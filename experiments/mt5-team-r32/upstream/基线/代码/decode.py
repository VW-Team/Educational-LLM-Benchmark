from collections import defaultdict
from functools import lru_cache
import itertools
import json
import re

import torch
from torch.nn.utils.rnn import pad_sequence
from transformers import LogitsProcessor

from core import encode_prompt


def branch_for(q):
    return "fill" if q["question_type"] == "fill_blank" else "choice"


def prepare(questions, spm, train=False):
    rows = []
    for q in questions:
        x, length = encode_prompt(spm, q["prompt"])
        row = dict(id=q["id"], question_type=q["question_type"], x=x, original_tokens=length,
                   blank_count=q.get("blank_count", 0))
        if train:
            row["y"] = spm.encode(q["target"], add_eos=True)
        if not row["blank_count"]:
            options = q["prompt"].rsplit("选项：\n", 1)[1]
            row["keys"] = tuple(re.findall(r"^([A-Z])\. ", options, re.M))
        rows.append(row)
    return rows


def choice_grammar(spm, keys, multiple):
    table = defaultdict(set)
    sizes = range(2, len(keys)+1) if multiple else (1,)
    for n in sizes:
        for group in itertools.combinations(keys, n):
            text = json.dumps({"prediction": group}, separators=(",", ":"))
            seq = [0] + spm.encode(text, add_eos=True)
            for i in range(4, len(seq)):
                table[tuple(seq[:i])].add(seq[i])
    return {k: list(v) for k,v in table.items()}


class BlankGrammar(LogitsProcessor):
    """令空位结束符按位置输出数组分隔符或右括号，空内文本由模型生成。"""

    def __init__(self, n):
        self.n = n

    def __call__(self, ids, scores):
        sep, close = 437, 204646
        boundary = scores[:, [sep, close, 1]].amax(1)
        scores[:, :3] = -torch.inf
        scores[:, 250000:] = -torch.inf
        scores[:, [sep, close]] = -torch.inf
        last = ids[:, -1]
        empty = (last == sep) | (ids.shape[1] == 4)
        boundary[empty] = -torch.inf
        final = (ids == sep).sum(1) == self.n-1
        scores[final, close] = boundary[final]
        scores[~final, sep] = boundary[~final]
        scores[last == close, 1] = torch.inf
        return scores


@lru_cache
def quote_tokens(spm):
    # 词表含 4"," 等合并词元，按单个逗号词元计数会错过空位。
    quoted = {i: spm.id_to_piece(i) for i in range(250000) if '"' in spm.id_to_piece(i)}
    merged = {i: s for i,s in quoted.items() if '","' in s and s.count('"') == 2}
    return sorted(quoted.keys()-merged.keys()-{204646}), merged


class MultiBlankGrammar(LogitsProcessor):
    def __init__(self, n, spm):
        self.n = n
        self.forbidden, self.parts = quote_tokens(spm)
        self.leading = [i for i,s in self.parts.items() if s.startswith('","')]
        self.merged = list(self.parts)

    def __call__(self, ids, scores):
        last = ids[:, -1]
        end_score = scores[:, [1, 437, 204646]].amax(1)
        scores[:, :3] = -torch.inf
        scores[:, 250000:] = -torch.inf
        scores[:, self.forbidden] = -torch.inf
        scores[:, 204646] = -torch.inf
        scores[:, 437] = -torch.inf
        for i, seq in enumerate(ids[:, 4:].tolist()):
            final = sum(t in self.parts for t in seq) >= self.n - 1
            empty = not seq or self.parts.get(seq[-1], "").endswith('","')
            if final:
                scores[i, self.merged] = -torch.inf
            elif empty:
                scores[i, self.leading] = -torch.inf
            if not empty:
                scores[i, 204646 if final else 437] = end_score[i]
        scores[last == 204646, 1] = torch.inf
        return scores


@torch.inference_mode()
def predict(model, rows, spm, split, run_id, progress=False):
    model.eval()
    groups = defaultdict(list)
    for r in rows:
        groups[(r["question_type"], r.get("keys"), r["blank_count"], len(r["x"]) > 384)].append(r)
    prefix = [0] + spm.encode('{"prediction":["')
    output = {}
    for (kind, keys, blanks, long), group in groups.items():
        group.sort(key=lambda r: len(r["x"]))
        if blanks:
            grammar = BlankGrammar(1) if blanks == 1 else MultiBlankGrammar(blanks, spm)
            kwargs = dict(logits_processor=[grammar], max_new_tokens=40*blanks+4)
        else:
            allowed = choice_grammar(spm, keys, kind == "multiple_choice")
            kwargs = dict(prefix_allowed_tokens_fn=lambda _, seq: allowed.get(tuple(seq.tolist()), [1]),
                          max_new_tokens=2*len(keys)+2)
        bs = 16 if long or blanks else 32
        for pos in range(0, len(group), bs):
            batch = group[pos:pos+bs]
            x = pad_sequence([torch.tensor(r["x"]) for r in batch], batch_first=True).cuda()
            decoder = torch.tensor([prefix]*len(batch), device="cuda")
            with torch.autocast("cuda", dtype=torch.bfloat16):
                seqs = model.generate(input_ids=x, attention_mask=x.ne(0).long(), decoder_input_ids=decoder,
                                      do_sample=False, num_beams=1, use_cache=True, **kwargs)
            for r, seq in zip(batch, seqs.tolist()):
                ids = seq[1:seq.index(1)] if 1 in seq else seq[1:]
                output[r["id"]] = dict(id=r["id"], split=split, run_id=run_id, question_type=kind,
                                       branch=branch_for(r), raw=spm.decode(ids), original_tokens=r["original_tokens"],
                                       input_tokens=len(r["x"]), generated_tokens=len(ids)-len(prefix)+1,
                                       eos=1 in seq)
            if progress and (pos % (bs*20) == 0 or pos + bs >= len(group)):
                print(run_id, kind, len(output), "/", len(rows), flush=True)
    return [output[r["id"]] for r in rows]

