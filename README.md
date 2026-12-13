# 每日新闻速览

自动抓取多源新闻摘要，生成静态页并发布到 GitHub Pages。

- **站点**：https://tekkener2026.github.io/daily-digest/
- **数据快照**：`site/latest.json`（机器可读，方便以后接别的用途）
- **归档**：`site/archive/`

## 这套流水线怎么工作

```
GitHub Actions（每 4 小时，UTC 0/4/8/12/16/20 点过 7 分）
   └─ python build.py
        ├─ 复用 news_fetch.py 抓取 RSS（只用标准库，无需安装任何包）
        ├─ 渲染 site/index.html + 每日归档 + latest.json
        └─ git commit & push
             └─ GitHub Pages 从 main 分支 /site 目录自动发布
```

定时任务本身就是产物的生产流程，符合 GitHub Actions 的使用条款（禁止的是拿 Actions 干与本仓库发布无关的活）。

## 本地运行

```powershell
$env:Path = "D:\软件安装目录\python\Scripts\;D:\软件安装目录\python\;" + $env:Path
$env:HTTPS_PROXY = "http://127.0.0.1:10808"   # 本机访问境外 RSS 需要代理
python build.py
```

生成结果在 `site/`，直接用浏览器打开 `site/index.html` 即可预览。

## 文件说明

| 文件 | 作用 |
|---|---|
| `news_fetch.py` | 抓取核心：RSS 解析、正文首段回退、去重、链接去追踪参数 |
| `build.py` | 调用抓取逻辑并渲染静态 HTML |
| `site/` | 发布目录（产物，每次运行覆盖） |
| `.github/workflows/digest.yml` | 定时任务定义 |

## 想改的地方

- **换新闻源**：改 `news_fetch.py` 顶部的 `SOURCES` 列表
- **改更新频率**：改 `digest.yml` 里的 `cron`（最小间隔 5 分钟）
- **改样式**：改 `build.py` 里的 `CSS` 常量
- **只保留近 N 天归档**：在 `build.py` 末尾加清理逻辑
