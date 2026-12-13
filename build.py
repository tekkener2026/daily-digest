#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
build.py —— 调用 news_fetch 抓取，渲染成静态 HTML 发布到 GitHub Pages

设计原则：
1. 抓取逻辑完全复用 news_fetch.py（不重复实现，避免两套规则漂移）
2. 单个源失败不影响整站（保留上次内容 + 顶部标注异常）
3. 零第三方依赖，只用标准库，GitHub Actions 的 ubuntu-latest 可直接跑
"""
import html
import json
import os
import sys
import time
from datetime import datetime, timezone, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import news_fetch as nf  # noqa: E402

OUT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "docs")
ARCHIVE_DIR = os.path.join(OUT_DIR, "archive")
CST = timezone(timedelta(hours=8))


def esc(text):
    return html.escape(text or "", quote=True)


def collect():
    """返回 [(源名, [条目], 错误信息或 None)]"""
    result = []
    for name, url in nf.SOURCES:
        try:
            items = nf.enrich(nf.parse(nf.fetch(url))[: nf.LIMIT])
            result.append((name, items, None))
        except Exception as exc:  # noqa: BLE001 单源失败不拖垮整站
            result.append((name, [], "%s: %s" % (type(exc).__name__, exc)))
        time.sleep(0.4)
    return result


CSS = """
:root{color-scheme:dark}
*{box-sizing:border-box}
body{margin:0;background:#0f1117;color:#e6e8ee;font:16px/1.75 "PingFang SC","Microsoft YaHei",system-ui,sans-serif}
header{padding:40px 20px 24px;border-bottom:1px solid #1e2430;background:linear-gradient(180deg,#141821,#0f1117)}
.wrap{max-width:860px;margin:0 auto;padding:0 20px}
h1{margin:0 0 8px;font-size:26px;letter-spacing:.5px}
.meta{color:#7c8698;font-size:13px}
.meta a{color:#6ea8fe;text-decoration:none}
.badge{display:inline-block;padding:2px 9px;border-radius:999px;font-size:12px;margin-left:8px;border:1px solid #2a3040}
.badge.ok{color:#7bd88f;border-color:#265c36;background:#12211a}
.badge.warn{color:#e0b060;border-color:#5c4a1e;background:#221c12}
section{margin:34px 0}
h2{font-size:17px;margin:0 0 14px;color:#aeb8cc;font-weight:600;display:flex;align-items:center;gap:10px}
h2::before{content:"";width:3px;height:16px;background:#4a7dff;border-radius:2px}
article{padding:16px 18px;margin:0 0 12px;background:#151a23;border:1px solid #1e2430;border-radius:10px;transition:border-color .15s}
article:hover{border-color:#2f3a4d}
article h3{margin:0 0 6px;font-size:16px;line-height:1.5}
article h3 a{color:#dbe3f0;text-decoration:none}
article h3 a:hover{color:#6ea8fe}
.time{color:#69758a;font-size:12px;margin-bottom:8px}
.summary{color:#9aa6ba;font-size:14px}
.tag{font-size:11px;color:#5f6b80;border:1px solid #232a38;border-radius:4px;padding:1px 6px;margin-left:6px}
.err{color:#d98b8b;font-size:13px;padding:12px 16px;background:#221414;border:1px solid #402020;border-radius:8px}
footer{padding:40px 20px 60px;color:#5a6478;font-size:12px;text-align:center;border-top:1px solid #1a1f29;margin-top:40px}
footer a{color:#6b7891}
"""


def render(sections, now):
    ok = sum(1 for _, items, err in sections if not err)
    total = len(sections)

    parts = []
    for name, items, err in sections:
        parts.append('<section><h2>%s</h2>' % esc(name))
        if err:
            parts.append('<div class="err">本次抓取失败：%s（下次运行会自动重试）</div>' % esc(err))
        elif not items:
            parts.append('<div class="err">该源本次返回空列表</div>')
        else:
            for it in items:
                link = nf.clean_link(it.get("link", "")) if it.get("link") else ""
                title = esc(it.get("title", "(无标题)"))
                head = '<a href="%s" target="_blank" rel="noopener">%s</a>' % (esc(link), title) if link else title
                tag = '<span class="tag">正文首段</span>' if it.get("from_body") else ""
                summary = esc(it.get("summary", "")) or "该源未提供摘要"
                parts.append(
                    '<article><h3>%s</h3><div class="time">%s%s</div><div class="summary">%s</div></article>'
                    % (head, esc(nf.short_time(it.get("published", ""))), tag, summary)
                )
        parts.append("</section>")

    badge = '<span class="badge %s">%d/%d 源正常</span>' % ("ok" if ok == total else "warn", ok, total)

    page = """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>每日新闻速览</title>
<meta name="description" content="自动抓取的多源新闻摘要，定时更新">
<style>%s</style></head>
<body>
<header><div class="wrap">
<h1>每日新闻速览 %s</h1>
<div class="meta">最近更新：%s ｜ 来源：%d 家主流媒体 ｜ <a href="archive/">历史归档</a>%s</div>
</div></header>
<main class="wrap">%s</main>
<footer>
本页由 GitHub Actions 定时抓取自动生成，内容版权归原媒体所有，仅作个人阅读索引。<br>
原始来源：Al Jazeera ｜ BBC News ｜ The Guardian
</footer>
</body></html>""" % (CSS, badge, now.strftime("%Y-%m-%d %H:%M"), total, "", "".join(parts))

    # badge 放在 h1 里更合适
    page = page.replace("<h1>每日新闻速览 ", "<h1>每日新闻速览<span class=\"badge %s\">%d/%d 源正常</span> " % (
        "ok" if ok == total else "warn", ok, total), 1)
    return page, ok, total


def main():
    os.makedirs(ARCHIVE_DIR, exist_ok=True)
    now = datetime.now(CST)

    sections = collect()
    page, ok, total = render(sections, now)

    with open(os.path.join(OUT_DIR, "index.html"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write(page)

    # 每日归档一份
    day = now.strftime("%Y-%m-%d")
    with open(os.path.join(ARCHIVE_DIR, day + ".html"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write(page)

    # 机器可读快照，方便以后接别的用途
    snapshot = {
        "generated_at": now.isoformat(),
        "sources_ok": ok,
        "sources_total": total,
        "sources": [
            {
                "name": name,
                "error": err,
                "items": [
                    {
                        "title": it.get("title", ""),
                        "link": nf.clean_link(it.get("link", "")) if it.get("link") else "",
                        "published": it.get("published", ""),
                        "summary": it.get("summary", ""),
                        "from_body": bool(it.get("from_body")),
                    }
                    for it in items
                ],
            }
            for name, items, err in sections
        ],
    }
    with open(os.path.join(OUT_DIR, "latest.json"), "w", encoding="utf-8", newline="\n") as fh:
        json.dump(snapshot, fh, ensure_ascii=False, indent=1)

    # 归档索引
    days = sorted(
        (f[:-5] for f in os.listdir(ARCHIVE_DIR) if f.endswith(".html")), reverse=True
    )
    links = "\n".join(
        '<li><a href="%s.html">%s</a></li>' % (d, d) for d in days
    )
    with open(os.path.join(ARCHIVE_DIR, "index.html"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write(
            """<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>归档 · 每日新闻速览</title><style>%s</style></head>
<body><header><div class="wrap"><h1>历史归档</h1>
<div class="meta"><a href="../">← 返回首页</a> ｜ 共 %d 天</div></div></header>
<main class="wrap"><section><ul class="arch">%s</ul></section></main></body></html>"""
            % (CSS + "\n.arch{list-style:none;padding:0;display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:10px}\n.arch a{display:block;padding:12px 14px;background:#151a23;border:1px solid #1e2430;border-radius:8px;color:#c3cfe2;text-decoration:none}.arch a:hover{border-color:#2f3a4d;color:#6ea8fe}",
               len(days), links)
        )

    print("生成完成：%d/%d 源正常，输出 %s" % (ok, total, OUT_DIR))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
