#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
translate.py —— 把英文内容翻译成中文

为什么需要：
    用户要求站点内容必须是中文，不许整段英文。即使主源已改为中文媒体，
    个别源仍可能返回英文条目（例如链接里的英文标题、英文摘要），
    必须在渲染前统一转成中文。

用什么：
    MyMemory 免费接口（无需 API Key）。经实测：
      - Google 免费 gtx 端点被墙（返回 Sorry 页）
      - LibreTranslate 公共实例全部 301/502
      - 有道免费接口返回空
    MyMemory 是唯一稳定可用的通道，但匿名额度有限（约每天 5000 字符），
    所以必须做三件事：缓存、预算、超预算时降级。

降级规则：
    预算耗尽或请求失败 → 返回空字符串，由调用方保留原文并标注「未翻译」，
    绝不静默丢弃条目。
"""
import hashlib
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request

_BASE = os.path.dirname(os.path.abspath(__file__))
CACHE_PATH = os.path.join(_BASE, "cache", "translate.json")

API = "https://api.mymemory.translated.net/get"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

MAX_SEG = 450          # MyMemory 单次请求约 500 字符上限，留余量
CHAR_BUDGET = 2600     # 每次运行最多翻译的源字符数（含缓存命中不计数）
SLEEP = 0.25           # 请求间隔，避免触发频率限制

_CJK = re.compile(r"[\u4e00-\u9fff]")
_ASCII_WORD = re.compile(r"[A-Za-z]")


def is_chinese(text, threshold=0.30):
    """判断文本是否已经是中文（中文字符占「字母+汉字」的比例）。"""
    if not text:
        return True
    letters = _ASCII_WORD.findall(text)
    han = _CJK.findall(text)
    total = len(letters) + len(han)
    if total == 0:
        return True
    return len(han) / total >= threshold


def _load_cache():
    try:
        with open(CACHE_PATH, encoding="utf-8") as fh:
            data = json.load(fh)
            return data if isinstance(data, dict) else {}
    except Exception:  # noqa: BLE001 缓存坏了就重建
        return {}


_cache = _load_cache()
_used = {"chars": 0}


def save_cache():
    if not _cache:
        return
    os.makedirs(os.path.dirname(CACHE_PATH), exist_ok=True)
    tmp = CACHE_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(_cache, fh, ensure_ascii=False)
    os.replace(tmp, CACHE_PATH)


def stats():
    return {"cached": len(_cache), "used_chars": _used["chars"], "budget": CHAR_BUDGET}


def _split(text, limit=MAX_SEG):
    """按句子切分，保证每段不超过 limit 字符。"""
    if len(text) <= limit:
        return [text]
    parts, buf = [], ""
    for sent in re.split(r"(?<=[.!?;:])\s+", text):
        while len(sent) > limit:          # 单句超长就硬切，优先在空格处
            cut = sent.rfind(" ", 0, limit)
            cut = cut if cut > limit // 2 else limit
            if buf:
                parts.append(buf)
                buf = ""
            parts.append(sent[:cut])
            sent = sent[cut:].lstrip()
        if len(buf) + len(sent) + 1 > limit:
            parts.append(buf)
            buf = sent
        else:
            buf = (buf + " " + sent).strip()
    if buf:
        parts.append(buf)
    return [p for p in parts if p.strip()]


def _call(segment):
    url = "%s?q=%s&langpair=en|zh-CN" % (API, urllib.parse.quote(segment))
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=25) as resp:
        payload = json.loads(resp.read().decode("utf-8", "ignore"))
    status = payload.get("responseStatus")
    if status != 200:
        raise RuntimeError("MyMemory 返回 %s：%s" % (status, payload.get("responseDetails")))
    text = (payload.get("responseData") or {}).get("translatedText") or ""
    if not text or text.strip().upper() == segment.strip().upper():
        raise RuntimeError("MyMemory 未返回译文")
    return text


def translate(text, budget=None):
    """把一段英文翻成中文。

    返回中文串；预算耗尽或失败返回 ""（调用方据此标注未翻译）。
    """
    if not text or is_chinese(text):
        return text

    key = hashlib.md5(text.encode("utf-8")).hexdigest()
    if key in _cache:
        return _cache[key]

    limit = CHAR_BUDGET if budget is None else budget
    if _used["chars"] + len(text) > limit:
        return ""
    _used["chars"] += len(text)

    out = []
    for seg in _split(text):
        for attempt in range(2):
            try:
                out.append(_call(seg))
                break
            except Exception:  # noqa: BLE001 失败重试一次再降级
                if attempt:
                    return ""
                time.sleep(0.8)
        time.sleep(SLEEP)

    result = " ".join(out).strip()
    if result:
        _cache[key] = result
    return result
