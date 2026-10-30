"""Offline API handoff: validate fixed dev requests and show only key presence."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from api_client import effective_settings
from provider_config import default_providers_path, load_provider_config
from eval_common import file_hash, hash_json, load_items
from run_eval import BASE, atomic_json, credentials, prepare, select_models


def inspect(providers_path, data_path, asset_root, smoke_path):
    config = load_provider_config(providers_path)
    items = load_items(data_path)
    smoke = json.loads(Path(smoke_path).read_text(encoding="utf-8-sig"))
    if smoke.get("dataset_sha256") != file_hash(data_path):
        raise ValueError("Smoke selection is stale for this dataset; review/regenerate before use")
    ids = [row["item_id"] for row in smoke["items"]]
    if len(ids) != 12 or len(set(ids)) != 12:
        raise ValueError("Smoke selection must contain exactly 12 distinct items")
    by_id = {it["id"]: it for it in items}
    if any(iid not in by_id or by_id[iid]["split"] != "dev" for iid in ids):
        raise ValueError("API interface smoke may only select current dev items")
    selected = [by_id[iid] for iid in ids]
    reports = []
    for pname, provider, model in select_models(config, None, False):
        settings = effective_settings(config["defaults"], provider, model)
        eligible = selected if model["vision"] else [it for it in selected if it.get("figure_level") == "none"]
        if not eligible:
            raise ValueError("No eligible current-dev smoke items for a configured model")
        plan = prepare(eligible, pname, provider, model, settings, "zero", False,
                       Path(data_path).resolve(), Path(asset_root).resolve(), Path(providers_path).resolve())
        meta = plan["meta"]
        reports.append({"provider": pname, "model": model["name"],
                        "api_key_env": provider.get("api_key_env"), "key_present": bool(credentials(provider)),
                        "config": meta["config"], "config_hash": meta["config_hash"],
                        "expected_n": len(eligible), "selected_ids": [it["id"] for it in eligible],
                        "full_smoke_scope": len(eligible) == len(selected),
                        "evaluation_role": model.get("evaluation_role", "multimodal_main" if model["vision"] else "text_subset_auxiliary"),
                        "scope": "full_multimodal_smoke" if model["vision"] else "original_text_only_interface_smoke",
                        "comparable_full_denominator": model["vision"],
                        "image_items": sum(meta["image_used_by_id"].values()),
                        "input_manifest_hash": hash_json(meta["input_hashes"]),
                        "account_verified": False})
    return {"schema_version": 1, "network_calls": 0, "paid_calls": 0,
            "dataset_sha256": file_hash(data_path), "smoke_manifest_sha256": file_hash(smoke_path),
            "scope": "current_dev_interface_only_not_final_release", "ids": ids,
            "local_requests_valid": True, "missing_key_envs": sorted({(r["api_key_env"] or r["provider"]) for r in reports if not r["key_present"]}),
            "providers": reports,
            "formal_test_ready": False,
            "formal_test_pending": ["engineering_snapshot_freeze", "interface_validation", "account_access"],
            "course_scope": "final_answer_accuracy_only",
            "not_required_for_course_run": ["manual_question_repair", "reasoning_quality_scoring", "error_cause_analysis"],
            "note": "Key presence does not prove account access, current model availability, usage semantics or image interpretation. Text-only models use original no-image items and are not comparable on the multimodal denominator."}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--providers", type=Path, default=default_providers_path())
    ap.add_argument("--data", type=Path, default=BASE / "data/physics_mcq.jsonl")
    ap.add_argument("--asset-root", type=Path, default=BASE)
    ap.add_argument("--smoke", type=Path, default=BASE / "audit/readiness_20261014/smoke_current_dev.json")
    ap.add_argument("--out", type=Path)
    args = ap.parse_args(argv)
    try:
        report = inspect(args.providers, args.data, args.asset_root, args.smoke)
        if args.out:
            if args.out.resolve() in {p.resolve() for p in (args.providers, args.data, args.smoke)}:
                raise ValueError("Output must not overwrite any input")
            args.out.parent.mkdir(parents=True, exist_ok=True)
            atomic_json(args.out, report)
        print(json.dumps({k: v for k, v in report.items() if k != "providers"}, ensure_ascii=False, indent=2))
        for provider in report["providers"]:
            print(f"{provider['provider']}:{provider['model']}: key_present={provider['key_present']}; images={provider['image_items']}/{provider['expected_n']}; scope={provider['scope']}; config={provider['config_hash']}")
        return 3 if report["missing_key_envs"] else 0
    except (ValueError, OSError, TypeError, KeyError) as exc:
        print(f"Offline preflight failed: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
