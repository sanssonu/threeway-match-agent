"""Line-item alignment across PO / GRN / Invoice.

Strategy (cheapest, most reliable signal first):
1. Exact SKU match, when both lines carry the same unique SKU.
2. For the remaining lines, build a score matrix from description similarity, quantity and unit
   price agreement, then solve the 1:1 assignment with the Hungarian algorithm.
   Pairs scoring below ``threshold`` stay unmatched (this is how EXTRA_LINE / MISSING_LINE show up).

The PO is the anchor: GRN and invoice lines are each aligned to PO lines, then merged by PO line.
Description similarity is injectable: the default is lexical (rapidfuzz); swap in an embedding
function (e.g. Bedrock Titan) later without touching the matcher. Quantity and price are strong
signals precisely when descriptions drift, so they carry most of the weight.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from decimal import Decimal

import numpy as np
from rapidfuzz import fuzz
from scipy.optimize import linear_sum_assignment

from threeway.schemas import GoodsReceipt, Invoice, LineAlignment, LineItem, PurchaseOrder

Similarity = Callable[[str, str], float]  # returns 0..1

THRESHOLD = 0.40  # swept 0.35-0.55 on a no-SKU stress set; 0.40 is the highest with no regressions


def lexical_similarity(a: str, b: str) -> float:
    return fuzz.token_set_ratio(a.lower(), b.lower()) / 100


def _closeness(a: Decimal, b: Decimal) -> float:
    if a == b:
        return 1.0
    big = max(abs(a), abs(b))
    return float(max(Decimal(0), 1 - abs(a - b) / big)) if big else 1.0


def _score(anchor: LineItem, other: LineItem, sim: Similarity) -> float:
    desc = sim(anchor.description, other.description)
    qty = _closeness(anchor.quantity, other.quantity)
    if anchor.unit_price is not None and other.unit_price is not None:
        # prices are compared strictly: a 5% price variance should still align the lines
        price = max(0.0, 1 - 10 * (1 - _closeness(anchor.unit_price, other.unit_price)))
        return 0.4 * desc + 0.3 * qty + 0.3 * price
    return 0.5 * desc + 0.5 * qty


def _align_to_po(
    po_lines: list[LineItem],
    other: list[LineItem],
    sim: Similarity,
    threshold: float,
) -> tuple[dict[int, int], dict[tuple[int, int], tuple[str, float]]]:
    """Return ({po_line_no: other_line_no}, {(po, other): (method, score)})."""
    pairs: dict[int, int] = {}
    info: dict[tuple[int, int], tuple[str, float]] = {}

    po_sku = Counter(ln.sku for ln in po_lines if ln.sku)
    ot_sku = Counter(ln.sku for ln in other if ln.sku)
    other_by_sku = {ln.sku: ln for ln in other if ln.sku}
    for p in po_lines:
        if p.sku and po_sku[p.sku] == 1 and ot_sku[p.sku] == 1:
            o = other_by_sku[p.sku]
            pairs[p.line_no] = o.line_no
            info[(p.line_no, o.line_no)] = ("sku", 1.0)

    rest_po = [p for p in po_lines if p.line_no not in pairs]
    used = set(pairs.values())
    rest_ot = [o for o in other if o.line_no not in used]
    if rest_po and rest_ot:
        m = np.array([[_score(p, o, sim) for o in rest_ot] for p in rest_po])
        rows, cols = linear_sum_assignment(m, maximize=True)
        for r, c in zip(rows, cols, strict=True):
            if m[r, c] >= threshold:
                p, o = rest_po[r], rest_ot[c]
                pairs[p.line_no] = o.line_no
                info[(p.line_no, o.line_no)] = ("similarity", float(m[r, c]))
    return pairs, info


def align_lines(
    po: PurchaseOrder,
    grn: GoodsReceipt,
    invoice: Invoice,
    sim: Similarity = lexical_similarity,
    threshold: float = THRESHOLD,
) -> list[LineAlignment]:
    g_pairs, g_info = _align_to_po(po.lines, grn.lines, sim, threshold)
    i_pairs, i_info = _align_to_po(po.lines, invoice.lines, sim, threshold)

    out: list[LineAlignment] = []
    for p in po.lines:
        g, i = g_pairs.get(p.line_no), i_pairs.get(p.line_no)
        scored = [info[(p.line_no, x)] for info, x in ((g_info, g), (i_info, i)) if x is not None]
        method = "unmatched"
        score = 1.0
        if scored:
            method = "sku" if all(m == "sku" for m, _ in scored) else "similarity"
            score = min(s for _, s in scored)
        out.append(
            LineAlignment(po_line=p.line_no, grn_line=g, invoice_line=i, method=method, score=score)
        )
    for g_ln in grn.lines:
        if g_ln.line_no not in g_pairs.values():
            out.append(LineAlignment(grn_line=g_ln.line_no, method="unmatched"))
    for i_ln in invoice.lines:
        if i_ln.line_no not in i_pairs.values():
            out.append(LineAlignment(invoice_line=i_ln.line_no, method="unmatched"))
    return out
