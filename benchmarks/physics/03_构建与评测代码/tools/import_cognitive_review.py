#!/usr/bin/env python
"""Validate, compare and explicitly apply cognitive reviews. See annotations/README.md."""
import argparse
import csv
from datetime import date
import re
import hashlib
import io
import json
import os
from pathlib import Path
import tempfile
from collections import Counter

BASE = Path(__file__).resolve().parents[1]
TIERS = ["基础记忆", "应用推理", "综合探究"]


def digest(data):
    return hashlib.sha256(data).hexdigest()


def encoded(obj):
    return (json.dumps(obj, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def load_review(path):
    """Read without silently collapsing duplicate IDs or treating blanks as votes."""
    path = Path(path)
    if path.suffix.lower() == ".json":
        obj = json.loads(path.read_text(encoding="utf-8-sig"))
        meta, records = obj.get("meta", {}), obj.get("items", [])
    elif path.suffix.lower() == ".csv":
        raw = list(csv.DictReader(io.StringIO(path.read_text(encoding="utf-8-sig"))))
        identities = {(r.get("复核人", "").strip(), r.get("日期", "").strip()) for r in raw}
        if len(identities) != 1:
            raise ValueError("CSV 必须具有唯一复核人和日期")
        reviewer, date = next(iter(identities))
        meta = {"reviewer": reviewer, "date": date}
        records = [{"item_id": r.get("item_id") or r.get("id"),
                    "human": r.get("人工判定", r.get("人工判定 ", "")),
                    "reason": r.get("改判理由", ""), "machine": r.get("机器判定", "")}
                   for r in raw]
    else:
        raise ValueError("只接受 JSON/CSV")
    if not isinstance(meta, dict) or not isinstance(records, list):
        raise ValueError("无效 meta/items 结构")
    if not isinstance(meta.get("reviewer"), str) or meta["reviewer"].strip() in ("", "未署名"):
        raise ValueError("必须填写复核人")
    meta = dict(meta, reviewer=meta["reviewer"].strip())
    out = {}
    for r in records:
        rid = r.get("item_id")
        if not isinstance(rid, str) or not rid.strip() or rid in out:
            raise ValueError(f"空或重复题号: {rid}")
        human = r.get("human", "")
        if human not in ["", *TIERS]:
            raise ValueError(f"非法人工判定: {rid}: {human}")
        reason = r.get("reason", "")
        if not isinstance(reason, str):
            raise ValueError(f"理由必须为文本: {rid}")
        out[rid] = {"human": human, "reason": reason.strip(), "machine": r.get("machine", "")}
    if not out:
        raise ValueError("空回传文件")
    return out, meta


def register_metadata(meta, batch_id=None, review_date=None):
    """Register missing legacy provenance without modifying received bytes."""
    result = dict(meta)
    missing = []
    provenance = {}
    if meta.get("date") and meta.get("review_date") and meta["date"] != meta["review_date"]:
        raise ValueError("文件中的 date/review_date 相互冲突")
    for field, supplied, existing in [
        ("batch_id", batch_id, meta.get("batch_id")),
        ("date", review_date, meta.get("date") or meta.get("review_date")),
    ]:
        for value in (existing, supplied):
            if value is not None and not isinstance(value, str):
                raise ValueError(f"{field} 必须为文本")
        existing = (existing or "").strip()
        supplied = (supplied or "").strip()
        if existing and supplied and existing != supplied:
            raise ValueError(f"文件与 CLI 登记的 {field} 冲突")
        value = existing or supplied
        if not value:
            missing.append(field)
            provenance[field] = "missing"
        elif field == "date":
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
                raise ValueError("复核日期须为 YYYY-MM-DD")
            try:
                date.fromisoformat(value)
            except ValueError:
                raise ValueError("复核日期不是有效日历日期")
            provenance[field] = "file" if existing else "cli_registration"
        else:
            if len(value) > 80 or any(ord(ch) < 32 for ch in value):
                raise ValueError("批次名须为 1–80 个可打印字符")
            provenance[field] = "file" if existing else "cli_registration"
        result[field] = value
    result["registration_sources"] = provenance
    result["missing_metadata"] = missing
    return result


def cohen_kappa(pairs):
    pairs = [(a, b) for a, b in pairs if a in TIERS and b in TIERS]
    n = len(pairs)
    if not n:
        return None, 0
    ca, cb = Counter(a for a, _ in pairs), Counter(b for _, b in pairs)
    po = sum(a == b for a, b in pairs) / n
    pe = sum(ca[t] * cb[t] for t in TIERS) / (n * n)
    return (None if pe == 1 else (po - pe) / (1 - pe)), n


def validate(review, meta, rows, source_hash, explicit_hash=None, adjudication=False, allow_missing_reasons=False):
    version = meta.get("source_sha256") or explicit_hash
    if version != source_hash or (meta.get("source_sha256") and explicit_hash and version != explicit_hash):
        raise ValueError("源题库 SHA-256 缺失或不匹配；旧 HTML 需登记 --source-sha256")
    unknown = set(review) - set(rows)
    if unknown:
        raise ValueError(f"未知题号: {sorted(unknown)}")
    for rid, vote in review.items():
        if not adjudication and vote["machine"] != rows[rid].get("cognitive"):
            raise ValueError(f"机器标签与源版本不符: {rid}")
        if vote["human"] and vote["human"] != vote["machine"] and not vote["reason"] and not allow_missing_reasons:
            raise ValueError(f"改判缺少理由: {rid}")


def load_missing_reason_policy(args, metas, raw_inputs, source_hash):
    """An explicit, version-bound single-review exception; never invent reasons."""
    policy_path = getattr(args, "missing_reason_policy", None)
    if not policy_path:
        return None
    if len(args.review) != 1 or args.adjudication:
        raise ValueError("缺失理由例外仅支持已指定主审的一份最终回传，不代替双人仲裁")
    raw = raw_inputs[str(policy_path)]
    policy = json.loads(raw.decode("utf-8-sig"))
    if not isinstance(policy, dict) or policy.get("schema_version") != 1 or policy.get("rule") != "allow_missing_change_reasons":
        raise ValueError("无效缺失理由例外文件")
    meta = metas[0]
    expected = {"source_sha256": source_hash, "review_sha256": digest(raw_inputs[str(args.review[0])]),
                "reviewer": meta["reviewer"], "batch_id": meta["batch_id"], "review_date": meta["date"]}
    if not meta["batch_id"] or not meta["date"] or any(policy.get(k) != v for k, v in expected.items()):
        raise ValueError("缺失理由例外与主审、批次、日期或原件/题库版本不匹配")
    if policy.get("authorized_by") != meta["reviewer"] or not isinstance(policy.get("authorization_text"), str) or not policy["authorization_text"].strip():
        raise ValueError("缺失理由例外必须记录主审的明确授权")
    return {"path": str(policy_path), "sha256": digest(raw), "authorization": policy}


def compare(reviews):
    a, b = reviews
    common = sorted(r for r in set(a) & set(b) if a[r]["human"] and b[r]["human"])
    pairs = [(a[r]["human"], b[r]["human"]) for r in common]
    k, n = cohen_kappa(pairs)
    conflicts = {r: [a[r]["human"], b[r]["human"]] for r in common if a[r]["human"] != b[r]["human"]}
    return {"n_common_valid": n, "agreement": sum(x == y for x, y in pairs) / n if n else None,
            "kappa": k, "kappa_undefined_reason": ("no_common_valid" if not n else "degenerate_marginals") if k is None else None,
            "confusion": {x: {y: pairs.count((x, y)) for y in TIERS} for x in TIERS},
            "conflicts": conflicts, "scope": "共同有效填写的机器辅助富集复核子集；非盲标、非全库估计"}


def immutable(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("xb") as f:
            f.write(data)
    except FileExistsError:
        if path.read_bytes() != data:
            raise ValueError(f"禁止覆盖既有记录: {path}")


def atomic_replace(path, data):
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def run(args):
    if not args.apply:
        return _run(args)
    lock = Path(str(Path(args.items).resolve()) + ".annotation.lock")
    try:
        handle = lock.open("x", encoding="utf-8")
    except FileExistsError:
        raise ValueError(f"导入锁已存在: {lock}；先核实上一事务状态")
    try:
        with handle:
            handle.write(str(os.getpid()))
        return _run(args)
    finally:
        lock.unlink()


def _run(args):
    path = Path(args.items)
    before = path.read_bytes()
    source_hash = digest(before)
    items = [json.loads(line) for line in before.decode("utf-8-sig").splitlines() if line.strip()]
    rows = {r["id"]: r for r in items}
    if len(rows) != len(items):
        raise ValueError("主数据存在重复题号")
    if not 1 <= len(args.review) <= 2:
        raise ValueError("必须提供一或两份原始回传")
    policy_path = getattr(args, "missing_reason_policy", None)
    input_paths = list(args.review) + ([args.adjudication] if args.adjudication else []) + ([policy_path] if policy_path else [])
    raw_inputs = {str(p): Path(p).read_bytes() for p in input_paths}
    loaded = [load_review(p) for p in args.review]
    loaded = [(r, register_metadata(m, getattr(args, "batch_id", None), getattr(args, "review_date", None))) for r, m in loaded]
    reviews, metas = [v[0] for v in loaded], [v[1] for v in loaded]
    batches = {m["batch_id"] for m in metas if m["batch_id"]}
    if len(batches) > 1:
        raise ValueError("原始回传批次不一致")
    if len(set(m["reviewer"] for m in metas)) != len(metas):
        raise ValueError("两份回传必须来自不同复核人")
    reason_policy = load_missing_reason_policy(args, metas, raw_inputs, source_hash)
    for r, m in loaded:
        validate(r, m, rows, source_hash, args.source_sha256, allow_missing_reasons=bool(reason_policy))
    report = {"source_sha256": source_hash, "reviewers": [m["reviewer"] for m in metas],
              "metadata": metas, "valid_counts": [sum(bool(v["human"]) for v in r.values()) for r in reviews],
              "comparison": compare(reviews) if len(reviews) == 2 else None}
    if reason_policy:
        report["missing_reason_policy"] = reason_policy
        report["missing_change_reason_ids"] = sorted(rid for rid, v in reviews[0].items()
                                                     if v["human"] and v["human"] != v["machine"] and not v["reason"])
    decisions = {}
    if len(reviews) == 1:
        decisions = {rid: dict(v, reviewers=report["reviewers"]) for rid, v in reviews[0].items() if v["human"]}
    else:
        for rid in set(reviews[0]) & set(reviews[1]):
            a, b = reviews[0][rid], reviews[1][rid]
            if a["human"] and a["human"] == b["human"]:
                decisions[rid] = dict(a, reviewers=report["reviewers"])
    sources = list(args.review)
    if args.adjudication:
        if len(reviews) != 2:
            raise ValueError("仲裁须同时提供两份原始回传")
        adj, meta = load_review(args.adjudication)
        meta = register_metadata(meta, getattr(args, "batch_id", None), getattr(args, "review_date", None))
        if meta["batch_id"] and batches and meta["batch_id"] not in batches:
            raise ValueError("仲裁批次与原始回传不一致")
        report["adjudication_metadata"] = meta
        validate(adj, meta, rows, source_hash, args.source_sha256, adjudication=True)
        conflicts = set(report["comparison"]["conflicts"])
        if set(adj) != conflicts or any(not v["human"] or not v["reason"] for v in adj.values()):
            raise ValueError("仲裁必须恰好覆盖全部分歧，逐题填写判定与理由")
        for rid, v in adj.items():
            decisions[rid] = dict(v, reviewers=[meta["reviewer"]], adjudicated=True)
        sources.append(args.adjudication)
    if any(Path(p).read_bytes() != raw_inputs[str(p)] for p in input_paths):
        raise ValueError("回传文件在核验期间变化")
    report["applicable_count"] = len(decisions)
    if args.report:
        immutable(Path(args.report), encoded(report))
    if not args.apply:
        return report
    all_metadata = metas + ([report["adjudication_metadata"]] if args.adjudication else [])
    if any(m["missing_metadata"] for m in all_metadata):
        raise ValueError("写回必须明确批次与复核日期；请核实后用 --batch-id/--review-date 登记缺项")
    if args.kappa_only:
        raise ValueError("--apply 与 --kappa-only 互斥")
    if report["comparison"] and report["comparison"]["conflicts"] and not args.adjudication:
        raise ValueError("有分歧，必须提供独立仲裁文件；不会采用第一份回传")
    if not decisions:
        raise ValueError("没有可写回的有效判定")
    for rid, vote in decisions.items():
        row = rows[rid]
        locks = row.get("annotation_locks", {})
        if not isinstance(locks, dict):
            raise ValueError(f"锁结构无效: {rid}")
        if locks.get("cognitive") or row.get("cognitive_locked"):
            raise ValueError(f"已有人工锁，需单独版本修订流程: {rid}")
        row["cognitive"] = vote["human"]
        row["annotation_locks"] = dict(locks, cognitive={"human": True, "reviewers": vote["reviewers"],
                "reason": vote["reason"], "source_sha256": source_hash, "adjudicated": vote.get("adjudicated", False)})
        if reason_policy and vote["human"] != vote["machine"] and not vote["reason"]:
            row["annotation_locks"]["cognitive"].update(reason_missing=True, reason_exception_policy_sha256=reason_policy["sha256"])
    after = ("\n".join(json.dumps(r, ensure_ascii=False) for r in items) + "\n").encode("utf-8")
    root = Path(args.annotations)
    hashes = []
    for index, src in enumerate(sources):
        raw = raw_inputs[str(src)]
        h = digest(raw)
        hashes.append(h)
        folder = "adjudicated" if index >= len(args.review) else "incoming"
        immutable(root / folder / h / ("original" + Path(src).suffix.lower()), raw)
    if reason_policy:
        immutable(root / "policies" / reason_policy["sha256"] / "original.json", raw_inputs[str(policy_path)])
    report.update(after_sha256=digest(after), source_files_sha256=hashes)
    tx = root / "transactions" / digest(encoded(report))
    immutable(tx / "before.jsonl", before)
    immutable(tx / "after.jsonl", after)
    immutable(tx / "report.json", encoded(report))
    # Refuse a concurrent source edit after validation; prepared receipt is recoverable.
    if path.read_bytes() != before:
        raise ValueError("主数据在核验期间变化，拒绝写回")
    atomic_replace(path, after)
    immutable(tx / "COMMITTED.json", encoded({"after_sha256": digest(after)}))
    report["transaction"] = str(tx)
    return report


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--review", action="append", required=True)
    ap.add_argument("--items", default=str(BASE / "data/physics_mcq.jsonl"))
    ap.add_argument("--source-sha256", help="旧 HTML 导出需由批次登记确认的源题库指纹")
    ap.add_argument("--batch-id", help="登记旧导出缺失的回收批次；与原件已有值冲突时拒绝")
    ap.add_argument("--review-date", help="登记旧导出缺失的实际复核日期 YYYY-MM-DD")
    ap.add_argument("--missing-reason-policy", help="明确授权的单份主审改判理由缺失例外；绑定原件、题库、复核人、批次与日期")
    ap.add_argument("--adjudication")
    ap.add_argument("--annotations", default=str(BASE / "annotations"))
    ap.add_argument("--report")
    ap.add_argument("--kappa-only", action="store_true")
    ap.add_argument("--apply", action="store_true", help="显式写回；默认只核验")
    args = ap.parse_args()
    try:
        print(json.dumps(run(args), ensure_ascii=False, indent=2))
    except (ValueError, KeyError, TypeError, OSError) as exc:
        ap.exit(2, f"拒绝导入: {exc}\n")


if __name__ == "__main__":
    main()
