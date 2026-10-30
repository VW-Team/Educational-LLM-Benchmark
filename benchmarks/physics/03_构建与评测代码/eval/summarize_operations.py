#!/usr/bin/env python
"""Validate run journals and export content-free operational metrics for slides.

Example: python -B eval/summarize_operations.py --run RUN.jsonl --out OPS.json
Missing records/API errors require --allow-incomplete; mocks require --include-mock.
Usage is summed ONLY from attempt_history, including failed attempts with usage.
Absent usage is unknown, never a claim of zero tokens or zero cost.
"""
import argparse
from collections import Counter
import json
import math
import os
from pathlib import Path
import sys
import tempfile

from eval_common import load_items, load_jsonl
from score_eval import BASE, score_run


TOKEN_PATHS = {
    "input_tokens": (("prompt_tokens",), ("input_tokens",)),
    "output_tokens": (("completion_tokens",), ("output_tokens",)),
    "cached_input_tokens": (("prompt_tokens_details", "cached_tokens"),
                            ("input_tokens_details", "cached_tokens"),
                            ("prompt_cache_hit_tokens",), ("cache_read_input_tokens",)),
    "uncached_input_tokens": (("prompt_cache_miss_tokens",),),
    "cache_write_input_tokens": (("cache_creation_input_tokens",),),
    "reasoning_tokens": (("completion_tokens_details", "reasoning_tokens"),
                         ("output_tokens_details", "reasoning_tokens"),
                         ("reasoning_tokens",)),
    "reported_total_tokens": (("total_tokens",),),
}


def _number(value, *, integer=False):
    return (type(value) in (int, float) and math.isfinite(value) and value >= 0
            and (not integer or type(value) is int))


def _usage_value(usage, paths):
    values = []
    for path in paths:
        value = usage
        for key in path:
            value = value.get(key) if isinstance(value, dict) else None
        if value is not None:
            if not _number(value, integer=True):
                raise ValueError("Usage token fields must be nonnegative integers")
            values.append(value)
    if len(set(values)) > 1:
        raise ValueError("Conflicting usage aliases; cannot safely aggregate")
    return values[0] if values else None


def _quantiles(values, unknown):
    """Linear interpolation between order statistics, including one-point samples."""
    values = sorted(values)
    def percentile(p):
        if not values:
            return None
        index = (len(values) - 1) * p
        lower = math.floor(index)
        upper = math.ceil(index)
        return round(values[lower] + (values[upper] - values[lower]) * (index - lower), 3)
    return {"unit": "ms", "n": len(values), "unknown": unknown,
            "p50": percentile(.5), "p90": percentile(.9),
            "method": "linear interpolation of sorted observations"}


def summarize_run(name, recs, items, meta, *, asset_root=None,
                  allow_incomplete=False, include_mock=False):
    # Mandatory correctness/content/journal validation, BEFORE operational aggregation.
    rows, _, _ = score_run(name, recs, items, meta, asset_root=asset_root,
                          allow_incomplete=allow_incomplete, include_mock=include_mock)
    score = rows[0]
    mock = score["mock"]
    events, record_latencies = [], []
    history_unknown = latency_unknown = internal_retries = 0
    latest_models = Counter()
    latest = {r["item_id"]: r for r in recs}
    for rec in latest.values():
        model = rec.get("returned_model")
        latest_models[model if isinstance(model, str) and model else "(unknown)"] += 1
    for rec in recs:
        latency = rec.get("latency_ms")
        if _number(latency):
            record_latencies.append(latency)
        else:
            latency_unknown += 1
        history = rec.get("attempt_history")
        if history is not None and not isinstance(history, list):
            raise ValueError("attempt_history must be a list")
        declared = rec.get("api_attempts")
        if declared is not None and not _number(declared, integer=True):
            raise ValueError("api_attempts must be a nonnegative integer")
        if history and declared is not None and declared != len(history):
            raise ValueError("api_attempts disagrees with attempt_history")
        if mock:
            if history or declared:
                raise ValueError("Mock run must not contain network attempts")
            continue
        if not history:
            history_unknown += 1
            continue
        internal_retries += len(history) - 1
        for index, event in enumerate(history, 1):
            if not isinstance(event, dict) or type(event.get("attempt")) is not int or event.get("attempt") != index:
                raise ValueError("Invalid network attempt sequence")
            if event.get("outcome") not in {"success", "error"}:
                raise ValueError("Unknown network attempt outcome")
            if event["outcome"] == "success" and index != len(history):
                raise ValueError("Network success cannot be followed by a retry")
            if index == len(history) and ((event["outcome"] == "error") != (rec["status"] == "api_error")):
                raise ValueError("Network outcome disagrees with journal status")
            # Explicit allowlist: never copy errors, bodies, answers, reasoning or IDs.
            events.append({"item_id": rec["item_id"], "journal_attempt": rec["attempt"],
                           "network_attempt": index, "outcome": event["outcome"],
                           "http_status": event.get("http_status") if type(event.get("http_status")) is int else None,
                           "error_type": event.get("error_type") if event.get("error_type") in
                               {"http_error", "network_error", "response_format"} else None,
                           "latency_ms": event.get("latency_ms") if _number(event.get("latency_ms")) else None,
                           "usage": event.get("usage")})
    metrics = {key: {"known_sum": 0, "known_attempts": 0, "unknown_attempts": 0}
               for key in TOKEN_PATHS}
    usage_unknown = 0
    for event in events:
        usage = event.pop("usage")
        usage = usage if isinstance(usage, dict) else {}
        observed = False
        for key, paths in TOKEN_PATHS.items():
            value = _usage_value(usage, paths)
            metric = metrics[key]
            if value is None:
                metric["unknown_attempts"] += 1
            else:
                observed = True
                metric["known_sum"] += value
                metric["known_attempts"] += 1
        if not observed:
            usage_unknown += 1
    for metric in metrics.values():
        if not metric["known_attempts"]:
            metric["known_sum"] = None
        metric["complete"] = not mock and not history_unknown and metric["unknown_attempts"] == 0 and bool(events)
    network_latency = [e["latency_ms"] for e in events if e["latency_ms"] is not None]
    outcomes = Counter(e["outcome"] for e in events)
    return {
        "run_id": score["run_id"], "provider": score["provider"], "model": score["model"],
        "style": score["style"], "mock": mock,
        "label": "OFFLINE MOCK — not model performance" if mock else score["score_status"],
        "score_status": score["score_status"],
        "score": {key: score[key] for key in ("n", "received", "responded", "parsed", "correct",
                    "unparseable", "refusal", "truncated", "api_error", "missing", "acc",
                    "acc_lower_bound", "ci_low", "ci_high")},
        "requests": {"journal_records": len(recs), "journal_resume_retries": len(recs) - len(latest),
                     "network_attempts_observed": len(events), "network_successes": outcomes["success"],
                     "network_failures": outcomes["error"], "internal_retries_observed": internal_retries,
                     "records_without_network_history": history_unknown,
                     "network_totals_complete": not history_unknown},
        "http_status_distribution": dict(sorted(Counter(str(e["http_status"]) if e["http_status"] is not None
                                                        else "(no_status)" for e in events).items())),
        "latency": {"journal_including_backoff": _quantiles(record_latencies, latency_unknown),
                    "network_attempt": _quantiles(network_latency, len(events) - len(network_latency)),
                    "mock_values_are_not_api_latency": mock},
        "usage": {"source": "attempt_history only; includes all journal retries",
                  "attempts_without_recognized_usage": usage_unknown, "tokens": metrics,
                  "note": "Token columns overlap. Reasoning and cached input are breakdowns, never added to output/input totals. Missing breakdowns remain unknown."},
        "cost": {"amount": None, "currency": None, "status": "not_calculated",
                 "reason": "No verified price table supplied; missing usage is not zero cost."},
        "returned_models_latest_records": dict(sorted(latest_models.items())),
        "network_attempt_metadata": events,
        "config_hash": score["config_hash"], "annotation_hash": score["annotation_hash"],
    }


def summarize_file(path, *, data_path=None, **kwargs):
    path = Path(path)
    meta = json.loads(path.with_suffix(".meta.json").read_text(encoding="utf-8"))
    data = Path(data_path or meta.get("dataset_path") or BASE / "data/physics_mcq.jsonl")
    return summarize_run(path.name, load_jsonl(path), load_items(data), meta, **kwargs)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", nargs="+", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--data")
    parser.add_argument("--asset-root")
    parser.add_argument("--allow-incomplete", action="store_true")
    parser.add_argument("--include-mock", action="store_true")
    args = parser.parse_args(argv)
    try:
        paths = [Path(p).resolve() for p in args.run]
        if len(paths) != len(set(paths)):
            raise ValueError("Duplicate run input")
        protected = set(paths) | {p.with_suffix(".meta.json") for p in paths}
        protected.add((BASE / "data/physics_mcq.jsonl").resolve())
        if args.data:
            protected.add(Path(args.data).resolve())
        for path in paths:
            meta = json.loads(path.with_suffix(".meta.json").read_text(encoding="utf-8"))
            if meta.get("dataset_path"):
                protected.add(Path(meta["dataset_path"]).resolve())
        output = Path(args.out).resolve()
        if output in protected:
            raise ValueError("Output must not overwrite a dataset, run or metadata")
        runs = [summarize_file(p, data_path=args.data, asset_root=args.asset_root,
                              allow_incomplete=args.allow_incomplete, include_mock=args.include_mock)
                for p in paths]
        if len({r["run_id"] for r in runs}) != len(runs):
            raise ValueError("Duplicate run_id")
        payload = {"schema_version": 1, "runs": runs}
        output.parent.mkdir(parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(dir=output.parent, prefix=output.name + ".", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                json.dump(payload, stream, ensure_ascii=False, indent=2, allow_nan=False)
                stream.write("\n")
            os.replace(temporary, output)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        print(f"Operations summary rejected: {exc}", file=sys.stderr)
        return 2
    print(f"Validated {len(runs)} run(s); saved {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
