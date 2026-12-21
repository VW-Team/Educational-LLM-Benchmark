# -*- coding: utf-8 -*-
"""调用商用模型 API 对 dev/test 集进行推理，原始响应逐题追加落盘、支持断点续跑。

用法示例:
  # 先小样本冒烟测试（5 题）
  python scripts/run_eval.py --model qwen38-flash --split dev --limit 5

  # dev 集 1000 题
  python scripts/run_eval.py --model qwen38-flash --split dev

  # 正式 test 集 9996 题
  python scripts/run_eval.py --model qwen38-flash --split test
"""
import argparse
import json
import os
import random
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone

from openai import OpenAI
import httpx

from common import ROOT, append_jsonl, load_dotenv, load_json, load_jsonl, load_split

_lock = threading.Lock()


def now_iso():
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def call_one(client, model_cfg, prompt):
    kwargs = {
        "model": model_cfg["model_id"],
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": model_cfg.get("max_tokens", 1024),
    }
    temperature = model_cfg.get("temperature", 0)
    if temperature is not None:
        kwargs["temperature"] = temperature
    extra_body = model_cfg.get("extra_body") or {}
    if extra_body:
        kwargs["extra_body"] = extra_body
    rf = model_cfg.get("response_format")
    if rf:
        kwargs["response_format"] = rf

    t0 = time.time()
    resp = client.chat.completions.create(**kwargs)
    latency_ms = int((time.time() - t0) * 1000)
    choice = resp.choices[0] if resp.choices else None
    msg = choice.message if choice else None
    content = msg.content if msg is not None else None
    reasoning = getattr(msg, "reasoning_content", None) if msg is not None else None
    usage_obj = getattr(resp, "usage", None)
    usage = {}
    if usage_obj is not None:
        try:
            usage = usage_obj.model_dump()
        except Exception:
            usage = {k: getattr(usage_obj, k, None) for k in ("prompt_tokens", "completion_tokens", "total_tokens")}
    return {
        "content": content,
        "reasoning_chars": len(reasoning) if isinstance(reasoning, str) else 0,
        "reasoning_present": bool(reasoning),
        "usage": usage,
        "model_returned": getattr(resp, "model", None) or model_cfg["model_id"],
        "finish_reason": getattr(choice, "finish_reason", None) if choice else None,
        "latency_ms": latency_ms,
    }


def run_item(client, model_cfg, item, max_attempts):
    qid = item["id"]
    prompt = item["prompt"]
    last_err = None
    for attempt in range(1, max_attempts + 1):
        try:
            r = call_one(client, model_cfg, prompt)
            return {
                "id": qid,
                "ok": True,
                **r,
                "attempts": attempt,
                "error": None,
                "timestamp": now_iso(),
            }
        except Exception as e:
            last_err = e
            status = getattr(e, "status_code", None)
            # 鉴权/参数/模型不存在类错误不重试
            if status in (400, 401, 403, 404):
                break
            if attempt < max_attempts:
                time.sleep(min(30, (2 ** attempt) + random.random() * 1.5))
    return {
        "id": qid,
        "ok": False,
        "content": None,
        "reasoning_chars": 0,
        "reasoning_present": False,
        "usage": {},
        "model_returned": None,
        "finish_reason": None,
        "latency_ms": None,
        "attempts": max_attempts,
        "error": f"{type(last_err).__name__}: {last_err}" if last_err else "unknown",
        "timestamp": now_iso(),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=None, help="configs/models.json 中的 slug")
    ap.add_argument("--split", default="dev", choices=["dev", "test"])
    ap.add_argument("--config", default=os.path.join(ROOT, "configs", "models.json"))
    ap.add_argument("--runs-dir", default=os.path.join(ROOT, "runs"))
    ap.add_argument("--workers", type=int, default=None, help="并发数，默认用配置中的 workers")
    ap.add_argument("--limit", type=int, default=None, help="本次最多新处理多少题（冒烟测试用）")
    ap.add_argument("--max-attempts", type=int, default=None)
    ap.add_argument("--dry-run", action="store_true", help="只打印配置，不发请求")
    ap.add_argument("--list-models", action="store_true", help="列出配置中的模型")
    args = ap.parse_args()

    load_dotenv()
    cfg = load_json(args.config)
    if args.list_models:
        for m in cfg["models"]:
            print(f"{m['slug']:18s} {m.get('provider',''):12s} {m['model_id']:24s} tier={m.get('tier','')}")
        return

    if not args.model:
        raise SystemExit("请通过 --model 指定模型 slug（可用 --list-models 查看）")

    model_cfg = next((m for m in cfg["models"] if m["slug"] == args.model), None)
    if model_cfg is None:
        raise SystemExit(f"未在配置中找到模型 slug: {args.model}（可用 --list-models 查看）")

    if args.dry_run:
        safe = {k: v for k, v in model_cfg.items() if "key" not in k.lower()}
        print(json.dumps(safe, ensure_ascii=False, indent=2))
        return

    api_key_env = model_cfg.get("api_key_env")
    api_key = os.environ.get(api_key_env, "").strip() if api_key_env else ""
    if not api_key:
        raise SystemExit(
            f"环境变量 {api_key_env} 未设置。请先设置 API Key，例如在 Git Bash 中:\n"
            f"  export {api_key_env}=你的Key"
        )

    mt5_items, _, _ = load_split(args.split)
    raw_path = os.path.join(args.runs_dir, model_cfg["slug"], f"{args.split}.jsonl")
    existing = load_jsonl(raw_path)
    done_ok = {r["id"] for r in existing if r.get("ok")}

    todo = [it for it in mt5_items if it["id"] not in done_ok]
    if args.limit is not None:
        todo = todo[: args.limit]

    workers = args.workers or model_cfg.get("workers") or cfg.get("default_workers", 4)
    max_attempts = args.max_attempts or cfg.get("max_attempts", 3)

    print(f"模型: {model_cfg['slug']} ({model_cfg['model_id']}) | split={args.split}")
    print(f"应测 {len(mt5_items)} | 已完成 {len(done_ok)} | 本次待跑 {len(todo)} | 并发 {workers}")
    print(f"原始输出: {raw_path}")
    if not todo:
        print("没有需要新跑的题。")
        return

    # 部分平台（如 DeepSeek）返回 zstd 压缩响应，当前环境的 httpcore/zstandard 版本不兼容；
    # 固定只接受 gzip/deflate，避免解压报错。
    http_client = httpx.Client(
        headers={"Accept-Encoding": "gzip, deflate"},
        timeout=model_cfg.get("timeout", 120),
    )
    client = OpenAI(
        api_key=api_key,
        base_url=model_cfg["base_url"],
        timeout=model_cfg.get("timeout", 120),
        max_retries=0,
        http_client=http_client,
    )

    n_ok = 0
    n_fail = 0
    t_start = time.time()
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(run_item, client, model_cfg, it, max_attempts): it for it in todo}
        for i, fut in enumerate(as_completed(futs), 1):
            res = fut.result()
            with _lock:
                append_jsonl(raw_path, res)
            if res["ok"]:
                n_ok += 1
            else:
                n_fail += 1
            if i % 20 == 0 or i == len(todo):
                elapsed = time.time() - t_start
                rate = i / elapsed if elapsed > 0 else 0
                eta = (len(todo) - i) / rate if rate > 0 else 0
                print(f"[{model_cfg['slug']}] {i}/{len(todo)} ok={n_ok} fail={n_fail} "
                      f"{rate:.1f}题/秒 ETA {eta/60:.1f}分钟", flush=True)

    print(f"完成: 成功 {n_ok}，失败 {n_fail}。失败题可再次运行本命令自动重试。")


if __name__ == "__main__":
    main()
