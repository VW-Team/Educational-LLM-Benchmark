#!/usr/bin/env python3
"""Turn allowlisted scanned chemistry exams into auditable candidate MC items.

The script is deliberately conservative: it does not manufacture an answer when
OCR misses it, and it keeps the rendered source page, OCR lines, coordinates,
confidence scores and original PDF page number for every candidate.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from datetime import date
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / "config" / "public_sources.json"
RAW_DIR = ROOT / "raw_sources"
OCR_DIR = ROOT / "ocr"

QUESTION_RE = re.compile(r"(?m)(?:^|\n)\s*(?P<number>[1-9]\d?)\s*[\.．、]")
OPTION_RE = re.compile(r"(?<![A-Za-z])(?P<label>[A-D])\s*[\.．、]")
ANSWER_RE = re.compile(r"(?<!\d)(?P<number>[1-9]\d?)\s*[\.．、]?\s*(?P<answer>[A-D])\b")


def dependency_error() -> None:
    print(
        "缺少 OCR 依赖。请先运行：\n"
        "  python -m pip install -r data/chemistry/scripts/requirements-ocr.txt",
        file=sys.stderr,
    )


try:
    import numpy as np
    import pymupdf
    from rapidocr_onnxruntime import RapidOCR
except ImportError:
    dependency_error()
    raise SystemExit(2)


def load_source(source_id: str) -> dict[str, Any]:
    config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    for source in config["sources"]:
        if source["source_id"] == source_id:
            if "ocr" not in source:
                raise ValueError(f"{source_id} has no OCR page configuration")
            return source
    raise ValueError(f"Unknown source_id: {source_id}")


def source_pdf(source: dict[str, Any], override: str | None) -> Path:
    if override:
        path = Path(override)
    else:
        prefix = f"{source['source_id']}__"
        files = sorted(RAW_DIR.glob(f"{prefix}*.pdf"))
        if len(files) != 1:
            raise FileNotFoundError(
                f"Expected exactly one downloaded PDF matching {prefix}*.pdf; found {len(files)}"
            )
        path = files[0]
    if not path.is_file():
        raise FileNotFoundError(path)
    return path


def line_record(result: list[Any], page_number: int) -> list[dict[str, Any]]:
    lines: list[dict[str, Any]] = []
    for box, text, confidence in result or []:
        x_values = [point[0] for point in box]
        y_values = [point[1] for point in box]
        lines.append(
            {
                "page": page_number,
                "bbox": box,
                "x": round(min(x_values), 2),
                "y": round(min(y_values), 2),
                "text": text.strip(),
                "confidence": round(float(confidence), 4),
            }
        )
    # RapidOCR already emits its reading order. Do not reorder these records by
    # coordinates: many examination pages put A--D in visual columns, and a
    # y-first sort can turn A,B,C,D into D,A,B,C. Coordinates remain in each
    # record for later review and layout-specific parsers.
    return lines


def page_text(lines: list[dict[str, Any]]) -> str:
    return "\n".join(row["text"] for row in lines if row["text"])


def parse_answer_key(text: str, lower: int, upper: int) -> dict[int, str]:
    answers: dict[int, str] = {}
    for match in ANSWER_RE.finditer(text):
        number = int(match.group("number"))
        if lower <= number <= upper:
            answers[number] = match.group("answer")
    return answers


def parse_options(question_text: str) -> tuple[str, dict[str, str], str | None]:
    matches = list(OPTION_RE.finditer(question_text))
    labels = [match.group("label") for match in matches]
    if labels[:4] != ["A", "B", "C", "D"]:
        return question_text.strip(), {}, "options_not_a_to_d"

    options: dict[str, str] = {}
    for index, match in enumerate(matches[:4]):
        end = matches[index + 1].start() if index < 3 else len(question_text)
        value = question_text[match.end() : end].strip()
        options[match.group("label")] = value
    stem = question_text[: matches[0].start()].strip()
    if not stem or any(not options[label] for label in "ABCD"):
        return stem, options, "empty_stem_or_option"
    return stem, options, None


def split_questions(text: str, lower: int, upper: int) -> list[tuple[int, str]]:
    matches = list(QUESTION_RE.finditer(text))
    questions: list[tuple[int, str]] = []
    for index, match in enumerate(matches):
        number = int(match.group("number"))
        if not lower <= number <= upper:
            continue
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        questions.append((number, text[match.start() : end]))
    return questions


def mean_confidence(lines: list[dict[str, Any]]) -> float:
    values = [line["confidence"] for line in lines if line["text"]]
    return round(sum(values) / len(values), 4) if values else 0.0


def write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    with path.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")


def main() -> int:
    parser = argparse.ArgumentParser(description="OCR and parse a configured public chemistry exam")
    parser.add_argument("--source", required=True, help="source_id from config/public_sources.json")
    parser.add_argument("--pdf", help="Override downloaded PDF path")
    parser.add_argument("--scale", type=float, help="Render scale; defaults to source config")
    parser.add_argument("--dry-run", action="store_true", help="Show processing plan only")
    args = parser.parse_args()

    source = load_source(args.source)
    pdf_path = source_pdf(source, args.pdf)
    ocr_config = source["ocr"]
    question_pages = ocr_config["question_pages"]
    answer_pages = ocr_config["answer_pages"]
    lower, upper = ocr_config["selection_question_range"]
    question_scale = args.scale or ocr_config.get("render_scale", 1.5)
    answer_scale = args.scale or ocr_config.get("answer_render_scale", question_scale)
    output_dir = OCR_DIR / source["source_id"]

    print(f"source: {source['source_id']}")
    print(f"pdf: {pdf_path}")
    print(f"question PDF pages: {question_pages}; answer PDF pages: {answer_pages}")
    if args.dry_run:
        return 0

    pages_dir = output_dir / "pages"
    pages_dir.mkdir(parents=True, exist_ok=True)
    document = pymupdf.open(pdf_path)
    engine = RapidOCR()
    all_lines: list[dict[str, Any]] = []
    page_lines: dict[int, list[dict[str, Any]]] = {}
    all_pages = list(dict.fromkeys(question_pages + answer_pages))

    for page_number in all_pages:
        if page_number < 1 or page_number > len(document):
            raise ValueError(f"Configured page {page_number} outside PDF range 1..{len(document)}")
        page_scale = answer_scale if page_number in answer_pages else question_scale
        page = document[page_number - 1]
        pixmap = page.get_pixmap(
            matrix=pymupdf.Matrix(page_scale, page_scale), colorspace=pymupdf.csGRAY, alpha=False
        )
        page_image = pages_dir / f"page-{page_number:03d}.png"
        pixmap.save(page_image)
        image = np.frombuffer(pixmap.samples, dtype=np.uint8).reshape(pixmap.height, pixmap.width)
        result, _elapsed = engine(image)
        lines = line_record(result, page_number)
        page_lines[page_number] = lines
        all_lines.extend(lines)
        print(f"OCR page {page_number} at {page_scale}x: {len(lines)} text lines")

    answer_text = "\n".join(page_text(page_lines[number]) for number in answer_pages)
    answers = parse_answer_key(answer_text, lower, upper)
    candidate_rows: list[dict[str, Any]] = []
    seen_numbers: set[int] = set()
    for page_number in question_pages:
        text = page_text(page_lines[page_number])
        for number, raw_question in split_questions(text, lower, upper):
            if number in seen_numbers:
                continue
            seen_numbers.add(number)
            stem, options, parse_issue = parse_options(raw_question)
            answer = answers.get(number, "")
            status = "candidate" if options and answer else "pending_answer"
            issue_parts = [part for part in (parse_issue, "missing_official_answer" if not answer else None) if part]
            candidate_rows.append(
                {
                    "candidate_id": f"{source['source_id']}-Q{number:02d}",
                    "source_id": source["source_id"],
                    "original_question_no": number,
                    "pdf_page": page_number,
                    "question_type": "single_choice",
                    "stem_ocr": stem,
                    "option_a_ocr": options.get("A", ""),
                    "option_b_ocr": options.get("B", ""),
                    "option_c_ocr": options.get("C", ""),
                    "option_d_ocr": options.get("D", ""),
                    "official_answer_ocr": answer,
                    "ocr_mean_confidence": mean_confidence(page_lines[page_number]),
                    "collection_status": status,
                    "parse_issue": ";".join(issue_parts),
                    "page_image": str(page_image_for(source["source_id"], page_number)),
                }
            )

    output_dir.mkdir(parents=True, exist_ok=True)
    write_jsonl(output_dir / "ocr_lines.jsonl", all_lines)
    fields = list(candidate_rows[0]) if candidate_rows else [
        "candidate_id", "source_id", "original_question_no", "pdf_page", "question_type",
        "stem_ocr", "option_a_ocr", "option_b_ocr", "option_c_ocr", "option_d_ocr",
        "official_answer_ocr", "ocr_mean_confidence", "collection_status", "parse_issue", "page_image",
    ]
    with (output_dir / "candidates.csv").open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(candidate_rows)
    manifest = {
        "source_id": source["source_id"],
        "input_pdf": str(pdf_path),
        "processed_on": str(date.today()),
        "ocr_engine": "rapidocr_onnxruntime",
        "question_render_scale": question_scale,
        "answer_render_scale": answer_scale,
        "question_pages": question_pages,
        "answer_pages": answer_pages,
        "selection_question_range": [lower, upper],
        "answer_key_found": answers,
        "parsed_candidates": len(candidate_rows),
        "candidates_pending_answer": sum(row["collection_status"] != "candidate" for row in candidate_rows),
        "review_rule": "OCR candidates require page-image and official-answer verification before acceptance.",
    }
    (output_dir / "run_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"Parsed {len(candidate_rows)} candidate questions; official answers found: {len(answers)}")
    print(f"Output: {output_dir}")
    return 0


def page_image_for(source_id: str, page_number: int) -> Path:
    return OCR_DIR / source_id / "pages" / f"page-{page_number:03d}.png"


if __name__ == "__main__":
    raise SystemExit(main())
