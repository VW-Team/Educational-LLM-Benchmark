"""在开发集用普通前向传播复查单选题的生成结果。"""
from collections import Counter
import json

import torch
from torch.nn.utils.rnn import pad_sequence

from core import LOG, WEIGHTS, load_inputs, load_model, save, tokenizer
from decode import prepare


@torch.inference_mode()
def main():
    torch.set_num_threads(4)
    spm = tokenizer()
    model = load_model(WEIGHTS/"choice.pt").eval()
    metadata = json.loads((LOG/"choice.json").read_bytes())
    chosen = metadata["selected_run"]
    rows = prepare([q for q in load_inputs("dev") if q["question_type"] == "single_choice"], spm)
    options = tuple("ABCD")
    assert all(r["keys"] == options for r in rows)
    output = {}
    for epoch in metadata["epochs"]:
        name = epoch["run_id"]
        raw = (LOG/"dev"/(name+".raw.jsonl")).read_bytes().splitlines()
        output[name] = {r["id"]: json.loads(r["raw"])["prediction"][0] for r in map(json.loads,raw)
                        if r["question_type"] == "single_choice"}
    # 用分词器从四种完整标签中定位选项词元，直接比较首次答案位置的四个分值。
    labels = [spm.encode(json.dumps({"prediction":[c]}, separators=(",",":"))) for c in options]
    candidates = [s[3] for s in labels]
    prefix = [0]+labels[0][:3]
    by_id = {}
    unrestricted = Counter()
    with torch.autocast("cuda",dtype=torch.bfloat16):
        for long, bs in [(False,32),(True,16)]:
            group = sorted([r for r in rows if (len(r["x"]) > 384) == long],key=lambda x:len(x["x"]))
            for i in range(0,len(group),bs):
                batch = group[i:i+bs]
                x = pad_sequence([torch.tensor(r["x"]) for r in batch],batch_first=True).cuda()
                scores = model(input_ids=x, attention_mask=x.ne(0).long(),
                               decoder_input_ids=torch.tensor([prefix]*len(batch),device="cuda"),
                               use_cache=False).logits[:, -1, :].float()
                unrestricted.update(scores.argmax(1).tolist())
                for r, value in zip(batch, scores[:,candidates].tolist()):
                    by_id[r["id"]] = value
    logits = torch.tensor([by_id[r["id"]] for r in rows])
    # 同分时 generate 在原词表中取最小 ID，按 A/B/C/D 重排会改变同分结果。
    original_order = sorted(range(4), key=candidates.__getitem__)
    direct = [options[original_order[i]] for i in logits[:,original_order].argmax(dim=1).tolist()]
    maxima = logits == logits.amax(dim=1, keepdim=True)
    probs = logits.softmax(1)
    printout = dict(scope="dev single_choice", n=len(rows),selected=chosen,
                    generated={k:dict(Counter(v.values())) for k,v in output.items()},
                    token_ids=candidates, direct_argmax=dict(Counter(direct)), tie_rule="first token ID",
                    top_ties=(maxima.sum(dim=1)>1).sum().item(),
                    ties_by_set=dict(Counter("".join(c for c,ok in zip(options,t) if ok) for t in maxima.tolist() if sum(t)>1)),
                    same_as_generated=sum(v==output[chosen][r["id"]] for v,r in zip(direct,rows)),
                    top_unconstrained={spm.id_to_piece(k):v for k,v in unrestricted.items()},
                    distinct_logit_vectors=logits.unique(dim=0).shape[0],
                    mean_abcd_probability=probs.mean(0).tolist(),
                    std_abcd_probability=probs.std(0).tolist())
    save(LOG/"单选解码复核.json", printout)
    print(printout)


if __name__ == "__main__":
    main()
