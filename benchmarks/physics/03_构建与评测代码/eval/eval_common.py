"""Shared, versioned validation for generation and scoring (no network calls)."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

SCHEMA_VERSION = 2
PROTOCOL_VERSION = "physics-eval-v2.1"
PARSER_VERSION = "finite-final-v2"
STATUSES = {"ok", "unparseable", "refusal", "truncated", "api_error"}
LABEL_FIELDS = ("domain", "topic", "knowledge_points", "cognitive", "grade",
                "kind", "year", "figure_level")


def hash_json(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                    separators=(",", ":"), allow_nan=False).encode("utf-8")).hexdigest()


def file_hash(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def load_jsonl(path):
    rows = []
    with open(path, encoding="utf-8-sig") as fh:
        for lineno, line in enumerate(fh, 1):
            if not line.strip():
                raise ValueError(f"{path}:{lineno}: empty JSONL line; journal is not repaired automatically")
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path}:{lineno}: invalid JSONL (possibly interrupted tail); preserve and inspect file") from exc
            if not isinstance(row, dict):
                raise ValueError(f"{path}:{lineno}: expected JSON object")
            rows.append(row)
    return rows


def load_items(path):
    rows = load_jsonl(path)
    if not rows:
        raise ValueError("Empty dataset")
    seen = set()
    for row in rows:
        item_id = row.get("id")
        if not isinstance(item_id, str) or not item_id or item_id in seen:
            raise ValueError(f"Missing or duplicate item ID: {item_id!r}")
        seen.add(item_id)
        if not isinstance(row.get("question"), str) or not row["question"].strip():
            raise ValueError(f"{item_id}: empty question")
        if row.get("answer") not in ("A", "B", "C", "D"):
            raise ValueError(f"{item_id}: invalid answer")
        if "answer_index" in row and row["answer_index"] != "ABCD".index(row["answer"]):
            raise ValueError(f"{item_id}: answer_index disagrees with answer")
        if row.get("split") not in ("dev", "test", "recent"):
            raise ValueError(f"{item_id}: invalid split")
        if row.get("figure_level") not in ("none", "auxiliary", "required"):
            raise ValueError(f"{item_id}: invalid figure_level")
        opts = [row.get(c, "") for c in "ABCD"]
        if any(not isinstance(x, str) for x in opts):
            raise ValueError(f"{item_id}: options must be strings")
        filled = sum(bool(x.strip()) for x in opts)
        has_options_image = bool(row.get("options_image")) or any(
            role == "options" for role, _ in image_references(row))
        if filled != 4 and not (filled == 0 and has_options_image):
            raise ValueError(f"{item_id}: incomplete options without options_image")
    return rows


def image_references(item):
    """Ordered image schema; an explicit list may not silently discard legacy images."""
    legacy = []
    for field, role in (("figure_path", "figure"), ("options_image", "options")):
        rel = item.get(field)
        if rel in (None, ""):
            continue
        if not isinstance(rel, str) or not rel.strip():
            raise ValueError(f"{item['id']}: invalid {field}")
        legacy.append((role, rel))
    if "images" not in item:
        return legacy
    images = item["images"]
    if not isinstance(images, list):
        raise ValueError(f"{item['id']}: images must be an ordered list")
    refs = []
    for entry in images:
        if (not isinstance(entry, dict) or set(entry) != {"path", "role"} or
                entry.get("role") not in ("figure", "options") or
                not isinstance(entry.get("path"), str) or not entry["path"].strip()):
            raise ValueError(f"{item['id']}: each image requires path and figure/options role")
        refs.append((entry["role"], entry["path"]))
    canonical = [(role, rel.replace("\\", "/")) for role, rel in refs]
    if len(set(canonical)) != len(canonical):
        raise ValueError(f"{item['id']}: duplicate image reference")
    if any((role, rel.replace("\\", "/")) not in canonical for role, rel in legacy):
        raise ValueError(f"{item['id']}: images omits a legacy image reference")
    return refs


def image_paths(item, asset_root):
    root = Path(asset_root).resolve()
    paths = []
    for role, rel in image_references(item):
        path = (root / rel.replace("\\", "/")).resolve()
        if not path.is_relative_to(root):
            raise ValueError(f"{item['id']}: image path outside asset root")
        if not path.is_file():
            raise ValueError(f"{item['id']}: missing image: {path}")
        paths.append((role, rel, path))
    return paths


def item_content_hash(item, asset_root):
    # Source metadata and editable annotations are deliberately excluded.
    value = {k: item.get(k, "") for k in ("id", "question", "A", "B", "C", "D", "answer")}
    value["images"] = [{"field": field, "path": rel, "sha256": file_hash(path)}
                       for field, rel, path in image_paths(item, asset_root)]
    return hash_json(value)


def parse_pred(text, style):
    if style not in ("zero", "cot"):
        raise ValueError(f"Unsupported prompt style: {style}")
    if not isinstance(text, str) or not text.strip():
        return ""
    if style == "zero":
        # Finite wrappers, not a free text search. No lower case or explanations.
        for pattern in (r"([ABCD])[。.]?", r"\(([ABCD])\)",
                        r"（([ABCD])）", r"答案[ \t]*[:：][ \t]*([ABCD])[。.]?"):
            match = re.fullmatch(pattern, text.strip())
            if match:
                return match.group(1)
        return ""
    # CoT may mention rejected options; only a standalone final answer line counts.
    last = text.strip().splitlines()[-1].strip()
    match = re.fullmatch(r"答案\s*[:：]\s*([ABCD])", last)
    return match.group(1) if match else ""


def is_refusal(raw, refusal=None):
    if isinstance(refusal, str) and refusal.strip():
        return True
    # Match the entire short response. A quotation or question containing these
    # words must not become a refusal simply because it mentions them.
    return isinstance(raw, str) and bool(re.fullmatch(
        r"(?:(?:抱歉|对不起)[，,。]?\s*)?(?:我)?(?:无法|不能|拒绝)"
        r"(?:回答|作答|解答)(?:此问题|这个问题|这道题|该题)?[。.!！]?|"
        r"(?:I'm sorry[, .]*\s*)?I (?:cannot|can't|refuse to) answer"
        r"(?: this question)?[.!]?", raw.strip(), re.IGNORECASE))


def response_status(raw, finish, style, api_ok=True, refusal=None):
    if not api_ok:
        return "api_error", ""
    if finish in ("length", "max_tokens"):
        return "truncated", ""
    pred = parse_pred(raw, style)
    if not pred and is_refusal(raw, refusal):
        return "refusal", ""
    return ("ok", pred) if pred and finish == "stop" else ("unparseable", "")


def validate_journal(meta, records):
    if not isinstance(meta, dict):
        raise ValueError("Run manifest must be a JSON object")
    if meta.get("schema_version") != SCHEMA_VERSION:
        raise ValueError("Unsupported run schema; a v2 manifest is required")
    if meta.get("protocol_version") != PROTOCOL_VERSION:
        raise ValueError("Unsupported manifest protocol_version")
    if not isinstance(meta.get("run_id"), str) or not meta["run_id"].strip():
        raise ValueError("Manifest run_id must be a nonempty string")
    config = meta.get("config", {})
    if not isinstance(config, dict):
        raise ValueError("Manifest config must be an object")
    if config.get("protocol_version") != PROTOCOL_VERSION:
        raise ValueError("Manifest config protocol_version differs from supported protocol")
    if config.get("parser_version") != PARSER_VERSION:
        raise ValueError("Unsupported manifest parser_version; do not reinterpret old replies")
    if type(config.get("mock")) is not bool:
        raise ValueError("Manifest config.mock must be an explicit boolean")
    if meta.get("config_hash") != hash_json(config):
        raise ValueError("Manifest config_hash mismatch")
    expected = meta.get("expected_ids")
    if (not isinstance(expected, list) or not expected or
            any(not isinstance(x, str) or not x for x in expected) or
            len(set(expected)) != len(expected)):
        raise ValueError("Manifest expected_ids must be nonempty and unique")
    if type(meta.get("expected_n")) is not int or meta["expected_n"] != len(expected):
        raise ValueError("Manifest expected_n does not match expected_ids")
    for field in ("content_hashes", "input_hashes", "split_by_id"):
        if not isinstance(meta.get(field), dict) or set(meta[field]) != set(expected):
            raise ValueError(f"Manifest {field} does not match expected IDs")
    if config.get("style") not in ("zero", "cot"):
        raise ValueError("Unsupported manifest prompt style")
    latest = {}
    for row in records:
        iid = row.get("item_id")
        if iid not in meta["content_hashes"]:
            raise ValueError(f"Unknown result item_id: {iid}")
        for field in ("run_id", "config_hash"):
            if row.get(field) != meta.get(field):
                raise ValueError(f"{iid}: journal {field} mismatch")
        for singular, plural in (("content_hash", "content_hashes"), ("input_hash", "input_hashes")):
            if row.get(singular) != meta[plural][iid]:
                raise ValueError(f"{iid}: journal {singular} mismatch")
        if row.get("mock") is not config.get("mock"):
            raise ValueError(f"{iid}: mock/real result mismatch")
        previous = latest.get(iid)
        attempt = 1 if previous is None else previous["attempt"] + 1
        if type(row.get("attempt")) is not int or row["attempt"] != attempt:
            raise ValueError(f"{iid}: duplicate or nonconsecutive attempt")
        if previous and previous.get("status") != "api_error":
            raise ValueError(f"{iid}: repeated model answer is forbidden")
        if row.get("status") not in STATUSES:
            raise ValueError(f"{iid}: invalid result status")
        raw = row.get("raw", "")
        if not isinstance(raw, str):
            raise ValueError(f"{iid}: raw final output must be text")
        status, pred = response_status(raw, row.get("finish"), config["style"],
                                       row["status"] != "api_error", row.get("refusal"))
        if row["status"] != status or row.get("pred", "") != pred:
            raise ValueError(f"{iid}: stored prediction/status disagrees with raw final output")
        if row["status"] == "api_error" and (raw or not row.get("error")):
            raise ValueError(f"{iid}: malformed api_error record")
        if row.get("gold") not in ("A", "B", "C", "D"):
            raise ValueError(f"{iid}: invalid recorded gold answer")
        if "image_used_by_id" in meta and row.get("image_used") != meta["image_used_by_id"][iid]:
            raise ValueError(f"{iid}: image_used changed")
        latest[iid] = row
    return latest
