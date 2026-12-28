"""Invented clients with files as a broker would send them, and the right answer for every field: a value, or "ask" where no careful person could know it."""
from __future__ import annotations

import json
import random
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path

from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

from .fields import FIELDS
from .llm import ask

FIRST = "Cedar Harbor Summit Prairie Lantern Copper Juniper Granite Willow Falcon Maple Orchard Beacon Quarry Meadow Anchor Sierra Birch Redwood Pioneer".split()
SECOND = {"Bakery": "commercial bakery", "Coffee Roasters": "coffee roaster", "Landscaping": "landscaping", "Machine Works": "metal machine shop", "Pet Supply": "pet supply store", "Print Shop": "commercial printer", "Dental Lab": "dental laboratory", "Fitness": "gym",
          "Cabinetry": "cabinet maker", "Brewing": "craft brewery", "Auto Glass": "auto glass repair", "Catering": "catering", "Flooring": "flooring installer", "Bicycle Works": "bicycle shop"}
ENTITY = {"LLC": "LLC", "Inc.": "Corporation", "Partners LP": "Partnership"}
CITY = [("Edmond", "73034"), ("Dayton", "45402"), ("Boise", "83702"), ("Tulsa", "74103"), ("Madison", "53703"), ("Salem", "97301"), ("Akron", "44308"), ("Macon", "31201"), ("Provo", "84601"), ("Peoria", "61602")]
STREET = "Mill Road|Harbor Street|Commerce Drive|Oak Avenue|Foundry Lane|Depot Street|Market Street|Quarry Road".split("|")
CARRIER = "Northfield Mutual|Harborline Insurance|Keystone Casualty|Bluestem Insurance Company|Sentry Oak|Great Plains Casualty".split("|")
NUMBER = {1_000_000: ["$1,000,000", "$1M", "a million"], 2_000_000: ["$2,000,000", "$2M", "two million"], 3_000_000: ["$3,000,000", "$3M", "three million"]}


def short(n: int, r: random.Random) -> str:
    """The same amount as people type it."""
    k = [f"${n:,}", f"{n:,}"]
    if n % 10_000 == 0 and n >= 1_000_000:
        k += [f"${n / 1e6:g}M", f"{n / 1e6:g} million"]
    if n % 1000 == 0 and n < 1_000_000:
        k += [f"${n // 1000}k", f"{n // 1000}K"]
    return r.choice(k)


def person(r):
    return r.choice("Dana Luis Priya Tom Grace Omar Helen Marcus Ivy Ruth".split()) + " " + r.choice("Reed Ortiz Shah Baker Lin Haddad Novak Webb Cole Frey".split())


def make(i: int, seed: int) -> dict:
    r = random.Random(f"{seed}-{i}")
    name, kind = r.choice(FIRST) + " " + r.choice(list(SECOND)), None
    kind = SECOND[name.split(" ", 1)[1]]
    form = r.choice(list(ENTITY))
    eff = date(2027, 1, 1) + timedelta(days=r.choice([0, 0, 14, 31, 45, 59, 90]))
    city, z = r.choice(CITY)
    rev = r.randrange(40, 900) * 10_000
    t = dict(legal_name=f"{name} {form}", entity=ENTITY[form], fein=f"{r.randrange(20, 88)}-{r.randrange(1_000_000, 9_999_999)}", founded=r.randrange(1965, 2022), street=f"{r.randrange(100, 9900)} {r.choice(STREET)}", city=city, zip=z,
             revenue=rev, payroll=round(rev * r.uniform(.15, .4) / 1000) * 1000, employees=max(2, int(rev / 1e5 * r.uniform(.6, 1.6))), effective=eff.isoformat(), each_occurrence=r.choice([1_000_000, 1_000_000, 2_000_000]), prior_carrier=r.choice(CARRIER))
    t["aggregate"] = t["each_occurrence"] + 1_000_000 if t["each_occurrence"] == 2_000_000 else 2_000_000
    sent = date(2026, 11, 20) + timedelta(days=r.randrange(0, 20))
    form_date = sent - timedelta(days=r.randrange(2, 12))
    typo, app, right, say = False, dict(t), dict(t), []                     # application, right answers, things the emails must contain
    traps = r.sample(["corrected", "conflict", "missing", "vague", "only_old", "fein_typo", "other_client", "email_only", "limits_up"], r.choice([1, 2, 2, 3]))
    free = [f for f in ("revenue", "payroll", "employees", "street", "effective")]
    r.shuffle(free)

    def other(f):
        if f in ("revenue", "payroll"):
            return round(t[f] * r.choice([.72, .85, 1.2, 1.35]) / 10_000) * 10_000 or 10_000
        if f == "employees":
            return t[f] + r.choice([2, 3, 5])
        if f == "effective":
            return (eff + timedelta(days=r.choice([14, 31]))).isoformat()
        return f"{r.randrange(100, 9900)} {r.choice(STREET)}"

    def words(f, v):
        return short(v, r) if f in ("revenue", "payroll") else date.fromisoformat(v).strftime(r.choice(["%B %-d, %Y", "%-m/%-d/%Y"])) if f == "effective" else str(v)
    noun = dict(revenue="annual sales", payroll="annual payroll", employees="number of employees", street="street address of the location", effective="effective date they want", each_occurrence="each occurrence limit", aggregate="general aggregate limit")
    for x in traps:
        if x == "corrected":
            f = free.pop()
            app[f] = other(f)
            say.append(dict(must=words(f, t[f]), note=f"Says clearly that the {noun[f]} on the attached application is out of date or wrong, and that the right one is {words(f, t[f])}. (The application says {words(f, app[f])}.)"))
        elif x == "conflict":
            f = free.pop()
            v = other(f)
            right[f] = None
            say.append(dict(must=words(f, v), note=f"Mentions in passing that the {noun[f]} is {words(f, v)}. The writer does not notice that the application says something else, so do not mention the application or any difference or change."))
        elif x == "missing":
            f = r.choice(["zip", "founded", "prior_carrier"] + ["each_occurrence"] * ("limits_up" not in traps))
            app[f] = None
            if not FIELDS[f].stable:
                right[f] = None
        elif x == "vague":
            f = next((g for g in free if g in ("revenue", "payroll")), None)
            if f:
                free.remove(f)
                app[f] = right[f] = None
                lo = max(1, t[f] // 100_000)
                m = f"{lo * 100}-{lo * 100 + 100}k" if lo < 10 else f"{lo / 10:g} to {lo / 10 + .2:g} million"
                say.append(dict(must=m, note=f"Says the {noun[f]} is somewhere around {m}, the client still has to confirm the exact number."))
        elif x == "only_old":
            f = r.choice(["fein", "payroll", "employees", "founded"])
            if f in free or f in ("fein", "founded"):
                if f in free:
                    free.remove(f)
                app[f] = None
                if not FIELDS[f].stable:
                    right[f] = None
        elif x == "fein_typo" and app["fein"]:
            a = list(t["fein"])
            k = r.randrange(3, 8)
            a[k], a[k + 1] = a[k + 1], a[k]
            v = "".join(a)
            if v != t["fein"]:
                typo = True
                say.append(dict(must=v, note=f"Gives the FEIN as {v}. Do not mention any doubt."))
        elif x == "other_client":
            o = f"{r.choice(FIRST)} {r.choice(list(SECOND))} LLC"
            m = short(r.randrange(40, 900) * 10_000, r)
            say.append(dict(must=m, note=f"Also asks, in one or two sentences, for the status of a different client, {o}, whose annual sales are {m} and whose policy renews on March 15, 2027."))
        elif x == "email_only":
            f = free.pop()
            app[f] = None
            say.append(dict(must=words(f, t[f]), note=f"Gives the {noun[f]}, {words(f, t[f])}, because it was left open on the application."))
        elif x == "limits_up" and app["each_occurrence"]:
            app["each_occurrence"], app["aggregate"] = 1_000_000, 2_000_000
            right["each_occurrence"], right["aggregate"] = 2_000_000, 4_000_000
            say.append(dict(must="4", note="Says their landlord or a big customer now wants higher limits, so please quote 2 million per occurrence and 4 million aggregate instead of what the application says."))
    old = dict(t, revenue=round(rev * r.uniform(.7, .95) / 10_000) * 10_000, payroll=round(t["payroll"] * r.uniform(.7, .95) / 1000) * 1000, employees=max(1, t["employees"] - r.choice([1, 2, 4])), effective=eff.replace(year=2026).isoformat(),
               street=t["street"] if r.random() < .6 else f"{r.randrange(100, 9900)} {r.choice(STREET)}", prior_carrier=r.choice(CARRIER), each_occurrence=1_000_000, aggregate=2_000_000)
    if typo and app["fein"] is None:                          # with two forms against one email the typing error is clear, with one against one it is not
        right["fein"] = None
    claims = []
    for _ in range(r.choice([0, 0, 1, 2, 3, 4])):
        d = eff - timedelta(days=r.randrange(60, 365 * 8))
        claims.append(dict(date=d.isoformat(), what=r.choice(["Customer slipped on wet floor", "Water damage to customer property", "Product complaint", "Customer vehicle damaged", "Tenant fire damage"]), paid=r.randrange(0, 60) * 500, status=r.choice(["Closed", "Closed", "Open"])))
    limit = eff.replace(year=eff.year - 5).isoformat()
    recent = [c for c in claims if c["date"] >= limit]
    return dict(id=f"{seed}-{i:03d}", business=kind, traps=traps, right=right, claims_count=len(recent), claims_paid=sum(c["paid"] for c in recent), application=app, application_date=form_date.isoformat(), old=old, old_date=(eff.replace(year=2026) - timedelta(days=40)).isoformat(),
                claims=claims, loss_date=(sent - timedelta(days=5)).isoformat(), say=say, sent=sent.isoformat(), broker=person(r), helper=person(r))


def pdf_form(path: Path, values: dict, when: str, title: str):
    c = canvas.Canvas(str(path), pagesize=letter)
    c.setFont("Helvetica-Bold", 14)
    c.drawString(54, 740, "COMMERCIAL GENERAL LIABILITY APPLICATION")
    c.setFont("Helvetica", 9)
    c.drawString(54, 722, f"{title}     Date prepared: {date.fromisoformat(when).strftime('%m/%d/%Y')}")
    y = 690
    for n, f in FIELDS.items():
        v = values.get(n)
        text = "" if v is None else f"${v:,}" if f.kind == "money" else date.fromisoformat(v).strftime("%m/%d/%Y") if f.kind == "date" else str(v)
        c.setFont("Helvetica", 8)
        c.drawString(54, y, f.label)
        c.setFont("Courier", 10)
        c.drawString(230, y, text)
        c.line(228, y - 3, 540, y - 3)
        y -= 24
        if n == "zip":
            c.showPage()
            y = 740
    c.save()


def pdf_losses(path: Path, a: dict):
    c = canvas.Canvas(str(path), pagesize=letter)
    c.setFont("Helvetica-Bold", 13)
    c.drawString(54, 740, "LOSS RUN")
    c.setFont("Helvetica", 9)
    t = a["old"]
    c.drawString(54, 722, f"Insured: {t['legal_name']}     Valuation date: {date.fromisoformat(a['loss_date']).strftime('%m/%d/%Y')}")
    y = 690
    c.drawString(54, y, "Date of loss        Description                                  Paid             Status")
    for x in a["claims"]:
        y -= 18
        for dx, s in ((54, date.fromisoformat(x["date"]).strftime("%m/%d/%Y")), (130, x["what"]), (300, f"${x['paid']:,}"), (380, x["status"])):
            c.drawString(dx, y, s)
    if not a["claims"]:
        c.drawString(54, y - 18, "No losses reported.")
    c.save()


WRITER = "You write realistic emails between people at an insurance brokerage. Plain text, no markdown. People write quickly: short sentences, small talk, sometimes a typo in ordinary words but never in numbers or names."


def write(a: dict, folder: Path):
    d = folder / a["id"]
    d.mkdir(parents=True, exist_ok=True)
    pdf_form(d / "application.pdf", a["application"], a["application_date"], "New policy term")
    pdf_form(d / "application_last_year.pdf", a["old"], a["old_date"], "Expired policy term")
    pdf_losses(d / "loss_run.pdf", a)
    if not (d / "email.txt").exists():
        notes = "\n".join(f"{i}. {s['note']}  Use exactly this text for the value: {s['must']}" for i, s in enumerate(a["say"], 1)) or "Nothing special, only a friendly note that the files are attached."
        sent = date.fromisoformat(a["sent"])
        prompt = f"""Write the email of {a['broker']} (broker) to the placement desk about the client {a['old']['legal_name']}, a {a['business']}. Attached are this year's application, last year's application and the loss run.
{'Make it a thread of two emails: the first from ' + a['helper'] + ' (assistant) with the files, the second a day later from ' + a['broker'] + ' with the points below.' if len(a['say']) > 1 else 'One email.'}
Points it must contain:
{notes}
Give no other numbers, dates, addresses or limits. Start every email with these lines: "From: <name>", "Date: {sent.isoformat()}" (the second one: {(sent + timedelta(days=1)).isoformat()}), "Subject: ...". Oldest email first. Write only the emails."""
        for _ in range(4):
            text = ask(WRITER, prompt, "claude-sonnet-5-6")
            if all(s["must"] in text for s in a["say"]):
                break
        else:
            raise RuntimeError(a["id"] + ": the email does not contain its facts")
        (d / "email.txt").write_text(text)
    (d / "truth.json").write_text(json.dumps(a, indent=1))


if __name__ == "__main__":
    name, n, seed = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
    with ThreadPoolExecutor(10) as pool:
        list(pool.map(lambda i: write(make(i, seed), Path("data") / name), range(n)))
    print(name, n)
