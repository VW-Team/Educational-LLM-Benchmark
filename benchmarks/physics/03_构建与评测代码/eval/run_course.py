"""Validate the complete frozen course scopes; network calls require --execute."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from api_client import effective_settings
from eval_common import hash_json, load_items
from provider_config import default_providers_path, load_provider_config
from release_gate import COURSE_POLICY, validate_release_manifest
import run_eval


def validate_all(args):
    """Finish every selected model's validation before handing any work to runner."""
    providers_path = Path(args.providers).resolve()
    manifest_path = Path(args.release_manifest).resolve()
    data_path = Path(args.data).resolve()
    asset_root = Path(args.asset_root).resolve()
    release = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
    if release.get("policy") != COURSE_POLICY:
        raise ValueError("Course launcher requires a course_final_answer_v1 manifest")
    scopes = release.get("model_scopes")
    if not isinstance(scopes, list) or not scopes:
        raise ValueError("Course manifest requires model_scopes")
    by_selector = {}
    for scope in scopes:
        if not isinstance(scope, dict) or not isinstance(scope.get("selector"), str):
            raise ValueError("Invalid frozen model scope")
        if scope["selector"] in by_selector:
            raise ValueError("Duplicate frozen model scope")
        by_selector[scope["selector"]] = scope
    providers = load_provider_config(providers_path)
    picks = run_eval.select_models(providers, args.models, bool(args.execute))
    items = load_items(data_path)
    by_id = {item["id"]: item for item in items}
    validated = []
    for pname, provider, model in picks:
        selector = f"{pname}:{model['name']}"
        if selector not in by_selector:
            raise ValueError("Selected model is absent from frozen model_scopes")
        settings = effective_settings(providers["defaults"], provider, model)
        settings["concurrency"] = 1
        config = run_eval.model_config(pname, provider, model, settings, "zero", False)
        gate = validate_release_manifest(manifest_path, items, asset_root, config)
        expected_ids = gate["expected_ids"]
        scope = by_selector[selector]
        if (scope.get("config_hash") != hash_json(config)
                or scope.get("expected_ids") != expected_ids
                or type(scope.get("expected_n")) is not int
                or scope["expected_n"] != len(expected_ids)
                or scope.get("evaluation_role") != gate["evaluation_role"]):
            raise ValueError("Frozen model scope differs from validated dataset/configuration")
        plan = run_eval.prepare([by_id[iid] for iid in expected_ids], pname, provider, model,
                                settings, "zero", False, data_path, asset_root, providers_path)
        if run_eval.check_release(plan, manifest_path, items, asset_root) != gate:
            raise ValueError("Course release changed during validation")
        validated.append({"selector": selector, "expected_ids": expected_ids,
                          "expected_n": len(expected_ids), "evaluation_role": gate["evaluation_role"],
                          "config_hash": plan["meta"]["config_hash"],
                          "image_items": sum(plan["meta"]["image_used_by_id"].values())})
    return validated


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--models", required=True, help="Comma-separated provider:model selectors")
    parser.add_argument("--providers", type=Path, default=default_providers_path())
    parser.add_argument("--release-manifest", type=Path,
                        default=run_eval.BASE / "audit/model_update_20261014/release_manifest.json")
    parser.add_argument("--data", type=Path, default=run_eval.BASE / "data/physics_mcq.jsonl")
    parser.add_argument("--asset-root", type=Path, default=run_eval.BASE)
    parser.add_argument("--out-dir", type=Path, default=run_eval.BASE / "eval/runs/course_20261014")
    parser.add_argument("--execute", action="store_true", help="Start real API calls after all offline checks pass")
    args = parser.parse_args(argv)
    try:
        if not any(selector.strip() for selector in args.models.split(",")):
            raise ValueError("--models must select at least one model")
        validated = validate_all(args)
        for row in validated:
            print(json.dumps({k: v for k, v in row.items() if k != "expected_ids"}, ensure_ascii=False))
        if not args.execute:
            print("Offline validation complete; no network calls or run journals created.")
            return 0
        for row in validated:
            code = run_eval.main([
                "--split", "all", "--ids", ",".join(row["expected_ids"]),
                "--models", row["selector"], "--concurrency", "1", "--styles", "zero",
                "--providers", str(args.providers.resolve()),
                "--release-manifest", str(args.release_manifest.resolve()),
                "--data", str(args.data.resolve()), "--asset-root", str(args.asset_root.resolve()),
                "--out-dir", str(args.out_dir.resolve()),
            ])
            if code:
                return code
        return 0
    except (ValueError, OSError, TypeError, KeyError) as exc:
        print(f"Course validation failed: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
