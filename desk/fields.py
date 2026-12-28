"""The values a carrier needs, how to read them from text, and which of them may be taken from last year's file."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class Field:
    name: str
    kind: str            # text, money, count, date, year, id
    stable: bool         # does not change from year to year, so an old document is good enough
    label: str           # as printed on the application form
    about: str


FIELDS = {f.name: f for f in [
    Field("legal_name", "text", True, "Applicant (legal name)", "full legal name of the business, with LLC, Inc. etc."),
    Field("entity", "text", True, "Entity type", "LLC, Corporation, Partnership or Sole proprietor"),
    Field("fein", "id", True, "FEIN", "federal tax number, 12-3456789"),
    Field("founded", "year", True, "Year established", "year the business started"),
    Field("street", "text", False, "Location, street", "street address of the insured location"),
    Field("city", "text", False, "City", "city of the insured location"),
    Field("zip", "id", False, "ZIP", "five digits"),
    Field("revenue", "money", False, "Annual gross sales", "sales or revenue for the coming policy year, in dollars"),
    Field("payroll", "money", False, "Annual payroll", "total payroll in dollars"),
    Field("employees", "count", False, "Number of employees", "all employees"),
    Field("effective", "date", False, "Proposed effective date", "first day of the new policy, YYYY-MM-DD"),
    Field("each_occurrence", "money", False, "Each occurrence limit", "wanted general liability limit per occurrence"),
    Field("aggregate", "money", False, "General aggregate limit", "wanted general aggregate limit"),
    Field("prior_carrier", "text", False, "Current carrier", "insurer of the policy that ends now"),
]}
WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "half a": .5}
MONTHS = {m[:3]: i for i, m in enumerate("january february march april may june july august september october november december".split(), 1)}


def amounts(text: str) -> list[float]:
    """Every number a text could mean: 1,250,000 and $1.25M and 850k and two million."""
    out = []
    for m in re.finditer(r"(\d[\d,]*(?:\.\d+)?)\s*(million|mil\b|mm\b|m\b|thousand|k\b)?", text, re.I):
        u = (m[2] or "").lower()
        out.append(round(float(m[1].replace(",", "")) * (1e6 if u.startswith("m") else 1e3 if u else 1), 2))
    for w, n in WORDS.items():
        for m in re.finditer(rf"\b{w}\b\s*(million|thousand)?", text, re.I):
            out.append(n * ({"million": 1e6, "thousand": 1e3}.get((m[1] or "").lower(), 1)))
    return out


def dates(text: str) -> list[str]:
    out = [f"{m[1]}-{m[2]}-{m[3]}" for m in re.finditer(r"(\d{4})-(\d\d)-(\d\d)", text)]
    for m in re.finditer(r"\b(\d{1,2})/(\d{1,2})/(\d{4}|\d\d)\b", text):
        out.append(f"{int(m[3]) + (2000 if len(m[3]) == 2 else 0)}-{int(m[1]):02d}-{int(m[2]):02d}")
    for m in re.finditer(r"\b([A-Za-z]{3,9})\.?\s+(\d{1,2})(?:st|nd|rd|th)?(?:,?\s+(\d{4}))?", text):
        if m[1][:3].lower() in MONTHS:
            out.append(f"{m[3] or '????'}-{MONTHS[m[1][:3].lower()]:02d}-{int(m[2]):02d}")
    return out


def plain(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(s).lower()).strip()


def normal(name: str, value):
    """One form for every way to write a value. None if it cannot be this field."""
    k = FIELDS[name].kind
    try:
        if value is None or str(value).strip() == "":
            return None
        if k in ("money", "count", "year"):
            n = value if isinstance(value, (int, float)) else max(amounts(str(value)))
            return int(round(n)) if n > 0 and (k != "year" or 1800 < n < 2100) else None
        if k == "date":
            return date.fromisoformat(dates(str(value))[0]).isoformat()
        if k == "id":
            d = re.sub(r"\D", "", str(value))
            return (f"{d[:2]}-{d[2:]}" if len(d) == 9 else None) if name == "fein" else (d[:5] if len(d) in (5, 9) else None)
        if name == "entity":
            p = plain(value)
            return next((v for w, v in (("limited liability", "LLC"), ("llc", "LLC"), ("corp", "Corporation"), ("inc", "Corporation"), ("partner", "Partnership"), ("sole", "Sole proprietor"), ("proprietor", "Sole proprietor")) if w in p), None)
        return str(value).strip()
    except (ValueError, IndexError):
        return None


def equal(name: str, a, b) -> bool:
    if a is None or b is None:
        return a is b
    if FIELDS[name].kind != "text":
        return a == b
    short = lambda s: re.sub(r"\b(street|st|avenue|ave|road|rd|drive|dr|boulevard|blvd|insurance|company|co|mutual|group)\b", "", plain(s)).split()
    return short(a) == short(b)


def inside(name: str, value, quote: str) -> bool:
    """Does the quote really say this value?"""
    k = FIELDS[name].kind
    if k in ("money", "count", "year"):
        return any(abs(x - value) < .5 for x in amounts(quote))
    if k == "date":
        return any(d == value or (d.startswith("????") and d[4:] == value[4:]) for d in dates(quote))
    if k == "id":
        return re.sub(r"\D", "", value) in re.sub(r"\D", "", quote)
    if name == "entity":
        return normal(name, quote) == value
    return plain(value) in plain(quote)
