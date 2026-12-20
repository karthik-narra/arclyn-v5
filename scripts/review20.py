"""Independent structural checks and explicit manual exceptions for frozen answers."""
from hashlib import sha256
import json
from pathlib import Path
import re
from statistics import mean, median

ROOT = Path(__file__).resolve().parents[1]
HASHES = {"before":"525b3ba7c6194047bd58f8c5e0c62925493f43b78621c4cc5d0fd3dd2c425b07",
          "after":"8ac576cad0d5a5fcabbfc5c1ef07e0830160b0a8f0008a7601308a02e4b67f76"}
# 1-based dataset rows, absence controls excluded. A correct factual answer
# with a wrong marker incurs a separate citation penalty.
FAILURES = {
    "before":{2:"Invents bytes-like input check",5:"Invents bytearray and memoryview checks",
              7:"Omits traceback reset",8:"Method incorrectly described as final",
              14:"Invented callers and truncated",15:"Incorrect boundary explanation",
              22:"No indexed count returned"},
    "after":{5:"Extra type claims conflict with source",9:"Change interpreted as graph impact",
             15:"Confuses membership with insertion, fails to explain both cases"},
}
# Minimum observable answer facts for deterministic checks. Manual review
# additionally checks the overall answer, including generated additions.
CHECKS = {1:["int","TypeError"],2:["groupdict","LocalProtocolError"],3:["ProtocolError"],
          4:["bytes","TypeError"],7:["_exception","_traceback","None"],8:["with_traceback","_result"],
          10:["Result.force_exception","Result.force_result"],12:["<< 32","| end"],
          13:["import bisect"],14:["intranges_contain CALLS"],17:["ledger","rules","api"],
          18:["charge","fee","checkout"],19:["Mutable default"],20:["None","fresh"],
          21:["ValueError","// 10"],22:["4 indexed Python files"]}


def run():
    results = {}
    sources = None
    dataset = (ROOT/"tests/phase20.json").read_text(encoding="utf8")
    for stage,locked in HASHES.items():
        raw = (ROOT/f"artifacts/evaluations/phase20-{stage}.json").read_text(encoding="utf8")
        if sha256(raw.encode()).hexdigest()!=locked:
            raise ValueError("Review changed transcripts before grading")
        data = json.loads(raw)
        assert sha256(dataset.encode()).hexdigest()==data["dataset"]
        sources = sources or data["sources"]
        assert sources==data["sources"]
        for model,rows in data["runs"].items():
            assert len(rows)==23
            marked = []
            absent = 0
            for i,row in enumerate(rows,1):
                if row["kind"]=="absent":
                    absent += int(row["status"]=="insufficient" and not row["answer"])
                    continue
                answer = row["answer"]
                if stage=="after" and i in CHECKS:
                    assert all(token in answer for token in CHECKS[i])
                refs = [int(n) for n in re.findall(r"\[(\d+)\]",answer)]
                assert all(1<=n<=len(row["cards"]) for n in refs)
                recall = mean(any(path==p and start<=line<=end for p,start,end in row["cards"])
                              for path,line in row["targets"])
                unsupported = i in ({2,5,8,14,15} if stage=="before" else {5,15})
                complete = i not in ({7,14,15,22} if stage=="before" else {9,15})
                invalid = int(stage=="before" and i==3 or stage=="after" and model=="small" and i in (5,15))
                marked.append(dict(id=i,complete=complete,grounded=bool(answer) and not unsupported,
                                   strict=complete and bool(answer) and not unsupported,
                                   relevant=bool(answer),unsupported=unsupported,recall5=recall,
                                   citations=len(refs),supported=len(refs)-invalid,
                                   note=FAILURES[stage].get(i,"Reference satisfied")))
            generated = [r for r in rows if r["generated"]]
            results[stage+"_"+model] = dict(
                **{k:mean(r[k] for r in marked) for k in ("strict","complete","grounded","relevant","unsupported","recall5")},
                citation_precision=sum(r["supported"] for r in marked)/sum(r["citations"] for r in marked),
                citation_coverage=mean(r["supported"]>0 for r in marked),abstentions=absent,
                generation_calls=len(generated),generation_route_s=mean(r["seconds"] for r in generated),
                all_mean_s=mean(r["seconds"] for r in rows),search_median_ms=median(r["search_s"] for r in rows)*1000,
                peak_mib=max(r["peak_mib"] for r in rows),records=marked)
    return results


if __name__=="__main__":
    scores = run()
    for name,data in scores.items():
        print(name,{k:round(v,4) for k,v in data.items() if k!="records"})
    (ROOT/"artifacts/evaluations/phase20-review.json").write_text(json.dumps(scores,indent=2),encoding="utf8")
