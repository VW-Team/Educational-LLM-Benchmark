import argparse
from datetime import datetime
import time

import torch

from core import (DATA, LOG, SEED, WEIGHTS, fit_epoch, load_inputs, load_model, optimizer_for,
                  read, save, save_rows, sha, tokenizer)
from decode import branch_for, predict, prepare
from score import compare_runs, score_records


def rank(branch, summary):
    sub = summary["by_type"]
    if branch == "choice":
        scores = [sub[k]["accuracy"] for k in ("single_choice", "multiple_choice")]
        return summary["valid"], sum(scores)/2 if None not in scores else -1
    return summary["valid"], sub["fill_blank"]["accuracy"] or 0, sub["fill_blank"]["bleu1"] or 0


def fine_tune(branch):
    start = datetime.now().isoformat(timespec="seconds")
    torch.manual_seed(SEED)
    spm = tokenizer()
    source = WEIGHTS / "pretrain.pt"
    digest = sha(source)
    assert digest == read(LOG/"pretrain.json")["sha256"]
    model = load_model(source)
    optimizer = optimizer_for(model, 3e-4)
    train = [r for r in load_inputs("train") if branch_for(r) == branch]
    dev = [r for r in load_inputs("dev") if branch_for(r) == branch]
    dev_keys = read(DATA/"评分键/dev.json")
    train_rows = prepare(train, spm, train=True)
    dev_rows = prepare(dev, spm)
    n_epochs = 3 if branch == "choice" else 8
    history = dict(branch=branch, start=start, source_sha256=digest, seed=SEED, lr=3e-4,
                   optimizer="Adafactor", batch=16, epochs=[], train_count=len(train), dev_count=len(dev),
                   clipped_train=sum(r["original_tokens"] > len(r["x"]) for r in train_rows))
    if branch == "choice":
        sample = [next(r for r in train_rows if len(r["keys"]) == 5),
                  next(r for r in train_rows if r["question_type"] == "multiple_choice"),
                  max(train_rows, key=lambda r: len(r["x"]))]
    else:
        sample = [train_rows[0]] + [r for r in train_rows if r["blank_count"] == 2]
    smoke = predict(model, sample, spm, "train", f"smoke-{branch}")
    save_rows(LOG/f"smoke-{branch}.jsonl", smoke)
    best = None
    records = {}
    dest = WEIGHTS / f"{branch}.pt"
    with (LOG/f"{branch}.steps.jsonl").open("w", encoding="utf-8") as f:
        for epoch in range(1, n_epochs+1):
            info = fit_epoch(model, optimizer, train_rows, branch, epoch, f)
            run_id = f"dev-{branch}-e{epoch:02}"
            t0 = time.perf_counter()
            answer = predict(model, dev_rows, spm, "dev", run_id)
            info["generation_seconds"] = time.perf_counter() - t0
            save_rows(LOG/"dev"/f"{run_id}.raw.jsonl", answer)
            summary, preds = score_records(dev, dev_keys, answer)
            records[run_id] = preds
            current = rank(branch, summary)
            print(run_id, "valid and dev metrics", current, flush=True)
            info.update(dev_summary=summary, selection=current, run_id=run_id)
            history["epochs"].append(info)
            if best is None or current > best:
                best = current
                torch.save(model.state_dict(), dest)
                history["selected_epoch"] = epoch
                history["selected_run"] = run_id
            save(LOG/"dev"/f"Predictions_mt5-small_{run_id}.json",
                 dict(model_id="mt5-small-"+branch, model_version="pretrain-01", run_id=run_id,
                      split="dev", config=dict(branch=branch, epoch=epoch, seed=SEED, lr=3e-4,
                                               prompt="course-original", decoding="greedy-json-v1"),
                      summary=summary, predictions=preds))
            save(LOG/f"{branch}.json", history)
    history["common_valid_comparison"] = compare_runs(dev, records)
    history["sha256"] = sha(dest)
    history["finish"] = datetime.now().isoformat(timespec="seconds")
    save(LOG/f"{branch}.json", history)
    print("saved", dest, history["selected_run"], history["sha256"], flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("branch", choices=["choice", "fill", "both"], default="both", nargs="?")
    args = parser.parse_args()
    branches = ["choice", "fill"] if args.branch == "both" else [args.branch]
    for name in branches:
        if (WEIGHTS/f"{name}.pt").exists() or (LOG/f"{name}.json").exists() or (LOG/f"{name}.steps.jsonl").exists():
            raise FileExistsError(f"{name} 权重或记录已存在，请在新实验目录微调。")
    torch.set_num_threads(4)
    for name in branches:
        fine_tune(name)
        torch.cuda.empty_cache()

