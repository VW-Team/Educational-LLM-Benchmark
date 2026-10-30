"""JSONL 存储层。

三层数据物理分开（方案第 4 节）：
  data/candidate.jsonl  采集到的原始结构化结果
  data/clean.jsonl      通过规则清洗
  data/locked.jsonl     人工复核后冻结

写入一律 append + 按 item_id 去重，避免重跑覆盖已有成果。
"""

from __future__ import annotations

import json
import pathlib
from typing import Iterable, Iterator

from schema import Question

ROOT = pathlib.Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
RAW = ROOT / "raw_sources"
ASSETS = ROOT / "assets"
AUDIT = ROOT / "audit"

for _d in (DATA, RAW, ASSETS, AUDIT):
    _d.mkdir(parents=True, exist_ok=True)


def load(path: pathlib.Path) -> dict[str, Question]:
    """读成 {item_id: Question}，便于增量合并。"""
    out: dict[str, Question] = {}
    if not path.exists():
        return out
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            d = json.loads(line)
            out[d["item_id"]] = Question.from_dict(d)
    return out


def iter_questions(path: pathlib.Path) -> Iterator[Question]:
    if not path.exists():
        return
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                yield Question.from_dict(json.loads(line))


def append(path: pathlib.Path, questions: Iterable[Question]) -> int:
    """追加新题；已在文件中的 item_id 跳过。返回实际写入条数。"""
    existing = load(path)
    n = 0
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        for q in questions:
            if q.item_id in existing:
                continue
            f.write(json.dumps(q.to_dict(), ensure_ascii=False) + "\n")
            existing[q.item_id] = q
            n += 1
    return n


def rewrite(path: pathlib.Path, questions: Iterable[Question]) -> int:
    """整表重写（用于清洗/锁定后）。"""
    items = list(questions)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for q in items:
            f.write(json.dumps(q.to_dict(), ensure_ascii=False) + "\n")
    return len(items)


def next_seq(path: pathlib.Path, subject: str) -> int:
    """下一个可用的编号序号。"""
    n = 0
    for q in iter_questions(path):
        if q.subject == subject and "-" in q.item_id:
            try:
                n = max(n, int(q.item_id.rsplit("-", 1)[1]))
            except ValueError:
                pass
    return n + 1


def evidence_path(url: str, suffix: str = ".html") -> pathlib.Path:
    """原始文件的落盘路径（证据层，永不清理）。"""
    import hashlib

    h = hashlib.sha1(url.encode("utf-8")).hexdigest()[:16]
    d = RAW / h[:2]
    d.mkdir(parents=True, exist_ok=True)
    return d / f"{h}{suffix}"
