"""Document linking: decide which PO an invoice / GRN belongs to.

1. If the document carries a PO reference, match it (normalised). A reference that points at no
   known PO is *not* silently re-linked elsewhere: that is a real anomaly, so we return unlinked.
2. With no reference (MISSING_PO_REF), fall back to a scored search over candidate POs:
   vendor (hard gate), line overlap, amount, and a date window. Linking is refused when the best
   score is low or the runner-up is too close, so ambiguity goes to a human instead of a guess.
"""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

from pydantic import BaseModel
from rapidfuzz import fuzz

from threeway.normalize import canonical_ref, normalize_vendor
from threeway.schemas import GoodsReceipt, Invoice, PurchaseOrder

VENDOR_GATE = 0.85
MIN_SCORE = 0.60
MIN_MARGIN = 0.10
MAX_DAYS_AFTER_PO = 180


class LinkResult(BaseModel):
    po: PurchaseOrder | None
    method: str  # "reference" | "fallback" | "none"
    score: float = 0.0
    reason: str = ""  # why unlinked / how the fallback decided


def _vendor_sim(a: Invoice | GoodsReceipt, po: PurchaseOrder) -> float:
    if a.vendor.tax_id and po.vendor.tax_id and a.vendor.tax_id == po.vendor.tax_id:
        return 1.0
    return (
        fuzz.token_sort_ratio(normalize_vendor(a.vendor.name), normalize_vendor(po.vendor.name))
        / 100
    )


def _line_overlap(doc: Invoice | GoodsReceipt, po: PurchaseOrder) -> float:
    """Share of the document's lines that also appear on the PO (SKU, else description)."""
    if not doc.lines:
        return 0.0
    po_skus = {ln.sku for ln in po.lines if ln.sku}
    hits = 0.0
    for ln in doc.lines:
        if ln.sku and ln.sku in po_skus:
            hits += 1
        else:
            best = max(
                (
                    fuzz.token_set_ratio(ln.description.lower(), p.description.lower()) / 100
                    for p in po.lines
                ),
                default=0.0,
            )
            hits += best if best >= 0.7 else 0.0
    return hits / max(len(doc.lines), len(po.lines))


def _amount_sim(doc: Invoice | GoodsReceipt, po: PurchaseOrder) -> float | None:
    if not isinstance(doc, Invoice):
        return None  # GRNs carry no amounts
    rel = abs(doc.total - po.total) / po.total if po.total else Decimal(1)
    return float(max(Decimal(0), 1 - rel * 5))


def _date_sim(doc: Invoice | GoodsReceipt, po: PurchaseOrder) -> float:
    delta = doc.issue_date - po.issue_date
    if delta < timedelta(0) or delta.days > MAX_DAYS_AFTER_PO:
        return 0.0
    return 1.0 - delta.days / (2 * MAX_DAYS_AFTER_PO)


def _score(doc: Invoice | GoodsReceipt, po: PurchaseOrder) -> float:
    lines, date_s, amount = _line_overlap(doc, po), _date_sim(doc, po), _amount_sim(doc, po)
    if amount is None:
        return 0.7 * lines + 0.3 * date_s
    return 0.4 * lines + 0.4 * amount + 0.2 * date_s


def link_to_po(doc: Invoice | GoodsReceipt, pos: list[PurchaseOrder]) -> LinkResult:
    ref = canonical_ref(doc.po_reference)
    if ref is not None:
        for po in pos:
            if canonical_ref(po.doc_number) == ref:
                return LinkResult(po=po, method="reference", score=1.0)
        return LinkResult(
            po=None, method="none", reason=f"PO reference {doc.po_reference!r} not found"
        )

    scored = sorted(
        ((_score(doc, po), po) for po in pos if _vendor_sim(doc, po) >= VENDOR_GATE),
        key=lambda t: t[0],
        reverse=True,
    )
    if not scored:
        return LinkResult(po=None, method="none", reason="no PO from a matching vendor")
    best, po = scored[0]
    runner_up = scored[1][0] if len(scored) > 1 else 0.0
    if best < MIN_SCORE:
        return LinkResult(
            po=None, method="none", score=best, reason=f"best score {best:.2f} too low"
        )
    if best - runner_up < MIN_MARGIN:
        return LinkResult(
            po=None, method="none", score=best,
            reason=f"ambiguous: {best:.2f} vs runner-up {runner_up:.2f}",
        )  # fmt: skip
    return LinkResult(po=po, method="fallback", score=best, reason="vendor+lines+amount+date")


def link_documents(
    invoice: Invoice, pos: list[PurchaseOrder], grns: list[GoodsReceipt]
) -> tuple[LinkResult, GoodsReceipt | None]:
    """Link an invoice to its PO, then pick the GRN that belongs to the same PO."""
    inv_link = link_to_po(invoice, pos)
    if inv_link.po is None:
        return inv_link, None
    for grn in grns:
        grn_link = link_to_po(grn, pos)
        if grn_link.po is not None and grn_link.po.doc_number == inv_link.po.doc_number:
            return inv_link, grn
    return inv_link, None
