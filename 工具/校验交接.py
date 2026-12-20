"""使用标准库校验交接文件和两份基线汇总，不加载模型。"""
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / "基线/代码"))
from score import compare_runs, score_records
from 新建实验 import prepare_data
from tempfile import TemporaryDirectory


def verify_files():
    lines = (ROOT/"SHA256SUMS").read_text(encoding="utf-8").splitlines()
    for line in lines:
        expected, name = line.split("  ", 1)
        h = hashlib.sha256()
        with (ROOT/name).open("rb") as f:
            for buf in iter(lambda: f.read(4*1024*1024), b""):
                h.update(buf)
        if h.hexdigest() != expected:
            raise ValueError("文件校验未通过 " + name)
    print(f"文件校验通过，共 {len(lines)} 个文件。")


def verify_dev():
    folder = ROOT / "基线/评测/dev-02"
    ref = json.loads((folder / "Predictions_mt5-small-k12_dev-02.json").read_bytes())
    raw = [json.loads(s) for s in (folder / "raw.jsonl").read_bytes().splitlines()]
    with TemporaryDirectory() as tmp:
        data = Path(tmp)/"data"
        prepare_data(data)
        inputs = json.loads((data / "dev.json").read_bytes())
        keys = json.loads((data / "评分键/dev.json").read_bytes())
        summary, predictions = score_records(inputs, keys, raw)
    if summary != ref["summary"] or predictions != ref["predictions"]:
        raise ValueError("开发集与封存的成绩不一致")
    print(f"开发集已逐题重算，{summary['correct']}/{summary['valid']}，与 dev-02 一致。")


def verify_test():
    base = json.loads((ROOT/"基线/评测/test-02/基线逐题得分.json").read_bytes())
    inputs = json.loads((ROOT/"mT5微调数据/test.json").read_bytes())
    stats = compare_runs(inputs, {"test-02":base["predictions"]})["runs"]["test-02"]
    if any(stats[k] != base["summary"][k] for k in ("valid", "correct", "macro_by_type", "accuracy")):
        raise ValueError("测试集分数汇总与封存结果不一致")
    print(f"测试集已核对题号和已有计分，{stats['correct']}/{stats['valid']}，未读取测试答案或重新判分。")


if __name__ == "__main__":
    verify_files()
    if (ROOT/"基线/评测/dev-02/raw.jsonl").exists():
        verify_dev()
        verify_test()
    else:
        print("文件校验完成。逐题复算需使用组内完整目录。")
