"""Aggregate one disclosed review of the two retained model transcripts, without inference."""
import hashlib
import json
from pathlib import Path
import re
from statistics import mean

if __package__:
    from .benchmark import CASES, fixture, loc
else:
    from benchmark import CASES, fixture, loc

DOCS = Path(__file__).resolve().parents[1] / "artifacts/evaluations"
HASHES = {
    "small": "f072a09cdf6d03d89d660692333bdccaec8a32cf459fe396266d363262445e14",
    "coder": "fcd1e5e5c8294457752684f1cfdb3e0eb7357cacb9e9cb0567fb785bc70fb665",
}
# Per answer: all factual claims supported, covers required content, review note.
REVIEW = {
    "small": [
        (1,1,"Correct file."),
        (1,1,"Both discounts and the amount condition."),
        (0,0,"Confuses example total with subtotal formula."),
        (0,0,"Reverses dependency direction."),
        (0,0,"Invents a field and misplaces functions."),
        (0,0,"Speculates about the change and misses the test."),
        (0,1,"Identifies orders.py but invents a fee threshold and ends mid-list."),
        (0,0,"Misstates complexity and attributes mutable default to fee."),
        (1,0,"Correct file, no description of dictionary storage."),
        (1,0,"Identifies events but omits the call and removal condition."),
        (1,1,"Correct declaration and class."),
        (1,1,"Returns 17."),
    ],
    "coder": [
        (1,1,"Correct location."),
        (1,1,"Both discounts and the amount condition."),
        (0,0,"Summing prices alone misses multiplication by quantity."),
        (1,1,"Names both incoming dependencies."),
        (0,1,"Covers submit, calculation and persistence but misplaces functions and test call."),
        (0,1,"Names both callers but asserts a system-wide effect."),
        (1,0,"Names defining file only, omits orders.py."),
        (0,1,"Covers all three issues but adds a business rule as a finding."),
        (1,1,"Identifies store.save and records."),
        (0,0,"Assumes console logging and omits removal condition."),
        (1,1,"Correct declaration and class."),
        (1,1,"Returns 17."),
    ],
}


def summarize(name, locations):
    # The reviewed files were hashed on Windows. Reconstruct those exact
    # line endings even in checkouts that use LF.
    raw = (DOCS/f"answers-{name}.json").read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
    if hashlib.sha256(raw).hexdigest() != HASHES[name]:
        raise ValueError("Transcript changed. Re-grade before reporting.")
    records = json.loads(raw)
    assert len(records) == len(CASES) == 15
    for row, (kind, question, expected, _) in zip(records, CASES):
        assert row["question"] == question
        assert all(s in locations for s in row["sources"])
    scored = records[:12]
    grades = REVIEW[name]
    assert len(grades) == len(scored) and all(r["answer"] for r in scored)
    cards = sum(len(r["sources"]) for r in scored)
    relevant = sum(len(set(r["sources"]) & set(case[2])) for r, case in zip(scored, CASES))
    supported = mean(a for a,_,_ in grades)
    return dict(transcript_sha256=HASHES[name], generated=len(scored),
                complete_and_supported=mean(a*b for a,b,_ in grades),
                complete=mean(b for _,b,_ in grades), fully_grounded=supported,
                any_unsupported_claim=1-supported, mean_seconds=mean(r["seconds"] for r in scored),
                valid_source_cards=cards, relevant_cards=relevant, relevance_at_5=relevant/cards,
                inline_citations=sum(len(re.findall(r"\[\d+\]", r["answer"])) for r in scored),
                abstentions=sum(r["status"]=="insufficient" and not r["answer"] for r in records[12:14]),
                ambiguity=records[14]["status"]=="ambiguous" and not records[14]["answer"],
                review=[dict(question=r["question"], supported=bool(a), complete=bool(b), notes=note)
                        for r,(a,b,note) in zip(scored, grades)])


def run():
    _, parts = fixture()
    locations = {loc(p) for p in parts}
    return {"scope":"Single assistant rubric review, raw saved generations before static overrides",
            "models":{name:summarize(name, locations) for name in REVIEW}}


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
