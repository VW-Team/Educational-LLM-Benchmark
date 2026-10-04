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
import shutil
import subprocess
import sys
import tempfile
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
RUN_SUMMARY = ROOT / "audit" / "batch_run_summary.jsonl"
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


@dataclass(frozen=True)
class CollectResult:
    found: int
    downloaded: int
    skipped_existing: int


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
    path = urllib.parse.urlparse(url).path.lower()
    if path.endswith(".pdf"):
        suffix = ".pdf"
    elif path.endswith(".rar"):
        suffix = ".rar"
    else:
        suffix = ".bin"
    return f"{source_id}__{role}_{index}{suffix}"


def sha256(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def extract_unique_pdf_from_rar(archive: Path, destination: Path) -> None:
    """Extract one PDF from a public RAR with the system tar reader.

    The archive itself remains the recorded primary source.  Refuse archives
    containing zero or multiple PDFs so a local cache cannot silently select a
    different document.
    """
    tar = shutil.which("tar")
    if tar is None:
        raise RuntimeError("本机缺少 tar，无法从已下载的 RAR 中安全抽取唯一 PDF")
    with tempfile.TemporaryDirectory(prefix="chemistry-rar-") as temporary:
        result = subprocess.run(
            [tar, "-xf", str(archive), "-C", temporary],
            check=False,
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:
            raise RuntimeError(f"RAR 解压失败：{result.stderr.strip() or result.stdout.strip()}")
        pdfs = [path for path in Path(temporary).rglob("*") if path.is_file() and path.suffix.lower() == ".pdf"]
        if len(pdfs) != 1:
            raise RuntimeError(f"RAR 中应且仅应包含一个 PDF，实际找到 {len(pdfs)} 个")
        shutil.copy2(pdfs[0], destination)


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


def load_config() -> dict:
    with CONFIG_PATH.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def selected_sources(source_ids: list[str] | None, batch_id: str | None, all_sources: bool) -> list[dict]:
    config = load_config()
    sources = config["sources"]
    by_id = {source["source_id"]: source for source in sources}
    if all_sources:
        return sources
    requested_ids = source_ids or []
    if batch_id:
        batches = {batch["batch_id"]: batch for batch in config.get("batches", [])}
        batch = batches.get(batch_id)
        if batch is None:
            available = ", ".join(sorted(batches)) or "（尚未配置批次）"
            raise SystemExit(f"未找到 batch_id：{batch_id}；可用批次：{available}")
        requested_ids = batch["source_ids"]
    if not requested_ids:
        raise SystemExit("请使用 --source、--batch 或 --all 明确选择采集范围。")

    unknown = [source_id for source_id in requested_ids if source_id not in by_id]
    if unknown:
        raise SystemExit(f"配置引用了不存在的 source_id：{', '.join(unknown)}")
    # Keep the configured/requested ordering, while avoiding duplicate downloads.
    selected: list[dict] = []
    seen: set[str] = set()
    for source_id in requested_ids:
        if source_id not in seen:
            selected.append(by_id[source_id])
            seen.add(source_id)
    return selected


def collect(source: dict, delay: float, dry_run: bool, refresh: bool) -> CollectResult:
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
    downloaded = 0
    skipped_existing = 0
    for index, resource in enumerate(resources, start=1):
        if not domain_allowed(resource.url, source["allowed_domains"]):
            raise RuntimeError(f"附件不在白名单域名中：{resource.url}")
        robots_allows(resource.url)
        filename = safe_name(source["source_id"], resource.role, index, resource.url)
        print(f"  [{resource.role}] {resource.label} -> {filename}")
        if dry_run:
            continue
        destination = RAW_DIR / filename
        if destination.exists() and not refresh:
            print("    已存在，跳过（如需重新下载请传 --refresh）")
            skipped_existing += 1
            continue
        time.sleep(delay)
        payload, content_type = fetch(resource.url)
        is_pdf = payload.startswith(b"%PDF") or "pdf" in content_type or resource.url.lower().endswith(".pdf")
        is_rar = payload.startswith(b"Rar!\x1a\x07") or resource.url.lower().endswith(".rar")
        if not (is_pdf or is_rar):
            raise RuntimeError(f"附件不是可识别的 PDF 或 RAR 压缩包：{resource.url}")
        destination.write_bytes(payload)
        if is_rar and source.get("extract_pdf_from_archive"):
            extracted = RAW_DIR / f"{source['source_id']}__paper_and_answer_1.pdf"
            extract_unique_pdf_from_rar(destination, extracted)
            print(f"    已抽取唯一 PDF -> {extracted.name}")
        downloaded += 1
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
    return CollectResult(len(resources), downloaded, skipped_existing)


def append_run_summary(rows: list[dict]) -> None:
    """Keep an ignored local audit trail for a multi-source run."""
    with RUN_SUMMARY.open("a", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")


def main() -> None:
    parser = argparse.ArgumentParser(description="Collect public chemistry exam attachments from allow-listed source pages.")
    target = parser.add_mutually_exclusive_group()
    target.add_argument("--source", action="append", metavar="SOURCE_ID", help="Run one source; repeat to select several")
    target.add_argument("--batch", metavar="BATCH_ID", help="Run one configured multi-source batch")
    target.add_argument("--all", action="store_true", help="Run every configured source, including reference samples")
    parser.add_argument("--delay", type=float, default=3.0, help="Seconds between attachment downloads; default: 3")
    parser.add_argument("--dry-run", action="store_true", help="Discover matching public attachments without downloading")
    parser.add_argument("--refresh", action="store_true", help="Re-download files that already exist locally")
    args = parser.parse_args()

    RAW_DIR.mkdir(parents=True, exist_ok=True)
    MANIFEST_CSV.parent.mkdir(parents=True, exist_ok=True)
    summaries: list[dict] = []
    total_found = total_downloaded = total_skipped = 0
    for source in selected_sources(args.source, args.batch, args.all):
        try:
            result = collect(source, args.delay, args.dry_run, args.refresh)
            total_found += result.found
            total_downloaded += result.downloaded
            total_skipped += result.skipped_existing
            summaries.append({
                "run_at": time.strftime("%Y-%m-%dT%H:%M:%S"), "batch_id": args.batch or "",
                "source_id": source["source_id"], "status": "ok", "found": result.found,
                "downloaded": result.downloaded, "skipped_existing": result.skipped_existing, "error": "",
            })
        except (RuntimeError, urllib.error.URLError, TimeoutError, ValueError) as exc:
            print(f"{source['source_id']}：失败，但将继续下一个来源：{exc}", file=sys.stderr)
            summaries.append({
                "run_at": time.strftime("%Y-%m-%dT%H:%M:%S"), "batch_id": args.batch or "",
                "source_id": source["source_id"], "status": "failed", "found": 0,
                "downloaded": 0, "skipped_existing": 0, "error": str(exc),
            })
    append_run_summary(summaries)
    failed = sum(row["status"] == "failed" for row in summaries)
    print(f"完成：发现 {total_found} 个公开附件；下载 {total_downloaded} 个；跳过已存在 {total_skipped} 个；失败来源 {failed} 个。")
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
