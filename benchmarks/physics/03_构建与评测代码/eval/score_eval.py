#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Validate a frozen run, then score it with the current annotation labels.

Missing attempts and API failures block normal scoring. --allow-incomplete
emits diagnostic lower bounds using the frozen expected set as denominator.
Use --include-mock only for explicitly labelled offline test results.
"""

import argparse
import collections
import csv
import json
import math
import os
from pathlib import Path
import sys
import tempfile

from eval_common import (hash_json, item_content_hash, load_items, load_jsonl,
                         response_status, validate_journal)

BASE = Path(__file__).resolve().parent.parent
GROUPS = ("split", "figure_level", "cognitive", "kind", "grade", "domain", "topic", "year")
TRUNCATED_FINISHES = {"length", "max_tokens"}
FIELDS = (
    "run", "run_id", "provider", "model", "style", "mock", "score_status",
    "group", "value", "n", "received", "responded", "parsed", "correct",
    "unparseable", "refusal", "truncated", "api_error", "missing", "parse_rate",
    "unparseable_rate", "refusal_rate", "truncated_rate", "api_error_rate", "missing_rate",
    "acc", "acc_lower_bound", "ci_low", "ci_high", "ci_method",
    "config_hash", "annotation_hash",
)


def wilson(k, n, z=1.96):
    if n == 0:
        return 0.0, 0.0
    p = k / n
    d = 1 + z * z / n
    c = p + z * z / (2 * n)
    r = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return max(0.0, (c - r) / d), min(1.0, (c + r) / d)


def _validate_meta(meta):
    if not isinstance(meta, dict) or meta.get("schema_version") != 2:
        raise ValueError("需要 schema_version=2 的开跑前元数据；不接受无清单的旧 run")
    if not isinstance(meta.get("run_id"), str) or not meta["run_id"]:
        raise ValueError("元数据缺少 run_id")
    config = meta.get("config")
    if not isinstance(config, dict) or meta.get("config_hash") != hash_json(config):
        raise ValueError("config_hash 不一致")
    if type(config.get("mock")) is not bool:
        raise ValueError("config.mock 必须明确为 true 或 false")
    if config.get("style") not in ("zero", "cot"):
        raise ValueError("元数据包含未知 style")
    ids = meta.get("expected_ids")
    if not isinstance(ids, list) or not ids or not all(isinstance(x, str) and x for x in ids):
        raise ValueError("expected_ids 必须为非空题号列表")
    if len(ids) != len(set(ids)):
        raise ValueError("expected_ids 含重复题号")
    for field in ("content_hashes", "input_hashes", "split_by_id"):
        if not isinstance(meta.get(field), dict) or set(meta[field]) != set(ids):
            raise ValueError(f"{field} 与 expected_ids 不一致")
    return config, ids


def _validate_response(rec, style, gold):
    """Derive outcomes from final content; never trust stored correctness."""
    item_id = rec["item_id"]
    if rec.get("gold") != gold:
        raise ValueError(f"{item_id}: journal gold 与当前答案不一致")
    raw, pred = rec.get("raw"), rec.get("pred")
    if not isinstance(raw, str) or not isinstance(pred, str):
        raise ValueError(f"{item_id}: raw/pred 必须为字符串")
    status = rec.get("status")
    if status == "api_error":
        if pred or raw:
            raise ValueError(f"{item_id}: api_error 不能包含模型答案")
        return
    truncated = rec.get("finish") in TRUNCATED_FINISHES
    if truncated != (status == "truncated"):
        raise ValueError(f"{item_id}: finish/status 截断标记不一致")
    expected_status, parsed = response_status(raw, rec.get("finish"), style,
                                             refusal=rec.get("refusal"))
    if pred != parsed or status != expected_status:
        raise ValueError(f"{item_id}: raw 重新解析与 pred/status 不一致")


def _group_value(item, group):
    value = item.get(group)
    if value is None or value == "" or value == []:
        return "(空)"
    if isinstance(value, (list, dict)):
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    return str(value)


def score_run(name, recs, items, meta, *, asset_root=None,
              allow_incomplete=False, include_mock=False):
    """Return (CSV-ready row dicts, prediction Counter, expected count).

    items is the current dataset list (or an already uniqueness-validated map).
    Only labels may change after the run; question/answer/images/split may not.
    """
    config, ids = _validate_meta(meta)
    if config["mock"] and not include_mock:
        raise ValueError("这是 mock run；仅 --include-mock 可生成明确标识的自测统计")
    values = list(items.values()) if isinstance(items, dict) else items
    by_id = {}
    for item in values:
        item_id = item.get("id")
        if not isinstance(item_id, str) or not item_id or item_id in by_id:
            raise ValueError(f"当前数据集含无效或重复题号: {item_id!r}")
        by_id[item_id] = item
    unknown = set(ids) - set(by_id)
    if unknown:
        raise ValueError(f"expected_ids 在当前数据集中不存在: {sorted(unknown)[:10]}")
    root = Path(asset_root or meta.get("asset_root") or BASE)
    for item_id in ids:
        item = by_id[item_id]
        if item_content_hash(item, root) != meta["content_hashes"][item_id]:
            raise ValueError(f"{item_id}: 题面/答案/图片内容指纹已变化，必须重新评测")
        if item.get("split") != meta["split_by_id"][item_id]:
            raise ValueError(f"{item_id}: split 已变化，拒绝重新归入其他切分")
        if item.get("answer") not in ("A", "B", "C", "D"):
            raise ValueError(f"{item_id}: 当前标准答案无效")
    latest = validate_journal(meta, recs)
    for rec in recs:
        _validate_response(rec, config["style"], by_id[rec["item_id"]]["answer"])
    missing = [item_id for item_id in ids if item_id not in latest]
    failed = [item_id for item_id in ids
              if item_id in latest and latest[item_id]["status"] == "api_error"]
    incomplete = bool(missing or failed)
    if incomplete and not allow_incomplete:
        raise ValueError(f"评测未完成: expected={len(ids)}, missing={len(missing)}, "
                         f"api_error={len(failed)}；请同配置续跑，或用 --allow-incomplete 查看诊断下界")
    mode = "diagnostic_lower_bound" if incomplete else "complete"
    if config["mock"]:
        mode = "mock_" + mode
    annotation_hash = hash_json([
        {"id": item_id, **{g: by_id[item_id].get(g) for g in GROUPS},
         "knowledge_points": by_id[item_id].get("knowledge_points")}
        for item_id in ids
    ])

    def summarize(group, value, group_ids):
        statuses = collections.Counter(latest[i]["status"] if i in latest else "missing"
                                       for i in group_ids)
        n = len(group_ids)
        correct = sum(latest[i]["status"] == "ok" and
                      latest[i]["pred"] == by_id[i]["answer"]
                      for i in group_ids if i in latest)
        # A diagnostic run has no official accuracy/CI, even in complete strata.
        lo, hi = wilson(correct, n) if not incomplete else (None, None)
        return {
            "run": name, "run_id": meta["run_id"], "provider": config.get("provider", ""),
            "model": config.get("model", ""), "style": config["style"],
            "mock": config["mock"], "score_status": mode, "group": group, "value": value,
            "n": n, "received": n - statuses["missing"],
            "responded": sum(statuses[s] for s in ("ok", "unparseable", "refusal", "truncated")),
            "parsed": statuses["ok"], "correct": correct,
            **{s: statuses[s] for s in ("unparseable", "refusal", "truncated", "api_error", "missing")},
            "parse_rate": round(statuses["ok"] / n, 6),
            **{f"{s}_rate": round(statuses[s] / n, 6)
               for s in ("unparseable", "refusal", "truncated", "api_error", "missing")},
            "acc": None if incomplete else round(correct / n, 6),
            "acc_lower_bound": round(correct / n, 6) if incomplete else None,
            "ci_low": round(lo, 6) if lo is not None else None,
            "ci_high": round(hi, 6) if hi is not None else None,
            "ci_method": "" if incomplete else "Wilson 95% (item-level)",
            "config_hash": meta["config_hash"], "annotation_hash": annotation_hash,
        }

    rows = [summarize("overall", "-", ids)]
    for group in GROUPS:
        grouped = collections.defaultdict(list)
        for item_id in ids:
            grouped[_group_value(by_id[item_id], group)].append(item_id)
        for value, group_ids in sorted(grouped.items(), key=lambda x: (-len(x[1]), x[0])):
            rows.append(summarize(group, value, group_ids))
    dist = collections.Counter(
        latest[i]["pred"] if i in latest and latest[i]["status"] == "ok"
        else "(" + (latest[i]["status"] if i in latest else "missing") + ")"
        for i in ids
    )
    return rows, dist, len(ids)


def score_file(path, *, data_path=None, asset_root=None,
               allow_incomplete=False, include_mock=False):
    path = Path(path)
    meta_path = path.with_suffix(".meta.json")
    if not meta_path.is_file():
        raise ValueError(f"缺少开跑前元数据: {meta_path}")
    with meta_path.open(encoding="utf-8") as fh:
        meta = json.load(fh)
    _validate_meta(meta)
    data_path = Path(data_path or meta.get("dataset_path") or BASE / "data" / "physics_mcq.jsonl")
    return score_run(path.name, load_jsonl(path), load_items(data_path), meta,
                     asset_root=asset_root, allow_incomplete=allow_incomplete,
                     include_mock=include_mock)


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--run", nargs="*", default=[])
    ap.add_argument("--run-dir", default="")
    ap.add_argument("--data", default=None, help="标签更新后的主数据；默认读取各 run 元数据所记路径")
    ap.add_argument("--asset-root", default=None, help="迁移目录时指定相对图片路径的根目录")
    ap.add_argument("--out", default=str(BASE / "eval" / "runs" / "_summary.csv"))
    ap.add_argument("--allow-incomplete", action="store_true", help="仅输出诊断下界，不是正式成绩")
    ap.add_argument("--include-mock", action="store_true", help="允许明确标为 mock 的离线自测")
    args = ap.parse_args(argv)
    files = [Path(p) for p in args.run]
    if args.run_dir:
        files.extend(sorted(p for p in Path(args.run_dir).glob("*.jsonl") if not p.name.startswith("_")))
    if not files:
        print("没有 run 文件（--run 或 --run-dir）", file=sys.stderr)
        return 2
    try:
        resolved = [p.resolve() for p in files]
        if len(resolved) != len(set(resolved)):
            raise ValueError("同一个 run 文件被选择多次")
        out = Path(args.out).resolve()
        protected = set(resolved) | {p.with_suffix(".meta.json") for p in resolved}
        protected.add((BASE / "data" / "physics_mcq.jsonl").resolve())
        if args.data:
            protected.add(Path(args.data).resolve())
        for path in files:
            meta_path = path.with_suffix(".meta.json")
            if meta_path.is_file():
                with meta_path.open(encoding="utf-8") as fh:
                    metadata = json.load(fh)
                if isinstance(metadata, dict) and metadata.get("dataset_path"):
                    protected.add(Path(metadata["dataset_path"]).resolve())
        if out in protected:
            raise ValueError("--out 不能覆盖输入数据、run 或元数据")
        all_rows, run_ids, summaries = [], set(), []
        for path in files:
            rows, dist, n = score_file(path, data_path=args.data, asset_root=args.asset_root,
                                      allow_incomplete=args.allow_incomplete,
                                      include_mock=args.include_mock)
            overall = rows[0]
            if overall["run_id"] in run_ids:
                raise ValueError(f"重复 run_id: {overall['run_id']}（可能选择了同一 run 的复制件）")
            run_ids.add(overall["run_id"])
            all_rows.extend(rows)
            summaries.append((overall, dist))
        out.parent.mkdir(parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(prefix=out.name + ".", suffix=".tmp", dir=out.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8-sig", newline="") as fh:
                writer = csv.DictWriter(fh, fieldnames=FIELDS)
                writer.writeheader()
                writer.writerows(all_rows)
            os.replace(temporary, out)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
        for overall, dist in summaries:
            print(f"\n{overall['run']} [{overall['score_status']}] mock={overall['mock']}")
            print(f"预期={overall['n']} 已回复={overall['responded']} 可解析={overall['parsed']} "
                  f"不可解析={overall['unparseable']} 拒答={overall['refusal']} 截断={overall['truncated']} "
                  f"API失败={overall['api_error']} 缺失={overall['missing']}")
            if overall["acc"] is None:
                print(f"诊断下界={overall['acc_lower_bound']:.4f}（以全部预期题为分母；非正式成绩）")
            else:
                print(f"准确率={overall['acc']:.4f} 95%CI=[{overall['ci_low']:.4f}, {overall['ci_high']:.4f}]")
            print("预测分布：" + " ".join(f"{k}:{v}" for k, v in sorted(dist.items())))
        print(f"\n汇总 → {out}（{len(all_rows)} 行，保留所有分层样本量）")
        return 0
    except (ValueError, OSError, TypeError, KeyError) as exc:
        print(f"拒绝评分：{exc}；未写入汇总。", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())

