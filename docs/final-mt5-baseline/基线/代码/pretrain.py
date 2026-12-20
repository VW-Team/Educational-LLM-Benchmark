from datetime import datetime
import json
import random
import sys

import torch
import transformers
from core import (CFG, LOG, ROOT, SEED, WEIGHTS, batch_tensors, chunks_of_step, encode_prompt,
                  fit_epoch, load_inputs, load_model, optimizer_for, read, save, sha, tokenizer)


def partition(n, k, rng):
    cut = [0] + sorted(rng.sample(range(1, n), k-1)) + [n]
    return [b - a for a, b in zip(cut, cut[1:])]


def corrupt(tokens, rng, sentinels):
    n = max(1, round(len(tokens) * 0.15))
    k = max(1, round(n / 3))
    normal = partition(len(tokens)-n, k, rng)
    masked = partition(n, k, rng)
    x, y, recovered = [], [], []
    pos = 0
    for i, (a, b) in enumerate(zip(normal, masked)):
        x.extend(tokens[pos:pos+a])
        x.append(sentinels[i])
        y.append(sentinels[i])
        y.extend(tokens[pos+a:pos+a+b])
        pos += a+b
    y.append(sentinels[k])
    cursor = 0
    for token in x:
        if token == y[cursor]:
            cursor += 1
            while y[cursor] < 250000:
                recovered.append(y[cursor])
                cursor += 1
        else:
            recovered.append(token)
    assert recovered == tokens
    return x + [1], y + [1], n, k


def make_data(split, spm, seed):
    rng = random.Random(seed)
    markers = [spm.encode(f"<extra_id_{i}>")[0] for i in range(100)]
    rows = []
    for q in load_inputs(split):
        tokens, length = encode_prompt(spm, q["prompt"], pretrain=True)
        x, y, n, k = corrupt(tokens, rng, markers)
        rows.append(dict(id=q["id"], x=x, y=y, source=len(tokens), masked=n, spans=k, clipped=length>len(tokens)))
    total = sum(r["source"] for r in rows)
    masked = sum(r["masked"] for r in rows)
    stat = dict(samples=len(rows), source_tokens=total, masked=masked, noise_ratio=masked/total,
                mean_span=masked/sum(r["spans"] for r in rows), clipped=sum(r["clipped"] for r in rows),
                roundtrip_checked=len(rows), seed=seed)
    return rows, stat


@torch.inference_mode()
def validation(model, rows):
    model.eval()
    total, count = 0., 0
    ordered = sorted(rows, key=lambda r: len(r["x"]))
    with torch.autocast("cuda", dtype=torch.bfloat16):
        for i in range(0, len(rows), 16):
            for batch in chunks_of_step(ordered[i:i+16], True):
                x, mask, y = batch_tensors(batch)
                loss = model(input_ids=x, attention_mask=mask, labels=y, use_cache=False).loss.item()
                n = sum(len(r["y"]) for r in batch)
                total += loss * n
                count += n
    return total/count


def main():
    dest = WEIGHTS / "pretrain.pt"
    if dest.exists() or (LOG/"pretrain.json").exists() or (LOG/"pretrain.steps.jsonl").exists():
        raise FileExistsError("二次预训练权重或记录已存在，请在新实验目录重训。")
    torch.manual_seed(SEED)
    torch.set_num_threads(4)
    spm = tokenizer()
    train, tr = make_data("train", spm, SEED)
    dev, dv = make_data("dev", spm, SEED+1)
    print("masking", tr, dv, flush=True)
    start = datetime.now().isoformat(timespec="seconds")
    source = WEIGHTS / "base/pytorch_model.bin"
    digest = sha(source)
    assert digest == read(ROOT / "配置/权重来源.json")["lfs"]["sha256"]
    model = load_model(source)
    info = dict(start=start, model="google/mt5-small", revision=(CFG/"revision.txt").read_text().strip(),
                source_sha256=digest, parameters=model.num_parameters(), independent_lm_head=True,
                strict_state_load=True, device=torch.cuda.get_device_name(), torch=torch.__version__,
                python=sys.version, transformers=transformers.__version__, lr=1e-4, batch=16,
                precision="FP32 parameters, BF16 autocast", optimizer="Adafactor",
                train=tr, dev=dv, example={k:train[0][k] for k in ("id","x","y")})
    info["dev_loss_before"] = validation(model, dev)
    print("before", info["dev_loss_before"], flush=True)
    save(LOG/"pretrain.json", info)
    with (LOG/"pretrain.steps.jsonl").open("w",encoding="utf-8") as log:
        info["epoch"] = fit_epoch(model, optimizer_for(model, 1e-4), train, "pretrain", 1, log)
    info["dev_loss_after"] = validation(model, dev)
    torch.save(model.state_dict(), dest)
    info["sha256"] = sha(dest)
    info["finish"] = datetime.now().isoformat(timespec="seconds")
    save(LOG/"pretrain.json", info)
    print("saved", dest, info["sha256"], "dev_loss_after", info["dev_loss_after"], flush=True)


if __name__ == "__main__":
    main()
