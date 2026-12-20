"""在独立实验目录开展实验。"""
import argparse
import json
from pathlib import Path
from shutil import copy2, copytree

BASE = Path(__file__).resolve().parents[1]
SOURCE = BASE / "基线"


def prepare_data(dest):
    data = BASE / "mT5微调数据"
    dest.mkdir()
    for name in ("train.json", "dev.json", "test.json", "预处理统计.json"):
        copy2(data / name, dest)
    # 本批 dev 每空仅一个参考写法，和公开的监督目标相同。
    keys = []
    for q in json.loads((dest / "dev.json").read_bytes()):
        pred = json.loads(q["target"])["prediction"]
        row = dict(id=q["id"], question_type=q["question_type"], canonical_prediction=pred)
        if q["question_type"] == "fill_blank":
            row["accepted_per_blank"] = [[x] for x in pred]
        keys.append(row)
    (dest / "评分键").mkdir()
    (dest / "评分键/dev.json").write_text(json.dumps(keys, ensure_ascii=False), encoding="utf-8")


def copy_model(project, mode):
    weights = project / "权重"
    weights.mkdir()
    logs = project / "基线/训练记录"
    (logs / "dev").mkdir(parents=True)
    copytree(SOURCE / "代码", project / "基线/代码", ignore=lambda *args: {"__pycache__"})
    copytree(SOURCE / "配置", project / "基线/配置")
    stages = ["pretrain"]
    if mode == "choice":
        stages.append("fill")
    elif mode == "fill":
        stages.append("choice")
    for name in stages:
        copy2(BASE / "权重" / (name + ".pt"), weights)
        f = copy2(SOURCE / "训练记录" / (name + ".json"), logs)
        if name != "pretrain":
            run_id = json.loads(Path(f).read_bytes())["selected_run"]
            copy2(SOURCE / "训练记录/dev" / (run_id + ".raw.jsonl"), logs / "dev")


def main():
    parser = argparse.ArgumentParser(description="建立空白实验，保留未改动的模型分支，不启动训练。")
    parser.add_argument("name", help="新实验的文件夹名，例如 s23a")
    parser.add_argument("mode", choices=("choice", "fill", "both", "external"))
    args = parser.parse_args()
    if not args.name or Path(args.name).name != args.name or args.name == "..":
        parser.error("请用单个文件夹名")
    required = [BASE / "mT5微调数据" / f for f in ("train.json","dev.json","test.json","预处理统计.json")]
    if args.mode != "external":
        required.append(BASE / "权重/pretrain.pt")
    if args.mode in ("choice", "fill"):
        other = "fill" if args.mode == "choice" else "choice"
        log = json.loads((SOURCE / "训练记录" / (other + ".json")).read_bytes())
        required.extend([BASE / "权重" / (other + ".pt"), SOURCE / "训练记录/dev" / (log["selected_run"] + ".raw.jsonl")])
    missing = [p.relative_to(BASE).as_posix() for p in required if not p.is_file()]
    if missing:
        parser.error("请按 README 从组内目录补齐 " + "、".join(missing))
    project = BASE / "实验" / args.name
    project.mkdir(parents=True, exist_ok=False)
    prepare_data(project / "mT5微调数据")
    if args.mode == "external":
        code = project / "基线/代码"
        code.mkdir(parents=True)
        for f in ("score.py", "verify.py", "复算.ps1"):
            copy2(SOURCE / "代码" / f, code)
    else:
        copy_model(project, args.mode)
    print("已创建", project)
    print("仅用开发集 target 生成开发评分文件。测试评分由独立评分端完成。")
    print("运行前清除旧终端的 EDU_DATA、EDU_WEIGHTS，或显式指向此实验。")


if __name__ == "__main__":
    main()
