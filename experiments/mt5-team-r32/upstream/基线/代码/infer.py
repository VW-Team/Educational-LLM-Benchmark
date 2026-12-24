"""先重载验证，再按已冻结的配置跑完整盲测。该程序没有评分键入口。"""
import argparse
from collections import Counter
from datetime import datetime
import json
from pathlib import Path
import time

import torch

from core import CFG, DATA, EVAL, LOG, ROOT, SEED, WEIGHTS, load_inputs, load_model, read, save, save_rows, sha, tokenizer
from decode import branch_for, predict, prepare


def snapshot(run, split):
    versions = {}
    for branch in ("choice", "fill"):
        result = read(LOG/f"{branch}.json")
        versions[branch] = dict(epoch=result["selected_epoch"], sha256=result["sha256"],
                                dev_run=result["selected_run"])
    sources = ["core.py", "pretrain.py", "finetune.py", "decode.py", "infer.py", "score.py"]
    config = dict(frozen_at=datetime.now().isoformat(timespec="seconds"), seed=SEED,
                  base="google/mt5-small", revision=(CFG/"revision.txt").read_text().strip(),
                  pretrain_sha256=read(LOG/"pretrain.json")["sha256"], branches=versions,
                  routing={"single_choice":"choice","multiple_choice":"choice","fill_blank":"fill"},
                  scoring="mt5-text-v1", math_equivalence="reference alternatives only, pending class rules",
                  prompt="course original", tokenizer="SentencePiece identity, preserve whitespace",
                  tokenizer_sha256=sha(CFG/"spiece.model"), precision="BF16 autocast",
                  input_limit=1024, long_input="retain both ends of stem and each option at UTF-8 character boundaries",
                  decode="greedy-json-v1", num_beams=1, do_sample=False,
                  choice_format="one legal key or sorted unique subset of two or more for multiple_choice",
                  fill_format="array boundary conditioned on blank_count", fill_max_new_tokens="40 * blank_count + 4",
                  choice_max_new_tokens="2 * option_count + 2", prefix='{"prediction":["',
                  batch="32 short choice, 16 long or fill, grouped and length sorted",
                  code_sha256={n:sha(ROOT/"代码"/n) for n in sources}, data_sha256=sha(DATA/f"{split}.json"))
    return dict(model_id="mt5-small-k12", model_version="dapt1-dual-v1", run_id=run, split=split, config=config)


def run(split, name):
    torch.manual_seed(SEED)
    torch.set_num_threads(4)
    spm = tokenizer()
    questions = load_inputs(split)
    if split == "test" and any(q.keys() - {"prompt","id","question_type","blank_count"} for q in questions):
        raise ValueError("盲测文件含多余字段")
    directory = EVAL / name
    directory.mkdir(parents=True)
    config = snapshot(name, split)
    save(directory/"config.json", config)
    seal = dict(config_sha256=sha(directory/"config.json"), generated={}, split=split, run_id=name)
    rows = {}
    for branch, version in config["config"]["branches"].items():
        checkpoint = WEIGHTS / f"{branch}.pt"
        assert sha(checkpoint) == version["sha256"]
        model = load_model(checkpoint)
        inputs = prepare([q for q in questions if branch_for(q) == branch], spm)
        torch.cuda.reset_peak_memory_stats()
        t0 = time.perf_counter()
        generated = predict(model, inputs, spm, split, name, progress=True)
        stats = dict(seconds=time.perf_counter()-t0, count=len(generated),
                     clipped=sum(r["input_tokens"] < r["original_tokens"] for r in generated),
                     missing_eos=sum(not r["eos"] for r in generated),
                     peak_allocated_MiB=torch.cuda.max_memory_allocated()/2**20)
        if split == "dev":
            file = LOG/"dev"/(version["dev_run"]+".raw.jsonl")
            prev = {obj["id"]:obj["raw"] for obj in map(json.loads, file.read_bytes().splitlines())}
            stats["matches_selected_dev"] = sum(r["raw"] == prev[r["id"]] for r in generated)
            assert stats["matches_selected_dev"] == len(inputs)
        seal["generated"][branch] = stats
        rows.update({r["id"]:r for r in generated})
        del model
        torch.cuda.empty_cache()
    ordered = [rows[q["id"]] for q in questions]
    save_rows(directory/"raw.jsonl", ordered)
    seal.update(raw_sha256=sha(directory/"raw.jsonl"), unique_ids=len(rows),
                by_type=dict(Counter(q["question_type"] for q in ordered)),
                sealed_at=datetime.now().isoformat(timespec="seconds"))
    save(directory/"seal.json", seal)
    print(name, seal, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("split", choices=["dev","test"])
    parser.add_argument("run_id")
    args = parser.parse_args()
    run(args.split, args.run_id)

