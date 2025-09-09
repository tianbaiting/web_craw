# DokuWiki Namespace PDF Crawler 使用说明

## 简介
本脚本用于批量抓取 DokuWiki 某命名空间下的所有 PDF 文件，支持递归遍历子命名空间，并可自动下载所有 PDF 到本地 `slide` 文件夹。适用于会议资料归档、实验文档收集等场景。

## 功能概述
- 支持 cookies 登录（兼容 cookies.txt 和 HTTP header 格式）
- 自动递归遍历命名空间及其子空间，发现所有 PDF 文件
- 解析页面 `<a>` 标签和 `<dl title="xxx.pdf">` 标签，智能拼接下载链接
- 可选参数实现批量下载到本地

## 使用方法
### 1. 基本命令
仅输出所有 PDF 链接：
```bash
python dokuwiki_craw.py --ns-url <命名空间页面URL> --cookie-file <cookies.txt>
```

### 2. 批量下载所有 PDF
```bash
python dokuwiki_craw.py --ns-url <命名空间页面URL> --cookie-file <cookies.txt> --download
```
所有 PDF 会自动保存到 `slide` 文件夹。

### 3. 参数说明
- `--ns-url`：DokuWiki 命名空间媒体页面 URL（如 `...?do=media&ns=samurai`）
- `--cookie-file`：登录 cookie 文件，支持 Netscape/Mozilla 格式或 HTTP header 格式
- `--download`：如指定则自动下载所有 PDF 到 `slide` 文件夹

## 原理说明
1. **登录认证**：通过加载 cookies.txt 文件，模拟已登录状态，支持 DokuWiki 权限页面访问。
2. **页面解析**：使用 BeautifulSoup 解析 HTML，查找所有 PDF 链接，包括：
   - `<a href="...fetch.php?media=...pdf">` 直接下载链接
   - `<dl title="xxx.pdf">` 媒体管理器中的 PDF 文件名，自动拼接 fetch.php 下载地址
3. **递归遍历**：自动发现页面中的子命名空间链接，递归进入所有子空间，确保所有 PDF 均被发现。
4. **批量下载**：如指定 `--download`，则自动下载所有 PDF 文件到本地 `slide` 文件夹，已存在文件自动跳过。

## 目录结构
- `dokuwiki_craw.py`：主脚本
- `cookies.txt`：登录 cookie 文件
- `slide/`：PDF 下载保存目录

## 常见问题
- **无法登录/无权限**：请确认 cookies.txt 有效且为登录状态
- **PDF未识别**：部分页面结构特殊，可补充解析逻辑或手动下载
- **下载失败**：检查网络、权限或 cookies 是否过期

## 适用场景
- DokuWiki 会议/实验文档批量归档
- 项目资料自动收集
- 需要递归下载命名空间下所有 PDF 的场合

---
如需定制化功能或遇到特殊页面结构，可进一步调整脚本解析逻辑。
