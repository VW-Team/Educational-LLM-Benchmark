#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""省级/地市级教育考试机构官网的来源发现。

对每个站点：抓首页与候选栏目页，挑出正文里含
「中考 / 初中学业水平 / 试题 / 真题 / 试卷 / 答案」的链接，输出成 JSON 供后续筛选。

用法：
  python discover.py sites <sites.txt> <out.json> [--depth 1]
  python discover.py links <url> [...]            # 只看单页链接
"""

import argparse
import json
import os
import re
import subprocess
import sys
from urllib.parse import urljoin, urlparse

sys.stdout.reconfigure(encoding="utf-8")

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")
# 用 curl 而不是 requests：不少政务站点会按 TLS 指纹拦 Python 客户端，curl 更稳
KEY = re.compile(r"中考|初中学业|学业水平|试题|真题|试卷|参考答案")
SKIP = re.compile(r"javascript:|mailto:|\.(jpg|jpeg|png|gif|css|js|ico)$", re.I)


def fetch(url: str, timeout: int = 25) -> str:
    for _ in range(3):
        p = subprocess.run(
            ["curl.exe", "-s", "-L", "-k", "-A", UA, "--max-time", str(timeout), url],
            capture_output=True,
        )
        if p.returncode == 0 and len(p.stdout) > 500:
            for enc in ("utf-8", "gbk"):
                try:
                    return p.stdout.decode(enc)
                except UnicodeDecodeError:
                    continue
    return ""


def links_of(html: str, base: str):
    out = []
    for m in re.finditer(r'<a[^>]+href=["\']([^"\']+)["\'][^>]*>(.*?)</a>', html, re.S | re.I):
        href, text = m.group(1).strip(), re.sub(r"<[^>]+>", "", m.group(2)).strip()
        if not text or SKIP.search(href):
            continue
        if KEY.search(text) or KEY.search(href):
            out.append({"text": text[:80], "url": urljoin(base, href)})
    return out


def same_host(a: str, b: str) -> bool:
    return urlparse(a).netloc == urlparse(b).netloc


def crawl(name: str, url: str, depth: int):
    html = fetch(url)
    if not html:
        return {"name": name, "url": url, "error": "fetch failed", "found": []}
    found = links_of(html, url)
    seen = {f["url"] for f in found}
    # 再往「栏目页」下钻一层，找历年试卷列表
    if depth > 0:
        sections = [f for f in found if re.search(r"中考|初中学业|学业水平", f["text"])][:6]
        for s in sections:
            if not same_host(s["url"], url):
                continue
            sub = links_of(fetch(s["url"]), s["url"])
            for f in sub:
                if f["url"] not in seen:
                    seen.add(f["url"])
                    found.append(f)
    return {"name": name, "url": url, "found": found}


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("sites")
    p.add_argument("sites")
    p.add_argument("out")
    p.add_argument("--depth", type=int, default=1)
    p = sub.add_parser("links")
    p.add_argument("urls", nargs="+")
    a = ap.parse_args()

    if a.cmd == "links":
        for u in a.urls:
            print("=" * 90)
            print(u)
            for f in links_of(fetch(u), u)[:40]:
                print(f"   {f['text'][:56]}\n      {f['url'][:110]}")
        return

    sites = []
    with open(a.sites, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            name, url = line.split(None, 1)
            sites.append((name, url.strip()))

    out = []
    for name, url in sites:
        rec = crawl(name, url, a.depth)
        out.append(rec)
        n = len(rec.get("found", []))
        print(f"{name:<8} {url[:44]:<46} 命中 {n}")
        for f in rec.get("found", [])[:6]:
            print(f"      {f['text'][:52]}  ->  {f['url'][:90]}")

    with open(a.out, "w", encoding="utf-8") as fh:
        json.dump(out, fh, ensure_ascii=False, indent=1)
    print(f"\nsaved={a.out}")


if __name__ == "__main__":
    main()
