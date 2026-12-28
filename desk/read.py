"""Reads one document at a time. The model finds values and copies the words that prove them. Code checks that the words are in the document and really say the value."""
from __future__ import annotations

import hashlib
import json
import re
import threading
from pathlib import Path

import pypdfium2

from . import llm
from .fields import FIELDS, amounts, dates, inside, normal

LIST = "\n".join(f"- {f.name}: {f.about}" for f in FIELDS.values())
SYSTEM = f"""You read documents for a commercial insurance desk. Report only what the document says about the client named in the request. Never guess, never compute, never use a value of another client.

Fields:
{LIST}

Reply with one JSON object:
{{"prepared": "YYYY-MM-DD, date printed on the document, null for emails",
 "facts": [{{"field": "...", "value": "...", "quote": "exact words copied from the document that contain the value, and enough words to show what it is", "message": 1, "how": "stated", "why": null}}],
 "claims": [{{"date": "YYYY-MM-DD", "paid": 0, "quote": "the whole line of this loss"}}]}}

how is one of:
  stated      the document simply gives the value
  corrects    the writer says that this value replaces another one, that the application is wrong or out of date, or asks for this value instead of the one on the application
  uncertain   a range, an estimate, or a value the writer says must still be confirmed
why: only for corrects, the exact words that say the other value is replaced, wrong or out of date. A value that simply stands in an email is "stated", even if it differs from the application.
message: number of the email in the thread, 1 is the first one in the text. 1 for other documents.
claims: only from a loss run, one entry for each loss. Otherwise [].
If the document has no values for these fields, reply with the object and empty lists, never with a sentence.
Leave out fields that are empty or not mentioned. A form that shows a label without a value has no fact for it. If a form has a value, copy it as the quote.
"""


LOCK = threading.Lock()                                       # the PDF library must not run in two threads


def text_of(path: Path) -> str:
    if path.suffix != ".pdf":
        return path.read_text()
    with LOCK:
        return pages(path)


def pages(path: Path) -> str:
    pdf = pypdfium2.PdfDocument(str(path))
    out = "\n".join(f"[page {i + 1}]\n" + pdf[i].get_textpage().get_text_bounded().replace("\r", "") for i in range(len(pdf)))
    pdf.close()
    return out


def cached(system: str, prompt: str, model: str) -> str:
    f = Path("data/cache") / (hashlib.sha256(json.dumps([system, prompt, model]).encode()).hexdigest()[:24] + ".txt")
    if not f.exists():
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(llm.ask(system, prompt, model))
    return f.read_text()


CHANGE = re.compile(r"instead|wrong|out of date|outdated|old|not |n't|correct|updat|replac|chang|ignore|actual|right|now|should be|error|mistake|typo|stale|disregard", re.I)
squeeze = lambda s: re.sub(r"\s+", " ", s).strip().lower()


def check(reply: dict, text: str) -> tuple[list[dict], list[str]]:
    """Keeps the facts that are proved and says what is wrong with the others."""
    good, bad = [], []
    for f in reply.get("facts") or []:
        n, q = f.get("field"), str(f.get("quote") or "")
        if n not in FIELDS or f.get("value") in (None, ""):
            continue
        v = normal(n, f["value"])
        if f.get("how") == "uncertain":
            if q and squeeze(q) in squeeze(text):
                good.append(dict(field=n, value=None, quote=q, how="uncertain", message=f.get("message") or 1))
            else:
                bad.append(f"{n}: the quote is not in the document: {q!r}")
        elif v is None:
            bad.append(f"{n}: {f['value']!r} is not a possible value")
        elif not q or squeeze(q) not in squeeze(text):
            bad.append(f"{n}: the quote is not in the document: {q!r}")
        elif not inside(n, v, q):
            bad.append(f"{n}: the quote {q!r} does not contain {f['value']!r}")
        else:
            good.append(dict(field=n, value=v, quote=q, how="corrects" if f.get("how") == "corrects" and CHANGE.search(why := str(f.get("why") or "")) and squeeze(why) in squeeze(text) else "stated", message=f.get("message") or 1))
    for c in reply.get("claims") or []:
        q, d = str(c.get("quote") or ""), normal("effective", c.get("date"))
        if squeeze(q) not in squeeze(text) or d not in dates(q) or not any(abs(x - float(c.get("paid") or 0)) < .5 for x in amounts(q)):
            bad.append(f"claim {c.get('date')}: date and paid amount must be in the quoted line, got {c.get('paid')} from {q!r}")
    return good, bad


def read(path: Path, client: str, model: str) -> dict:
    text = text_of(path)
    prompt = f"Client: {client}\nFile: {path.name}\n\n{text}"
    good, bad, reply, readable = [], [], {}, False
    for turn in range(3):
        more = "" if not turn else "\n\nYour last reply had these problems, correct or leave out these facts and give the whole object again:\n" + "\n".join(bad)
        try:
            reply = llm.last_json(cached(SYSTEM, prompt + more, model))
            good, bad = check(reply, text)
            readable = True
        except (ValueError, AttributeError, TypeError) as e:
            bad = [f"the reply was not one JSON object: {e}"]
        if not bad:
            break
    days = re.findall(r"^Date:\s*(\d{4}-\d\d-\d\d)", text, re.M)
    prepared = normal("effective", reply.get("prepared"))
    for f in good:
        f["file"] = path.name
        f["date"] = days[min(int(f["message"]), len(days)) - 1] if days else prepared
    claims = [dict(date=normal("effective", c.get("date")), paid=c.get("paid")) for c in reply.get("claims") or []]
    return dict(file=path.name, prepared=prepared or (days[-1] if days else None), facts=good, claims=claims, dropped=bad, readable=readable and not any(b.startswith("claim") for b in bad))
