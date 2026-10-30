#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""来源页体检：看一个公开试卷页面里到底有什么可下载/可截取的东西。

用法：
    python probe_source.py <url> [<url> ...] [--json out.json]

对每个页面输出：标题、PDF/Word 等附件链接、正文图片数量与前若干张的绝对地址、
以及正文纯文本开头。用于来源盘点阶段快速判断「这套卷是 PDF 还是图片版」。
"""

import argparse
import json
import re
import sys
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

sys.stdout.reconfigure(encoding="utf-8")

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "zh-CN,zh;q=0.9",
}
ATT_RE = re.compile(r"\.(pdf|docx?|xlsx?|pptx?|zip|rar|jpe?g|png|gif|tiff?)$", re.I)
JUNK_IMG = re.compile(r"logo|banner|icon|btn|share|qrcode|weixin|bg\d*\.|nav", re.I)


def probe(url: str) -> dict:
    r = requests.get(url, headers=HEADERS, timeout=30, verify=False)
    r.encoding = r.apparent_encoding or "utf-8"
    soup = BeautifulSoup(r.text, "lxml")
    title = soup.title.get_text(strip=True) if soup.title else ""

    atts = []
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if ATT_RE.search(href) or re.search(r"/W0\d+\.(pdf|docx?|jpe?g|png)", href, re.I):
            atts.append({"text": a.get_text(strip=True)[:60], "url": urljoin(url, href)})

    imgs = []
    for i in soup.find_all("img", src=True):
        src = i["src"].strip()
        if src.startswith("data:") or JUNK_IMG.search(src):
            continue
        imgs.append(urljoin(url, src))

    for t in soup(["script", "style"]):
        t.decompose()
    body = re.sub(r"\s+", " ", soup.get_text(" ", strip=True))

    return {
        "url": url,
        "status": r.status_code,
        "title": title,
        "attachments": atts,
        "image_count": len(imgs),
        "images": imgs[:20],
        "text_head": body[:600],
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("urls", nargs="+")
    ap.add_argument("--json")
    a = ap.parse_args()

    out = []
    for u in a.urls:
        try:
            info = probe(u)
        except Exception as exc:  # noqa: BLE001
            info = {"url": u, "error": f"{type(exc).__name__}: {exc}"}
        out.append(info)
        if "error" in info:
            print(f"FAIL {u} :: {info['error']}")
            continue
        print("=" * 90)
        print(f"{info['status']}  {info['title'][:70]}\n{info['url']}")
        for at in info["attachments"]:
            print(f"   [附件] {at['text']}  ->  {at['url']}")
        print(f"   [图片] {info['image_count']} 张")
        for im in info["images"][:6]:
            print(f"          {im}")
        print(f"   [正文] {info['text_head'][:200]}")

    if a.json:
        with open(a.json, "w", encoding="utf-8") as fh:
            json.dump(out, fh, ensure_ascii=False, indent=2)
        print(f"\nsaved={a.json}")


if __name__ == "__main__":
    main()
