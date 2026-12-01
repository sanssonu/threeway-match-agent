"""Baseline A: Amazon Textract AnalyzeExpense (SummaryFields + LineItemGroups)."""

from __future__ import annotations

import time
from decimal import Decimal
from pathlib import Path

from threeway.extract.base import ExtractionResult, image_bytes
from threeway.extract.parse import to_date, to_decimal
from threeway.schemas import (
    Currency,
    DocType,
    GoodsReceipt,
    Invoice,
    LineItem,
    Party,
    PurchaseOrder,
)

_MODELS = {DocType.PO: PurchaseOrder, DocType.GRN: GoodsReceipt, DocType.INVOICE: Invoice}


def _summary(resp: dict) -> dict[str, tuple[str, float]]:
    """Type -> (text, confidence 0..1); first occurrence of each type wins."""
    out: dict[str, tuple[str, float]] = {}
    for d in resp.get("ExpenseDocuments", []):
        for f in d.get("SummaryFields", []):
            t = f.get("Type", {}).get("Text")
            v = f.get("ValueDetection", {})
            if t and v.get("Text") and t not in out:
                out[t] = (v["Text"], v.get("Confidence", 0.0) / 100)
    return out


def _lines(resp: dict) -> list[LineItem]:
    lines: list[LineItem] = []
    for d in resp.get("ExpenseDocuments", []):
        for g in d.get("LineItemGroups", []):
            for item in g.get("LineItems", []):
                f = {
                    x["Type"]["Text"]: x["ValueDetection"]["Text"]
                    for x in item.get("LineItemExpenseFields", [])
                    if x.get("ValueDetection", {}).get("Text") and "Type" in x
                }
                qty = to_decimal(f.get("QUANTITY"))
                if qty is None and not f.get("ITEM"):
                    continue
                lines.append(
                    LineItem(
                        line_no=len(lines) + 1,
                        sku=f.get("PRODUCT_CODE"),
                        description=f.get("ITEM", ""),
                        quantity=qty if qty is not None else Decimal(0),
                        unit_price=to_decimal(f.get("UNIT_PRICE")),
                        line_total=to_decimal(f.get("PRICE")),
                    )
                )
    return lines


def parse_expense(resp: dict, doc_type: DocType, engine: str = "textract") -> ExtractionResult:
    s = _summary(resp)
    text = lambda k: s[k][0] if k in s else None  # noqa: E731
    conf = {k: v[1] for k, v in s.items()}
    cur_hit = next((c for c in Currency if any(c.value in v[0] for v in s.values())), None)
    common = dict(
        doc_number=text("INVOICE_RECEIPT_ID") or "",
        currency=cur_hit or Currency.USD,
        vendor=Party(name=text("VENDOR_NAME") or "", address=text("VENDOR_ADDRESS")),
        buyer=Party(name=text("RECEIVER_NAME") or "", address=text("RECEIVER_ADDRESS")),
        issue_date=to_date(text("INVOICE_RECEIPT_DATE")) or to_date("1970-01-01"),
        lines=_lines(resp),
    )
    if doc_type == DocType.GRN:
        doc = GoodsReceipt(**common, po_reference=text("PO_NUMBER"))
    else:
        money = dict(
            subtotal=to_decimal(text("SUBTOTAL")) or Decimal(0),
            tax_total=to_decimal(text("TAX")) or Decimal(0),
            total=to_decimal(text("TOTAL")) or Decimal(0),
            payment_terms=text("PAYMENT_TERMS"),
        )
        extra = {} if doc_type == DocType.PO else {"po_reference": text("PO_NUMBER")}
        doc = _MODELS[doc_type](**common, **money, **extra)
    return ExtractionResult(engine, doc, field_confidence=conf, raw=resp)


class TextractExtractor:
    def __init__(self, client=None, region: str | None = None, price_per_page: float = 0.0):
        if client is None:
            import boto3

            client = boto3.client("textract", region_name=region)
        self.client = client
        self.name = "textract"
        self.price = price_per_page  # set from the current pricing page; not hard-coded

    def extract(self, path: Path, doc_type: DocType) -> ExtractionResult:
        data, _ = image_bytes(path)
        t0 = time.perf_counter()
        try:
            resp = self.client.analyze_expense(Document={"Bytes": data})
        except Exception as e:
            return ExtractionResult(
                self.name, None, latency_s=time.perf_counter() - t0, error=repr(e)
            )
        res = parse_expense(resp, doc_type, self.name)
        res.latency_s, res.cost_usd = time.perf_counter() - t0, self.price
        return res
