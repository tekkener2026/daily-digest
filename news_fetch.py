#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
news_fetch.py —— 主流媒体新闻抓取（RSS + 正文首段回退）

源：全部为中文媒体（用户要求站点内容必须是中文，不许整段英文）
    - 德国之声中文、法国国际广播电台中文、纽约时报中文网、BBC 中文
    这四家都是国际新闻的中文版，由记者直接用中文撰写，质量优于机器翻译。

只用 Python 标准库，无需装第三方包。
输出：纯文本到标准输出（由 ensure.sh 重定向到 /opt/jobs/data/news/latest.txt）

规则见 /opt/jobs/RULES-news.md：
每条必须是 标题 + 时间 + 链接 + 内容摘要 五要素，只有标题和链接的条目不合格。
R2：摘要 200~400 字符；R3 第 3 条：RSS 摘要不足时回退抓正文首段，并如实标注来源。
"""
import sys
import time
import re
import html
import difflib
import urllib.request
import urllib.error
import xml.etree.ElementTree as ET
from datetime import datetime, timezone, timedelta
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode
from concurrent.futures import ThreadPoolExecutor

SOURCES = [
    ("德国之声中文", "https://rss.dw.com/rdf/rss-chi-all"),
    ("法国国际广播电台中文", "https://www.rfi.fr/cn/rss"),
    ("纽约时报中文网", "https://cn.nytimes.com/rss/"),
    ("BBC 中文", "https://feeds.bbci.co.uk/zhongwen/trad/rss.xml"),
]

UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0 Safari/537.36")
LIMIT = 12
TIMEOUT = 25
SUMMARY_LIMIT = 400          # 摘要字符上限（RULES-news R2：200~400 字符）
MIN_SUMMARY = 200            # 低于此长度就回退抓正文（R3 第 3 条）
BODY_TIMEOUT = 12
BODY_WORKERS = 6

# R1：链接必须去掉 RSS 追踪参数
TRACK_PARAMS = {
    "traffic_source", "at_medium", "at_campaign", "at_custom1", "at_custom2",
    "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
    "fbclid", "gclid", "ref", "ref_src", "cmpid",
}

TAG_RE = re.compile(r"<[^>]+>")
WS_RE = re.compile(r"\s+")
BLOCK_RE = re.compile(r"<(script|style|noscript|template)\b[^>]*>.*?</\1>", re.S | re.I)
P_RE = re.compile(r"<p\b[^>]*>(.*?)</p>", re.S | re.I)
BOILER_RE = re.compile(
    r"(Continue reading|The post .{0,80}? appeared first on|Read more:?|"
    r"Sign up (for|to)|Get the latest|All rights reserved|Share this article|"
    r"Follow us on|Subscribe to|^Published |^Updated |^Image source|^Media caption|"
    r"This video can not be played|^Watch: |^Advertisement|^By [A-Z])",
    re.I,
)


def clean_text(raw, limit=SUMMARY_LIMIT):
    """去掉 HTML 标签与实体，压缩空白，按 limit 截断。"""
    if not raw:
        return ""
    t = TAG_RE.sub(" ", raw)
    t = html.unescape(t)
    t = WS_RE.sub(" ", t).strip()
    t = re.sub(r"\s*Continue reading\.{0,3}\s*$", "", t).strip()
    if len(t) > limit:
        t = t[:limit].rstrip()
        # 不切在半个词上：退到最近的空格
        if " " in t[-25:]:
            t = t[:t.rfind(" ")]
        t = t.rstrip(" ,;:.-—") + "…"
    return t


def clean_link(link):
    """去掉追踪参数，保留真正有意义的 query。"""
    if not link:
        return ""
    parts = urlsplit(link.strip())
    q = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
         if k.lower() not in TRACK_PARAMS]
    return urlunsplit((parts.scheme, parts.netloc, parts.path,
                       urlencode(q), ""))


def fetch(url, accept="application/rss+xml, application/xml, text/xml, */*"):
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Accept": accept,
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.5",
    })
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        return resp.read()


def fetch_page(url):
    """抓文章页，返回解码后的 HTML 文本。"""
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Accept": "text/html,application/xhtml+xml",
        "Accept-Language": "en-US,en;q=0.9",
    })
    with urllib.request.urlopen(req, timeout=BODY_TIMEOUT) as resp:
        ctype = (resp.headers.get("Content-Type") or "").lower()
        raw = resp.read(600000)
    charset = "utf-8"
    m = re.search(r"charset=([\w-]+)", ctype)
    if m:
        charset = m.group(1)
    try:
        return raw.decode(charset, "ignore")
    except LookupError:
        return raw.decode("utf-8", "ignore")


def drop_titleish(text, title):
    """正文首段常把标题再抄一句，与标题高度相似就丢掉这一句。"""
    m = re.match(r"(.{10,200}?[.!?])\s+", text)
    if not m:
        return text
    ratio = difflib.SequenceMatcher(None, m.group(1).lower(), (title or "").lower()).ratio()
    return text[m.end():].strip() if ratio > 0.6 else text


def body_summary(url, title=""):
    """R3 第 3 条：取正文段落拼成 200~400 字符的摘要，失败返回空串。"""
    head = re.sub(r"\W+", " ", (title or "").lower()).strip()[:40]
    try:
        page = fetch_page(url)
    except Exception:  # noqa: BLE001 单条失败不影响整体
        return ""
    page = BLOCK_RE.sub(" ", page)
    paras = []
    for raw_p in P_RE.findall(page):
        t = clean_text(raw_p, 1200)
        if len(t) < 60:            # 太短的多半是图注、署名
            continue
        if BOILER_RE.search(t):
            continue
        # 跳过与标题重复的首段（页面常把标题再做成一个 <p>）
        if head and re.sub(r"\W+", " ", t.lower()).strip().startswith(head):
            continue
        t = drop_titleish(t, title)
        if len(t) < 60:
            continue
        paras.append(t)
    if not paras:
        return ""
    buf = ""
    for p in paras:
        if len(buf) >= MIN_SUMMARY:
            break
        buf = (buf + " " + p).strip()
    # 句末收口，避免断在半句
    if len(buf) > SUMMARY_LIMIT:
        cut = buf[:SUMMARY_LIMIT]
        dot = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
        buf = (cut[:dot + 1] if dot > MIN_SUMMARY // 2 else cut.rstrip()) + "…"
    return buf.strip()


def _local(tag):
    """取标签的本地名，去掉 {namespace} 前缀。"""
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _text(el, *names):
    """按本地名取第一个非空子元素文本。"""
    for ch in el:
        if _local(ch.tag) in names:
            val = (ch.text or "").strip()
            if val:
                return val
    return ""


def parse(xml_bytes):
    """兼容 RSS 1.0(RDF) / RSS 2.0 / Atom。
    返回 [{'title','published','link','summary'}, ...]（RULES-news R1/R2）。

    注意：德国之声用的是 RSS 1.0 RDF，条目是 {http://purl.org/rss/1.0/}item，
    带命名空间前缀，所以不能按精确标签名 iter("item") 匹配，
    必须按本地名判断，否则整源解析出 0 条。
    """
    items = []
    root = ET.fromstring(xml_bytes)

    for it in root.iter():
        if _local(it.tag) != "item":
            continue
        title = _text(it, "title")
        link = _text(it, "link")
        if not link:                                   # Atom 风格：href 属性
            for ch in it:
                if _local(ch.tag) == "link":
                    link = (ch.get("href") or "").strip()
                    if link:
                        break
        pub = _text(it, "pubDate", "date", "published", "updated")
        summary = _text(it, "description", "summary", "content", "encoded")
        if title or link:
            items.append({
                "title": title,
                "published": pub,
                "link": link,
                "summary": clean_text(summary),
            })

    # Atom: entry（RDF/2.0 都没抓到时的兜底）
    if not items:
        ns = {"a": "http://www.w3.org/2005/Atom"}
        for it in root.iter("{http://www.w3.org/2005/Atom}entry"):
            title = (it.findtext("a:title", default="", namespaces=ns) or "").strip()
            link_el = it.find("a:link", ns)
            link = link_el.get("href", "") if link_el is not None else ""
            pub = (it.findtext("a:updated", default="", namespaces=ns) or "").strip()
            summary = (it.findtext("a:summary", default="", namespaces=ns) or "").strip()
            if not summary:
                summary = (it.findtext("a:content", default="", namespaces=ns) or "").strip()
            if title or link:
                items.append({
                    "title": title,
                    "published": pub,
                    "link": link,
                    "summary": clean_text(summary),
                })

    # R5：标题为空的条目直接丢弃
    return [x for x in items if x["title"]]


def enrich(items):
    """R2/R3：RSS 摘要不足 200 字符的，回退抓正文首段补足。"""
    need = [it for it in items if len(it["summary"]) < MIN_SUMMARY and it["link"]]
    if not need:
        return items
    with ThreadPoolExecutor(max_workers=BODY_WORKERS) as pool:
        results = list(pool.map(lambda it: body_summary(it["link"], it["title"]), need))
    for it, body in zip(need, results):
        if len(body) > len(it["summary"]):
            it["summary"] = body
            it["from_body"] = True
    return items


CST = timezone(timedelta(hours=8))


def _to_cst(dt):
    if dt.tzinfo is None:          # "%Z" 解析出的 GMT 是无时区的
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(CST)


def short_time(raw):
    """把各种时间格式压成 2026-12-07 09:30（北京时间），解析不了就原样截断。"""
    if not raw:
        return "时间未知"
    text = raw.strip()
    for fmt in ("%a, %d %b %Y %H:%M:%S %z", "%a, %d %b %Y %H:%M:%S %Z",
                "%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%SZ",
                "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return _to_cst(datetime.strptime(text, fmt)).strftime("%Y-%m-%d %H:%M")
        except ValueError:
            continue
    try:                            # ISO 8601 带偏移或毫秒
        return _to_cst(datetime.fromisoformat(text.replace("Z", "+00:00"))).strftime("%Y-%m-%d %H:%M")
    except ValueError:
        pass
    return text[:25]


def main():
    out = []
    out.append("=" * 56)
    out.append("主流媒体新闻速览  " + datetime.now().strftime("%Y-%m-%d %H:%M %Z"))
    out.append("=" * 56)

    ok_count = 0
    for name, url in SOURCES:
        out.append("")
        out.append(f"【{name}】")
        try:
            items = parse(fetch(url))
            if not items:
                out.append("  （该源本次返回空列表）")
                continue
            ok_count += 1
            items = enrich(items[:LIMIT])
            for idx, it in enumerate(items[:LIMIT], 1):
                out.append(f"{idx:>2}. {it['title']}")
                out.append(f"    时间: {short_time(it['published'])}")
                if it["link"]:
                    out.append("    链接: " + clean_link(it["link"]))
                # R1/R3：摘要必须出现，缺失时写明原因，不许省略
                if not it["summary"]:
                    out.append("    摘要: 该源未提供摘要")
                else:
                    label = "摘要（正文首段）" if it.get("from_body") else "摘要"
                    out.append(f"    {label}: {it['summary']}")
        except urllib.error.HTTPError as e:
            out.append(f"  （抓取失败：HTTP {e.code}）")
        except urllib.error.URLError as e:
            out.append(f"  （抓取失败：{e.reason}）")
        except ET.ParseError as e:
            out.append(f"  （解析失败：{e}）")
        except Exception as e:  # noqa: BLE001 保证单个源出错不影响整体
            out.append(f"  （未知错误：{type(e).__name__}: {e}）")
        time.sleep(0.5)

    out.append("")
    out.append(f"—— 共 {ok_count}/{len(SOURCES)} 个源抓取成功 ——")
    sys.stdout.write("\n".join(out) + "\n")

    # 一个源都没成功时返回非零，方便 ensure.sh 记日志、下分钟重试
    return 0 if ok_count else 1


if __name__ == "__main__":
    sys.exit(main())
