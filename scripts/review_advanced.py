"""Single source-based review of locked raw model responses."""
import hashlib
import json
from pathlib import Path
from statistics import mean
import re

DOCS = Path(__file__).resolve().parents[1]/"artifacts/evaluations"
# Complete, supported, on topic, supported numbered citations, review.
REVIEW = {
    "small":[
        (0,0,0,0,"Only a number."),
        (0,0,1,0,"Omits non-None guards and invents a formatting guarantee."),
        (0,0,0,0,"Invents clear_line and assignment to None."),
        (0,0,0,0,"Only numbers."),
        (1,1,1,0,"Correct value but cites clear_line."),
        (0,1,1,0,"Identifies control characters but omits the 2; prefix."),
        (1,0,1,1,"Correct suffixes but confuses wheel errors. First definition supports the return description."),
        (1,1,1,0,"Four expected fields."),
        (0,0,1,0,"Invents normalization step."),
        (0,1,1,0,"Mentions CSI and str but omits m and repeats itself.")],
    "coder":[
        (1,1,1,1,"Condition and exception match."),
        (0,1,1,0,"Restoration correct but omits individual non-None guards."),
        (0,1,1,0,"Names deinit but omits finally on exceptional exit."),
        (0,0,1,0,"Reverses wrapping condition and invents additional exits."),
        (1,1,1,0,"Correct default and expression."),
        (0,0,1,0,"Invents CSI and omits 2; prefix."),
        (1,0,1,0,"Correct suffixes but fabricated code and reversed exception."),
        (1,0,1,0,"Names four fields but ignores empty tuple when build absent."),
        (0,0,1,0,"Invents a regex allowing dots and underscores."),
        (0,0,1,0,"Misstates concatenation and drifts into unrelated code.")],
}


def review():
    raw = (DOCS/"advanced-eval.json").read_bytes().replace(b"\r\n",b"\n").replace(b"\n",b"\r\n")
    if hashlib.sha256(raw).hexdigest()!="3e33aa378afdf4e2b23d7f750b05c2cd42a9754571f0df177409c86358aa00e1":
        raise ValueError("Changed records require a fresh source review")
    data = json.loads(raw)
    results = {}
    for name,grades in REVIEW.items():
        rows = data["generations"][name]
        assert len(rows)==12
        examples = []
        for case,row,(complete,supported,relevant,valid,note) in zip(data["cases"],rows,grades):
            assert row["question"]==case[1] and row["reference"]==case[3]
            locations = [row["sources"][int(n)-1] for n in re.findall(r"\[(\d+)\]",row["answer"])
                         if 1<=int(n)<=len(row["sources"])]
            refs = len(re.findall(r"\[\d+\]",row["answer"]))
            examples.append(dict(question=row["question"],complete=complete,grounded=supported,
                correct=complete*supported,relevant=relevant,unsupported=int(bool(re.search(r"[A-Za-z]",row["answer"])) and not supported),
                citations=refs,matching_locations=sum(loc in case[2] for loc in locations),
                supported_citations=valid,notes=note))
        total = sum(r["citations"] for r in examples)
        results[name] = dict(
            **{k:mean(r[k] for r in examples) for k in ("correct","complete","grounded","relevant","unsupported")},
            **{k:mean(r[k] for r in rows[:10]) for k in ("first_token_s","tokens_per_second","seconds")},
            peak_mib=max(r["peak_mib"] for r in rows), citations=total,
            citation_precision=sum(r["supported_citations"] for r in examples)/total,
            location_precision=sum(r["matching_locations"] for r in examples)/total,
            citation_coverage=mean(int(r["supported_citations"]>0) for r in examples),
            abstained=sum(r["status"]=="insufficient" and not r["answer"] for r in rows[10:]),examples=examples)
    return results


if __name__=="__main__":
    results = review()
    for name,r in results.items():
        print(name,{k:v for k,v in r.items() if k!="examples"})
    (DOCS/"advanced-review.json").write_text(json.dumps(results,indent=2),encoding="utf8")
