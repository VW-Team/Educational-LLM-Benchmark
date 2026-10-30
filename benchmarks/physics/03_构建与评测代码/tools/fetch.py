#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""物理候选题采集辅助脚本（只做下载与检索，不做任何题目改写或生成）。

用法：
    python fetch.py search "关键词" [--engine bing|sogou] [--count 20]
    python fetch.py get <url> [-o 保存路径]      # 保存网页原件到 raw_sources
    python fetch.py download <url> -o 保存路径    # 下载 PDF/图片等二进制文件
    python fetch.py probe <url>                  # 只打印状态码与长度，不落盘

说明：脚本只负责“把公开页面/文件原样取回来”，题目切分、清洗与标注由后续步骤完成。
"""

import argparse
import hashlib
import os
import re
import sys
import time
from urllib.parse import quote, urlparse

import requests

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)
HEADERS = {
    "User-Agent": UA,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
}
BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SESS = requests.Session()
SESS.headers.update(HEADERS)


def _strip_tags(html: str) -> str:
    html = re.sub(r"(?s)<script.*?</script>", " ", html)
    html = re.sub(r"(?s)<style.*?</style>", " ", html)
    html = re.sub(r"(?s)<!--.*?-->", " ", html)
    return re.sub(r"[ \t\r\f\v]+", " ", re.sub(r"<[^>]+>", " ", html))


def search_bing(query: str, count: int = 20) -> list[tuple[str, str]]:
    out, seen = [], set()
    for first in range(1, max(2, count // 10 + 1) + 1):
        url = f"https://www.bing.com/search?q={quote(query)}&count=20&first={first}"
        html = SESS.get(url, timeout=25).text
        for m in re.finditer(
            r'<h2[^>]*>\s*<a[^>]+href="(http[^"]+)"[^>]*>(.*?)</a>', html, re.S
        ):
            u, t = m.group(1), re.sub(r"<[^>]+>", "", m.group(2)).strip()
            if u in seen:
                continue
            seen.add(u)
            out.append((t, u))
        time.sleep(0.8)
        if len(out) >= count:
            break
    return out[:count]


def search_sogou(query: str, count: int = 20) -> list[tuple[str, str]]:
    out, seen = [], set()
    for page in range(1, max(2, count // 10 + 1) + 1):
        url = f"https://www.sogou.com/web?query={quote(query)}&page={page}"
        html = SESS.get(url, timeout=25).text
        for m in re.finditer(r'<a[^>]+href="(/link\?url=[^"]+)"[^>]*>(.*?)</a>', html, re.S):
            t = re.sub(r"<[^>]+>", "", m.group(2)).strip()
            if not t or len(t) < 6 or m.group(1) in seen:
                continue
            seen.add(m.group(1))
            out.append((t, "https://www.sogou.com" + m.group(1)))
        time.sleep(0.8)
        if len(out) >= count:
            break
    return out[:count]


def default_out(url: str) -> str:
    name = os.path.basename(urlparse(url).path) or "index"
    if "." not in name:
        name += ".html"
    return os.path.join(BASE, "raw_sources", name)


def get_page(url: str, out: str | None, as_text: bool) -> None:
    r = SESS.get(url, timeout=30)
    r.encoding = r.apparent_encoding or "utf-8"
    payload = _strip_tags(r.text) if as_text else r.text
    text = payload.encode("utf-8")
    digest = hashlib.sha256(text).hexdigest()[:16]
    if out is None:
        if as_text:
            sys.stdout.reconfigure(encoding="utf-8")
            print(payload)
            return
        out = default_out(url)
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    with open(out, "wb") as fh:
        fh.write(text)
    print(f"status={r.status_code} bytes={len(text)} sha256_16={digest}\nsaved={out}")


def download(url: str, out: str) -> None:
    r = SESS.get(url, timeout=60, stream=True)
    r.raise_for_status()
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    h = hashlib.sha256()
    n = 0
    with open(out, "wb") as fh:
        for chunk in r.iter_content(65536):
            fh.write(chunk)
            h.update(chunk)
            n += len(chunk)
    print(f"status={r.status_code} bytes={n} sha256_16={h.hexdigest()[:16]}\nsaved={out}")


def probe(url: str) -> None:
    try:
        r = SESS.get(url, timeout=20)
        print(f"OK   {r.status_code} len={len(r.content)} {r.headers.get('Content-Type','')} {url}")
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL {url} :: {exc}")


def resolve(url: str) -> str:
    """把搜索引擎的跳转链接还原成真实目标地址。"""
    r = SESS.get(url, timeout=25)
    for pat in (
        r'location\.replace\("([^"]+)"',
        r"location\.href\s*=\s*'([^']+)'",
        r"URL='([^']+)'",
        r"URL=([^\"'>]+)",
    ):
        m = re.search(pat, r.text)
        if m:
            return m.group(1)
    return r.url


def resolve_many(urls: list[str]) -> list[str]:
    out = []
    for u in urls:
        target = resolve(u)
        out.append(target)
        print(target)
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description="物理候选题采集辅助脚本")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("search")
    p.add_argument("query")
    p.add_argument("--engine", default="bing", choices=["bing", "sogou"])
    p.add_argument("--count", type=int, default=20)

    p = sub.add_parser("get")
    p.add_argument("url")
    p.add_argument("-o", "--out")
    p.add_argument("--text", action="store_true", help="只保存去标签后的纯文本")

    p = sub.add_parser("download")
    p.add_argument("url")
    p.add_argument("-o", "--out", required=True)

    p = sub.add_parser("probe")
    p.add_argument("urls", nargs="+")

    p = sub.add_parser("resolve")
    p.add_argument("urls", nargs="+")

    a = ap.parse_args()
    if a.cmd == "search":
        fn = search_bing if a.engine == "bing" else search_sogou
        for i, (t, u) in enumerate(fn(a.query, a.count), 1):
            print(f"{i:>2}. {t}\n    {u}")
    elif a.cmd == "get":
        get_page(a.url, a.out, a.text)
    elif a.cmd == "download":
        download(a.url, a.out)
    elif a.cmd == "probe":
        for u in a.urls:
            probe(u)
    else:
        resolve_many(a.urls)


if __name__ == "__main__":
    main()
