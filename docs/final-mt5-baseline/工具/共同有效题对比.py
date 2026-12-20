"""在所有轮次共同有效的题目上，对比已计分答卷与 2.2 基线。"""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / "基线/代码"))
from score import compare_runs


def compare(files):
    entries = [json.loads(p.read_bytes()) for p in files]
    split = entries[0]["split"]
    if split not in ("dev", "test") or any(e["split"] != split for e in entries):
        raise ValueError("一次只比较同一个划分的完整 dev 或 test 答卷")
    rid = f"{split}-02"
    filename = "基线逐题得分.json" if split == "test" else f"Predictions_mt5-small-k12_{rid}.json"
    base = ROOT / "基线/评测" / rid / filename
    entries.insert(0, json.loads(base.read_bytes()))
    inputs = json.loads((ROOT / "mT5微调数据" / f"{split}.json").read_bytes())
    runs = {}
    for e in entries:
        name = f'{e["model_id"]} / {e["model_version"]} / {e["run_id"]}'
        if name in runs:
            raise ValueError(f"重复轮次 {name}。基线已自动加入，其他实验请使用各自的轮次标识")
        if any(row["score"] not in (0, 1, None) for row in e["predictions"]):
            raise ValueError(f"{name} 的逐题 score 须为 0、1 或 null")
        runs[name] = e["predictions"]

    result = compare_runs(inputs, runs)
    for name, metrics in result["runs"].items():
        types = metrics["by_type"]
        choice = [types["single_choice"], types["multiple_choice"]]
        n = sum(t["valid"] for t in choice)
        metrics["choice_accuracy"] = sum(t["correct"] for t in choice) / n if n else None
        metrics["by_type"] = {k: {f: v[f] for f in ("valid", "correct", "accuracy")}
                              for k, v in types.items()}
        fields = ("missing", "valid", "correct", "accuracy", "choice_accuracy", "macro_by_type", "by_type")
        result["runs"][name] = {k: metrics[k] for k in fields}
    return {
        "split": split, "baseline": next(iter(runs)),
        "说明": "missing 为各轮全量无效数。其余得分限于所有轮次共同有效的 ID，按已有逐题 score 汇总。"
                "请确保各轮评分规则相同。严格 EM 和 BLEU-1 需参考答案，未在共同集上重算。",
        **result,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("files", type=Path, nargs="+", help="其他模型的完整 Predictions 文件，不用传基线")
    parser.add_argument("--out", type=Path, help="保存对比 JSON，省略时输出到终端")
    args = parser.parse_args()
    try:
        report = compare(args.files)
    except (KeyError, ValueError, OSError) as exc:
        parser.error(str(exc))
    text = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if args.out:
        args.out.write_text(text, encoding="utf-8")
        print(f'{report["split"]} 共同有效 {report["common_valid"]}/{report["expected"]} 题，已保存到 {args.out}')
    else:
        print(text, end="")


if __name__ == "__main__":
    main()
