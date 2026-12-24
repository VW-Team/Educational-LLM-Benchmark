import hashlib
import json
import os
from pathlib import Path
import random
import re
import time

import sentencepiece as sp
from sentencepiece import sentencepiece_model_pb2
import torch
from torch.nn.utils.rnn import pad_sequence
from transformers import Adafactor, MT5Config, MT5ForConditionalGeneration


ROOT = Path(__file__).resolve().parents[1]
DATA = Path(os.getenv("EDU_DATA", ROOT.parent / "mT5微调数据"))
WEIGHTS = Path(os.getenv("EDU_WEIGHTS", ROOT.parent / "权重"))
CFG = ROOT / "配置" / "mt5-small"
LOG = ROOT / "训练记录"
EVAL = ROOT / "评测"
SEED = 42
LIMIT = 1024


def sha(path):
    with path.open("rb") as file:
        h = hashlib.sha256()
        for chunk in iter(lambda: file.read(8 * 1024 * 1024), b""):
            h.update(chunk)
        return h.hexdigest()  # Python 3.10 compatibility; identical digest


def read(path):
    return json.loads(path.read_bytes())


def save(path, record):
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_text(json.dumps(record, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")


def save_rows(path, rows):
    path.parent.mkdir(exist_ok=True, parents=True)
    with path.open("w", encoding="utf-8") as f:
        for row in rows:
            print(json.dumps(row, ensure_ascii=False, allow_nan=False), file=f)


def load_inputs(split):
    src = DATA / f"{split}.json"
    expected = read(ROOT / "配置/数据与分词核查.json")["数据"][split]
    if sha(src) != expected["SHA256"]:
        raise ValueError(f"{split} 输入指纹不符")
    return read(src)


def tokenizer():
    model = sentencepiece_model_pb2.ModelProto.FromString((CFG / "spiece.model").read_bytes())
    # 不让分词器把数学指数等字符折叠成普通数字。
    model.normalizer_spec.name = "identity"
    model.normalizer_spec.ClearField("precompiled_charsmap")
    model.normalizer_spec.remove_extra_whitespaces = False
    return sp.SentencePieceProcessor(model_proto=model.SerializeToString())


def load_model(path):
    cfg = MT5Config.from_json_file(str(CFG / "config.json"))
    model = MT5ForConditionalGeneration(cfg)
    # 官方权重的输入嵌入与输出投影各有独立张量。本机 5.5.0 初始化时强制绑定。
    model.lm_head = torch.nn.Linear(cfg.d_model, cfg.vocab_size, bias=False)
    model.config.tie_word_embeddings = False
    state = torch.load(path, map_location="cpu", weights_only=True)
    model.load_state_dict(state, strict=True)
    assert model.num_parameters() == 300176768
    assert model.shared.weight.data_ptr() != model.lm_head.weight.data_ptr()
    assert torch.equal(model.lm_head.weight, state["lm_head.weight"])
    return model.cuda()


def crop(spm, ids, n):
    if len(ids) <= n:
        return ids
    left = n // 2
    right = len(ids) - (n - left)
    # mT5 的 UTF-8 续字节在词表中连续。两个切点都退到完整字符边界。
    first, last = spm.piece_to_id("<0x80>"), spm.piece_to_id("<0xBF>")
    while left and first <= ids[left] <= last:
        left -= 1
    while right < len(ids) and first <= ids[right] <= last:
        right += 1
    return ids[:left] + ids[right:]


def encode_prompt(spm, text, pretrain=False):
    if pretrain:
        text = text.split("题目：\n", 1)[1].rsplit("输出 JSON：", 1)[0].strip()
    ids = spm.encode(text)
    limit = LIMIT if pretrain else LIMIT - 1
    size = len(ids)
    if size > limit:
        stem, marker, choices = text.rpartition("选项：\n")
        if marker:
            parts = re.split(r"(?m)(?=^[A-Z]\. )", choices)
            chunks = [spm.encode(s) for s in parts if s.strip()]
            body = spm.encode(stem)
            header = spm.encode(marker)
            room = limit - len(header)
            each = (room - min(320, len(body))) // len(chunks)
            options = [tok for part in chunks for tok in crop(spm, part, each)]
            ids = crop(spm, body, room - len(options)) + header + options
        else:
            ids = crop(spm, ids, limit)
    if not pretrain:
        ids.append(1)
    return ids, size + int(not pretrain)


def batch_tensors(batch):
    x = pad_sequence([torch.tensor(r["x"]) for r in batch], batch_first=True).cuda()
    y = pad_sequence([torch.tensor(r["y"]) for r in batch], batch_first=True, padding_value=-100).cuda()
    return x, x.ne(0).long(), y


def chunks_of_step(batch, pretrain):
    length = max(len(r["x"]) for r in batch)
    if pretrain:
        count = 8 if length <= 192 else 4 if length <= 384 else 2 if length <= 640 else 1
    else:
        count = 16 if length <= 384 else 4 if length <= 768 else 2
    for i in range(0, len(batch), count):
        yield batch[i:i + count]


def optimizer_for(model, lr):
    return Adafactor(model.parameters(), lr=lr, scale_parameter=False, relative_step=False, warmup_init=False)


def fit_epoch(model, optimizer, data, stage, epoch, stream):
    model.train()
    rng = random.Random(SEED + epoch)
    rows = sorted(data, key=lambda r: len(r["x"]) + rng.random() * 8)
    steps = [rows[i:i+16] for i in range(0, len(rows), 16)]
    rng.shuffle(steps)
    pretrain = stage == "pretrain"
    torch.cuda.reset_peak_memory_stats()
    losses, tokens = [], []
    start = time.perf_counter()
    for step, batch in enumerate(steps, 1):
        optimizer.zero_grad(set_to_none=True)
        count = sum(len(r["y"]) for r in batch)
        loss = torch.zeros((), device="cuda")
        for chunk in chunks_of_step(batch, pretrain):
            x, mask, y = batch_tensors(chunk)
            weight = sum(len(r["y"]) for r in chunk) / count
            with torch.autocast("cuda", dtype=torch.bfloat16):
                l = model(input_ids=x, attention_mask=mask, labels=y, use_cache=False).loss * weight
            l.backward()
            loss += l.detach()
        optimizer.step()
        value = loss.item()
        losses.append(value)
        tokens.append(count)
        seconds = time.perf_counter() - start
        stream.write(json.dumps(dict(stage=stage, epoch=epoch, step=step, n=len(batch),
                                     tokens=count, loss=value, seconds=seconds), allow_nan=False) + "\n")
        if step % 25 == 0 or step == len(steps) or step == 1:
            stream.flush()
            print(stage, epoch, step, "/", len(steps), "loss", round(sum(losses[-25:])/len(losses[-25:]),4),
                  "elapsed", round(seconds,1), flush=True)
    optimizer.zero_grad(set_to_none=True)
    return dict(epoch=epoch, steps=len(steps), n=len(data), target_tokens=sum(tokens),
                train_loss=sum(l*n for l,n in zip(losses, tokens))/sum(tokens),
                first_25_mean=sum(losses[:25])/len(losses[:25]), last_25_mean=sum(losses[-25:])/len(losses[-25:]),
                seconds=seconds, peak_allocated_MiB=torch.cuda.max_memory_allocated()/2**20)

