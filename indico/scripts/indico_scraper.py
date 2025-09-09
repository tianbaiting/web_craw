#!/usr/bin/env python3
"""
Indico PDF scraper

Usage examples:
  python scripts/indico_scraper.py --url https://indico2.riken.jp/event/5134/s
  python scripts/indico_scraper.py --url https://indico2.riken.jp/event/5134/s --username you@example.com

The script will prompt for a password if a username is provided but no password is set via env var.

Notes:
- This script attempts to perform a form-based login by finding a form that contains a password input.
- It may fail on sites that require 2FA or external SSO providers.
- If the event pages are public, no login is required; the script will still collect PDF links.
"""
from __future__ import annotations

import argparse
import getpass
import json
import os
import sys
from typing import Dict, List, Optional
from urllib.parse import urljoin, urlparse
from collections import deque

import requests
from bs4 import BeautifulSoup
import re
import http.cookiejar as cookiejar
from http import cookies as http_cookies


def find_login_form(soup: BeautifulSoup):
    for form in soup.find_all("form"):
        if form.find("input", {"type": "password"}):
            return form
    return None


def guess_field_names(form) -> Dict[str, str]:
    inputs = {inp.get('name'): inp for inp in form.find_all('input') if inp.get('name')}

    username_candidates = ['username', 'user', 'email', 'login', 'userid', 'user_id']
    password_candidates = ['password', 'passwd', 'pass', 'pwd']

    username_field = None
    password_field = None

    for name in username_candidates:
        if name in inputs:
            username_field = name
            break

    for name in password_candidates:
        if name in inputs:
            password_field = name
            break

    # fallback: pick first non-hidden input as username, and the password input name if exists
    if not username_field:
        for name, inp in inputs.items():
            itype = inp.get('type', '').lower()
            if itype not in ('hidden', 'submit', 'button'):
                username_field = name
                break

    if not password_field:
        # find the input which originally had type password
        for inp in form.find_all('input'):
            if inp.get('type', '').lower() == 'password' and inp.get('name'):
                password_field = inp.get('name')
                break

    return {'username': username_field, 'password': password_field}


def login(session: requests.Session, base_url: str, username: str, password: str, verbose: bool = False) -> bool:
    """Attempt a form-based login. Returns True if login seems successful."""
    # try common login endpoints first
    tried = []
    candidates = [
        urljoin(base_url, '/account/login'),
        urljoin(base_url, '/login'),
        urljoin(base_url, '/auth/login'),
        urljoin(base_url, '/auth/LocalAuth'),
        base_url,
    ]

    for url in candidates:
        try:
            r = session.get(url, timeout=15)
        except Exception:
            continue
        if r.status_code != 200:
            continue
        soup = BeautifulSoup(r.text, 'html.parser')
        form = find_login_form(soup)
        if not form:
            continue

        action = form.get('action') or url
        action = urljoin(r.url, action)

        fields = {}
        for inp in form.find_all('input'):
            name = inp.get('name')
            if not name:
                continue
            val = inp.get('value', '')
            fields[name] = val

        names = guess_field_names(form)
        if not names['username'] or not names['password']:
            if verbose:
                print('Could not guess username/password field names for form at', action)
            continue

        fields[names['username']] = username
        fields[names['password']] = password

        # submit
        try:
            pr = session.post(action, data=fields, timeout=15)
        except Exception as e:
            if verbose:
                print('POST failed to', action, 'error:', e)
            continue

        # heuristic: if after login we are not on a login page and status is 200/302, assume success
        if pr.status_code in (200, 302):
            # follow redirect and look for a logout link or absence of password input
            try:
                rr = session.get(base_url, timeout=15)
                if 'logout' in rr.text.lower() or 'sign out' in rr.text.lower():
                    return True
                if 'password' not in rr.text.lower():
                    # best-effort success
                    return True
            except Exception:
                return True

    return False


def collect_pdfs(session: requests.Session, url: str) -> List[Dict[str, str]]:
    r = session.get(url, timeout=20)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, 'html.parser')
    return collect_pdfs_from_soup(soup, r.url)


def collect_pdfs_from_soup(soup: BeautifulSoup, base_url: str) -> List[Dict[str, str]]:
    """Extract PDF links from a BeautifulSoup-parsed page and return list of dicts."""
    links = []
    def sanitize_candidate(candidate: str) -> Optional[str]:
        if not candidate:
            return None
        s = candidate.strip()
        # if there's a full http(s) URL inside the string, extract it
        m = re.search(r"(https?://[^\s)']+?\.pdf(?:\?[^\s)']+)?)", s, re.IGNORECASE)
        if m:
            return m.group(1)
        # if looks like a path or filename (may contain labels like "(Protected)"), split at whitespace or paren
        token = re.split(r"[\s()]+", s)[0]
        if token:
            return urljoin(base_url, token)
        return None
    for a in soup.find_all('a', href=True):
        href = a['href']
        # sanitize href candidate (may contain extra display text)
        cand = sanitize_candidate(href)
        if cand and '.pdf' in cand.lower():
            full = cand
            text = (a.get_text() or '').strip()
            parsed = urlparse(full)
            fname = os.path.basename(parsed.path) or parsed.query or full
            links.append({'text': text, 'url': full, 'filename': fname})

    # Also check for attachments listed in data attributes or other attributes (simple heuristic)
    for tag in soup.find_all(attrs=True):
        for attr, val in tag.attrs.items():
            # attribute values can be lists (e.g., class), handle strings only
            if isinstance(val, str) and '.pdf' in val.lower():
                cand = sanitize_candidate(val)
                if not cand:
                    continue
                parsed = urlparse(cand)
                fname = os.path.basename(parsed.path) or cand
                links.append({'text': '', 'url': cand, 'filename': fname})

    # deduplicate by url
    seen = set()
    out = []
    for it in links:
        if it['url'] in seen:
            continue
        seen.add(it['url'])
        out.append(it)

    return out


def crawl_and_collect(session: requests.Session, start_url: str, max_depth: int = 2, same_host_only: bool = True, max_pages: int = 200, verbose: bool = False, allow_parent: bool = False) -> List[Dict[str, str]]:
    """Recursively crawl pages starting from start_url (bounded by depth and page limit) and collect PDF links.

    - same_host_only: restricts crawl to the same network location as start_url
    - max_pages: hard limit on number of HTML pages fetched to avoid runaway crawling
    """
    start_parsed = urlparse(start_url)
    base_netloc = start_parsed.netloc
    base_path = start_parsed.path.rstrip('/')

    q = deque()
    q.append((start_url, 0))
    visited = set()
    pdfs = []
    pages_visited = 0

    while q:
        url, depth = q.popleft()
        # normalize fragment
        url = url.split('#', 1)[0]
        if url in visited:
            continue
        if depth > max_depth:
            continue
        if pages_visited >= max_pages:
            if verbose:
                print('Reached max_pages limit', max_pages, file=sys.stderr)
            break

        visited.add(url)
        try:
            r = session.get(url, timeout=20)
        except Exception as e:
            if verbose:
                print('Fetch failed for', url, e, file=sys.stderr)
            continue

        # If link points directly to a PDF via redirect/content-type
        ctype = r.headers.get('Content-Type', '')
        if 'pdf' in ctype.lower():
            parsed = urlparse(r.url)
            fname = os.path.basename(parsed.path) or parsed.query or r.url
            pdfs.append({'text': '', 'url': r.url, 'filename': fname})
            continue

        # assume HTML
        try:
            soup = BeautifulSoup(r.text, 'html.parser')
        except Exception:
            continue

        pages_visited += 1

        # collect pdfs on this page
        page_pdfs = collect_pdfs_from_soup(soup, r.url)
        for it in page_pdfs:
            pdfs.append(it)

        # find links to follow
        for a in soup.find_all('a', href=True):
            href = a['href']
            full = urljoin(r.url, href)
            parsed = urlparse(full)
            # skip mailto, javascript, fragments
            if parsed.scheme not in ('http', 'https'):
                continue
            if same_host_only and parsed.netloc != base_netloc:
                continue

            # normalize
            full = full.split('#', 1)[0]
            if full in visited:
                continue

            # if link is a PDF, collect immediately
            if '.pdf' in parsed.path.lower() or '.pdf' in parsed.query.lower():
                fname = os.path.basename(parsed.path) or parsed.query or full
                pdfs.append({'text': (a.get_text() or '').strip(), 'url': full, 'filename': fname})
                continue

            # Heuristic: follow if path looks like a page (no file extension or html-like)
            ext = os.path.splitext(parsed.path)[1].lower()
            if ext in ('', '.html', '.htm') or parsed.path.endswith('/') or parsed.path == '':
                # optionally restrict to same event path if start had an event-style path
                if not allow_parent:
                    if base_path and base_path != '/' and not parsed.path.startswith(base_path):
                        # allow if the link path contains the event id
                        if str(start_parsed.path).strip('/') not in parsed.path:
                            # Also allow contribution/attachment paths which often live outside the base path
                            if '/contributions/' in parsed.path or '/attachments/' in parsed.path:
                                pass
                            else:
                                continue
                q.append((full, depth + 1))

    # deduplicate pdfs by url
    seen = set()
    out = []
    for it in pdfs:
        if it['url'] in seen:
            continue
        seen.add(it['url'])
        out.append(it)

    return out


def main(argv=None):
    p = argparse.ArgumentParser(description='Indico PDF scraper')
    p.add_argument('--url', '-u', required=True, help='Event page URL')
    p.add_argument('--username', help='Indico username (email). If omitted will try anonymous access')
    p.add_argument('--password-env', default='INDICO_PASSWORD', help='Environment variable name that holds password')
    p.add_argument('--output', '-o', help='Output file (json or csv). Default: prints JSON to stdout')
    p.add_argument('--format', choices=['json', 'csv'], default='json')
    p.add_argument('--recursive', action='store_true', help='Recursively crawl pages linked from the start URL')
    p.add_argument('--max-depth', type=int, default=5, help='Maximum crawl depth when --recursive is used')
    p.add_argument('--max-pages', type=int, default=200, help='Maximum number of pages to fetch when crawling')
    p.add_argument('--same-host-only', action='store_true', help='When crawling, restrict to same host as start URL')
    p.add_argument('--allow-parent', action='store_true', help='Allow crawling to follow links outside the start URL path (server/parent directories)')
    p.add_argument('--verbose', action='store_true')
    p.add_argument('--cookie-file', help='Path to Netscape-format cookies.txt to load into session (optional)')
    p.add_argument('--download', action='store_true', help='If set, download all found PDFs to slides directory')
    args = p.parse_args(argv)

    session = requests.Session()

    # load cookies from Netscape cookies.txt if provided
    def load_cookies_into_session(session: requests.Session, path: str, verbose: bool = False) -> None:
        """Try to load cookies from a file into the given requests session.

        Supports:
        - Netscape/Mozilla cookies.txt (loaded via MozillaCookieJar)
        - HTTP request dump containing a "Cookie: ..." header or "Set-Cookie:" lines
        If Netscape load fails, falls back to scanning for Cookie/Set-Cookie headers.
        """
        # first try Netscape/Mozilla cookiejar format
        try:
            cj = cookiejar.MozillaCookieJar()
            cj.load(path, ignore_discard=True, ignore_expires=True)
            # transfer cookies into requests' session cookie jar
            for c in cj:
                try:
                    session.cookies.set(c.name, c.value, domain=getattr(c, 'domain', None) or None, path=getattr(c, 'path', None) or None)
                except Exception:
                    # best-effort: set without domain/path
                    session.cookies.set(c.name, c.value)
            if verbose:
                print('Loaded Netscape/Mozilla cookies from', path, file=sys.stderr)
            return
        except Exception:
            # fallthrough to header-style parsing
            pass

        # fallback: parse Cookie: or Set-Cookie: lines from a saved HTTP request/response text
        try:
            with open(path, 'r', encoding='utf-8', errors='ignore') as fh:
                txt = fh.read()
        except Exception as e:
            if verbose:
                print('Could not read cookie file', path, e, file=sys.stderr)
            return

        cookie_map = {}

        # collect Cookie: header(s)
        for line in txt.splitlines():
            if ':' not in line:
                continue
            k, v = line.split(':', 1)
            if k.strip().lower() == 'cookie':
                # v contains name=val; name2=val2
                try:
                    sc = http_cookies.SimpleCookie()
                    sc.load(v)
                    for name, morsel in sc.items():
                        cookie_map[name] = morsel.value
                except Exception:
                    # fallback simple split
                    parts = v.split(';')
                    for p in parts:
                        if '=' in p:
                            n, val = p.split('=', 1)
                            cookie_map[n.strip()] = val.strip()

        # collect Set-Cookie: lines (pick first token before ';')
        for line in txt.splitlines():
            if ':' not in line:
                continue
            k, v = line.split(':', 1)
            if k.strip().lower() == 'set-cookie':
                try:
                    sc = http_cookies.SimpleCookie()
                    sc.load(v)
                    for name, morsel in sc.items():
                        cookie_map[name] = morsel.value
                except Exception:
                    token = v.split(';', 1)[0]
                    if '=' in token:
                        n, val = token.split('=', 1)
                        cookie_map[n.strip()] = val.strip()

        if cookie_map:
            session.cookies.update(cookie_map)
            if verbose:
                print(f'Loaded {len(cookie_map)} cookies from header-style file {path}', file=sys.stderr)
        else:
            if verbose:
                print('No cookies found in', path, file=sys.stderr)

    if args.cookie_file:
        load_cookies_into_session(session, args.cookie_file, verbose=args.verbose)

    if args.username:
        pwd = os.environ.get(args.password_env)
        if not pwd:
            pwd = getpass.getpass(f'Password for {args.username}: ')
        ok = login(session, args.url, args.username, pwd, verbose=args.verbose)
        if not ok:
            print('Warning: login may have failed. The script will still try to fetch the page (public pages may work).', file=sys.stderr)

    try:
        if args.recursive:
            items = crawl_and_collect(session, args.url, max_depth=args.max_depth, same_host_only=args.same_host_only, max_pages=args.max_pages, verbose=args.verbose, allow_parent=args.allow_parent)
        else:
            items = collect_pdfs(session, args.url)
    except Exception as e:
        print('Failed to fetch or parse the page:', e, file=sys.stderr)
        sys.exit(2)

    # 如果指定 --download，则下载所有 PDF 到 slides 文件夹
    if args.download:
        slides_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'slides')
        os.makedirs(slides_dir, exist_ok=True)
        print(f"Downloading {len(items)} PDFs to {slides_dir} ...", file=sys.stderr)
        for it in items:
            url = it['url']
            fname = it['filename']
            target = os.path.join(slides_dir, fname)
            try:
                resp = session.get(url, timeout=60)
                resp.raise_for_status()
                with open(target, 'wb') as f:
                    f.write(resp.content)
                print(f"Saved: {fname}", file=sys.stderr)
            except Exception as e:
                print(f"Failed to download {url}: {e}", file=sys.stderr)

    if args.format == 'json':
        out = json.dumps(items, ensure_ascii=False, indent=2)
        if args.output:
            with open(args.output, 'w', encoding='utf-8') as f:
                f.write(out)
        else:
            print(out)
    else:
        # csv
        import csv
        if args.output:
            fp = open(args.output, 'w', newline='', encoding='utf-8')
        else:
            fp = sys.stdout
        writer = csv.writer(fp)
        writer.writerow(['text', 'url', 'filename'])
        for it in items:
            writer.writerow([it['text'], it['url'], it['filename']])
        if args.output:
            fp.close()


if __name__ == '__main__':
    main()
