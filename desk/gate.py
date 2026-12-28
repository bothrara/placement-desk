"""May a new model or prompt replace the one in use? Both read the same clients, so the comparison is made client by client.

  yes          even in the bad case (95%) it sends at most `allow` more wrong values per 100 clients
  no           it sends clearly more wrong values, or clearly more questions than allowed
  not enough   the clients tested so far cannot decide it, with a guess how many would
"""
from __future__ import annotations

import json
import sys

import numpy as np


def per_client(rows, kind):
    out = {}
    for r in rows:
        out[r["client"]] = out.get(r["client"], 0) + (r["result"] == kind)
    return out


def upper(d: np.ndarray, draws=10_000) -> tuple[float, float]:
    """One-sided 95% limits for the mean difference per client. With no difference at all a bootstrap would claim certainty, so the rule of three is the least it can say."""
    x = d[np.random.default_rng(0).integers(0, len(d), (draws, len(d)))].mean(1)
    three = 3 / len(d)
    return min(float(np.quantile(x, .05)), d.mean()), max(float(np.quantile(x, .95)), d.mean() + (three if not d.any() else 0), three if d.mean() <= 0 and (d > 0).sum() == 0 else -9)


def gate(old, new, allow=5.0, allow_questions=20.0) -> dict:
    out, verdict = {}, "yes"
    for kind, most in (("wrong value", allow), ("needless question", allow_questions)):
        a, b = per_client(old, kind), per_client(new, kind)
        if a.keys() != b.keys():
            raise ValueError("both must have read the same clients")
        d = np.array([b[c] - a[c] for c in sorted(a)], float)
        lo, hi = upper(d)
        out[kind] = dict(old=int(sum(a.values())), new=int(sum(b.values())), more_per_100_clients=round(100 * d.mean(), 1), range=[round(100 * lo, 1), round(100 * hi, 1)])
        if 100 * lo > most:
            verdict = "no"
        elif 100 * hi > most and verdict == "yes":
            verdict = "not enough"
            half = max(100 * (hi - d.mean()), 1e-9)
            out["clients_needed"] = int(np.ceil(len(d) * (half / max(most - 100 * d.mean(), .5)) ** (1 if not d.any() else 2)))
    return dict(verdict=verdict, clients=len(d), **out)


if __name__ == "__main__":
    print(json.dumps(gate(*(json.load(open(p)) for p in sys.argv[1:3])), indent=1))
