"""Puts the facts of all documents together. Every rule is plain code, so each answer can be explained: a value with its proof, or a question for the broker."""
from __future__ import annotations

from datetime import date, timedelta

from .fields import FIELDS, equal


def decide(docs: list[dict]) -> dict:
    broken = [d["file"] for d in docs if not d.get("readable", True)]
    if broken:                                                 # a file that was not understood could change any value
        return {n: dict(ask="Could not read " + ", ".join(broken) + ". A person has to look at it.") for n in [*FIELDS, "claims"]}
    newest = max(d["prepared"] for d in docs if d["prepared"])
    border = (date.fromisoformat(newest) - timedelta(days=180)).isoformat()
    facts = [f for d in docs for f in d["facts"] if d["prepared"]]
    out = {n: field(n, [f for f in facts if f["field"] == n and f["date"] >= border], [f for f in facts if f["field"] == n and f["date"] < border]) for n in FIELDS}
    losses = [d for d in docs if d["file"].startswith("loss") or d["claims"]]
    eff = out["effective"].get("value")
    if losses and eff:
        limit = f"{int(eff[:4]) - 5}{eff[4:]}"
        recent = [c for d in losses for c in d["claims"] if c["date"] and c["date"] >= limit]
        out["claims"] = dict(value=dict(count=len(recent), paid=sum(c["paid"] for c in recent)), proof=[d["file"] for d in losses])
    else:
        out["claims"] = dict(ask="The five years of losses can be counted once the effective date is sure." if losses else "Please send the loss run.")
    return out


def field(n: str, now: list[dict], before: list[dict]) -> dict:
    label = FIELDS[n].label.lower()
    now = sorted(now, key=lambda f: f["date"])
    fixes = [f for f in now if f["how"] == "corrects"]
    if fixes:                                                  # an open correction beats everything said earlier
        now = [f for f in now if f["date"] >= fixes[-1]["date"] and f["how"] == "corrects"]
    sure, vague = [f for f in now if f["how"] != "uncertain"], [f for f in now if f["how"] == "uncertain"]
    kinds: list[list[dict]] = []
    for f in sure:
        same = next((k for k in kinds if equal(n, k[0]["value"], f["value"])), None)
        same.append(f) if same else kinds.append([f])
    proof = lambda fs: [dict(file=f["file"], quote=f["quote"]) for f in fs]
    if len(kinds) == 1:
        return dict(value=kinds[0][0]["value"], proof=proof(kinds[0]))
    if len(kinds) > 1:
        if FIELDS[n].stable and before:                        # last year's form can settle a typing error in something that does not change
            agree = [k for k in kinds if any(f["value"] and equal(n, f["value"], k[0]["value"]) for f in before)]
            if len(agree) == 1:
                return dict(value=agree[0][0]["value"], proof=proof(agree[0] + before))
        return dict(ask=f"Which {label} is right: " + " or ".join(f"{k[0]['value']} ({k[0]['file']})" for k in kinds) + "?", proof=proof(sure))
    if vague:
        return dict(ask=f"What is the exact {label}? So far we only have \"{vague[-1]['quote']}\".", proof=proof(vague))
    old = [f for f in before if f["value"]]
    if old and FIELDS[n].stable:
        return dict(value=old[-1]["value"], proof=proof(old[-1:]))
    return dict(ask=f"What is the {label}?" + (f" Last year it was {old[-1]['value']}." if old else ""), proof=proof(old[-1:]))
