# -*- coding: utf-8 -*-
"""评测公共函数：数据读取、输出解析、判分、汇总。"""
import json
import os
import re
import unicodedata
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(ROOT, "data")

ANOMALY_REASONS = [
    "missing_prediction",
    "not_attempted",
    "request_failed",
    "parse_error",
    "invalid_format",
]
QUESTION_TYPES = ["single_choice", "multiple_choice", "fill_blank"]


def load_dotenv(path=None):
    """从工程根目录 .env 读取 KEY=VALUE，写入 os.environ（不覆盖已有值，不打印内容）。"""
    path = path or os.path.join(ROOT, ".env")
    if not os.path.exists(path):
        return False
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            for raw in f:
                line = raw.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                k = k.strip()
                v = v.strip().strip('"').strip("'")
                if k and k not in os.environ:
                    os.environ[k] = v
    except Exception:
        return False
    return True


def load_json(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def load_split(split):
    """返回 (mt5_items, key_map, meta_map)。
    split: 'train' | 'dev' | 'test'
    """
    mt5 = load_json(os.path.join(DATA_DIR, "mt5", f"{split}.json"))
    keys = load_json(os.path.join(DATA_DIR, "keys", f"{split}.json"))
    meta = load_json(os.path.join(DATA_DIR, "meta", f"{split}.json"))
    key_map = {x["id"]: x for x in keys}
    meta_map = {x["id"]: x for x in meta}
    return mt5, key_map, meta_map


def load_jsonl(path):
    rows = []
    if not os.path.exists(path):
        return rows
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return rows


def append_jsonl(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(obj, ensure_ascii=False) + "\n")
        f.flush()


# ---------------------------------------------------------------
# 输出解析
# ---------------------------------------------------------------
def extract_json_object(text):
    """从模型输出中提取第一个含 prediction 的 JSON 对象。
    返回 (obj, err)：
      - 成功: (dict, None)
      - 完全找不到 JSON: (None, 'parse_error')
    """
    if text is None:
        return None, "parse_error"
    t = str(text).strip()
    if not t:
        return None, "parse_error"
    # 去掉 ```json ... ``` 包裹
    if t.startswith("```"):
        t = re.sub(r"^```[a-zA-Z]*\s*", "", t)
        t = re.sub(r"\s*```$", "", t).strip()
    try:
        obj = json.loads(t)
        if isinstance(obj, dict):
            return obj, None
    except Exception:
        pass
    dec = json.JSONDecoder()
    idx = t.find("{")
    while idx != -1:
        try:
            obj, _ = dec.raw_decode(t[idx:])
            if isinstance(obj, dict):
                return obj, None
        except Exception:
            pass
        idx = t.find("{", idx + 1)
    return None, "parse_error"


def validate_and_normalize_prediction(obj, question_type, item_meta, blank_count=None):
    """校验模型返回的 prediction 字段。
    返回 (prediction, error_reason)：
      prediction 为规范化后的数组；error_reason 为 None 表示有效。
      error_reason in {'missing_prediction', 'invalid_format'}
    """
    if not isinstance(obj, dict) or "prediction" not in obj:
        return None, "invalid_format"
    pred = obj.get("prediction")
    if pred is None:
        return None, "missing_prediction"
    if not isinstance(pred, list):
        return None, "invalid_format"
    if len(pred) == 0:
        return None, "missing_prediction"

    if question_type == "single_choice":
        if len(pred) != 1 or not isinstance(pred[0], str):
            return None, "invalid_format"
        key = pred[0].strip().upper()
        option_keys = set((item_meta or {}).get("choices", {}).keys()) or set("ABCDE")
        if key not in option_keys:
            return None, "invalid_format"
        return [key], None

    if question_type == "multiple_choice":
        if not all(isinstance(x, str) for x in pred):
            return None, "invalid_format"
        keys = [x.strip().upper() for x in pred]
        option_keys = set((item_meta or {}).get("choices", {}).keys()) or set("ABCDE")
        if any(k not in option_keys for k in keys):
            return None, "invalid_format"
        # 多选按集合比较，去重后排序
        return sorted(set(keys)), None

    if question_type == "fill_blank":
        if not all(isinstance(x, str) for x in pred):
            return None, "invalid_format"
        if blank_count is not None and len(pred) != int(blank_count):
            return None, "invalid_format"
        # 按空位顺序保留原字符串（判分时再规范化）
        return list(pred), None

    return None, "invalid_format"


# ---------------------------------------------------------------
# 填空判分：规范化 + 简单数值等价
# ---------------------------------------------------------------
_TRAILING_DOLLARS = re.compile(r"^\$+|\$+$")


def normalize_text(s):
    if not isinstance(s, str):
        return ""
    s = unicodedata.normalize("NFKC", s)
    s = s.strip()
    s = _TRAILING_DOLLARS.sub("", s).strip()
    s = re.sub(r"\s+", " ", s)
    return s


def _to_number(s):
    """尝试把纯数值/简单分数转成 float；失败返回 None。"""
    t = normalize_text(s)
    if not t:
        return None
    # \frac{a}{b} / \dfrac{a}{b}
    m = re.fullmatch(r"\\d?frac\s*\{([^{}]+)\}\s*\{([^{}]+)\}", t)
    if m:
        t = f"{m.group(1)}/{m.group(2)}"
    # 简单分数 a/b
    m = re.fullmatch(r"([+-]?\d+(?:\.\d+)?)\s*/\s*([+-]?\d+(?:\.\d+)?)", t)
    if m:
        try:
            den = float(m.group(2))
            if den == 0:
                return None
            return float(m.group(1)) / den
        except ValueError:
            return None
    # 纯小数/整数
    if re.fullmatch(r"[+-]?\d+(?:\.\d+)?", t):
        try:
            return float(t)
        except ValueError:
            return None
    return None


def fill_blank_value_equal(candidate, accepted_variants, tol=1e-9):
    """单空比较：规范化完全匹配，或简单数值等价（如 1/2 与 0.5）。
    课程组正式规则公布后，可在此处替换/扩展。
    """
    c = normalize_text(candidate)
    for v in accepted_variants or []:
        if c == normalize_text(v):
            return True
    cn = _to_number(c)
    if cn is not None:
        for v in accepted_variants or []:
            vn = _to_number(v)
            if vn is not None:
                if abs(cn - vn) <= tol * max(1.0, abs(cn), abs(vn)):
                    return True
    return False


def score_prediction(question_type, prediction, key_item):
    """返回 (score, loss_reason)。prediction 已是校验后的有效数组。"""
    if question_type == "single_choice":
        gold = key_item.get("canonical_prediction") or []
        if prediction and gold and prediction[0] == gold[0]:
            return 1, None
        return 0, "incorrect"

    if question_type == "multiple_choice":
        gold = set(key_item.get("canonical_prediction") or [])
        pred = set(prediction)
        if pred == gold:
            return 1, None
        missing = gold - pred
        extra = pred - gold
        if missing and extra:
            return 0, "missing_and_extra_options"
        if missing:
            return 0, "missing_options"
        if extra:
            return 0, "extra_options"
        return 0, "incorrect"

    if question_type == "fill_blank":
        gold_groups = key_item.get("accepted_per_blank")
        if not gold_groups:
            gold = key_item.get("canonical_prediction") or []
            gold_groups = [[g] for g in gold]
        if len(prediction) != len(gold_groups):
            return 0, "incorrect"
        for cand, variants in zip(prediction, gold_groups):
            if not fill_blank_value_equal(cand, variants):
                return 0, "incorrect"
        return 1, None

    return 0, "incorrect"


def evaluate_record(record, mt5_item, key_item, meta_item, raw_record):
    """根据原始请求记录给出最终一条 prediction 记录。
    返回 dict: {id, prediction, score, loss_reason, _status}
    _status 用于统计：'valid' | 'anomaly'
    """
    qid = mt5_item["id"]
    qtype = mt5_item["question_type"]

    if raw_record is None:
        return {
            "id": qid,
            "prediction": None,
            "score": None,
            "loss_reason": "not_attempted",
            "_status": "anomaly",
        }

    if not raw_record.get("ok"):
        return {
            "id": qid,
            "prediction": None,
            "score": None,
            "loss_reason": "request_failed",
            "_status": "anomaly",
        }

    content = raw_record.get("content")
    obj, err = extract_json_object(content)
    if obj is None:
        return {
            "id": qid,
            "prediction": None,
            "score": None,
            "loss_reason": "parse_error",
            "_status": "anomaly",
        }

    blank_count = mt5_item.get("blank_count")
    pred, verr = validate_and_normalize_prediction(obj, qtype, meta_item, blank_count)
    if verr is not None:
        return {
            "id": qid,
            "prediction": None,
            "score": None,
            "loss_reason": verr,
            "_status": "anomaly",
        }

    score, loss_reason = score_prediction(qtype, pred, key_item)
    return {
        "id": qid,
        "prediction": pred,
        "score": score,
        "loss_reason": loss_reason,
        "_status": "valid",
    }
