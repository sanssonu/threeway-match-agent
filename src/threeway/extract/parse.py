"""Tolerant parsing of messy OCR/VLM strings into Decimal and date."""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

_DATE_FORMATS = ("%Y-%m-%d", "%d/%m/%Y", "%B %d, %Y", "%d-%m-%Y", "%m/%d/%Y", "%d %b %Y")


def to_decimal(v: object) -> Decimal | None:
    """'1,234.50', '$ 12', '1.234,50' (EU) -> Decimal; None if not parseable."""
    if v is None:
        return None
    if isinstance(v, int | float | Decimal):
        return Decimal(str(v))
    s = re.sub(r"[^\d,.\-]", "", str(v))
    if not s or s in "-.,":
        return None
    if "," in s and "." in s:
        s = (
            s.replace(",", "")
            if s.rfind(".") > s.rfind(",")
            else s.replace(".", "").replace(",", ".")
        )
    elif "," in s:
        head, _, tail = s.rpartition(",")
        s = head.replace(",", "") + "." + tail if len(tail) <= 2 else s.replace(",", "")
    try:
        return Decimal(s)
    except InvalidOperation:
        return None


def to_date(v: object) -> date | None:
    if isinstance(v, date):
        return v
    if not v:
        return None
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(str(v).strip(), fmt).date()
        except ValueError:
            continue
    return None
