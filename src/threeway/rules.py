"""Deterministic decision engine: the only component allowed to approve payment.

Takes already-extracted PO / GRN / Invoice plus a line alignment, applies tolerances from
``config/tolerances.yaml`` and returns a status with reason codes and evidence. No LLM involved.

Reason codes are either *blocking* (force EXCEPTION) or *informational* (logged, still APPROVE).
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

import yaml
from rapidfuzz import fuzz

from threeway.normalize import normalize_doc_number, normalize_vendor
from threeway.schemas import (
    GoodsReceipt,
    Invoice,
    LineAlignment,
    LineItem,
    MatchResult,
    PurchaseOrder,
    Status,
)

BLOCKING = {
    "PRICE_VARIANCE",
    "QTY_OVERBILLED",
    "OVER_RECEIPT",
    "EXTRA_LINE",
    "TAX_ERROR",
    "TOTAL_MISMATCH",
    "DUPLICATE_INVOICE",
}
INFORMATIONAL = {"SHORT_SHIPMENT", "MISSING_LINE"}

DEFAULT_CONFIG = Path(__file__).resolve().parents[2] / "config" / "tolerances.yaml"


@dataclass(frozen=True)
class Tolerances:
    price_variance_pct: Decimal = Decimal("2.0")
    qty_over_abs: Decimal = Decimal("0")
    over_receipt_abs: Decimal = Decimal("0")
    tax_abs: Decimal = Decimal("0.05")
    total_abs: Decimal = Decimal("0.05")
    # routing thresholds (used by pipeline.py): below these an APPROVE becomes NEEDS_REVIEW
    min_alignment_score: Decimal = Decimal("0.60")
    min_fallback_link_score: Decimal = Decimal("0.75")
    min_doc_confidence: Decimal = Decimal("0.80")
    # when True, an EXCEPTION on a low-confidence document is routed to NEEDS_REVIEW instead
    downgrade_low_conf_exceptions: bool = False

    @classmethod
    def from_yaml(cls, path: Path = DEFAULT_CONFIG) -> Tolerances:
        raw = yaml.safe_load(path.read_text()) or {}
        return cls(**{k: v if isinstance(v, bool) else Decimal(str(v)) for k, v in raw.items()})


def alignments_from_links(
    links: list[tuple[int | None, int | None, int | None]],
) -> list[LineAlignment]:
    """Oracle alignment from ground-truth ``line_links`` (until the real matcher exists)."""
    return [
        LineAlignment(po_line=p, grn_line=g, invoice_line=i, method="oracle") for p, g, i in links
    ]


def _by_no(lines: list[LineItem]) -> dict[int, LineItem]:
    return {ln.line_no: ln for ln in lines}


def _same_vendor(a: str, b: str) -> bool:
    """Equal after normalising, or one name contains the other's words. A VLM often reads the
    address into the vendor name ('Sunrise Traders No. 7, 3rd Cross...'); an exact comparison
    would then miss a duplicate and approve it."""
    na, nb = normalize_vendor(a), normalize_vendor(b)
    return bool(na and nb) and (na == nb or fuzz.token_set_ratio(na, nb) >= 95)


def find_duplicate(invoice: Invoice, prior_invoices: list[Invoice]) -> Invoice | None:
    """A prior invoice that is the same bill. Either the same (tolerantly matched) vendor with the
    same invoice number, or the same total on the same date; or, whatever the vendor reads as,
    the same number AND total AND date (a misread vendor must never hide a duplicate)."""
    number = normalize_doc_number(invoice.doc_number)
    for prior in prior_invoices:
        same_number = normalize_doc_number(prior.doc_number) == number
        same_amount_date = prior.total == invoice.total and prior.issue_date == invoice.issue_date
        if same_number and same_amount_date:
            return prior
        if _same_vendor(prior.vendor.name, invoice.vendor.name) and (
            same_number or same_amount_date
        ):
            return prior
    return None


def evaluate(
    po: PurchaseOrder,
    grn: GoodsReceipt,
    invoice: Invoice,
    alignments: list[LineAlignment],
    prior_invoices: list[Invoice] | None = None,
    tol: Tolerances | None = None,
) -> MatchResult:
    tol = tol or Tolerances.from_yaml()
    po_l, grn_l, inv_l = _by_no(po.lines), _by_no(grn.lines), _by_no(invoice.lines)
    codes: set[str] = set()
    evidence: dict[str, list[dict[str, object]]] = {}

    def flag(code: str, **info: object) -> None:
        codes.add(code)
        evidence.setdefault(code, []).append({k: str(v) for k, v in info.items()})

    # --- line-level rules -------------------------------------------------------------
    for a in alignments:
        po_ln = po_l.get(a.po_line) if a.po_line is not None else None
        grn_ln = grn_l.get(a.grn_line) if a.grn_line is not None else None
        inv_ln = inv_l.get(a.invoice_line) if a.invoice_line is not None else None

        if inv_ln is not None and po_ln is None:
            flag("EXTRA_LINE", invoice_line=inv_ln.line_no, sku=inv_ln.sku)
            continue
        if po_ln is not None and inv_ln is None:
            if grn_ln is None:
                flag("MISSING_LINE", po_line=po_ln.line_no, sku=po_ln.sku)
            continue
        if po_ln is None or inv_ln is None:
            continue

        if po_ln.unit_price and inv_ln.unit_price is not None:
            pct = abs(inv_ln.unit_price - po_ln.unit_price) / po_ln.unit_price * 100
            if pct > tol.price_variance_pct:
                flag(
                    "PRICE_VARIANCE",
                    invoice_line=inv_ln.line_no,
                    po_price=po_ln.unit_price,
                    invoice_price=inv_ln.unit_price,
                    pct=round(pct, 2),
                )

        received = grn_ln.quantity if grn_ln is not None else Decimal(0)
        if inv_ln.quantity > received + tol.qty_over_abs:
            flag(
                "QTY_OVERBILLED",
                invoice_line=inv_ln.line_no,
                invoiced=inv_ln.quantity,
                received=received,
            )
        if received > po_ln.quantity + tol.over_receipt_abs:
            # Received more than ordered: needs a human (PO amendment / return), and it is also
            # how an OCR misread on the GRN would hide an over-billing.
            flag(
                "OVER_RECEIPT",
                po_line=po_ln.line_no,
                ordered=po_ln.quantity,
                received=received,
            )
        if received < po_ln.quantity:
            flag(
                "SHORT_SHIPMENT",
                po_line=po_ln.line_no,
                ordered=po_ln.quantity,
                received=received,
            )

    # --- invoice arithmetic -----------------------------------------------------------
    line_sum = sum((ln.line_total or Decimal(0) for ln in invoice.lines), Decimal(0))
    for ln in invoice.lines:
        if ln.unit_price is not None and ln.line_total is not None:
            if abs(ln.quantity * ln.unit_price - ln.line_total) > tol.total_abs:
                flag("TOTAL_MISMATCH", invoice_line=ln.line_no, reason="qty x price != line_total")
    if abs(line_sum - invoice.subtotal) > tol.total_abs:
        flag(
            "TOTAL_MISMATCH",
            reason="sum(lines) != subtotal",
            lines=line_sum,
            subtotal=invoice.subtotal,
        )
    if abs(invoice.subtotal + invoice.tax_total - invoice.total) > tol.total_abs:
        flag("TOTAL_MISMATCH", reason="subtotal + tax != total", total=invoice.total)

    # Tax check. Prefer per-line rates when the document prints them. Many invoices print only a
    # header tax total, so with no line rates we compare against the PO's effective tax rate
    # instead (a real invoice should tax the same goods at the rate the PO agreed).
    rated = [ln for ln in invoice.lines if ln.tax_rate is not None]
    if rated:
        expected_tax = sum(
            ((ln.line_total or Decimal(0)) * (ln.tax_rate or Decimal(0)) / 100 for ln in rated),
            Decimal(0),
        )
        allowed = tol.tax_abs
        basis = "line rates"
    elif po.subtotal:
        expected_tax = invoice.subtotal * po.tax_total / po.subtotal
        # the PO's own tax is rounded to the cent; scale that rounding by the subtotal ratio
        allowed = tol.tax_abs + Decimal("0.005") * max(Decimal(1), invoice.subtotal / po.subtotal)
        basis = "PO effective rate"
    else:
        expected_tax, allowed, basis = invoice.tax_total, tol.tax_abs, "none"
    if abs(expected_tax - invoice.tax_total) > allowed:
        flag("TAX_ERROR", stated=invoice.tax_total, recomputed=round(expected_tax, 2), basis=basis)

    # --- duplicate detection ----------------------------------------------------------
    dup = find_duplicate(invoice, prior_invoices or [])
    if dup is not None:
        flag("DUPLICATE_INVOICE", prior_invoice=dup.doc_number)

    status = Status.EXCEPTION if codes & BLOCKING else Status.APPROVE
    return MatchResult(
        status=status,
        reason_codes=sorted(codes),
        line_alignments=alignments,
        evidence=dict(evidence),
    )
