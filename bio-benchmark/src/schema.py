"""统一数据契约。

字段名严格对齐《第一阶段 客观题基准构建方案》TABLE 4 的字段组，
方便后续评测脚本、标注工具直接复用。

一条记录 = 一道选择题。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, asdict
from typing import Literal

# ---- 受控词表 ----------------------------------------------------------

Subject = Literal["物理", "化学", "生物"]
QuestionType = Literal["single_choice", "multiple_choice"]
CognitiveLevel = Literal["基础记忆", "应用推理", "综合探究"]
# 对应方案第 8 节：纯文本模型只在「文本可作答」子集上比较
ImageRole = Literal["text_sufficient", "image_assistive", "image_required"]
Status = Literal["candidate", "clean", "locked", "rejected"]
SourceType = Literal["official_exam", "official_paper", "question_bank", "dataset"]

SUBJECT_PREFIX = {"物理": "PHY", "化学": "CHE", "生物": "BIO"}


@dataclass
class ImageRef:
    """assets/{item_id}/ 下的一张图。"""

    path: str  # 相对项目根的路径
    sha256: str
    role: ImageRole = "text_sufficient"
    origin_url: str = ""


@dataclass
class Question:
    # ---- 身份与来源 ----
    item_id: str
    source_id: str
    source_url: str
    source_type: SourceType
    crawl_date: str
    exam_year: int | None = None
    region: str = ""
    paper_title: str = ""
    # 来源说明（人读的一句话）。来源可追溯时写具体试卷，
    # 来自公开数据集时**必须写明「原始出处未标注」**，不能让人误以为是真题。
    provenance: str = ""
    original_qno: int | None = None

    # ---- 题目内容 ----
    stem: str = ""
    options: dict[str, str] = field(default_factory=dict)
    answer: str = ""  # 多选按 "ACD" 固定升序保存；缺失留空
    explanation: str = ""
    question_type: QuestionType = "single_choice"

    # 共享材料：真实卷子里存在「阅读以下资料，完成 3~4 题」这类材料题，
    # 多道题共用一段背景文字。切题时必须保留，否则题干会失去作答依据。
    # 带同一 material_id 的题**不是独立样本**，必须进同一个数据切分
    # （方案第 7 节：同源题必须同 split，否则准确率虚高）。
    shared_material: str = ""
    material_id: str = ""

    # ---- 学科标注 ----
    subject: Subject = "生物"
    grade: str = ""
    domain: str = ""
    topic: str = ""
    knowledge_points: list[str] = field(default_factory=list)
    cognitive_level: CognitiveLevel = "基础记忆"

    # ---- 难度与形式 ----
    source_difficulty: str | None = None
    images: list[ImageRef] = field(default_factory=list)
    image_role: ImageRole = "text_sufficient"
    has_formula_or_table: bool = False

    # ---- 质量审计 ----
    # ⚠️ `dedup_group` 与 `paper_group` 是**两回事**，不能混用：
    #   dedup_group —— 近重复题聚类（题干 SimHash / 选项集合相同），
    #                  「去重后独立题数」按它统计
    #   paper_group —— 同一套卷的题；**不是重复**，只是必须进同一数据切分
    #                  （方案第 7 节：近重复题、同源题必须同 split，否则准确率虚高）
    # 早期实现把「同卷」也塞进 dedup_group，导致一套卷的几十道正常题被算成重复，
    # 「去重后独立题数」被严重低估（实测 367 → 292，其中 75 道是假的重复）。
    dedup_group: str = ""
    paper_group: str = ""
    rule_check: str = "pending"  # pass | fail | pending
    risk_flags: list[str] = field(default_factory=list)
    reviewer: str = ""
    review_date: str = ""
    status: Status = "candidate"
    extraction_method: str = ""  # html | ocr | pdf_text —— 便于定位质量问题
    ocr_confidence: float | None = None

    def to_dict(self) -> dict:
        d = asdict(self)
        d["images"] = [asdict(i) if not isinstance(i, dict) else i for i in self.images]
        return d

    @staticmethod
    def from_dict(d: dict) -> "Question":
        d = dict(d)
        imgs = [ImageRef(**i) if isinstance(i, dict) else i for i in d.pop("images", [])]
        return Question(images=imgs, **d)


# ---- 校验规则（方案 TABLE 5「规则清洗」一步的落地）---------------------

IMG_PLACEHOLDER = re.compile(r"\[\[IMG(\d+)\]\]")


def validate(q: Question) -> list[str]:
    """返回 risk flag 列表。只标记，不自动删除（方案第 6 节要求）。"""
    flags: list[str] = []

    # 1) 必填完整性
    if not q.stem.strip():
        flags.append("缺题干")
    if not q.options:
        flags.append("缺选项")
    elif len(q.options) < 4:
        flags.append(f"选项不足4个({len(q.options)})")

    # 2) 答案合法性
    if q.answer:
        letters = set(q.answer)
        if not letters <= set(q.options):
            flags.append("答案字母不在选项内")
        if q.question_type == "single_choice" and len(q.answer) != 1:
            flags.append("单选却有多个答案字母")
        if q.question_type == "multiple_choice" and len(q.answer) < 2:
            flags.append("多选却只有一个答案字母")
    else:
        flags.append("缺答案")

    # 3) 图片一致性：题干有占位符但没图 / 有图但题干没引用
    n_ref = len(IMG_PLACEHOLDER.findall(q.stem))
    if n_ref and not q.images:
        flags.append("题干引用图片但未入库")
    if len(q.images) < n_ref:
        flags.append("图片数量少于占位符数量")
    if "如图" in q.stem and not q.images and not n_ref:
        flags.append("题干含『如图』但没有图")

    # 4) 排除填空/判断题混入（方案明确排除）
    #
    # ⚠️ 中文选择题的标准写法就是「……下列正确的是（）」—— 结尾的空括号是
    # **答题括号**，不是填空题。实测旧规则（`（\s*）\s*$` 或单个 `____`）
    # 把 **278/367** 道正常选择题误标成「疑似填空题」（含全部 218 道 C-Eval），
    # 人工复核队列因此彻底失去意义。
    #
    # 真正该拦的是「一道题里出现**多处**填空」：
    #   - `___` 出现 ≥2 处
    #   - 编号空 `（1）（2）` 出现 ≥2 处，且没有任何 `___`
    # 那才是填空题混进来（4 个选项齐备时，单个空就是被挖空的选择题）。
    _blanks = len(re.findall(r"_{2,}", q.stem))
    _numbered = len(re.findall(r"[（(]\s*\d{1,2}\s*[）)]", q.stem))
    if _blanks >= 2 or (_numbered >= 2 and _blanks == 0):
        flags.append("疑似填空题")

    # 5) 选项暗示 / 题面质量
    joined = " ".join(q.options.values())
    if "以上都对" in joined or "以上都正确" in joined:
        flags.append("含『以上都对』型选项")
    if "以上都不对" in joined:
        flags.append("含『以上都不对』型选项")
    if re.search(r"[A-D][．.、]\s*$", q.stem):
        flags.append("题干混入选项")

    # 6) 歧义风险：否定式题干单独标记，需人工确认（方案 5.1）
    if re.search(r"不正确的是|错误的是|不属于|不是", q.stem):
        flags.append("否定式题干-需确认无多解")

    # 7) OCR 质量
    if q.ocr_confidence is not None and q.ocr_confidence < 0.80:
        flags.append(f"OCR置信度低({q.ocr_confidence:.2f})")

    # 8) 共享材料题：不是独立样本，必须与同材料题进同一数据切分
    if q.shared_material:
        flags.append("共享材料题-须与同材料题同切分")

    return flags


def infer_image_role(q: Question) -> ImageRole:
    """粗判图像作用；最终以人工复核为准。"""
    refers_img = bool(IMG_PLACEHOLDER.search(q.stem)) or "如图" in q.stem
    if not q.images:
        # ⚠️ 题干引用了图、但图没入库 —— 必须按「图像必需」处理。
        # 旧实现无条件返回 text_sufficient，会让纯文本模型在缺图的题上
        # 被当成「文本可作答」而误判（实测 13 道）。
        return "image_required" if refers_img else "text_sufficient"
    # 题干用「图」来指代作答必需信息时才升为 required，交人工确认
    return "image_required" if refers_img else "image_assistive"


def make_item_id(subject: Subject, seq: int) -> str:
    return f"{SUBJECT_PREFIX[subject]}-{seq:04d}"
