"""Runs a client from file to carriers. Every finished step is written to Postgres, so a new process goes on where a dead one stopped.

A submission to a carrier is the part that must not happen twice. Before the request goes out, the row says "sending". If the process dies, or no answer comes, nobody knows whether the carrier has it.
What happens then depends on the carrier:
  key      it accepts an idempotency key: send again with the same key
  lookup   it can be asked for our reference: ask first, send only if it is not there
  mail     it can do neither (an email inbox): a person decides, because every automatic choice can be wrong
"""
from __future__ import annotations

import http.client
import json
import os
import socket
import sys
import time
import urllib.parse

import psycopg
from psycopg.types.json import Jsonb

SCHEMA = """
create table if not exists clients (id text primary key, file jsonb not null, state text not null default 'new' check (state in ('new', 'asking', 'sending', 'done')), worker text, seen timestamptz);
create table if not exists steps (client text references clients, name text, result jsonb not null, primary key (client, name));
create table if not exists outbox (client text references clients, carrier text, how text not null, body jsonb not null, state text not null default 'ready' check (state in ('ready', 'sending', 'sent', 'person')),
  tries int not null default 0, answer jsonb, primary key (client, carrier));
"""
LEASE = float(os.environ.get("LEASE", "30"))
_left = [int(os.environ.get("CRASH_AT", "0"))]


def point():
    """Places where the crash test may end the process without any warning."""
    _left[0] -= 1
    if _left[0] == 0:
        os._exit(9)


def step(db, client: str, name: str, work):
    """Does a step once. The result is stored before anybody may use it."""
    row = db.execute("select result from steps where client = %s and name = %s", (client, name)).fetchone()
    if row:
        return row[0]
    result = work()
    point()
    db.execute("insert into steps values (%s, %s, %s) on conflict do nothing", (client, name, Jsonb(result)))
    db.commit()
    point()
    return result


def take(db, me: str):
    """One client that nobody works on, or whose worker has been silent for too long."""
    row = db.execute("""update clients set worker = %s, seen = clock_timestamp() where id = (select id from clients where state in ('new', 'sending') and (worker is null or seen < clock_timestamp() - make_interval(secs => %s))
        order by id for update skip locked limit 1) returning id, file, state""", (me, LEASE)).fetchone()
    db.commit()
    return row


def mine(db, client: str, me: str) -> bool:
    """Still our client? A worker that was asleep for longer than its lease must stop."""
    ok = db.execute("update clients set seen = clock_timestamp() where id = %s and worker = %s returning 1", (client, me)).fetchone()
    db.commit()
    return ok is not None


class Refused(Exception):
    """The carrier answered, and the answer is no."""

    def __init__(self, code):
        self.code = code


class Local(http.client.HTTPConnection):
    """HTTP over a Unix socket. The carriers of the crash test run on this machine."""

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self.host)


def call(base: str, path: str, body=None, key=None, timeout=1.0):
    c = Local(base, timeout=timeout) if base.startswith("/") else http.client.HTTPSConnection(base, timeout=timeout)
    try:
        c.request("POST" if body is not None else "GET", path, json.dumps(body) if body is not None else None, {"content-type": "application/json", **({"idempotency-key": key} if key else {})})
        a = c.getresponse()
        text = a.read()
    except (OSError, http.client.HTTPException) as e:
        raise OSError("no answer") from e
    finally:
        c.close()
    if a.status != 200:
        raise Refused(a.status)
    return json.loads(text)


def send(db, base: str, client: str, carrier: str, how: str, body: dict, state: str, me: str) -> str:
    ref = f"{client}/{carrier}"
    for turn in range(8):
        if state == "sending":                                 # an earlier try has an unknown end
            if how == "mail":
                return finish(db, client, carrier, "person", None)
            if how == "lookup":
                try:
                    found = call(base, f"/{carrier}/find?" + urllib.parse.urlencode(dict(ref=ref)))
                except (OSError, Refused):
                    time.sleep(.02 * 2 ** turn)
                    continue
                if found.get("id"):
                    return finish(db, client, carrier, "sent", found)
        if not mine(db, client, me):
            return "lost"
        db.execute("update outbox set state = 'sending', tries = tries + 1 where client = %s and carrier = %s", (client, carrier))
        db.commit()
        point()
        try:
            answer = call(base, f"/{carrier}/submit", dict(body, ref=ref), key=ref if how == "key" else None)
            point()
            return finish(db, client, carrier, "sent", answer)
        except Refused as e:                                   # a clear no: the carrier did not take it
            state = "ready" if e.code == 503 else "sending"
            db.execute("update outbox set state = %s where client = %s and carrier = %s", (state, client, carrier))
            db.commit()
        except OSError:                                        # no answer: it may have arrived
            state = "sending"
        time.sleep(.02 * 2 ** turn)
    return "later"


def finish(db, client, carrier, state, answer) -> str:
    db.execute("update outbox set state = %s, answer = %s where client = %s and carrier = %s", (state, Jsonb(answer), client, carrier))
    db.commit()
    point()
    return state


def work(dsn: str, base: str, me: str, read, markets: dict[str, str]):
    """Works until nothing is left. read(file) gives the documents, markets says how each carrier can be reached."""
    from .decide import decide
    with psycopg.connect(dsn) as db:
        idle = 0
        while idle < 3:
            row = take(db, me)
            if not row:
                left = db.execute("select count(*) from clients where state in ('new', 'sending')").fetchone()[0]
                db.commit()
                idle = 0 if left else idle + 1
                time.sleep(.05)
                continue
            client, file, state = row
            point()
            docs = step(db, client, "read", lambda: read(file))
            answer = step(db, client, "decide", lambda: decide(docs))
            questions = {n: a["ask"] for n, a in answer.items() if "ask" in a}
            if state == "new":
                with db.transaction():                         # the plan to send and the new state belong together
                    if not questions:
                        body = {n: a["value"] for n, a in answer.items()}
                        for c, how in markets.items():
                            db.execute("insert into outbox (client, carrier, how, body) values (%s, %s, %s, %s) on conflict do nothing", (client, c, how, Jsonb(body)))
                    db.execute("update clients set state = %s where id = %s and worker = %s", ("asking" if questions else "sending", client, me))
                point()
                if questions:
                    continue
            ends = [send(db, base, client, c, how, body, st, me) for c, how, body, st in db.execute("select carrier, how, body, state from outbox where client = %s and state in ('ready', 'sending') order by carrier", (client,)).fetchall()]
            db.commit()
            if not {"later", "lost"} & set(ends):
                db.execute("update clients set state = 'done' where id = %s and worker = %s", (client, me))
            else:
                db.execute("update clients set worker = null where id = %s and worker = %s", (client, me))
            db.commit()
            point()


def answer_question(db, client: str, field: str, value) -> None:
    """The broker's reply. It goes into the file as one more document that corrects the others, and the client starts again."""
    docs = db.execute("select result from steps where client = %s and name = 'read'", (client,)).fetchone()[0]
    today = max(d["prepared"] for d in docs if d["prepared"])
    docs.append(dict(file="broker's answer", prepared=today, claims=[], dropped=[], readable=True, facts=[dict(field=field, value=value, quote=str(value), how="corrects", message=1, date=today, file="broker's answer")]))
    with db.transaction():
        db.execute("update steps set result = %s where client = %s and name = 'read'", (Jsonb(docs), client))
        db.execute("delete from steps where client = %s and name = 'decide'", (client,))
        db.execute("update clients set state = 'new', worker = null where id = %s and state = 'asking'", (client,))


if __name__ == "__main__":
    dsn, base, me, markets = sys.argv[1], sys.argv[2], sys.argv[3], json.loads(sys.argv[4])
    work(dsn, base, me, lambda file: file["docs"], markets)
