import requests
from bs4 import BeautifulSoup
import http.cookiejar as cookiejar
import os
import argparse
import time

ns_url = ""
cookie_file = "cookies.txt"

def load_cookies(session, cookie_path):
    # 支持 Netscape/Mozilla cookies.txt 格式
    try:
        cj = cookiejar.MozillaCookieJar()
        cj.load(cookie_path, ignore_discard=True, ignore_expires=True)
        for c in cj:
            try:
                session.cookies.set(c.name, c.value, domain=getattr(c, 'domain', None) or None, path=getattr(c, 'path', None) or None)
            except Exception:
                session.cookies.set(c.name, c.value)
        print(f"Loaded cookies from {cookie_path}")
        return
    except Exception:
        pass
    # 兼容 HTTP 请求头格式
    try:
        with open(cookie_path, 'r', encoding='utf-8', errors='ignore') as fh:
            txt = fh.read()
        for line in txt.splitlines():
            if line.lower().startswith('cookie:'):
                cookie_str = line.split(':', 1)[1].strip()
                for pair in cookie_str.split(';'):
                    if '=' in pair:
                        k, v = pair.split('=', 1)
                        session.cookies.set(k.strip(), v.strip())
        print(f"Loaded header-style cookies from {cookie_path}")
    except Exception as e:
        print(f"Failed to load cookies: {e}")

def find_pdfs_and_namespaces(session, ns_url, ns):
    r = session.get(ns_url)
    soup = BeautifulSoup(r.text, 'html.parser')
    pdf_links = []
    namespaces = set()
    # 1. 原有 a 标签查找
    for a in soup.find_all('a', href=True):
        href = a['href']
        if 'fetch.php?media=' in href and href.endswith('.pdf'):
            full_url = requests.compat.urljoin(ns_url, href)
            pdf_links.append(full_url)
        if 'do=media&ns=' in href:
            ns_part = href.split('do=media&ns=')[-1].split('&')[0]
            namespaces.add(ns_part)
    # 2. 新增 <dl> 标签 title 查找
    for dl in soup.find_all('dl', title=True):
        filename = dl['title']
        if filename.lower().endswith('.pdf'):
            # 拼接下载链接
            fetch_url = f"https://ribf.riken.jp/SAMURAI/samuraiwiki/lib/exe/fetch.php?media={ns}:{filename}"
            pdf_links.append(fetch_url)
    return pdf_links, namespaces

def crawl_namespace(session, base_url, ns, visited_ns=None):
    if visited_ns is None:
        visited_ns = set()
    ns_url = f"{base_url}?do=media&ns={ns}"
    if ns in visited_ns:
        return []
    visited_ns.add(ns)
    pdfs, sub_namespaces = find_pdfs_and_namespaces(session, ns_url, ns)
    all_pdfs = list(pdfs)
    for sub_ns in sub_namespaces:
        all_pdfs.extend(crawl_namespace(session, base_url, sub_ns, visited_ns))
        time.sleep(0.5)  # 防止请求过快
    return all_pdfs

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="DokuWiki namespace PDF crawler (recursive)")
    parser.add_argument('--download', action='store_true', help='Download PDFs instead of just listing links')
    parser.add_argument('--cookie-file', default='cookies.txt', help='Cookie file for login')
    parser.add_argument('--ns-url', default='https://ribf.riken.jp/SAMURAI/samuraiwiki/doku.php?do=media&ns=samurai:experiments:24s047s053:meetinglog', help='Namespace media page URL')
    args = parser.parse_args()

    session = requests.Session()
    load_cookies(session, args.cookie_file)

    # 提取 base_url 和初始 ns
    from urllib.parse import urlparse, parse_qs
    parsed = urlparse(args.ns_url)
    base_url = f"{parsed.scheme}://{parsed.netloc}{parsed.path}"
    qs = parse_qs(parsed.query)
    ns = qs.get('ns', [''])[0]
    if not ns:
        print("No namespace specified in ns-url.")
        exit(1)

    pdf_links = crawl_namespace(session, base_url, ns)
    print(f"Found {len(pdf_links)} PDF files.")
    for url in pdf_links:
        print(url)

    if args.download:
        slide_dir = "slide"
        if not os.path.exists(slide_dir):
            os.makedirs(slide_dir)
        for url in pdf_links:
            resp = session.get(url)
            fname = url.split('media=')[-1].split('/')[-1]
            out_path = os.path.join(slide_dir, fname)
            if os.path.exists(out_path):
                print(f"Skip {out_path}, already exists.")
                continue
            with open(out_path, 'wb') as f:
                f.write(resp.content)
            print(f"Downloaded: {out_path}")