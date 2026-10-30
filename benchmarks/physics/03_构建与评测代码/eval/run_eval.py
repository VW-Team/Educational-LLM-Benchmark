#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Auditable physics evaluation. Dry-run and mock never use the network."""
from __future__ import annotations

import argparse
import base64
import copy
import io
import json
import os
import platform
import re
import sys
import time
import uuid
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from PIL import Image, __version__ as PIL_VERSION
import requests

from api_client import call_api, effective_settings
from provider_config import default_providers_path, load_provider_config
from eval_common import (SCHEMA_VERSION, PROTOCOL_VERSION, PARSER_VERSION,
                         LABEL_FIELDS, file_hash, hash_json, image_paths,
                         item_content_hash, load_items, load_jsonl, parse_pred,
                         response_status, validate_journal)

BASE = Path(__file__).resolve().parent.parent
SYSTEM_ZERO = "你是一名初中物理做题助手。阅读题目后只输出最终选项字母（A/B/C/D），不要输出任何其他内容。"
SYSTEM_COT = "你是一名初中物理做题助手。请先简要推理，最后一行只输出「答案：X」（X 为 A/B/C/D 之一）。"
SUFFIX_ZERO = "\n请只回答一个字母：A/B/C/D"
SUFFIX_COT = "\n请推理后按格式作答。"


def utcnow():
    return datetime.now(timezone.utc).isoformat()


def implementation_hash():
    return hash_json({name: file_hash(Path(__file__).parent / name)
                      for name in ("run_eval.py", "eval_common.py", "api_client.py", "release_gate.py", "provider_config.py")})


def atomic_json(path, value):
    path = Path(path)
    tmp = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    try:
        with tmp.open("x", encoding="utf-8") as fh:
            json.dump(value, fh, ensure_ascii=False, indent=2, allow_nan=False)
            fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink()


@contextmanager
def run_lock(path):
    """OS lock releases on process death; retained .lock file is harmless."""
    lock = Path(str(path) + ".lock").open("a+b")
    acquired = False
    try:
        if lock.seek(0, 2) == 0:
            lock.write(b"0")
            lock.flush()
        lock.seek(0)
        if os.name == "nt":
            import msvcrt
            try:
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as exc:
                raise ValueError("Run is already in use by another process") from exc
        else:
            import fcntl
            try:
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as exc:
                raise ValueError("Run is already in use by another process") from exc
        acquired = True
        yield
    finally:
        if acquired:
            lock.seek(0)
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock.fileno(), fcntl.LOCK_UN)
        lock.close()


def fmt_question(item):
    opts = [f"{c}. {item.get(c, '').strip()}" for c in "ABCD" if item.get(c, "").strip()]
    return item["question"].strip() + "\n" + ("\n".join(opts) if opts else
                            "（A–D 四个选项见附图，图中已标注 A/B/C/D）")


def encode_image(path, max_side):
    with Image.open(path) as original:
        original.load()
        original_size = original.size
        im = original.convert("RGB")
        if max(im.size) > max_side:
            im.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        im.save(buf, format="JPEG", quality=80)
    encoded = buf.getvalue()
    return encoded, {"original_size": list(original_size), "sent_size": list(im.size),
                     "scale": min(im.width / original_size[0], im.height / original_size[1]),
                     "encoded_bytes": len(encoded)}


def img_data_url(path, max_side):
    encoded, _ = encode_image(path, max_side)
    return "data:image/jpeg;base64," + base64.b64encode(encoded).decode("ascii")


def build_messages(item, style, shots, vision, max_side, asset_root=BASE):
    if shots:
        raise ValueError("few-shot is not enabled in the validated evaluation protocol")
    if style not in ("zero", "cot"):
        raise ValueError(f"Unsupported style: {style}")
    paths = image_paths(item, asset_root)
    if item["figure_level"] != "none" and not paths:
        raise ValueError(f"{item['id']}: figure_level requires an image but no path exists")
    if not vision and (paths or item["figure_level"] != "none"):
        raise ValueError(f"{item['id']}: text-only model may only use figure_level=none with no image")
    text = fmt_question(item) + (SUFFIX_COT if style == "cot" else SUFFIX_ZERO)
    content = text
    if paths:
        content = [{"type": "text", "text": text}]
        content.extend({"type": "image_url", "image_url": {"url": img_data_url(path, max_side)}}
                       for _, _, path in paths)
    return ([{"role": "system", "content": SYSTEM_COT if style == "cot" else SYSTEM_ZERO},
             {"role": "user", "content": content}], bool(paths))


def mock_reply(item, model, style, seed=20261013):
    value = int(hash_json([item["id"], model, style, seed]), 16)
    others = [c for c in "ABCD" if c != item["answer"]]
    pred = item["answer"] if value % 100 < 70 else others[value % 3]
    return "离线测试。\n答案：" + pred if style == "cot" else pred


def model_config(pname, provider, model, cfg, style, mock):
    endpoint = urlsplit(provider["base_url"])
    if (endpoint.scheme not in ("http", "https") or not endpoint.netloc or
            endpoint.username or endpoint.password or endpoint.query or endpoint.fragment):
        raise ValueError("base_url must be HTTP(S) without credentials/query/fragment")
    return {"provider": pname, "base_url": provider["base_url"], "model": model["name"],
            "vision": model["vision"], "style": style, "mock": bool(mock),
            "evaluation_role": "multimodal_main" if model["vision"] else "text_subset_auxiliary",
            "generation": cfg["generation"], "max_image_side": cfg["max_image_side"],
            "transport": {k: cfg[k] for k in ("timeout_s", "retries", "concurrency")},
            "prompt": {"system": SYSTEM_COT if style == "cot" else SYSTEM_ZERO,
                       "suffix": SUFFIX_COT if style == "cot" else SUFFIX_ZERO},
            "parser_version": PARSER_VERSION, "protocol_version": PROTOCOL_VERSION,
            "image_encoding": {"format": "JPEG", "quality": 80, "pillow": PIL_VERSION}}


def credentials(provider):
    env_name = provider.get("api_key_env")
    value = os.environ.get(env_name, "") if env_name else ""
    return value or provider.get("api_key", "")


def select_models(pj, wanted, real):
    requested = [s.strip() for s in wanted.split(",") if s.strip()] if wanted else []
    if real and not requested:
        raise ValueError("Real evaluation requires explicit --models provider:model")
    if len(requested) != len(set(requested)):
        raise ValueError("Duplicate --models entries")
    found, picks = set(), []
    for pname, provider in pj.get("providers", {}).items():
        for model in provider.get("models", []):
            full = f"{pname}:{model['name']}"
            if full in found:
                raise ValueError(f"Duplicate configured model: {full}")
            found.add(full)
            if requested and full not in requested:
                continue
            if type(model.get("vision")) is not bool:
                raise ValueError(f"{full}: vision must be an explicit boolean")
            if real and not credentials(provider):
                raise ValueError(f"{full}: missing API key (set api_key_env or local config)")
            picks.append((pname, provider, model))
    if set(requested) - found:
        raise ValueError("Unknown --models: " + ", ".join(sorted(set(requested) - found)))
    if not picks:
        raise ValueError("No configured models")
    return picks


def prepare(items, pname, provider, model, cfg, style, mock, data_path, asset_root, providers_path):
    config = model_config(pname, provider, model, cfg, style, mock)
    messages, inputs, contents, image_used = {}, {}, {}, {}
    for it in items:
        iid = it["id"]
        contents[iid] = item_content_hash(it, asset_root)
        msgs, used = build_messages(it, style, [], model["vision"], cfg["max_image_side"], asset_root)
        messages[iid] = msgs
        inputs[iid] = hash_json({"model": model["name"], "messages": msgs, "stream": False, **cfg["generation"]})
        image_used[iid] = used
    meta = {"schema_version": SCHEMA_VERSION, "protocol_version": PROTOCOL_VERSION,
            "run_id": uuid.uuid4().hex, "created_at": utcnow(), "status": "prepared",
            "config": config, "config_hash": hash_json(config),
            "expected_ids": [it["id"] for it in items], "expected_n": len(items),
            "content_hashes": contents, "input_hashes": inputs,
            "split_by_id": {it["id"]: it["split"] for it in items},
            "image_used_by_id": image_used,
            "dataset_path": str(data_path), "asset_root": str(asset_root),
            "providers_path": str(providers_path), "implementation_hash": implementation_hash(),
            "environment": {"python": platform.python_version(), "pillow": PIL_VERSION,
                            "requests": requests.__version__},
            "initial_label_hash": hash_json([{k: it.get(k) for k in ("id", *LABEL_FIELDS)} for it in items])}
    validate_journal(meta, [])
    return {"meta": meta, "items": items, "messages": messages,
            "provider": provider, "model": model, "settings": cfg}


def brief_request(plan):
    meta, cfg = plan["meta"], plan["meta"]["config"]
    print(f"{cfg['provider']}:{cfg['model']} | n={len(meta['expected_ids'])} | style={cfg['style']} | mock={cfg['mock']}")
    print("generation=" + json.dumps(cfg["generation"], ensure_ascii=False, sort_keys=True))
    print("config_hash=" + meta["config_hash"])
    sample = list(dict.fromkeys([meta["expected_ids"][0]] +
                  [iid for iid in meta["expected_ids"] if meta["image_used_by_id"][iid]][:1]))
    for iid in sample:
        msgs = copy.deepcopy(plan["messages"][iid])
        for msg in msgs:
            if isinstance(msg["content"], list):
                for part in msg["content"]:
                    if part.get("type") == "image_url":
                        part["image_url"]["url"] = "<local JPEG redacted>"
        print(iid + " " + json.dumps(msgs, ensure_ascii=False))


def work(plan, item, attempt):
    meta, cfg, provider = plan["meta"], plan["settings"], plan["provider"]
    config, iid = meta["config"], item["id"]
    started = time.monotonic()
    if config["mock"]:
        res = {"ok": True, "content": mock_reply(item, config["model"], config["style"]),
               "reasoning_content": "", "finish": "stop", "usage": {},
               "returned_model": "mock:" + config["model"], "attempts": 0}
    else:
        res = call_api(config["provider"], provider["base_url"], credentials(provider),
                       config["model"], plan["messages"][iid], cfg, cfg["retries"])
    # A malformed successful HTTP response is a terminal model output. It must
    # never become an API failure eligible for a second attempt at answering.
    malformed = res.get("error_type") == "response_format"
    content = res.get("content", "")
    raw = content if res.get("ok") and isinstance(content, str) else ""
    status, pred = response_status(raw, res.get("finish"), config["style"],
                                   res.get("ok", False) or malformed, res.get("refusal"))
    rec = {"run_id": meta["run_id"], "item_id": iid, "attempt": attempt,
           "timestamp": utcnow(), "status": status, "pred": pred, "gold": item["answer"],
           "raw": raw, "reasoning_content": res.get("reasoning_content", ""),
           "finish": res.get("finish"), "usage": res.get("usage"),
           "latency_ms": round((time.monotonic() - started) * 1000),
           "image_used": meta["image_used_by_id"][iid], "mock": config["mock"],
           "content_hash": meta["content_hashes"][iid], "input_hash": meta["input_hashes"][iid],
           "config_hash": meta["config_hash"], "returned_model": res.get("returned_model"),
           "request_id": res.get("request_id"), "system_fingerprint": res.get("system_fingerprint"),
           "api_attempts": res.get("attempts", 0), "attempt_history": res.get("attempt_history", []),
           "errors": res.get("errors", []), "refusal": res.get("refusal"),
           "error_type": res.get("error_type"), "format_warnings": res.get("format_warnings", [])}
    if malformed:
        rec["response_json"] = res.get("response_json")
        rec["format_error"] = res.get("error")
    if status == "api_error":
        rec["error"] = res.get("error") or "API request failed"
    return rec


def execute(plan, out, meta, records, retry_errors=False):
    latest = validate_journal(meta, records)
    pending = [it for it in plan["items"] if it["id"] not in latest or
               (retry_errors and latest[it["id"]]["status"] == "api_error")]
    if not pending:
        failed = sum(r["status"] == "api_error" for r in latest.values())
        print(f"No pending items; saved={len(latest)}, api_error={failed} (use --retry-errors to retry API failures)")
        return 3 if failed else 0
    meta["status"] = "running"
    meta["updated_at"] = utcnow()
    atomic_json(out.with_suffix(".meta.json"), meta)
    pool = ThreadPoolExecutor(plan["settings"]["concurrency"])
    interrupted, fatal, halted, futures = False, None, False, {}
    start = time.monotonic()
    with out.open("ab") as fh:
        if out.stat().st_size:
            with out.open("rb") as check:
                check.seek(-1, 2)
                if check.read(1) != b"\n":
                    fh.write(b"\n")
                    fh.flush()
                    os.fsync(fh.fileno())
        def commit(rec):
            validate_journal(meta, records + [rec])
            fh.write((json.dumps(rec, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8"))
            fh.flush()
            os.fsync(fh.fileno())
            records.append(rec)
            latest[rec["item_id"]] = rec
        try:
            for it in pending:
                previous = latest.get(it["id"])
                attempt = previous["attempt"] + 1 if previous else 1
                futures[pool.submit(work, plan, it, attempt)] = it["id"]
            completed = 0
            for future in as_completed(futures):
                rec = future.result()
                commit(rec)
                completed += 1
                if completed % 25 == 0 or completed == len(pending):
                    print(f"{out.name}: {completed}/{len(pending)} newly saved", flush=True)
                if rec["status"] == "api_error" and any(
                        e.get("http_status") in (400, 401, 403, 404)
                        for e in rec["attempt_history"]):
                    halted = True
                    print("Permanent API error: stopping queued requests; inspect saved errors before resuming.", flush=True)
                    break
        except KeyboardInterrupt:
            interrupted = True
        except Exception as exc:
            fatal = exc
        finally:
            # Drain already sent calls on graceful interrupt to preserve billed responses.
            for future in futures:
                future.cancel()
            pool.shutdown(wait=True, cancel_futures=True)
            if interrupted or fatal or halted:
                for future, iid in futures.items():
                    if future.cancelled() or not future.done() or future.exception() is not None:
                        continue
                    rec = future.result()
                    if any(r["item_id"] == iid and r["attempt"] == rec["attempt"] for r in records):
                        continue
                    commit(rec)
    counts = Counter(r["status"] for r in latest.values())
    missing = len(meta["expected_ids"]) - len(latest)
    meta.update(updated_at=utcnow(), result_counts=dict(counts), missing=missing,
                last_session_elapsed_s=round(time.monotonic() - start, 3),
                status="interrupted" if interrupted else "failed" if fatal else
                       "incomplete" if missing or counts["api_error"] else "complete")
    atomic_json(out.with_suffix(".meta.json"), meta)
    print(f"Saved {out} | status={meta['status']} | counts={dict(counts)} | missing={missing}", flush=True)
    if fatal:
        raise fatal
    return 130 if interrupted else 3 if missing or counts["api_error"] else 0


def parser():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--providers", default=None)
    ap.add_argument("--data", default=None)
    ap.add_argument("--asset-root", default=None)
    ap.add_argument("--split", choices=["dev", "test", "recent", "all"], default=None)
    ap.add_argument("--styles", default=None, help="zero / cot, comma separated; few is disabled")
    ap.add_argument("--models", default=None)
    ap.add_argument("--ids", default=None)
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--figure-level", default=None)
    ap.add_argument("--concurrency", type=int, default=None)
    ap.add_argument("--out-dir", default=str(BASE / "eval" / "runs"))
    ap.add_argument("--tag", default="")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--mock", action="store_true", default=None)
    ap.add_argument("--resume", default=None, metavar="RUN.jsonl")
    ap.add_argument("--retry-errors", action="store_true")
    ap.add_argument("--release-manifest", default=None,
                    help="Verified release manifest required for real non-dev requests")
    return ap


def check_release(plan, manifest_path, all_items, asset_root):
    if plan["meta"]["config"]["mock"] or all(it["split"] == "dev" for it in plan["items"]):
        return None
    if not manifest_path:
        raise ValueError("Real non-dev requests require --release-manifest; dev is for interface validation only")
    is_course = False
    manifest_file = Path(manifest_path)
    if manifest_file.is_file():
        is_course = json.loads(manifest_file.read_text(encoding="utf-8-sig")).get("policy") == "course_final_answer_v1"
    if not is_course and {it["id"] for it in plan["items"]} != {it["id"] for it in all_items if it["split"] == "test"}:
        raise ValueError("Formal test must cover the entire frozen test set; use dev for interface checks")
    from release_gate import validate_release_manifest
    gate = validate_release_manifest(manifest_path, all_items, asset_root, plan["meta"]["config"])
    if is_course and {it["id"] for it in plan["items"]} != set(gate["expected_ids"]):
        raise ValueError("Course evaluation must cover the entire frozen scope for this model")
    return gate


def resume_run(a):
    out = Path(a.resume).resolve()
    if not out.is_file():
        raise ValueError("Resume journal does not exist")
    with run_lock(out):
        meta_path = out.with_suffix(".meta.json")
        if not meta_path.is_file():
            raise ValueError("Resume requires the original .meta.json manifest")
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        records = load_jsonl(out)
        validate_journal(meta, records)
        if meta.get("protocol_version") != PROTOCOL_VERSION or meta.get("implementation_hash") != implementation_hash():
            raise ValueError("Evaluation code/protocol changed; do not mix versions in one run")
        cfg_old = meta["config"]
        full = f"{cfg_old['provider']}:{cfg_old['model']}"
        if a.models is not None and a.models != full:
            raise ValueError("--models conflicts with resumed run")
        if a.styles is not None and a.styles != cfg_old["style"]:
            raise ValueError("--styles conflicts with resumed run")
        if a.mock is not None and a.mock != cfg_old["mock"]:
            raise ValueError("Cannot mix mock and real results")
        if any(x is not None for x in (a.ids, a.limit, a.figure_level)):
            raise ValueError("Resume uses the saved item list; omit --ids/--limit/--figure-level")
        if a.split and a.split != "all" and set(meta["split_by_id"].values()) != {a.split}:
            raise ValueError("--split conflicts with resumed run")
        data_path = Path(a.data or meta["dataset_path"]).resolve()
        asset_root = Path(a.asset_root or meta["asset_root"]).resolve()
        providers_path = Path(a.providers or meta["providers_path"]).resolve()
        all_items = load_items(data_path)
        by_id = {it["id"]: it for it in all_items}
        if set(meta["expected_ids"]) - by_id.keys():
            raise ValueError("Dataset is missing expected item IDs")
        items = [by_id[iid] for iid in meta["expected_ids"]]
        pj = load_provider_config(providers_path)
        pname, provider, model = select_models(pj, full, not cfg_old["mock"] and not a.dry_run)[0]
        cfg = effective_settings(pj["defaults"], provider, model)
        if a.concurrency is not None:
            if not 1 <= a.concurrency <= 128:
                raise ValueError("--concurrency must be between 1 and 128")
            cfg["concurrency"] = a.concurrency
        plan = prepare(items, pname, provider, model, cfg, cfg_old["style"], cfg_old["mock"],
                       data_path, asset_root, providers_path)
        for field in ("config_hash", "content_hashes", "input_hashes", "split_by_id", "image_used_by_id"):
            if plan["meta"][field] != meta[field]:
                raise ValueError(f"Resume refused: {field} changed (annotations alone may change)")
        plan["meta"] = meta
        if a.dry_run:
            brief_request(plan)
            return 0
        gate = check_release(plan, a.release_manifest or (meta.get("release_gate") or {}).get("path"),
                             all_items, asset_root)
        if gate != meta.get("release_gate"):
            raise ValueError("Release manifest changed; do not mix release versions in one run")
        return execute(plan, out, meta, records, a.retry_errors)


def start_runs(a):
    if a.retry_errors:
        raise ValueError("--retry-errors requires --resume")
    split = a.split or "dev"
    styles = (a.styles or "zero").split(",")
    if len(set(styles)) != len(styles) or any(s not in ("zero", "cot") for s in styles):
        raise ValueError("--styles must be zero and/or cot; few-shot is disabled")
    if a.limit is not None and a.limit < 0:
        raise ValueError("--limit must be nonnegative")
    data_path = Path(a.data or BASE / "data" / "physics_mcq.jsonl").resolve()
    asset_root = Path(a.asset_root).resolve() if a.asset_root else data_path.parent.parent
    providers_path = Path(a.providers or default_providers_path()).resolve()
    all_items = load_items(data_path)
    items = [it for it in all_items if split == "all" or it["split"] == split]
    if a.ids is not None:
        ids = [s.strip() for s in a.ids.split(",") if s.strip()]
        if not ids or len(set(ids)) != len(ids):
            raise ValueError("--ids must be nonempty and unique")
        missing = set(ids) - {it["id"] for it in items}
        if missing:
            raise ValueError("Unknown ID or ID outside selected split: " + ", ".join(sorted(missing)))
        items = [it for it in items if it["id"] in ids]
    if a.figure_level:
        levels = a.figure_level.split(",")
        if any(x not in ("none", "required", "auxiliary") for x in levels):
            raise ValueError("Invalid --figure-level")
        if a.ids and any(it["figure_level"] not in levels for it in items):
            raise ValueError("--ids conflicts with --figure-level")
        items = [it for it in items if it["figure_level"] in levels]
    pj = load_provider_config(providers_path)
    picks = select_models(pj, a.models, not a.mock and not a.dry_run)
    plans = []
    for pname, provider, model in picks:
        cfg = effective_settings(pj["defaults"], provider, model)
        if a.concurrency is not None:
            if not 1 <= a.concurrency <= 128:
                raise ValueError("--concurrency must be between 1 and 128")
            cfg["concurrency"] = a.concurrency
        selected = items
        if not model["vision"]:
            if a.ids and any(it["figure_level"] != "none" for it in items):
                raise ValueError("Explicit IDs include image items for a text-only model")
            selected = [it for it in items if it["figure_level"] == "none"]
        if a.limit:
            selected = selected[:a.limit]
        if not selected:
            raise ValueError(f"{pname}:{model['name']}: empty item selection")
        for style in styles:
            plans.append(prepare(selected, pname, provider, model, cfg, style, bool(a.mock),
                                 data_path, asset_root, providers_path))
    if a.dry_run:
        for plan in plans:
            brief_request(plan)
        return 0
    # Validate every plan before opening any run journal or issuing any request.
    for plan in plans:
        gate = check_release(plan, a.release_manifest, all_items, asset_root)
        if gate:
            plan["meta"]["release_gate"] = gate
    out_dir = Path(a.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    result = 0
    for plan in plans:
        meta = plan["meta"]
        config = meta["config"]
        name = f"{datetime.now().strftime('%Y%m%d_%H%M%S')}_{split}_{config['style']}_{config['provider']}__{config['model']}"
        if a.tag:
            name += "_" + a.tag
        name = re.sub(r"[^\w.-]+", "_", name)[:180] + "_" + meta["run_id"]
        if config["mock"]:
            name = "MOCK_" + name
        out = out_dir / (name + ".jsonl")
        with run_lock(out):
            with out.open("x", encoding="utf-8"):
                pass
            atomic_json(out.with_suffix(".meta.json"), meta)
            code = execute(plan, out, meta, [])
            if code == 130:
                return code
            result = max(result, code)
    return result


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    a = parser().parse_args(argv)
    try:
        return resume_run(a) if a.resume else start_runs(a)
    except (ValueError, OSError, KeyError, TypeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
