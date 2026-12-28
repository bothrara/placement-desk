"""Kills workers and counts what the carriers got.

  each     one client, killed at the first place where it can die, then at the second, and so on. A new worker finishes the job.
  storm    many clients, four workers, one of them killed every fraction of a second
  naive    the usual way: send, and send again if there was no answer. The same storm.
"""
from __future__ import annotations

import collections
import json
import os
import random
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import psycopg
from psycopg.types.json import Jsonb

from .workflow import SCHEMA, call

MARKETS = {"atlas": "key", "borealis": "lookup", "corner_mail": "mail"}
DSN = os.environ.get("DSN", "host=/tmp/placement-desk port=5499 user=desk dbname=postgres")
DOC = lambda i: dict(docs=[dict(file="application.pdf", prepared="2026-12-01", readable=True, dropped=[], claims=[], facts=[dict(field=n, value=v, quote=str(v), how="stated", message=1, file="application.pdf", date="2026-12-01") for n, v in dict(
    legal_name=f"Client {i} LLC", entity="LLC", fein="12-3456789", founded=2001, street="1 Mill Road", city="Akron", zip="44308", revenue=1_000_000 + i, payroll=300_000, employees=9, effective="2027-01-01", each_occurrence=1_000_000, aggregate=2_000_000, prior_carrier="Keystone").items()]),
                           dict(file="loss_run.pdf", prepared="2026-12-01", readable=True, dropped=[], claims=[], facts=[])])


def carriers(busy, silent):
    sock = tempfile.mktemp(prefix="carriers-", dir="/tmp/placement-desk")
    p = subprocess.Popen([sys.executable, "-m", "desk.carriers", sock, json.dumps(MARKETS), str(busy), str(silent)], stdout=subprocess.PIPE, text=True)
    p.stdout.readline()
    return p, sock


def fresh(n):
    with psycopg.connect(DSN, autocommit=True) as db:
        db.execute("drop table if exists outbox, steps, clients")
        db.execute(SCHEMA)
        for i in range(n):
            db.execute("insert into clients (id, file) values (%s, %s)", (f"c{i:04d}", Jsonb(DOC(i))))


def worker(base, name, crash_at=0, lease="0.3"):
    return subprocess.Popen([sys.executable, "-m", "desk.workflow", DSN, base, name, json.dumps(MARKETS)], env={**os.environ, "CRASH_AT": str(crash_at), "LEASE": lease})


def count(base, n) -> dict:
    """What the carriers have, against what they should have."""
    got = collections.Counter((a["carrier"], a["ref"]) for a in call(base, "/accepted", timeout=10))
    with psycopg.connect(DSN) as db:
        states = {(c, f"{i}/{c}"): s for i, c, s in db.execute("select client, carrier, state from outbox").fetchall()}
        done = db.execute("select count(*) from clients where state = 'done'").fetchone()[0]
    want = [(c, f"c{i:04d}/{c}") for i in range(n) for c in MARKETS]
    return dict(submissions=len(want), once=sum(got[w] == 1 for w in want), twice_or_more=sum(got[w] > 1 for w in want), lost=sum(got[w] == 0 and states.get(w) != "person" for w in want), given_to_a_person=sum(states.get(w) == "person" for w in want), clients_done=done)


def each() -> dict:
    total, k = collections.Counter(), 0
    while True:
        k += 1
        p, base = carriers(0, 0)
        fresh(1)
        code = worker(base, "first", k).wait()
        worker(base, "second").wait()
        total.update(count(base, 1))
        p.kill()
        if code == 0:                                          # it finished before it reached this place, so all places are done
            return dict(places=k - 1, **total)


def storm(n=300, seed=1, naive=False) -> dict:
    r = random.Random(seed)
    p, base = carriers(.1, .1)
    fresh(n)
    start = (lambda name: subprocess.Popen([sys.executable, "-m", "desk.naive", DSN, base, json.dumps(MARKETS)])) if naive else (lambda name: worker(base, name, lease="3"))
    ws, kills = [start(f"w{i}") for i in range(4)], 0
    end = time.time() + 300
    while time.time() < end:
        time.sleep(r.uniform(.3, .9))
        alive = [i for i, w in enumerate(ws) if w.poll() is None]
        if not alive:
            break
        if kills < 60:
            i = r.choice(alive)
            ws[i].kill()
            kills += 1
            ws[i] = start(f"w{i}-{kills}")
    for w in ws:
        w.kill()
    out = dict(kills=kills, **count(base, n))
    p.kill()
    return out


if __name__ == "__main__":
    out = dict(each=each(), storm=storm(), naive=storm(naive=True))
    Path("results/crash.json").write_text(json.dumps(out, indent=1))
    print(json.dumps(out, indent=1))
