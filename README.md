# 每日新闻速览

自动抓取中文新闻源，生成静态页并发布到 GitHub Pages。**页面内容强制中文**——用户明确要求，不许出现整段英文。

- **站点**：https://tekkener2026.github.io/daily-digest/
- **机器可读快照**：`docs/latest.json`
- **历史归档**：`docs/archive/`

## 架构（为什么不用 GitHub Actions）

流水线跑在 **1 号服务器**上，不是 GitHub Actions：

```
1 号服务器 /opt/jobs/ensure.sh（每分钟自检）
   └─ 每 4 小时触发 /opt/jobs/run/digest_push.sh
        ├─ cd /opt/daily-digest && python3 build.py
        │    ├─ news_fetch.py 抓 4 家中文媒体的 RSS
        │    ├─ translate.py 兜底：非中文内容翻成中文
        │    ├─ opencc 把 BBC 中文（只有繁体版）转成简体
        │    └─ 渲染 docs/index.html + 每日归档 + latest.json
        └─ 用 Deploy Key 直接 git push 到 main
             └─ GitHub Pages 从 main 分支 /docs 目录发布
```

**放弃 Actions 的原因**：本机 gh CLI 的 token 只有 `repo` scope，缺 `workflow` scope，
推含 `.github/workflows/*.yml` 的提交会被 GitHub 直接拒收
（`refusing to allow an OAuth App to create or update workflow ... without workflow scope`）。
服务器构建 + Deploy Key 推送绕开了这个限制，也不消耗 Actions 额度。

**Pages 的目录限制**：分支发布模式下 `source[path]` 只能是 `/` 或 `/docs`，
所以产物目录必须叫 `docs`（原名 `site` 已改掉，`build.py` 里的 `OUT_DIR` 同步改）。

## 新闻源（全部原生中文）

| 源 | 地址 |
|---|---|
| 德国之声中文 | `https://rss.dw.com/rdf/rss-chi-all` |
| 法国国际广播电台中文 | `https://www.rfi.fr/cn/rss` |
| 纽约时报中文网 | `https://cn.nytimes.com/rss/` |
| BBC 中文（繁体，本地转简体） | `https://feeds.bbci.co.uk/zhongwen/trad/rss.xml` |

选中文媒体而不是「英文源 + 机器翻译」，是因为记者直接用中文写的质量远高于机翻。
`translate.py` 只做保险，处理个别源偶尔混进的英文条目。

## 翻译层（translate.py）

- 通道：MyMemory 免费接口（无需 API Key）。实测 Google gtx 返回拦截页、LibreTranslate 公共实例全挂、有道返回空，MyMemory 是唯一稳定可用的。
- 三道防线：`cache/translate.json` 缓存 → 单次运行 2600 字符预算 → 超预算/失败时保留原文并在页面标注「原文未翻译」，绝不静默丢条目。
- 匿名额度约 5000 字符/天，所以主源必须用中文媒体，翻译只当兜底。

## 本地运行

```powershell
$env:Path = "D:\软件安装目录\python\Scripts\;D:\软件安装目录\python\;" + $env:Path
$env:HTTPS_PROXY = "http://127.0.0.1:10808"   # 本机访问境外 RSS 需要代理
cd H:\open code\daily-digest
python build.py
```

生成结果在 `docs/`，用浏览器打开 `docs/index.html` 预览。

繁体转简体依赖 `opencc-python-reimplemented`（可选）：装不上就保留繁体，不影响出站。

## 文件说明

| 文件 | 作用 |
|---|---|
| `news_fetch.py` | 抓取核心：RSS 解析、正文首段回退、去重、链接去追踪参数 |
| `build.py` | 调用抓取 + 翻译，渲染静态 HTML 与归档 |
| `translate.py` | 英文转中文（MyMemory + 缓存 + 预算） |
| `docs/` | 发布目录（产物，每次运行覆盖） |
| `cache/` | 翻译缓存（本地生成，不进仓库） |

## 想改的地方

- **换新闻源**：改 `news_fetch.py` 顶部的 `SOURCES` 列表（必须选中文源）
- **改更新频率**：改 1 号 `/opt/jobs/ensure.sh` 里的间隔秒数（当前 14400 秒 = 4 小时）
- **改样式**：改 `build.py` 里的 `CSS` 常量
- **调翻译预算**：改 `translate.py` 里的 `CHAR_BUDGET`
