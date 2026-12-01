import json
from decimal import Decimal

import pytest
from eval.metrics import header_accuracy, line_item_f1

from threeway.extract.confidence import arithmetic_checks, document_confidence
from threeway.extract.parse import to_date, to_decimal
from threeway.extract.textract import parse_expense
from threeway.extract.vlm import VlmExtractor
from threeway.schemas import Discrepancy, DocType
from threeway.synth.generate import generate_triplet
from threeway.synth.render import render_triplet


@pytest.mark.parametrize(
    "raw,exp",
    [
        ("1,234.50", "1234.50"),
        ("$ 12", "12"),
        ("1.234,50", "1234.50"),
        ("1,234", "1234"),
        ("12,5", "12.5"),
        ("abc", None),
        (None, None),
    ],
)
def test_to_decimal(raw, exp):
    assert to_decimal(raw) == (Decimal(exp) if exp else None)


def test_to_date():
    assert str(to_date("04/09/2026")) == "2026-09-04"
    assert to_date("garbage") is None


def test_metrics_perfect_and_degraded():
    gt = generate_triplet(1, 0, Discrepancy.CLEAN)
    assert all(header_accuracy(gt.invoice, gt.invoice).values())
    assert line_item_f1(gt.invoice, gt.invoice)["f1"] == 1.0
    cut = gt.invoice.model_copy(update={"lines": gt.invoice.lines[:-1]})
    r = line_item_f1(cut, gt.invoice)
    assert r["precision"] == 1.0 and r["recall"] < 1.0
    assert header_accuracy(None, gt.invoice)["total"] is False


def test_confidence_flags_arithmetic_errors():
    clean = generate_triplet(1, 0, Discrepancy.CLEAN).invoice
    assert all(arithmetic_checks(clean).values())
    bad = generate_triplet(1, 0, Discrepancy.TOTAL_MISMATCH).invoice
    assert not arithmetic_checks(bad)["total"]
    s_clean, _ = document_confidence(clean, clean)
    s_bad, _ = document_confidence(bad, clean)
    assert s_clean == 1.0 and s_bad < s_clean


class FakeBedrock:
    def __init__(self, payload):
        self.payload, self.calls = payload, []

    def converse(self, **kw):
        self.calls.append(kw)
        return {
            "output": {"message": {"content": [{"toolUse": {"input": self.payload}}]}},
            "usage": {"inputTokens": 2000, "outputTokens": 500},
        }


def test_vlm_extractor_roundtrip(tmp_path):
    gt = generate_triplet(1, 0, Discrepancy.CLEAN, "clean")
    files = render_triplet(gt, tmp_path)
    payload = json.loads(gt.invoice.model_dump_json())
    fake = FakeBedrock(payload)
    ex = VlmExtractor("test-model", client=fake, price_in_per_mtok=3.0, price_out_per_mtok=15.0)
    res = ex.extract(tmp_path / gt.triplet_id / files["INVOICE"], DocType.INVOICE)
    assert res.error is None and res.doc == gt.invoice
    assert res.cost_usd == pytest.approx((2000 * 3 + 500 * 15) / 1e6)
    assert fake.calls[0]["toolConfig"]["toolChoice"] == {"tool": {"name": "record_document"}}


def test_vlm_extractor_reports_bad_output(tmp_path):
    gt = generate_triplet(1, 0, Discrepancy.CLEAN, "clean")
    files = render_triplet(gt, tmp_path)
    res = VlmExtractor("m", client=FakeBedrock({"nonsense": 1})).extract(
        tmp_path / gt.triplet_id / files["INVOICE"], DocType.INVOICE
    )
    assert res.doc is None and "schema validation" in res.error


def _f(t, v, c=99.0):
    return {"Type": {"Text": t}, "ValueDetection": {"Text": v, "Confidence": c}}


def test_parse_textract():
    resp = {
        "ExpenseDocuments": [
            {
                "SummaryFields": [
                    _f("INVOICE_RECEIPT_ID", "INV-1"),
                    _f("VENDOR_NAME", "Apex"),
                    _f("TOTAL", "1,180.00 INR"),
                    _f("SUBTOTAL", "1,000.00"),
                    _f("TAX", "180.00"),
                    _f("INVOICE_RECEIPT_DATE", "04/09/2026"),
                    _f("PO_NUMBER", "PO-123456", 80.0),
                ],
                "LineItemGroups": [
                    {
                        "LineItems": [
                            {
                                "LineItemExpenseFields": [
                                    _f("ITEM", "Bolt"),
                                    _f("QUANTITY", "10"),
                                    _f("UNIT_PRICE", "100.00"),
                                    _f("PRICE", "1,000.00"),
                                    _f("PRODUCT_CODE", "FAS-1"),
                                ]
                            }
                        ]
                    }
                ],
            }
        ]
    }
    r = parse_expense(resp, DocType.INVOICE)
    assert r.doc.total == Decimal("1180.00") and r.doc.currency.value == "INR"
    assert r.doc.lines[0].sku == "FAS-1" and r.field_confidence["PO_NUMBER"] == pytest.approx(0.8)


def test_pdf_rendering_is_safe_from_many_threads(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    from threeway.extract.base import image_bytes
    from threeway.synth.generate import generate_triplet
    from threeway.synth.render import render_triplet

    render_triplet(generate_triplet(3, 0, None, "clean"), tmp_path)
    pdf = next(tmp_path.glob("*/po.*"))
    with ThreadPoolExecutor(8) as pool:
        sizes = list(pool.map(lambda _: len(image_bytes(pdf)[0]), range(32)))
    assert len(set(sizes)) == 1
