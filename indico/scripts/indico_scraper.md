# Indico PDF Scraper 使用说明与原理解析

## 一、脚本简介
`indico_scraper.py` 是一个用于批量抓取 Indico 会议网站 PDF 文件的 Python 脚本。支持自动登录、递归爬取、PDF链接提取、批量下载等功能，适用于会议资料归档、学术报告收集等场景。

## 二、主要功能
1. **自动登录**：支持表单登录（用户名/密码），也可加载 cookies.txt 实现免登录。
2. **PDF链接提取**：自动识别页面上的 PDF 下载链接，包括 `<a>` 标签、属性、附件等。
3. **递归爬取**：可递归访问会议页面及其子页面，自动发现所有 PDF。
4. **批量下载**：加 `--download` 参数后，自动将所有 PDF 保存到 `slides` 文件夹。
5. **格式化输出**：支持 JSON/CSV 格式输出所有 PDF 信息。

## 三、使用方法
### 基本命令
```bash
python3 scripts/indico_scraper.py --url <会议页面URL>
```

### 递归爬取并下载所有 PDF
```bash
python3 scripts/indico_scraper.py --url <会议页面URL> --recursive --cookie-file cookies.txt --download
```

### 其他参数
- `--username`/`--password-env`：用于登录（如需权限）。
- `--output`：指定输出文件。
- `--format`：输出格式（json/csv）。
- `--max-depth`/`--max-pages`：递归深度与页面数限制。
- `--same-host-only`：只爬取同主机页面。
- `--allow-parent`：允许爬取父目录。

## 四、原理说明
### 1. 登录机制
- 优先尝试常见登录页面（如 `/login`、`/account/login`）。
- 自动识别表单中的用户名/密码字段，提交登录。
- 支持 cookies.txt 导入，适合已登录用户或 SSO 场景。

### 2. PDF链接提取
- 解析 HTML 页面，查找所有 `<a href="...">` 标签，筛选 `.pdf` 链接。
- 额外检查页面属性（如 data-*、其他标签属性）是否包含 PDF 链接。
- 对于 Indico 附件，自动拼接完整下载地址。
- 去重处理，确保每个 PDF 只下载一次。

### 3. 递归爬取
- 使用广度优先队列，按设定深度递归访问所有子页面。
- 只跟踪同主机、同事件路径的页面，避免爬虫跑偏。
- 每访问一个页面，自动提取 PDF 链接并加入下载列表。

### 4. 批量下载
- 若指定 `--download`，自动将所有 PDF 下载到 `slides` 文件夹。
- 支持断点续传（如已存在则跳过），下载失败自动提示。

### 5. 输出与扩展
- 默认输出所有 PDF 信息（标题、URL、文件名）为 JSON。
- 可选 CSV 格式，便于后续整理。
- 支持自定义输出路径。

## 五、常见问题
- **参数错误**：需加 `--url` 参数名。
- **登录失败**：建议用 cookies.txt 或检查用户名/密码。
- **下载失败**：检查网络、权限或 cookies 是否有效。
- **PDF未识别**：部分 Indico 页面需 JS 渲染，静态爬虫可能漏掉，建议用递归或手动补充。

## 六、目录结构
- `scripts/indico_scraper.py`：主脚本
- `slides/`：PDF下载保存目录
- `cookies.txt`：登录 cookie 文件（可选）

## 七、适用场景
- Indico 会议资料批量归档
- 学术报告自动收集
- 会议网站 PDF 批量下载

---
如需定制化功能或遇到特殊页面结构，可进一步调整脚本解析逻辑。
