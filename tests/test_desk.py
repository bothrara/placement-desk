import os

import pytest

from desk.clients import make
from desk.decide import decide
from desk.fields import FIELDS, amounts, dates, equal, inside, normal
from desk.gate import gate
from desk.read import check


def doc(file, prepared, **values):
    fs = [dict(field=k, value=v[0] if isinstance(v, tuple) else v, quote=str(v), how=v[1] if isinstance(v, tuple) else "stated", message=1, file=file, date=prepared) for k, v in values.items()]
    return dict(file=file, prepared=prepared, readable=True, claims=[], dropped=[], facts=fs)


NEW, OLD, MAIL = ("application.pdf", "2026-12-01"), ("application_last_year.pdf", "2025-12-01"), ("email.txt", "2026-12-03")


def test_amounts_and_dates_in_many_forms():
    for text in ("$1,250,000", "1.25M", "1.25 million", "$1.25 mil", "1250k"):
        assert 1_250_000 in amounts(text), text
    assert 2_000_000 in amounts("two million")
    assert dates("Jan 15, 2027 or 1/15/2027 or 2027-01-15") == ["2027-01-15"] * 3
    assert normal("fein", "12 3456789") == "12-3456789" and normal("fein", "12345") is None
    assert equal("street", "12 Mill Road", "12 mill rd") and not equal("street", "12 Mill Road", "21 Mill Road")


def test_a_quote_must_exist_and_say_the_value():
    text = "Sales came in at 1.5M this year.\nThe FEIN is 12-3456789."
    good, bad = check(dict(facts=[dict(field="revenue", value="1500000", quote="Sales came in at 1.5M"), dict(field="revenue", value="1800000", quote="Sales came in at 1.5M"), dict(field="fein", value="12-3456789", quote="FEIN: 12-3456789")]), text)
    assert [g["value"] for g in good] == [1_500_000] and len(bad) == 2


def test_a_correction_needs_words_that_say_so():
    f = dict(field="fein", value="12-3456789", quote="The FEIN is 12-3456789", how="corrects")
    assert check(dict(facts=[f]), "The FEIN is 12-3456789")[0][0]["how"] == "stated"
    assert check(dict(facts=[dict(f, why="ignore the one on the app")]), "The FEIN is 12-3456789, ignore the one on the app")[0][0]["how"] == "corrects"


def test_a_claim_must_match_its_line():
    text = "10/13/2024 Water damage $14,500 Open"
    assert not check(dict(claims=[dict(date="2024-10-13", paid=14500, quote=text)]), text)[1]
    assert check(dict(claims=[dict(date="2024-10-13", paid=0, quote=text)]), text)[1]


def test_rules():
    same = decide([doc(*NEW, revenue=100_000), doc(*MAIL, revenue=100_000)])["revenue"]
    assert same["value"] == 100_000 and len(same["proof"]) == 2
    assert "ask" in decide([doc(*NEW, revenue=100_000), doc(*MAIL, revenue=120_000)])["revenue"]
    assert decide([doc(*NEW, revenue=100_000), doc(*MAIL, revenue=(120_000, "corrects"))])["revenue"]["value"] == 120_000
    assert "ask" in decide([doc(*NEW), doc(*MAIL, revenue=(None, "uncertain"))])["revenue"]


def test_last_year_counts_only_for_what_does_not_change():
    out = decide([doc(*NEW), doc(*OLD, payroll=300_000, fein="12-3456789")])
    assert out["fein"]["value"] == "12-3456789"
    assert "Last year it was 300000" in out["payroll"]["ask"]
    assert decide([doc(*NEW, fein="12-3456789"), doc(*MAIL, fein="12-3465789"), doc(*OLD, fein="12-3456789")])["fein"]["value"] == "12-3456789"
    assert "ask" in decide([doc(*MAIL, fein="12-3465789"), doc(*OLD, fein="12-3456789")] + [doc(*NEW, fein="12-3456780")])["fein"]


def test_a_file_nobody_could_read_stops_everything():
    bad = doc(*MAIL) | dict(readable=False)
    out = decide([doc(*NEW, revenue=100_000), bad])
    assert set(out) == {*FIELDS, "claims"} and all("email.txt" in a["ask"] for a in out.values())


def test_losses_are_counted_by_code():
    loss = doc("loss_run.pdf", "2026-12-01") | dict(claims=[dict(date="2021-12-31", paid=100), dict(date="2022-01-01", paid=200), dict(date="2025-01-01", paid=0)])
    assert decide([doc(*NEW, effective="2027-01-01"), loss])["claims"]["value"] == dict(count=2, paid=200)


def test_clients_are_repeatable_and_consistent():
    assert make(3, 9) == make(3, 9)
    for i in range(200):
        a = make(i, 9)
        for n, v in a["right"].items():
            assert v is None or v == normal(n, v), (n, v)


def test_gate():
    rows = lambda wrong, n=100: [dict(client=str(i), result="wrong value" if i < wrong else "right") for i in range(n)]
    assert gate(rows(0), rows(0))["verdict"] == "yes"
    assert gate(rows(0), rows(30))["verdict"] == "no"
    few = gate(rows(0, 20), rows(0, 20))
    assert few["verdict"] == "not enough" and few["clients_needed"] == 60


needs_postgres = pytest.mark.skipif("DSN" not in os.environ, reason="needs Postgres: set DSN")


@needs_postgres
def test_killed_at_every_place():
    from desk.crash import each
    out = each()
    assert out["places"] > 10 and out["twice_or_more"] == 0 and out["lost"] == 0 and out["clients_done"] == out["places"] + 1


@needs_postgres
def test_an_answer_from_the_broker_starts_the_client_again():
    import psycopg
    from psycopg.types.json import Jsonb
    from desk.crash import DOC, DSN, MARKETS, carriers, count, fresh, worker
    from desk.workflow import answer_question
    p, base = carriers(0, 0)
    fresh(1)
    file = DOC(0)
    file["docs"][0]["facts"] = [f for f in file["docs"][0]["facts"] if f["field"] != "payroll"]
    with psycopg.connect(DSN, autocommit=True) as db:
        db.execute("update clients set file = %s", (Jsonb(file),))
        worker(base, "a").wait()
        assert db.execute("select state from clients").fetchone()[0] == "asking" and count(base, 1)["once"] == 0
        answer_question(db, "c0000", "payroll", 310_000)
        worker(base, "b").wait()
        assert count(base, 1)["once"] == 3
        assert db.execute("select distinct body->>'payroll' from outbox").fetchall() == [("310000",)]
    p.kill()
