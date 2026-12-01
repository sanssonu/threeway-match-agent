"""Core Pydantic models shared by the generator, extractors, matcher and rules engine.

Money uses ``Decimal`` so arithmetic checks (qty * price == line_total) are exact.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class DocType(StrEnum):
    PO = "PO"
    GRN = "GRN"
    INVOICE = "INVOICE"
    OTHER = "OTHER"


class Currency(StrEnum):
    INR = "INR"
    USD = "USD"
    EUR = "EUR"


class Status(StrEnum):
    APPROVE = "APPROVE"
    EXCEPTION = "EXCEPTION"
    NEEDS_REVIEW = "NEEDS_REVIEW"


class Discrepancy(StrEnum):
    """Planted discrepancy types (ground-truth labels for the synthetic set)."""

    CLEAN = "CLEAN"
    PRICE_VARIANCE = "PRICE_VARIANCE"
    QTY_OVERBILLED = "QTY_OVERBILLED"
    SHORT_SHIPMENT = "SHORT_SHIPMENT"
    EXTRA_LINE = "EXTRA_LINE"
    MISSING_LINE = "MISSING_LINE"
    TAX_ERROR = "TAX_ERROR"
    TOTAL_MISMATCH = "TOTAL_MISMATCH"
    DUPLICATE_INVOICE = "DUPLICATE_INVOICE"
    MISSING_PO_REF = "MISSING_PO_REF"
    DESCRIPTION_DRIFT = "DESCRIPTION_DRIFT"


class _Base(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Party(_Base):
    name: str
    tax_id: str | None = None
    address: str | None = None


class LineItem(_Base):
    line_no: int
    sku: str | None = None
    description: str
    quantity: Decimal
    uom: str = "EA"
    unit_price: Decimal | None = None  # GRNs normally carry no price
    line_total: Decimal | None = None
    tax_rate: Decimal | None = None  # percent, e.g. 18 for 18%


class _Document(_Base):
    doc_number: str
    vendor: Party
    buyer: Party
    issue_date: date
    currency: Currency = Currency.USD
    lines: list[LineItem] = Field(default_factory=list)


class PurchaseOrder(_Document):
    doc_type: DocType = DocType.PO
    subtotal: Decimal
    tax_total: Decimal
    total: Decimal
    payment_terms: str | None = None


class GoodsReceipt(_Document):
    doc_type: DocType = DocType.GRN
    po_reference: str | None = None


class Invoice(_Document):
    doc_type: DocType = DocType.INVOICE
    po_reference: str | None = None
    subtotal: Decimal
    tax_total: Decimal
    total: Decimal
    payment_terms: str | None = None


class LineAlignment(_Base):
    po_line: int | None = None
    grn_line: int | None = None
    invoice_line: int | None = None
    method: str  # "sku" | "embedding" | "llm" | "unmatched"
    score: float = 1.0


class MatchResult(_Base):
    status: Status
    reason_codes: list[str] = Field(default_factory=list)
    line_alignments: list[LineAlignment] = Field(default_factory=list)
    field_confidences: dict[str, float] = Field(default_factory=dict)
    explanation: str = ""
    evidence: dict[str, object] = Field(default_factory=dict)


class GroundTruth(_Base):
    """Per-triplet label written next to the rendered documents."""

    triplet_id: str
    seed: int
    discrepancies: list[Discrepancy]
    expected_status: Status
    expected_reason_codes: list[str]
    po: PurchaseOrder
    grn: GoodsReceipt
    invoice: Invoice
    # line_no mappings per document: (po_line, grn_line, invoice_line); None = absent
    line_links: list[tuple[int | None, int | None, int | None]]
    prior_invoices: list[Invoice] = Field(default_factory=list)  # for DUPLICATE_INVOICE
    layouts: dict[str, str]  # doc type -> template name
    degradation: str  # clean | scanned | photo
