#!/usr/bin/env python3
"""Extract auditable junior-high chemistry constructed-response subquestions.

The extractor only segments wording and the matching official-answer region from
the original scanned pages.  It never invents an answer; a subquestion without
an answer region remains ``pending_answer`` for human review.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
from pathlib import Path

import pymupdf
from rapidocr_onnxruntime import RapidOCR

from ocr_extract_chemistry_items import OCR_DIR, load_source, source_pdf


PARENT_RE = re.compile(r"(?m)(?:^|\n)\s*(1[1-8])\s*[\.．、]")
SUB_RE = re.compile(r"(?m)(?:^|\n)\s*[（(](\d+)[）)]")


def ocr_page(engine: RapidOCR, pdf: pymupdf.Document, page_number: int, scale: float) -> tuple[str, float]:
    page = pdf[page_number - 1]
    pixmap = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
    result, _ = engine(pixmap.tobytes("png"))
    rows = result or []
    text = "\n".join(str(row[1]).strip() for row in rows if str(row[1]).strip())
    confidence = round(sum(float(row[2]) for row in rows) / len(rows), 4) if rows else 0.0
    return text, confidence


def split_parents(text: str) -> dict[str, str]:
    matches = list(PARENT_RE.finditer(text))
    parts: dict[str, str] = {}
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        parts[match.group(1)] = text[match.start() : end].strip()
    return parts


def split_subquestions(parent_text: str) -> list[tuple[str, str]]:
    matches = list(SUB_RE.finditer(parent_text))
    if not matches:
        return [("0", parent_text)]
    stem = parent_text[: matches[0].start()].strip()
    rows: list[tuple[str, str]] = []
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(parent_text)
        body = match.group(0).strip() + " " + parent_text[match.end() : end].strip()
        rows.append((match.group(1), (stem + "\n" + body).strip()))
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description="Extract configured constructed-response chemistry candidates.")
    parser.add_argument("--source", required=True, help="source_id with a constructed OCR configuration")
    args = parser.parse_args()

    source = load_source(args.source)
    config = source.get("constructed_ocr")
    if not config:
        raise SystemExit(f"{args.source} has no constructed_ocr configuration")
    pdf_path = source_pdf(source, None)
    pdf = pymupdf.open(pdf_path)
    question_pages = config["question_pages"]
    answer_pages = config["answer_pages"]
    scale = float(config.get("render_scale", 2.5))
    answer_scale = float(config.get("answer_render_scale", 3.0))
    engine = RapidOCR()

    question_text: dict[int, str] = {}
    confidence: dict[int, float] = {}
    for page in question_pages:
        question_text[page], confidence[page] = ocr_page(engine, pdf, page, scale)
    answer_text: dict[int, str] = {}
    for page in answer_pages:
        answer_text[page], _ = ocr_page(engine, pdf, page, answer_scale)

    questions = split_parents("\n".join(question_text.values()))
    answers = split_parents("\n".join(answer_text.values()))
    target = OCR_DIR / args.source / "constructed_candidates.csv"
    target.parent.mkdir(parents=True, exist_ok=True)
    fields = [
        "candidate_id", "source_id", "original_question_no", "original_subquestion_no",
        "question_type", "question_ocr", "official_answer_ocr", "question_pages",
        "answer_pages", "ocr_mean_confidence", "collection_status", "parse_issue",
    ]
    records: list[dict[str, str]] = []
    for number, parent in questions.items():
        answer_parent = answers.get(number, "")
        answer_subs = dict(split_subquestions(answer_parent)) if answer_parent else {}
        for subnumber, prompt in split_subquestions(parent):
            answer = answer_subs.get(subnumber, answer_parent if subnumber == "0" else "")
            records.append({
                "candidate_id": f"{args.source}-CR{number}-{subnumber}",
                "source_id": args.source,
                "original_question_no": number,
                "original_subquestion_no": subnumber,
                "question_type": "constructed_response",
                "question_ocr": prompt,
                "official_answer_ocr": answer,
                "question_pages": ";".join(map(str, question_pages)),
                "answer_pages": ";".join(map(str, answer_pages)),
                "ocr_mean_confidence": str(round(sum(confidence.values()) / len(confidence), 4)),
                "collection_status": "candidate" if answer else "pending_answer",
                "parse_issue": "" if answer else "official_answer_subpart_not_matched",
            })
    with target.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(records)
    print(f"source: {args.source}; constructed subquestion candidates: {len(records)}; output: {target}")


if __name__ == "__main__":
    main()
