"""在 train/dev 监督标签上逐步检查约束解码的可达性。"""
from collections import Counter
import json

import torch
from core import LOG, load_inputs, save, tokenizer
from decode import BlankGrammar, MultiBlankGrammar, choice_grammar, prepare


def check_blank(spm, seq, count):
    grammar = MultiBlankGrammar(count, spm) if count > 1 else BlankGrammar(1)
    scores = torch.empty((1, 250112))
    for step in range(4, len(seq)):
        scores.zero_()
        scores[0, seq[step]] = 10
        grammar(torch.tensor([seq[:step]]), scores)
        assert scores.argmax().item() == seq[step], (seq, step)


def main():
    torch.set_num_threads(2)
    spm = tokenizer()
    grammars = {}
    checked = {}
    for split in ["train", "dev"]:
        rows = prepare(load_inputs(split), spm, train=True)
        stats = Counter()
        for row in rows:
            seq = [0] + row["y"]
            assert seq[:4] == [0,5043,91429,3673]
            if row["blank_count"]:
                check_blank(spm, seq, row["blank_count"])
            else:
                key = row["keys"], row["question_type"] == "multiple_choice"
                if key not in grammars:
                    grammars[key] = choice_grammar(spm, *key)
                table = grammars[key]
                for j in range(4, len(seq)):
                    assert seq[j] in table[tuple(seq[:j])]
            stats[row["question_type"]] += 1
        checked[split] = dict(stats)
    examples = [["100.0", "2"], ["4","3或4"], ["x²", "4", "a+b"], [str(i) for i in range(1, 21)]]
    for values in examples:
        text = json.dumps({"prediction":values}, separators=(",",":"), ensure_ascii=False)
        check_blank(spm, [0]+spm.encode(text, add_eos=True), len(values))
    save(LOG/"格式可达性检查.json", dict(labels_checked=checked, multi_blank_arrays=examples, passed=True))
    print(checked, "and multi-blank arrays passed")


if __name__ == "__main__":
    main()
