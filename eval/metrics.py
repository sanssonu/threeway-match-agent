"""Extraction metrics: header exact-match accuracy and DocILE-style line-item F1."""

from __future__ import annotations

from decimal import Decimal

import numpy as np
from rapidfuzz import fuzz
from scipy.optimize import linear_sum_assignment

from threeway.extract.base import Doc
from threeway.schemas import GoodsReceipt, LineItem

HEADER_FIELDS = [
    "doc_number",
    "po_reference",
    "vendor",
    "buyer",
    "issue_date",
    "currency",
    "subtotal",
    "tax_total",
    "total",
]


def _hv(doc: Doc, f: str):
    if f in ("vendor", "buyer"):
        return getattr(doc, f).name.strip().lower()
    if isinstance(doc, GoodsReceipt) and f in ("subtotal", "tax_total", "total"):
        return None
    v = getattr(doc, f, None)
    return v.strip() if isinstance(v, str) else v


def header_accuracy(pred: Doc | None, truth: Doc) -> dict[str, bool]:
    """Per-field exact match (strings stripped; vendor/buyer case-insensitive)."""
    out = {}
    for f in HEADER_FIELDS:
        t = _hv(truth, f)
        if t is None and not hasattr(truth, f) and f not in ("vendor", "buyer"):
            continue
        if isinstance(truth, GoodsReceipt) and f in ("subtotal", "tax_total", "total"):
            continue
        out[f] = pred is not None and _hv(pred, f) == t
    return out


def _num_eq(a: Decimal | None, b: Decimal | None, tol: str = "0.01") -> bool:
    return (a is None and b is None) or (
        a is not None and b is not None and abs(a - b) <= Decimal(tol)
    )


def _line_correct(p: LineItem, t: LineItem) -> bool:
    desc_ok = (p.sku is not None and p.sku == t.sku) or fuzz.token_set_ratio(
        p.description.lower(), t.description.lower()
    ) >= 70
    return (
        desc_ok
        and _num_eq(p.quantity, t.quantity)
        and _num_eq(p.unit_price, t.unit_price)
        and _num_eq(p.line_total, t.line_total)
    )


def line_item_f1(pred: Doc | None, truth: Doc) -> dict[str, float]:
    """Align predicted to true lines (Hungarian on description similarity); a pair counts as a
    true positive only if description AND quantity AND price fields all match."""
    tl, pl = truth.lines, (pred.lines if pred else [])
    if not tl and not pl:
        return {"precision": 1.0, "recall": 1.0, "f1": 1.0}
    tp = 0
    if tl and pl:
        sim = np.array(
            [
                [
                    fuzz.token_set_ratio(p.description.lower(), t.description.lower())
                    + (100 if p.sku and p.sku == t.sku else 0)
                    for t in tl
                ]
                for p in pl
            ]
        )
        rows, cols = linear_sum_assignment(-sim)
        tp = sum(_line_correct(pl[r], tl[c]) for r, c in zip(rows, cols, strict=True))
    precision = tp / len(pl) if pl else 0.0
    recall = tp / len(tl) if tl else 0.0
    f1 = 2 * precision * recall / (precision + recall) if tp else 0.0
    return {"precision": precision, "recall": recall, "f1": f1}
