# -*- coding: utf-8 -*-
"""
评分程序 —— 严格对齐《文字题库模型评测要求（学生版）》

题型规则：
- single_choice : 准确率 Accuracy。提交选项与标准选项相同得 1 分。
- multiple_choice: 完全匹配率 Exact Match。按集合比较，顺序无关；全对 1 分，漏选/多选 0 分。
                  另提供选项级宏平均 F1（不计入主成绩）。
- fill_blank    : 规范化后完全匹配率 NEM。按空位顺序比较，所有空正确得 1 分。

loss_reason 取值：
  1 分 -> null
  0 分 -> incorrect / missing_options / extra_options / missing_and_extra_options
  异常 -> missing_prediction / not_attempted / request_failed / parse_error / invalid_format
"""
import json
import re
from collections import defaultdict

# 题型常量
SINGLE = "single_choice"
MULTI = "multiple_choice"
BLANK = "fill_blank"


# ---------------------------------------------------------------------------
# 文本规范化：首尾空白、全半角、常见数学符号差异
# ---------------------------------------------------------------------------
def normalize_text(s: str) -> str:
    if s is None:
        return ""
    s = str(s)
    # 全角转半角
    s = s.translate(str.maketrans(
        "０１２３４５６７８９（）［］｛｝：；，．！？＝＋－×÷＜＞％＾／",
        "0123456789()[]{}:;,.!?=+-x/<>%^/"
    ))
    # 去除所有空白
    s = re.sub(r"\s+", "", s)
    # 统一度数符号
    s = s.replace("°", "°")
    return s


def _strip_latex_wrap(s: str) -> str:
    r"""去掉外层数学定界符 $...$ / $$...$$ / \( \) """
    s = s.strip()
    if s.startswith("$$") and s.endswith("$$"):
        s = s[2:-2]
    elif s.startswith("$") and s.endswith("$"):
        s = s[1:-1]
    elif s.startswith("\\(") and s.endswith("\\)"):
        s = s[2:-2]
    elif s.startswith("\\[") and s.endswith("\\]"):
        s = s[2:-2]
    return s.strip()


def norm_answer(s: str) -> str:
    """规范化单个答案：去包装、去空白、全半角归一。"""
    s = _strip_latex_wrap(s)
    s = normalize_text(s)
    return s


# ---------------------------------------------------------------------------
# 数值等价判定（含分数、小数、科学计数法）
# ---------------------------------------------------------------------------
def _to_num(s: str):
    """尝试把字符串解析成数值；无法解析返回 None。"""
    t = normalize_text(s)
    t = t.replace("^", "**")  # 简单幂处理留待特殊情况
    # 分数 a/b
    m = re.fullmatch(r"(-?\d+(?:\.\d+)?)/(\d+(?:\.\d+)?)", t)
    if m:
        try:
            return float(m.group(1)) / float(m.group(2))
        except ZeroDivisionError:
            return None
    # 科学计数法
    m = re.fullmatch(r"(-?\d+(?:\.\d+)?)[eE](-?\d+)", t)
    if m:
        try:
            return float(m.group(1)) * (10 ** int(m.group(2)))
        except OverflowError:
            return None
    try:
        return float(t)
    except ValueError:
        return None


def numeric_equal(a: str, b: str, tol: float = 1e-6) -> bool:
    na, nb = _to_num(a), _to_num(b)
    if na is None or nb is None:
        return False
    return abs(na - nb) <= tol


# ---------------------------------------------------------------------------
# 单题判分
# ---------------------------------------------------------------------------
def score_single(pred, gold):
    """pred/gold 均为选项键列表（如 ['B']）。"""
    if not isinstance(pred, list) or len(pred) == 0:
        return 0, "missing_options"
    if len(pred) != 1:
        return 0, "invalid_format"
    if not isinstance(gold, list) or len(gold) == 0:
        return 0, "incorrect"
    return (1, None) if pred[0] == gold[0] else (0, "incorrect")


def score_multiple(pred, gold):
    """按集合比较。gold 为标准选项集合，pred 为提交选项集合。"""
    if not isinstance(pred, list):
        return 0, "invalid_format"
    g = set(gold) if gold else set()
    p = set(pred)
    if p == g:
        return 1, None
    missing = g - p
    extra = p - g
    if missing and extra:
        return 0, "missing_and_extra_options"
    if missing:
        return 0, "missing_options"
    if extra:
        return 0, "extra_options"
    return 0, "incorrect"


def score_blank(pred, accepted_per_blank):
    """按空位顺序比较。pred 为答案列表，accepted_per_blank 为每空的参考写法列表。"""
    if not isinstance(pred, list):
        return 0, "invalid_format"
    nb = len(accepted_per_blank)
    if nb == 0:
        return 0, "invalid_format"
    if len(pred) != nb:
        return 0, "invalid_format"  # 空位数量不符
    for i, (ans, refs) in enumerate(zip(pred, accepted_per_blank)):
        ans_n = norm_answer(ans)
        ok = False
        for ref in refs:
            ref_n = norm_answer(ref)
            if ans_n == ref_n:
                ok = True
                break
            # 数值等价（分数/小数/科学计数）
            if numeric_equal(ans_n, ref_n):
                ok = True
                break
        if not ok:
            return 0, "incorrect"
    return 1, None


def score_one(question_type, pred, key):
    """对单题判分，返回 (score, loss_reason)。
    key: 评分键条目（含 canonical_prediction / accepted_per_blank）"""
    if question_type == SINGLE:
        return score_single(pred, key.get("canonical_prediction"))
    if question_type == MULTI:
        return score_multiple(pred, key.get("canonical_prediction"))
    if question_type == BLANK:
        return score_blank(pred, key.get("accepted_per_blank", []))
    return 0, "invalid_format"


# ---------------------------------------------------------------------------
# 多选题选项级宏平均 F1（不计入主成绩）
# ---------------------------------------------------------------------------
def multiple_choice_f1(preds, golds):
    """preds/golds 均为选项集合列表。返回选项级宏平均 F1。"""
    per_option = defaultdict(lambda: {"tp": 0, "fp": 0, "fn": 0})
    for p, g in zip(preds, golds):
        ps, gs = set(p), set(g)
        all_opts = ps | gs
        for o in all_opts:
            if o in ps and o in gs:
                per_option[o]["tp"] += 1
            elif o in ps:
                per_option[o]["fp"] += 1
            elif o in gs:
                per_option[o]["fn"] += 1
    fs = []
    for o, c in per_option.items():
        tp, fp, fn = c["tp"], c["fp"], c["fn"]
        prec = tp / (tp + fp) if (tp + fp) else 0.0
        rec = tp / (tp + fn) if (tp + fn) else 0.0
        f1 = 2 * prec * rec / (prec + rec) if (prec + rec) else 0.0
        fs.append(f1)
    return sum(fs) / len(fs) if fs else 0.0


# ---------------------------------------------------------------------------
# 汇总统计
# ---------------------------------------------------------------------------
def build_summary(results, expected_ids, meta):
    """
    results: dict id -> {"prediction": [...], "score": 0/1/None, "loss_reason": str}
    expected_ids: 应测题 id 列表
    meta: dict，含 id -> {question_type, subject, school_stage, grade, key}
    返回 summary 字典，符合文档格式。
    """
    expected = len(expected_ids)
    by_type = {SINGLE: defaultdict(int), MULTI: defaultdict(int), BLANK: defaultdict(int)}
    anomaly_by_reason = defaultdict(int)
    by_stage_subject = defaultdict(lambda: {"correct": 0, "valid": 0})

    attempted = 0
    valid = 0
    correct = 0
    incorrect = 0
    anomalies = 0

    for qid in expected_ids:
        m = meta[qid]
        qt = m["question_type"]
        r = results.get(qid, {"prediction": None, "score": None, "loss_reason": "not_attempted"})
        st = by_type[qt]
        st["expected"] += 1

        if r.get("prediction") is None or r.get("score") is None:
            # 异常
            anomalies += 1
            st["anomalies"] += 1
            reason = r.get("loss_reason") or "not_attempted"
            anomaly_by_reason[reason] += 1
            continue

        attempted += 1
        st["attempted"] += 1
        valid += 1
        st["valid"] += 1

        if r["score"] == 1:
            correct += 1
            st["correct"] += 1
        else:
            incorrect += 1
            st["incorrect"] += 1

        # 分学段/学科
        key = (m.get("school_stage", "未知"), m.get("subject", "未知"))
        by_stage_subject[key]["valid"] += 1
        by_stage_subject[key]["correct"] += (1 if r["score"] == 1 else 0)

    # 组装 by_type
    by_type_out = {}
    type_accs = []
    for qt in [SINGLE, MULTI, BLANK]:
        st = by_type[qt]
        acc = (st["correct"] / st["valid"]) if st["valid"] > 0 else None
        by_type_out[qt] = {
            "expected": st["expected"],
            "attempted": st["attempted"],
            "valid": st["valid"],
            "correct": st["correct"],
            "incorrect": st["incorrect"],
            "anomalies": st["anomalies"],
            "accuracy": acc,
        }
        if acc is not None:
            type_accs.append(acc)

    macro_by_type = (sum(type_accs) / len(type_accs)) if type_accs else None
    accuracy = (correct / valid) if valid > 0 else None
    coverage = (valid / expected) if expected > 0 else 0.0
    anomaly_rate = (anomalies / expected) if expected > 0 else 0.0

    # 分学段学科统计
    stage_subject_out = {}
    for (stage, subj), c in sorted(by_stage_subject.items()):
        stage_subject_out[f"{stage}-{subj}"] = {
            "correct": c["correct"],
            "valid": c["valid"],
            "accuracy": (c["correct"] / c["valid"]) if c["valid"] else None,
        }

    return {
        "expected": expected,
        "attempted": attempted,
        "valid": valid,
        "correct": correct,
        "incorrect": incorrect,
        "anomalies": anomalies,
        "coverage": round(coverage, 6),
        "anomaly_rate": round(anomaly_rate, 6),
        "accuracy": accuracy,
        "macro_by_type": macro_by_type,
        "by_type": by_type_out,
        "anomaly_by_reason": dict(anomaly_by_reason),
        "by_stage_subject": stage_subject_out,
    }


def load_answer_key(path):
    """加载评分键，返回 {id: key_entry}"""
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    return {x["id"]: x for x in data}


def load_test_input(path):
    """加载盲测输入，返回 [(id, question_type, prompt)] 及完整记录列表。"""
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    return data
