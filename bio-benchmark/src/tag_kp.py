"""知识点规则初标。

用 knowledge/bio_kp_tree.yaml 的关键词表打分，产出初稿。
**规则只出初稿，必须人工确认**（方案第 6 节：不为了填满标签而机械多标，
主知识点还要说明与正确答案的关系）。

打分思路：命中关键词按「关键词长度 × 出现次数」加权 —— 长关键词更具体，
理应压过「细胞」这类泛词。每题取 Top 1~3 个知识点。
"""

from __future__ import annotations

import pathlib

import yaml

from schema import Question

ROOT = pathlib.Path(__file__).resolve().parent.parent
TREE_PATH = ROOT / "knowledge" / "bio_kp_tree.yaml"

# 低于此分不标，宁可留空交人工。
#
# 打分是 `关键词字数 × 出现次数`，所以阈值等价于「最短多少字的关键词出现一次能过」。
# 原值 4.0 = 只有 4 字以上的词单次出现才算数 —— 实测把「显微镜」「食物链」
# 「分解者」「外骨骼」「青春期」这类 3 字**高度具体的术语**全丢掉了（1000 道里
# 有约 80 道因此未标注）。
# 降到 3.0 = 3 字术语单次出现即达标；而「器官」「组织」「系统」「种」这类
# 2 字泛词仍只得 2.0 被拦住，不会大面积误命中。
MIN_SCORE = 3.0

# 第 2、3 位知识点的门槛要更高。
#
# 实测：首位也用 3.0 时，首位命中率上去了（未标注 22.4% → 4.5%），
# 但 2/3 位开始进噪音 ——「梭梭…」被挂上「病毒」、「卷柏肾蕨…」被挂上「真菌」，
# 都是选项里偶然出现的词刚好凑够 3.0。这正是方案第 6 节说的
# 「不为了填满标签而机械多标」。
# 首位 3.0 保召回；2/3 位要 6.0 —— 等价于「3 字词出现两次」或「6 字词出现一次」。
MIN_SCORE_EXTRA = 6.0
MAX_POINTS = 3


def load_tree(path: pathlib.Path = TREE_PATH) -> list[dict]:
    """展平成 [{grade, domain, topic, point, keywords}]。"""
    with path.open("r", encoding="utf-8") as f:
        data = yaml.safe_load(f)

    flat: list[dict] = []
    for g in data.get("grades", []):
        for d in g.get("domains", []):
            for t in d.get("topics", []):
                for p in t.get("points", []):
                    flat.append(
                        {
                            "grade": g["grade"],
                            "domain": d["domain"],
                            "topic": t["topic"],
                            "point": p["name"],
                            "keywords": list(p.get("keywords") or []),
                        }
                    )
    return flat


def tag(q: Question, tree: list[dict] | None = None) -> Question:
    """就地标注 grade/domain/topic/knowledge_points/cognitive_level。"""
    tree = tree if tree is not None else load_tree()
    text = q.stem + " " + " ".join(q.options.values())
    # 正确答案选项里出现的关键词更有指示性，额外加权
    ans_text = " ".join(q.options[k] for k in q.answer if k in q.options)

    scored: list[tuple[float, dict]] = []
    for node in tree:
        score = 0.0
        for kw in node["keywords"]:
            n = text.count(kw)
            if not n:
                continue
            score += len(kw) * n
            if kw in ans_text:
                score += len(kw) * 0.5
        if score > 0:
            scored.append((score, node))

    scored.sort(key=lambda kv: -kv[0])
    top: list[dict] = []
    for score, node in scored:
        if len(top) >= MAX_POINTS:
            break
        need = MIN_SCORE if not top else MIN_SCORE_EXTRA
        if score >= need:
            top.append(node)

    if not top:
        q.cognitive_level = _cognitive_level(q.stem)
        return q

    best = top[0]
    q.grade = best["grade"]
    q.domain = best["domain"]
    q.topic = best["topic"]
    q.knowledge_points = [n["point"] for n in top]
    q.cognitive_level = _cognitive_level(q.stem)
    return q


def _cognitive_level(stem: str) -> str:
    """三档认知难度的粗判，对齐方案 5.3（最终以人工为准）。

    判断只看题干提问方式，不看学生答对率 —— 因为我们拿不到后者。
    """
    if any(k in stem for k in ("实验", "设计", "探究", "为什么", "解释", "推测", "分析并")):
        return "综合探究"
    if any(k in stem for k in ("如图", "据此", "由此推断", "下列做法", "应用", "判断", "比较", "应用所学")):
        return "应用推理"
    return "基础记忆"


def coverage_report(questions: list[Question], tree: list[dict] | None = None) -> dict:
    """主题覆盖体检 —— 直接回答「1000 题是否均衡覆盖」这个问题。"""
    tree = tree if tree is not None else load_tree()
    by_topic: dict[str, int] = {f'{n["domain"]} / {n["topic"]}': 0 for n in tree}
    by_grade: dict[str, int] = {}
    by_level: dict[str, int] = {}
    untagged = 0

    for q in questions:
        if not q.topic:
            untagged += 1
            continue
        key = f"{q.domain} / {q.topic}"
        by_topic[key] = by_topic.get(key, 0) + 1
        by_grade[q.grade] = by_grade.get(q.grade, 0) + 1
        by_level[q.cognitive_level] = by_level.get(q.cognitive_level, 0) + 1

    empty = [k for k, v in by_topic.items() if v == 0]
    return {
        "total": len(questions),
        "untagged": untagged,
        "by_grade": by_grade,
        "by_cognitive_level": by_level,
        "empty_topics": empty,
        "empty_topic_count": len(empty),
        "min_topic_count": min(by_topic.values()) if by_topic else 0,
        "max_topic_count": max(by_topic.values()) if by_topic else 0,
    }
