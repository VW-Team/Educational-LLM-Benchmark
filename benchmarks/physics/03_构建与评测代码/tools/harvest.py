#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""批量采集「官方中考试卷」候选页面。

思路：搜索引擎逐个省份查询太慢且会被限流，改成「多引擎 × 多关键词模板」批量跑，
把命中的 gov.cn / edu.cn 页面解析出真实地址，按域名去重后落盘，供后续人工筛选。

用法：
  python harvest.py <queries.txt> <out.json> [--engines sogou,so,baidu] [--sleep 8]
"""

import argparse
import json
import os
import re
import subprocess
import sys
import time
from urllib.parse import parse_qs, quote, urlparse, unquote

sys.stdout.reconfigure(encoding="utf-8")

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")
GOOD_HOST = re.compile(r"(gov\.cn|edu\.cn|jyj\.|jyks|zsks|eea\.|sneea|jseea|edu\.)", re.I)


def curl(url: str, timeout: int = 25) -> str:
    p = subprocess.run(["curl.exe", "-s", "-L", "-k", "-A", UA,
                        "--max-time", str(timeout), url], capture_output=True)
    for enc in ("utf-8", "gbk"):
        try:
            return p.stdout.decode(enc)
        except UnicodeDecodeError:
            continue
    return ""


def search(engine: str, query: str):
    q = quote(query)
    if engine == "sogou":
        html = curl(f"https://www.sogou.com/web?query={q}")
        return re.findall(r'<a[^>]+href="(/link\?url=[^"]+)"[^>]*>(.*?)</a>', html, re.S)
    if engine == "so":
        html = curl(f"https://www.so.com/s?q={q}")
        out = []
        for m in re.finditer(r'<h3[^>]*>\s*<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', html, re.S):
            out.append((m.group(1), m.group(2)))
        return out
    html = curl(f"https://www.baidu.com/s?wd={q}&rn=20")
    out = []
    for m in re.finditer(r'<h3[^>]*>\s*<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', html, re.S):
        out.append((m.group(1), m.group(2)))
    return out


def resolve(link: str) -> str:
    """把搜索引擎的跳转链接还原成真实地址。"""
    if link.startswith("http") and "baidu.com/link" not in link and "sogou.com/link" not in link:
        return link
    if link.startswith("/"):
        link = "https://www.sogou.com" + link
    html = curl(link, timeout=20)
    for pat in (r'location\.replace\("([^"]+)"', r"URL='([^']+)'", r'URL=([^"\'>\s]+)'):
        m = re.search(pat, html)
        if m:
            return unquote(m.group(1))
    return ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("queries")
    ap.add_argument("out")
    ap.add_argument("--engines", default="sogou,so")
    ap.add_argument("--sleep", type=float, default=8)
    a = ap.parse_args()

    queries = [q.strip() for q in open(a.queries, encoding="utf-8")
               if q.strip() and not q.startswith("#")]
    engines = [e.strip() for e in a.engines.split(",")]

    seen, hits = set(), []
    for qi, query in enumerate(queries):
        for eng in engines:
            try:
                raw = search(eng, query)
            except Exception as exc:  # noqa: BLE001
                print(f"  [{eng}] 检索失败 {exc}", file=sys.stderr)
                continue
            got = 0
            for link, title in raw[:12]:
                title = re.sub(r"<[^>]+>", "", title).strip()
                if not title or len(title) < 6:
                    continue
                real = resolve(link)
                if not real or not GOOD_HOST.search(real):
                    continue
                key = urlparse(real).netloc + urlparse(real).path
                if key in seen:
                    continue
                seen.add(key)
                hits.append({"query": query, "engine": eng, "title": title,
                             "url": real, "host": urlparse(real).netloc})
                got += 1
            print(f"[{qi + 1}/{len(queries)}] {eng:<7} {query[:34]:<36} 新增官方页 {got}")
            time.sleep(a.sleep)

    with open(a.out, "w", encoding="utf-8") as fh:
        json.dump(hits, fh, ensure_ascii=False, indent=1)
    hosts = {}
    for h in hits:
        hosts[h["host"]] = hosts.get(h["host"], 0) + 1
    print(f"\n合计 {len(hits)} 条，来自 {len(hosts)} 个站点")
    for k, v in sorted(hosts.items(), key=lambda x: -x[1])[:25]:
        print(f"   {v:>3}  {k}")
    print(f"saved={a.out}")


if __name__ == "__main__":
    main()
