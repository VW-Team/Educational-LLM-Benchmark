"""Paired micro-accuracy differences with whole-group percentile bootstrap.

Every selected run must be complete and cover exactly the same frozen items.
Candidate source groups are allowed only for explicitly diagnostic output.
"""
from __future__ import annotations

import argparse
import itertools
import json
import random
from collections import defaultdict
from pathlib import Path
import sys

from eval_common import file_hash, hash_json, load_items, load_jsonl, validate_journal
from score_eval import score_run


def percentile(values, probability):
    values = sorted(values)
    index = (len(values) - 1) * probability
    lo = int(index)
    hi = min(lo + 1, len(values) - 1)
    return values[lo] + (values[hi] - values[lo]) * (index - lo)


def cluster_bootstrap(left, right, groups, *, repetitions=10000, seed=20261014):
    if not left or set(left) != set(right) or not set(left).issubset(groups):
        raise ValueError("Paired outcomes and groups must cover identical nonempty item IDs")
    if type(repetitions) is not int or repetitions < 100:
        raise ValueError("At least 100 bootstrap repetitions are required")
    if any(type(x) is not int or x not in (0, 1) for x in [*left.values(), *right.values()]):
        raise ValueError("Outcomes must be binary integers")
    aggregate = defaultdict(lambda: [0, 0])
    for iid in sorted(left):
        group = groups[iid]
        if not isinstance(group, str) or not group.strip():
            raise ValueError(f"Missing group: {iid}")
        aggregate[group][0] += left[iid] - right[iid]
        aggregate[group][1] += 1
    clusters = [aggregate[g] for g in sorted(aggregate)]
    estimate = (sum(left.values()) - sum(right.values())) / len(left)
    result = {"n": len(left), "clusters": len(clusters), "difference": estimate,
              "direction": "left_minus_right", "seed": seed, "repetitions": repetitions,
              "ci_method": "paired whole-group percentile bootstrap; micro-average per draw",
              "ci_low": None, "ci_high": None}
    if len(clusters) < 2:
        result["ci_status"] = "undefined_fewer_than_two_clusters"
        return result
    rng = random.Random(seed)
    draws = []
    for _ in range(repetitions):
        delta = count = 0
        for _ in clusters:
            d, n = clusters[rng.randrange(len(clusters))]
            delta += d
            count += n
        draws.append(delta / count)
    result.update(ci_low=percentile(draws, .025), ci_high=percentile(draws, .975), ci_status="defined")
    return result


def load_groups(path, items, *, allow_candidate=False):
    manifest = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    if manifest.get("schema_version") != 1:
        raise ValueError("Unsupported group manifest schema")
    frozen = manifest.get("status") == "frozen"
    if not frozen and not allow_candidate:
        raise ValueError("Groups are not frozen; --allow-candidate-groups is diagnostic only")
    rows = manifest.get("items")
    if not isinstance(rows, list):
        raise ValueError("Group manifest items must be an array")
    groups = {}
    for row in rows:
        iid, group = row.get("item_id"), row.get("group_id")
        if iid in groups or not isinstance(iid, str) or not isinstance(group, str) or not group.strip():
            raise ValueError("Duplicate or invalid item/group in group manifest")
        groups[iid] = group
    by_id = {item["id"]: item for item in items}
    if set(groups) != set(by_id):
        raise ValueError("Group manifest and current dataset IDs differ")
    # A content fingerprint permits later pure annotation changes.
    content = manifest.get("content_hashes")
    if frozen and not isinstance(content, dict):
        raise ValueError("Frozen groups require content_hashes")
    splits = defaultdict(set)
    for iid, group in groups.items():
        splits[group].add(by_id[iid]["split"])
    if frozen and any(len(s) != 1 for s in splits.values()):
        raise ValueError("Frozen source/duplicate group crosses dataset splits")
    return manifest, groups


def compare_files(paths, group_path, *, data_path=None, asset_root=None,
                  include_mock=False, allow_candidate=False, repetitions=10000, seed=20261014):
    if len(paths) < 2 or len({Path(p).resolve() for p in paths}) != len(paths):
        raise ValueError("Select at least two distinct run files")
    loaded, run_ids = [], set()
    for path in map(Path, paths):
        meta = json.loads(path.with_suffix(".meta.json").read_text(encoding="utf-8-sig"))
        items = load_items(data_path or meta["dataset_path"])
        records = load_jsonl(path)
        rows, _, _ = score_run(path.name, records, items, meta, asset_root=asset_root,
                               include_mock=include_mock)
        if meta["run_id"] in run_ids:
            raise ValueError("Duplicate run_id")
        run_ids.add(meta["run_id"])
        latest = validate_journal(meta, records)
        gold = {it["id"]: it["answer"] for it in items}
        outcome = {iid: int(latest[iid]["status"] == "ok" and latest[iid]["pred"] == gold[iid])
                   for iid in meta["expected_ids"]}
        loaded.append((meta, rows[0], outcome, items))
    reference = loaded[0][0]
    for meta, _, _, _ in loaded[1:]:
        for field in ("content_hashes", "input_hashes", "split_by_id"):
            # input hashes include model and generation; compare the common input protocol below instead.
            if field != "input_hashes" and meta[field] != reference[field]:
                raise ValueError(f"Runs differ in frozen {field}; no intersection-only comparison")
        for field in ("style", "mock", "protocol_version", "parser_version", "max_image_side", "vision",
                      "prompt", "image_encoding"):
            if meta["config"].get(field) != reference["config"].get(field):
                raise ValueError(f"Runs differ in common input protocol: {field}")
        if meta.get("implementation_hash") != reference.get("implementation_hash"):
            raise ValueError("Runs differ in implementation_hash")
    manifest, groups = load_groups(group_path, loaded[0][3], allow_candidate=allow_candidate)
    frozen = manifest.get("status") == "frozen"
    if frozen:
        if any(manifest["content_hashes"].get(iid) != h for iid, h in reference["content_hashes"].items()):
            raise ValueError("Frozen group content differs from run content")
    elif manifest.get("dataset_sha256"):
        dataset = data_path or reference["dataset_path"]
        if file_hash(dataset) != manifest["dataset_sha256"]:
            raise ValueError("Candidate group manifest dataset has changed; regenerate evidence")
    comparisons = []
    for left, right in itertools.combinations(loaded, 2):
        result = cluster_bootstrap(left[2], right[2], groups, repetitions=repetitions, seed=seed)
        result.update(left_run_id=left[0]["run_id"], right_run_id=right[0]["run_id"],
                      left_model=left[0]["config"]["provider"] + ":" + left[0]["config"]["model"],
                      right_model=right[0]["config"]["provider"] + ":" + right[0]["config"]["model"],
                      left_accuracy=left[1]["acc"], right_accuracy=right[1]["acc"])
        comparisons.append(result)
    return {"schema_version": 1, "mock": reference["config"]["mock"],
            "status": "frozen_groups" if frozen else "diagnostic_candidate_groups",
            "group_manifest_sha256": file_hash(group_path),
            "paired_content_hash": hash_json(reference["content_hashes"]),
            "comparisons": comparisons,
            "limitations": "Intervals describe this dataset's grouped sampling uncertainty, not training contamination; no significance claims or multiple-testing adjustment."}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--runs", nargs="+", required=True)
    ap.add_argument("--groups", required=True)
    ap.add_argument("--data")
    ap.add_argument("--asset-root")
    ap.add_argument("--out", required=True)
    ap.add_argument("--include-mock", action="store_true")
    ap.add_argument("--allow-candidate-groups", action="store_true")
    ap.add_argument("--repetitions", type=int, default=10000)
    ap.add_argument("--seed", type=int, default=20261014)
    args = ap.parse_args(argv)
    try:
        protected = {Path(args.groups).resolve()}
        for path in map(Path, args.runs):
            protected.update((path.resolve(), path.with_suffix(".meta.json").resolve()))
            meta = json.loads(path.with_suffix(".meta.json").read_text(encoding="utf-8-sig"))
            protected.add(Path(args.data or meta["dataset_path"]).resolve())
        if Path(args.out).resolve() in protected:
            raise ValueError("Output would overwrite an input")
        result = compare_files(args.runs, args.groups, data_path=args.data, asset_root=args.asset_root,
                               include_mock=args.include_mock, allow_candidate=args.allow_candidate_groups,
                               repetitions=args.repetitions, seed=args.seed)
        from run_eval import atomic_json
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        atomic_json(Path(args.out), result)
        print(f"{result['status']}; mock={result['mock']}; comparisons={len(result['comparisons'])} -> {args.out}")
        return 0
    except (ValueError, OSError, TypeError, KeyError) as exc:
        print(f"Refused comparison: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
