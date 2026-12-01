"""Normalisation helpers: make values from different documents comparable.

Extraction returns whatever the page says ("Apex Industrial Supplies Pvt. Ltd.", "1.234,50",
"PO 730099"). Everything downstream (linking, matching, duplicate detection) compares the
normalised forms, never the raw strings.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

_LEGAL_SUFFIXES = {
    "ltd", "limited", "pvt", "private", "inc", "incorporated", "llc", "llp", "corp",
    "corporation", "co", "company", "gmbh", "ag", "sa", "sarl", "plc", "bv", "srl",
}  # fmt: skip

_UOM_SYNONYMS = {
    "EA": {"EA", "EACH", "PC", "PCS", "PIECE", "PIECES", "NOS", "NO", "UNIT", "UNITS"},
    "BOX": {"BOX", "BOXES", "BX", "CARTON", "CTN"},
    "KG": {"KG", "KGS", "KILO", "KILOS", "KILOGRAM", "KILOGRAMS"},
    "M": {"M", "MTR", "MTRS", "METER", "METRE", "METERS", "METRES"},
    "SET": {"SET", "SETS", "KIT"},
}
_UOM_LOOKUP = {alias: canon for canon, aliases in _UOM_SYNONYMS.items() for alias in aliases}

_DATE_FORMATS_DAY_FIRST = ["%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%d %b %Y", "%d %B %Y",
                           "%b %d, %Y", "%B %d, %Y", "%d/%m/%y"]  # fmt: skip
_DATE_FORMATS_MONTH_FIRST = ["%Y-%m-%d", "%m/%d/%Y", "%m-%d-%Y", "%b %d, %Y", "%B %d, %Y",
                             "%d %b %Y", "%d %B %Y", "%m/%d/%y"]  # fmt: skip


def normalize_vendor(name: str) -> str:
    """Lowercase, drop punctuation and legal suffixes: 'Apex Industrial Supplies Pvt. Ltd.' ->
    'apex industrial supplies'."""
    s = name.lower().replace("&", " and ")
    s = re.sub(r"[^a-z0-9\s]", " ", s)
    tokens = [t for t in s.split() if t not in _LEGAL_SUFFIXES]
    return " ".join(tokens)


def normalize_doc_number(value: str | None) -> str | None:
    """'PO-730099', 'po 730099', 'PO730099' all become 'PO730099'."""
    if value is None:
        return None
    s = re.sub(r"[^A-Za-z0-9]", "", value).upper()
    return s or None


_REF_RE = re.compile(r"([A-Za-z]{1,6})[\s#:/.\-]*(\d{3,})")


def canonical_ref(value: str | None) -> str | None:
    """Reference number with label decoration removed: 'REF PO-167074', 'PO # PO-362658' and
    'po 167074' all reduce to the bare reference ('PO167074'). Falls back to plain normalising."""
    if value is None:
        return None
    m = _REF_RE.search(value)
    if m:
        return f"{m.group(1).upper()}{m.group(2)}"
    return normalize_doc_number(value)


def normalize_uom(value: str | None) -> str | None:
    if value is None:
        return None
    key = re.sub(r"[^A-Za-z]", "", value).upper()
    return _UOM_LOOKUP.get(key, key or None)


def parse_amount(text: str) -> Decimal:
    """Parse '₹1,23,456.78', '1.234,56', '€ 1 234,56', '(12.50)' into a Decimal.

    Rule: when both separators appear the last one is the decimal point; a lone comma is a
    decimal point only if exactly 1-2 digits follow it (so '1,234' is a thousand, '12,5' is 12.5);
    a lone dot is a decimal point unless repeated.
    """
    s = text.strip()
    negative = s.startswith("(") and s.endswith(")") or s.startswith("-")
    s = re.sub(r"[^\d.,]", "", s)
    if not s:
        raise ValueError(f"no digits in amount: {text!r}")
    if "," in s and "." in s:
        dec = "," if s.rfind(",") > s.rfind(".") else "."
    elif "," in s:
        tail = s.rsplit(",", 1)[1]
        dec = "," if s.count(",") == 1 and len(tail) in (1, 2) else None
    elif "." in s:
        dec = "." if s.count(".") == 1 else None  # 1.234.567 = thousands separators
    else:
        dec = None
    if dec is None:
        digits = re.sub(r"[.,]", "", s)
    else:
        whole, frac = s.rsplit(dec, 1)
        digits = re.sub(r"[.,]", "", whole) + "." + frac
    try:
        value = Decimal(digits)
    except InvalidOperation as e:
        raise ValueError(f"cannot parse amount: {text!r}") from e
    return -value if negative else value


def parse_date(text: str, day_first: bool = True) -> date:
    """Parse the common date formats. '03/04/2026' is 3 April if ``day_first`` else 4 March."""
    s = re.sub(r"\s+", " ", text.strip()).replace("Sept", "Sep")
    formats = _DATE_FORMATS_DAY_FIRST if day_first else _DATE_FORMATS_MONTH_FIRST
    for fmt in formats:
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"unrecognised date: {text!r}")
