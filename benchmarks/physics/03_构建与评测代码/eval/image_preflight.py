"""Offline inventory of the exact JPEG preprocessing; never changes original images."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from eval_common import file_hash, image_paths, load_items, PROTOCOL_VERSION
from run_eval import encode_image


def inspect_images(items, asset_root, max_side):
    if type(max_side) is not int or max_side < 1:
        raise ValueError("max_side must be a positive integer")
    rows = []
    for item in items:
        paths = image_paths(item, asset_root)
        if item["figure_level"] != "none" and not paths:
            raise ValueError(f"{item['id']}: image required but not supplied")
        for index, (role, rel, path) in enumerate(paths):
            encoded, dimensions = encode_image(path, max_side)
            rows.append({"item_id": item["id"], "split": item["split"], "order": index,
                         "role": role, "path": rel, "original_sha256": file_hash(path),
                         "sent_sha256": hashlib.sha256(encoded).hexdigest(), **dimensions,
                         "review_status": "pending_human_readability",
                         "risk_flags": (["downscaled"] if dimensions["scale"] < 1 else []) +
                         (["short_side_below_128"] if min(dimensions["sent_size"]) < 128 else [])})
    return {"protocol_version": PROTOCOL_VERSION, "max_image_side": max_side,
            "encoding": "RGB JPEG quality=80, Pillow LANCZOS thumbnail, no upscaling",
            "scope": "Exact local request JPEG; provider-side transformations unknown",
            "limitation": "Dimensions and risk flags do not prove text, scale marks or units readable. Human review pending.",
            "items": len(items), "image_items": len({r['item_id'] for r in rows}),
            "image_references": len(rows), "unique_paths": len({r['path'] for r in rows}),
            "downscaled": sum(r['scale'] < 1 for r in rows), "images": rows}


def main():
    root = Path(__file__).resolve().parent.parent
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--data", type=Path, default=root / "data/physics_mcq.jsonl")
    ap.add_argument("--asset-root", type=Path, default=root)
    ap.add_argument("--max-side", type=int, default=1024)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    report = inspect_images(load_items(args.data), args.asset_root, args.max_side)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("x", encoding="utf-8") as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    print(json.dumps({k: v for k, v in report.items() if k != "images"}, ensure_ascii=False))


if __name__ == "__main__":
    main()
