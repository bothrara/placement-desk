"""Measures the desk against one prompt that gets the whole file. Per field: right, a wrong value (the dangerous kind), or a question that was not needed."""
from __future__ import annotations

import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

from . import llm
from .decide import decide
from .fields import FIELDS, equal, normal
from .read import LIST, cached, read, text_of

FILES = ["application.pdf", "application_last_year.pdf", "loss_run.pdf", "email.txt"]
ONE = f"""You prepare commercial insurance submissions. You get all files of one client. Fill the fields below for the new policy. A wrong value can leave the client without cover, so if the file does not settle a value, answer null and it will be asked.

Fields:
{LIST}
- claims: number of losses with a date in the five years before the new effective date, and the sum paid for them

Rules:
- A value that the broker says is a correction replaces the one on the application.
- If two current documents disagree and nobody says which one is right, answer null.
- A range or a value that must still be confirmed is null.
- Last year's application may only be used for legal_name, entity, fein and founded, which do not change. It can also settle a disagreement about these four.
- Ignore other clients that are mentioned.

Reply with one JSON object: {{"legal_name": ..., ..., "claims": {{"count": 0, "paid": 0}}}}"""


def one_prompt(folder: Path, client: str, model: str) -> dict:
    prompt = f"Client: {client}\n\n" + "\n\n".join(f"===== {f}\n{text_of(folder / f)}" for f in FILES)
    for turn in range(2):
        try:
            j = llm.last_json(cached(ONE, prompt + " " * turn, model))
            return {n: dict(value=normal(n, j.get(n))) for n in FIELDS} | dict(claims=dict(value=j.get("claims")))
        except (ValueError, AttributeError):
            pass
    return {n: dict(value=None) for n in [*FIELDS, "claims"]}


def desk(folder: Path, client: str, model: str) -> dict:
    return decide([read(folder / f, client, model) for f in FILES])


DESIGNS = {"one prompt": one_prompt, "desk": desk}


def grade(answer: dict, truth: dict) -> list[dict]:
    rows = []
    for n in [*FIELDS, "claims"]:
        got = answer[n].get("value")
        if n == "claims":
            want = dict(count=truth["claims_count"], paid=truth["claims_paid"]) if truth["right"]["effective"] else None
            ok = got == want
        else:
            want = truth["right"][n]
            ok = equal(n, want, got)
        rows.append(dict(client=truth["id"], field=n, want=want, got=got, result="right" if ok else "wrong value" if got is not None else "needless question"))
    return rows


def share(rows: list[dict], kind: str, draws=4000) -> dict:
    """Share of fields and a 95% range. Whole clients are drawn, because the fields of one client share their documents."""
    ids = sorted({r["client"] for r in rows})
    k = np.array([[sum(r["result"] == kind for r in rows if r["client"] == i), sum(r["client"] == i for r in rows)] for i in ids])
    pick = np.random.default_rng(0).integers(0, len(ids), (draws, len(ids)))
    x = k[pick, 0].sum(1) / k[pick, 1].sum(1)
    return dict(count=int(k[:, 0].sum()), of=int(k[:, 1].sum()), percent=round(100 * k[:, 0].sum() / k[:, 1].sum(), 2), range=[round(100 * float(q), 2) for q in np.quantile(x, [.025, .975])])


def run(data: str, design: str, model: str) -> list[dict]:
    folders = sorted(p.parent for p in Path("data", data).glob("*/truth.json"))

    def one(folder):
        t = json.loads((folder / "truth.json").read_text())
        return grade(DESIGNS[design](folder, t["old"]["legal_name"], model), t)
    with ThreadPoolExecutor(12) as pool:
        return [r for rows in pool.map(one, folders) for r in rows]


def summary(rows):
    by = {}
    for r in rows:
        by.setdefault(r["client"], []).append(r["result"])
    return dict(right=share(rows, "right"), wrong_value=share(rows, "wrong value"), needless_question=share(rows, "needless question"), clients=len(by), clients_without_wrong_value=sum("wrong value" not in v for v in by.values()))


if __name__ == "__main__":
    data, out = sys.argv[1], {}
    for design, model in [a.split(":") for a in sys.argv[2:]] or [(d, m) for d in DESIGNS for m in ("claude-haiku-4-5", "claude-sonnet-5-6")]:
        rows = run(data, design, model)
        s = out[f"{design}, {model}"] = summary(rows)
        Path("results", f"{data}_{re.sub('[^a-z0-9]+', '_', design + '_' + model)}.json").write_text(json.dumps(rows))
        print(f"{design:11} {model:18} right {s['right']['percent']}%  wrong values {s['wrong_value']['count']} of {s['wrong_value']['of']} {s['wrong_value']['range']}  needless questions {s['needless_question']['count']}  clients without a wrong value {s['clients_without_wrong_value']}/{s['clients']}", flush=True)
        if data == "dev":
            for r in rows:
                if r["result"] != "right":
                    print("    ", r["client"], r["field"], "want", r["want"], "got", r["got"])
    if len(sys.argv) == 2:
        Path("results", f"{data}.json").write_text(json.dumps(out, indent=1))
