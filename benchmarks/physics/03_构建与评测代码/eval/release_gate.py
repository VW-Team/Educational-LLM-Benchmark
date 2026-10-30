"""Validate an immutable experiment snapshot before real non-dev calls.

The course_final_answer_v1 policy follows the 2026-10-14 teacher scope:
unmodified items and answer-only scoring; human content review is not required.
Legacy evidence-rich releases remain readable without inventing review claims.
"""
from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

from eval_common import PARSER_VERSION, PROTOCOL_VERSION, file_hash, item_content_hash

EVIDENCE_KINDS = ("content_review", "answer_review", "source_groups", "image_readability", "dev_acceptance")
COURSE_POLICY = "course_final_answer_v1"


def _validate_course_release(release, path, all_items, asset_root, config):
    """Freezing bytes/configuration is not a claim of human-verified questions."""
    from eval_common import hash_json, image_paths
    if release.get("score_target") != "final_answer" or release.get("question_modification") != "none":
        raise ValueError("Course release requires unchanged questions and final-answer-only scoring")
    if release.get("reasoning_scored") is not False or release.get("error_causes_scored") is not False:
        raise ValueError("Course release must not score reasoning or error causes")
    if config.get("style") != "zero":
        raise ValueError("Course release requires the answer-only zero style")
    by_id = {it["id"]: it for it in all_items}
    if not by_id or len(by_id) != len(all_items):
        raise ValueError("Release requires unique dataset IDs")
    for key in ("content_hashes", "split_by_id"):
        if not isinstance(release.get(key), dict) or set(release[key]) != set(by_id):
            raise ValueError(f"Release {key} must cover the complete dataset")
    for iid, item in by_id.items():
        if release["content_hashes"][iid] != item_content_hash(item, asset_root):
            raise ValueError(f"Release content changed: {iid}")
        if release["split_by_id"][iid] != item["split"]:
            raise ValueError(f"Release split changed: {iid}")
    main_ids = release.get("evaluation_ids")
    if (not isinstance(main_ids, list) or not main_ids or len(main_ids) != len(set(main_ids))
            or set(main_ids) != {iid for iid, it in by_id.items() if it["split"] in ("test", "recent")}):
        raise ValueError("Course evaluation_ids must cover the frozen test + recent set, excluding dev")
    if not isinstance(release.get("known_limitations"), list):
        raise ValueError("Course release must record known limitations, without false human-review claims")
    configs = release.get("config_hashes")
    if not isinstance(configs, list) or hash_json(config) not in configs:
        raise ValueError("Model configuration differs from the frozen course protocol")
    role = "multimodal_main" if config.get("vision") is True else "text_subset_auxiliary"
    expected = main_ids if role == "multimodal_main" else [
        iid for iid in main_ids if by_id[iid]["figure_level"] == "none" and not image_paths(by_id[iid], asset_root)]
    if not expected:
        raise ValueError("Empty frozen evaluation scope")
    return {"path": str(path), "sha256": file_hash(path), "policy": COURSE_POLICY,
            "content_version": release["content_version"], "split_version": release["split_version"],
            "protocol_version": release["protocol_version"], "evaluation_role": role,
            "expected_ids": expected, "human_content_review_required": False}


def validate_release_manifest(path, all_items, asset_root, config):
    if not path:
        raise ValueError("Real test calls require --release-manifest with a frozen dataset and protocol")
    path = Path(path).resolve()
    release = json.loads(path.read_text(encoding="utf-8-sig"))
    if release.get("schema_version") != 1 or release.get("status") != "frozen":
        raise ValueError("Release manifest must be schema_version=1 and status=frozen")
    common_fields = ("content_version", "annotation_version", "split_version", "protocol_version")
    legacy_fields = () if release.get("policy") == COURSE_POLICY else ("reviewed_by", "reviewed_at")
    for key in common_fields + legacy_fields:
        if not isinstance(release.get(key), str) or not release[key].strip():
            raise ValueError(f"Missing release field: {key}")
    if release["protocol_version"] != PROTOCOL_VERSION or release.get("parser_version") != PARSER_VERSION:
        raise ValueError("Release protocol/parser version is stale")
    if release.get("policy") == COURSE_POLICY:
        return _validate_course_release(release, path, all_items, asset_root, config)
    by_id = {it["id"]: it for it in all_items}
    if not by_id or len(by_id) != len(all_items):
        raise ValueError("Release dataset must have unique nonempty IDs")
    for key in ("content_hashes", "split_by_id", "group_by_id"):
        if not isinstance(release.get(key), dict) or set(release[key]) != set(by_id):
            raise ValueError(f"Release {key} must cover every dataset item exactly")
    groups = defaultdict(set)
    for iid, item in by_id.items():
        if release["content_hashes"][iid] != item_content_hash(item, asset_root):
            raise ValueError(f"Release content changed: {iid}")
        if release["split_by_id"][iid] != item["split"] or item["split"] not in ("dev", "test"):
            raise ValueError(f"Release requires frozen dev/test split: {iid}")
        group = release["group_by_id"][iid]
        if not isinstance(group, str) or not group.strip():
            raise ValueError(f"Missing release group: {iid}")
        groups[group].add(item["split"])
    if {it["split"] for it in all_items} != {"dev", "test"}:
        raise ValueError("Release must contain both dev and test")
    if any(len(splits) != 1 for splits in groups.values()):
        raise ValueError("A frozen source/duplicate group crosses dev/test")
    if config.get("vision") is not True or config.get("style") != "zero":
        raise ValueError("Main release requires vision=True and style=zero")
    configs = release.get("approved_config_hashes")
    from eval_common import hash_json
    if not isinstance(configs, list) or hash_json(config) not in configs:
        raise ValueError("Model configuration has not passed frozen dev acceptance")
    evidence = release.get("evidence")
    if not isinstance(evidence, dict):
        raise ValueError("Missing reviewed release evidence")
    for kind in EVIDENCE_KINDS:
        entry = evidence.get(kind)
        if not isinstance(entry, dict) or entry.get("status") != "passed":
            raise ValueError(f"Release evidence not passed: {kind}")
        if not isinstance(entry.get("reviewed_by"), str) or not entry["reviewed_by"].strip():
            raise ValueError(f"Release evidence lacks reviewer: {kind}")
        if not isinstance(entry.get("path"), str) or not entry["path"]:
            raise ValueError(f"Release evidence lacks path: {kind}")
        evidence_path = (path.parent / entry["path"]).resolve()
        if evidence_path == path or not evidence_path.is_file() or file_hash(evidence_path) != entry.get("sha256"):
            raise ValueError(f"Release evidence hash mismatch: {kind}")
    return {"path": str(path), "sha256": file_hash(path),
            "content_version": release["content_version"], "split_version": release["split_version"],
            "protocol_version": release["protocol_version"]}
