#!/usr/bin/env python3
"""Download allow-listed, publicly linked chemistry exam files.

The collector is intentionally conservative: it obeys robots.txt, uses a fixed
user agent and delay, follows no login flow, and only downloads links found on
configured government or education-institution pages.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path
from typing import Iterable


ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / "config" / "public_sources.json"
RAW_DIR = ROOT / "raw_sources"
SOURCES_CSV = ROOT / "sources.csv"
MANIFEST_CSV = ROOT / "audit" / "download_manifest.csv"
USER_AGENT = "Educational-LLM-Benchmark-Research/0.1 (course-project; contact: repository-maintainer)"


class LinkParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.links: list[tuple[str, str]] = []
        self._href: str | None = None
        self._parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() != "a":
            return
        values = dict(attrs)
        href = values.get("href")
        if href:
            self._href = href
            self._parts = []

    def handle_data(self, data: str) -> None:
        if self._href is not None:
            self._parts.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "a" and self._href is not None:
            self.links.append((self._href, "".join(self._parts).strip()))
            self._href = None
            self._parts = []


@dataclass(frozen=True)
class Resource:
    url: str
    label: str
    role: str


def domain_allowed(url: str, domains: Iterable[str]) -> bool:
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    return any(host == domain.lower() or host.endswith("." + domain.lower()) for domain in domains)


def fetch(url: str) -> tuple[bytes, str]:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "text/html,application/pdf;q=0.9,*/*;q=0.1"})
    with urllib.request.urlopen(req, timeout=45) as response:
        return response.read(), response.headers.get_content_type()


def robots_allows(url: str) -> bool:
    parsed = urllib.parse.urlparse(url)
    robots_url = urllib.parse.urlunparse((parsed.scheme, parsed.netloc, "/robots.txt", "", "", ""))
    try:
        payload, _ = fetch(robots_url)
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            raise RuntimeError(f"robots.txt 拒绝访问，停止采集：{robots_url}") from exc
        if exc.code == 404:
            return True
        raise RuntimeError(f"无法读取 robots.txt：{robots_url} ({exc})") from exc
    except (urllib.error.URLError, TimeoutError, ValueError) as exc:
        raise RuntimeError(f"无法读取 robots.txt：{robots_url} ({exc})") from exc
    robot = urllib.robotparser.RobotFileParser()
    robot.parse(payload.decode("utf-8", errors="ignore").splitlines())
    if not robot.can_fetch(USER_AGENT, url):
        raise RuntimeError(f"robots.txt 不允许采集：{url}")
    return True


def find_resources(source: dict, page_bytes: bytes) -> list[Resource]:
    page_url = source["page_url"]
    parser = LinkParser()
    parser.feed(page_bytes.decode("utf-8", errors="ignore"))
    patterns = [re.compile(pattern) for pattern in source["include_patterns"]]
    found: list[Resource] = []
    for href, label in parser.links:
        if not any(pattern.search(label) for pattern in patterns):
            continue
        target = urllib.parse.urljoin(page_url, href)
        if not domain_allowed(target, source["allowed_domains"]):
            continue
        role = "answer" if "答案" in label else "paper"
        found.append(Resource(target, label, role))
    unique: dict[str, Resource] = {item.url: item for item in found}
    return list(unique.values())


def safe_name(source_id: str, role: str, index: int, url: str) -> str:
    suffix = ".pdf" if urllib.parse.urlparse(url).path.lower().endswith(".pdf") else ".bin"
    return f"{source_id}__{role}_{index}{suffix}"


def sha256(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def append_csv(path: Path, fieldnames: list[str], row: dict, key_fields: tuple[str, ...]) -> None:
    existing: list[dict] = []
    if path.exists():
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            existing = list(csv.DictReader(handle))
    if any(all(old.get(k, "") == str(row.get(k, "")) for k in key_fields) for old in existing):
        return
    with path.open("a", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        if path.stat().st_size == 0:
            writer.writeheader()
        writer.writerow({field: row.get(field, "") for field in fieldnames})


def load_sources() -> list[dict]:
    with CONFIG_PATH.open("r", encoding="utf-8") as handle:
        return json.load(handle)["sources"]


def selected_sources(source_id: str | None) -> list[dict]:
    sources = load_sources()
    if source_id is None:
        return sources
    matches = [source for source in sources if source["source_id"] == source_id]
    if not matches:
        raise SystemExit(f"未找到 source_id：{source_id}")
    return matches


def collect(source: dict, delay: float, dry_run: bool) -> int:
    page_url = source.get("page_url") or source["publish_url"]
    if "document_urls" in source:
        resources = [Resource(item["url"], item["label"], item["role"]) for item in source["document_urls"]]
    else:
        if not domain_allowed(page_url, source["allowed_domains"]):
            raise RuntimeError(f"来源页不在白名单域名中：{page_url}")
        robots_allows(page_url)
        page_bytes, content_type = fetch(page_url)
        if "html" not in content_type:
            raise RuntimeError(f"来源页不是 HTML，无法发现附件：{page_url}")
        resources = find_resources(source, page_bytes)
    if not resources:
        raise RuntimeError(f"未在页面中找到与 include_patterns 匹配的公开附件：{page_url}")

    print(f"{source['source_id']}：发现 {len(resources)} 个公开附件")
    for index, resource in enumerate(resources, start=1):
        if not domain_allowed(resource.url, source["allowed_domains"]):
            raise RuntimeError(f"附件不在白名单域名中：{resource.url}")
        robots_allows(resource.url)
        filename = safe_name(source["source_id"], resource.role, index, resource.url)
        print(f"  [{resource.role}] {resource.label} -> {filename}")
        if dry_run:
            continue
        time.sleep(delay)
        payload, content_type = fetch(resource.url)
        if not (payload.startswith(b"%PDF") or "pdf" in content_type or resource.url.lower().endswith(".pdf")):
            raise RuntimeError(f"附件不是可识别的 PDF：{resource.url}")
        destination = RAW_DIR / filename
        destination.write_bytes(payload)
        digest = sha256(payload)
        append_csv(
            MANIFEST_CSV,
            ["source_id", "role", "label", "download_url", "local_file", "download_date", "file_sha256", "bytes"],
            {
                "source_id": source["source_id"], "role": resource.role, "label": resource.label,
                "download_url": resource.url, "local_file": str(destination.relative_to(ROOT)),
                "download_date": time.strftime("%Y-%m-%d"), "file_sha256": digest, "bytes": len(payload),
            },
            ("source_id", "download_url"),
        )
        append_csv(
            SOURCES_CSV,
            ["source_id", "document_title", "subject", "publisher", "province", "city", "exam_year", "exam_type", "publish_url", "download_url", "download_date", "original_filename", "file_sha256", "access_status", "usage_note", "collector", "notes"],
            {
                "source_id": source["source_id"], "document_title": source["document_title"], "subject": "chemistry",
                "publisher": source["publisher"], "province": source["province"], "city": source["city"],
                "exam_year": source["exam_year"], "exam_type": source["exam_type"], "publish_url": page_url,
                "download_url": resource.url, "download_date": time.strftime("%Y-%m-%d"), "original_filename": filename,
                "file_sha256": digest, "access_status": "public_attachment", "usage_note": "course research; retain source evidence",
                "collector": "fetch_public_exams.py", "notes": resource.role,
            },
            ("source_id", "download_url"),
        )
    return len(resources)


def main() -> None:
    parser = argparse.ArgumentParser(description="Collect public chemistry exam attachments from allow-listed source pages.")
    parser.add_argument("--source", help="Only run one source_id from config/public_sources.json")
    parser.add_argument("--delay", type=float, default=3.0, help="Seconds between attachment downloads; default: 3")
    parser.add_argument("--dry-run", action="store_true", help="Discover matching public attachments without downloading")
    args = parser.parse_args()

    RAW_DIR.mkdir(parents=True, exist_ok=True)
    MANIFEST_CSV.parent.mkdir(parents=True, exist_ok=True)
    total = 0
    for source in selected_sources(args.source):
        total += collect(source, args.delay, args.dry_run)
    print(f"完成：处理 {total} 个公开附件。")


if __name__ == "__main__":
    main()
