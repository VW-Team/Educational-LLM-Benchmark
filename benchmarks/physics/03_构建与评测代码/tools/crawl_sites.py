#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""在各地市教育局/考试院站点内部定位「中考试卷」页面。

对每个站点做小规模 BFS：首页 → 中考/学业水平栏目 → 栏目里的文章页，
收集标题同时命中「中考|初中学业水平」和「试题|试卷|真题|答案」的链接。
每个站点限制抓取页数，避免把人家站点爬穿。

用法：python crawl_sites.py cities.txt out.json [--budget 25] [--sleep 0.4]
"""

import argparse
import json
import re
import subprocess
import sys
import time
from collections import deque
from urllib.parse import urljoin, urlparse

sys.stdout.reconfigure(encoding="utf-8")

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")

# 栏目页：文字或 URL 命中都算
SECTION = re.compile(r"中考|初中学业|学业水平|招生考试|中招|zkzz|zsks|zhongkao|/zk/|czk|xysp")
# 目标页：标题要同时含「中考类」和「试题类」词
TARGET = re.compile(r"(中考|初中学业水平|学业考试).{0,24}(试题|试卷|真题|答案)|"
                    r"(试题|试卷|真题|答案).{0,24}(中考|初中学业水平|学业考试)")
ARTICLE = re.compile(r"(t20\d{6}_\d+|/20\d{2}[-/]\d{2}/|content_\d+|post_\d+|/\d{4,}\.html?$|/\d{5,}\.s?html?$)")
# 政务站常见的中考栏目路径，首页没给入口时主动试探
GUESS = ["zkzz/", "zsks/", "czk/", "zk/", "zsksy/", "jyzx/zkzz/"]
SKIP = re.compile(r"javascript:|mailto:|\.(jpg|jpeg|png|gif|css|js|ico|pdf|doc|docx|rar|zip)$", re.I)


def curl(url, timeout=20):
    p = subprocess.run(["curl.exe", "-s", "-L", "-k", "-A", UA,
                        "--max-time", str(timeout), url], capture_output=True)
    for enc in ("utf-8", "gbk"):
        try:
            return p.stdout.decode(enc)
        except UnicodeDecodeError:
            continue
    return ""


def anchors(html, base):
    out = []
    for m in re.finditer(r'<a[^>]+href=["\']([^"\']+)["\'][^>]*>(.*?)</a>', html, re.S | re.I):
        href = m.group(1).strip()
        text = re.sub(r"<[^>]+>", "", m.group(2)).strip()
        text = re.sub(r"\s+", " ", text)
        if not text or len(text) < 4 or SKIP.search(href):
            continue
        out.append((text[:100], urljoin(base, href)))
    return out


def crawl(name, home, budget, sleep):
    host = urlparse(home).netloc
    seen, queued = set(), {home}
    q = deque([(home, 0)])
    for g in GUESS:                      # 先塞几个猜测的栏目页
        queued.add(urljoin(home, g))
        q.append((urljoin(home, g), 1))
    found, pages = [], 0
    while q and pages < budget:
        url, depth = q.popleft()
        html = curl(url)
        pages += 1
        time.sleep(sleep)
        if not html:
            continue
        for text, link in anchors(html, url):
            if urlparse(link).netloc != host:
                continue
            key = link.split("#")[0]
            if target_hit := TARGET.search(text):
                if key not in seen:
                    seen.add(key)
                    found.append({"text": text, "url": key, "from": url})
            # 栏目页：文字或 URL 任一中即可
            if depth < 3 and (SECTION.search(text) or SECTION.search(key)) and key not in queued:
                # 只下钻栏目页，别跟着文章页到处跑
                if not ARTICLE.search(key):
                    queued.add(key)
                    q.append((key, depth + 1))
    return {"name": name, "home": home, "pages_fetched": pages, "found": found}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cities")
    ap.add_argument("out")
    ap.add_argument("--budget", type=int, default=25)
    ap.add_argument("--sleep", type=float, default=0.4)
    a = ap.parse_args()

    sites = []
    for line in open(a.cities, encoding="utf-8"):
        line = line.strip()
        if line and not line.startswith("#"):
            name, url = line.split(None, 1)
            sites.append((name, url.strip()))

    results = []
    for name, url in sites:
        rec = crawl(name, url, a.budget, a.sleep)
        results.append(rec)
        n = len(rec["found"])
        print(f"{name:<8} 抓 {rec['pages_fetched']:>3} 页  命中 {n}")
        for f in rec["found"][:4]:
            print(f"      {f['text'][:60]}")

    with open(a.out, "w", encoding="utf-8") as fh:
        json.dump(results, fh, ensure_ascii=False, indent=1)
    total = sum(len(r["found"]) for r in results)
    print(f"\n合计命中 {total} 条，saved={a.out}")


if __name__ == "__main__":
    main()
