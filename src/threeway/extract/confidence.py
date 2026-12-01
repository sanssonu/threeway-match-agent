"""Confidence for extracted documents (raw VLM output has none, so we derive it).

Signals: arithmetic consistency, format validity, cross-engine agreement, native engine score.
Each check returns a score in [0, 1]; ``document_confidence`` takes the minimum of the checks
so a single failed invariant caps the whole document (conservative: models read, rules decide).
"""

from __future__ import annotations

import re
from decimal import Decimal

from threeway.extract.base import Doc
from threeway.normalize import normalize_doc_number, normalize_vendor
from threeway.schemas import GoodsReceipt

PO_RE = re.compile(r"^[A-Z]{2,4}-?\d{4,}$")
CRITICAL_AGREEMENT = ("line_values", "total")  # fields where any disagreement caps confidence
TOL = Decimal("0.02")  # absolute tolerance for rounding


def _close(a: Decimal | None, b: Decimal | None, tol: Decimal = TOL) -> bool:
    return a is not None and b is not None and abs(a - b) <= tol


def arithmetic_checks(doc: Doc) -> dict[str, bool]:
    """Pass/fail per invariant. GRNs have no money so only priced docs are checked."""
    if isinstance(doc, GoodsReceipt):
        return {}
    res: dict[str, bool] = {}
    priced = [ln for ln in doc.lines if ln.unit_price is not None and ln.line_total is not None]
    res["line_math"] = (
        all(_close(ln.quantity * ln.unit_price, ln.line_total, Decimal("0.05")) for ln in priced)
        if priced
        else False
    )
    res["subtotal"] = _close(
        sum((ln.line_total or Decimal(0) for ln in doc.lines), Decimal(0)), doc.subtotal
    )
    res["total"] = _close(doc.subtotal + doc.tax_total, doc.total)
    return res


def format_checks(doc: Doc) -> dict[str, bool]:
    res = {
        "has_number": bool(doc.doc_number.strip()),
        "has_vendor": bool(doc.vendor.name.strip()),
        "has_lines": len(doc.lines) > 0,
        "date_sane": 2000 <= doc.issue_date.year <= 2100,
    }
    ref = getattr(doc, "po_reference", None)
    if ref:
        res["po_ref_format"] = bool(PO_RE.match(ref))
    return res


def _line_values(doc: Doc) -> list[tuple]:
    return sorted((ln.quantity, ln.unit_price or Decimal(-1)) for ln in doc.lines)


def field_agreement(a: Doc, b: Doc) -> dict[str, bool]:
    """Cross-engine agreement (e.g. two VLMs, or a VLM and BDA) on header fields and on every
    line's quantity and unit price, the values a misread digit would corrupt."""
    res = {
        "doc_number": normalize_doc_number(a.doc_number) == normalize_doc_number(b.doc_number),
        "issue_date": a.issue_date == b.issue_date,
        "vendor": normalize_vendor(a.vendor.name) == normalize_vendor(b.vendor.name),
        "n_lines": len(a.lines) == len(b.lines),
        "line_values": _line_values(a) == _line_values(b),
    }
    if not isinstance(a, GoodsReceipt) and not isinstance(b, GoodsReceipt):
        res["total"] = _close(a.total, b.total)
    return res


def document_confidence(doc: Doc, other: Doc | None = None) -> tuple[float, dict[str, float]]:
    """Return (score, per-signal breakdown). Fraction passed per signal group; score = min."""
    groups: dict[str, dict[str, bool]] = {
        "arithmetic": arithmetic_checks(doc),
        "format": format_checks(doc),
    }
    if other is not None:
        groups["agreement"] = field_agreement(doc, other)
    breakdown = {g: (sum(c.values()) / len(c)) for g, c in groups.items() if c}
    agree = groups.get("agreement")
    if agree and not all(agree.get(k, True) for k in CRITICAL_AGREEMENT):
        breakdown["agreement"] = 0.0  # a disagreement on money or quantities is never minor
    return (min(breakdown.values()) if breakdown else 0.0), breakdown
