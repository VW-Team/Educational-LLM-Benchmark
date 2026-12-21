# -*- coding: utf-8 -*-
"""汇总各模型提交文件，生成对比表（Markdown + CSV），并统计实际 token 用量和估算费用。

用法:
  python scripts/summarize_all.py --split test --run-id run-01
  python scripts/summarize_all.py --split dev --run-id dev-v1
"""
import argparse
import csv
import glob
import json
import os

from common import QUESTION_TYPES, ROOT, load_json, load_jsonl


def load_usage(slug, split):
    path = os.path.join(ROOT, "runs", slug, f"{split}.jsonl")
    rows = load_jsonl(path)
    # 每题取最后一次成功记录，避免失败重试重复计数
    ok_last = {}
    for r in rows:
        if r.get("ok"):
            ok_last[r["id"]] = r
    usage = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
    for r in ok_last.values():
        u = r.get("usage") or {}
        for k in usage:
            v = u.get(k)
            if isinstance(v, (int, float)):
                usage[k] += int(v)
    return usage, len(ok_last)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", default="test", choices=["dev", "test"])
    ap.add_argument("--run-id", default="run-01")
    ap.add_argument("--output-dir", default=os.path.join(ROOT, "output"))
    ap.add_argument("--config", default=os.path.join(ROOT, "configs", "models.json"))
    args = ap.parse_args()

    cfg = load_json(args.config)
    models = cfg["models"]

    if args.split == "test":
        paths = {m["slug"]: os.path.join(args.output_dir, f"Predictions_{m['slug']}_{args.run_id}.json") for m in models}
    else:
        paths = {m["slug"]: os.path.join(args.output_dir, f"DevSummary_{m['slug']}_{args.run_id}.json") for m in models}

    records = []
    for m in models:
        slug = m["slug"]
        p = paths[slug]
        if not os.path.exists(p):
            continue
        doc = load_json(p)
        s = doc["summary"]
        usage, n_ok = load_usage(slug, args.split)
        prices = m.get("prices_cny_per_m") or {}
        cost = None
        if prices.get("input") is not None and prices.get("output") is not None:
            cost = usage["prompt_tokens"] / 1e6 * prices["input"] + usage["completion_tokens"] / 1e6 * prices["output"]
        records.append({
            "slug": slug,
            "name": m.get("display_name", slug),
            "provider": m.get("provider"),
            "tier": m.get("tier"),
            "model_returned": doc.get("model_version"),
            "expected": s["expected"],
            "valid": s["valid"],
            "correct": s["correct"],
            "coverage": s["coverage"],
            "anomaly_rate": s["anomaly_rate"],
            "accuracy": s["accuracy"],
            "macro_by_type": s["macro_by_type"],
            "single_accuracy": s["by_type"]["single_choice"]["accuracy"],
            "multiple_em": s["by_type"]["multiple_choice"]["accuracy"],
            "fill_accuracy": s["by_type"]["fill_blank"]["accuracy"],
            "anomalies": s["anomalies"],
            "anomaly_detail": {k: v for k, v in s["anomaly_by_reason"].items() if v},
            "prompt_tokens": usage["prompt_tokens"],
            "completion_tokens": usage["completion_tokens"],
            "cost_cny": round(cost, 2) if cost is not None else None,
            "file": os.path.basename(p),
        })

    if not records:
        print("没有找到任何已完成的汇总文件。")
        return

    os.makedirs(args.output_dir, exist_ok=True)
    csv_path = os.path.join(args.output_dir, f"summary_all_{args.split}_{args.run_id}.csv")
    fields = [
        "slug", "name", "provider", "tier", "model_returned", "expected", "valid",
        "correct", "coverage", "anomaly_rate", "accuracy", "macro_by_type",
        "single_accuracy", "multiple_em", "fill_accuracy", "anomalies",
        "prompt_tokens", "completion_tokens", "cost_cny", "file",
    ]
    with open(csv_path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        for r in records:
            w.writerow(r)

    def fmt(x):
        return "-" if x is None else (f"{x:.4f}" if isinstance(x, float) else str(x))

    lines = []
    lines.append(f"# {args.split} 评测汇总（run_id={args.run_id}）\n")
    lines.append("| 模型 | 厂商 | 档位 | 应测 | 有效 | 正确 | 覆盖率 | 题型宏平均 | 单选 | 多选 | 填空 | 费用(元) |")
    lines.append("|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
    for r in records:
        lines.append(
            f"| {r['name']} | {r['provider']} | {r['tier']} | {r['expected']} | {r['valid']} | "
            f"{r['correct']} | {fmt(r['coverage'])} | {fmt(r['macro_by_type'])} | "
            f"{fmt(r['single_accuracy'])} | {fmt(r['multiple_em'])} | {fmt(r['fill_accuracy'])} | {fmt(r['cost_cny'])} |"
        )
    md = "\n".join(lines) + "\n"
    md_path = os.path.join(args.output_dir, f"summary_all_{args.split}_{args.run_id}.md")
    with open(md_path, "w", encoding="utf-8") as f:
        f.write(md)
    print(md)
    print("已保存:", csv_path)
    print("已保存:", md_path)


if __name__ == "__main__":
    main()
