from decimal import Decimal

import pytest

from threeway.schemas import Discrepancy, Status
from threeway.synth.generate import PRICE_TOLERANCE_PCT, generate_triplet

ALL = list(Discrepancy)


def test_deterministic():
    a = generate_triplet(7, 3, None)
    b = generate_triplet(7, 3, None)
    assert a.model_dump_json() == b.model_dump_json()


def test_different_index_differs():
    assert generate_triplet(7, 1).po.doc_number != generate_triplet(7, 2).po.doc_number


@pytest.mark.parametrize("kind", ALL)
@pytest.mark.parametrize("i", range(15))
def test_labels_consistent(kind, i):
    gt = generate_triplet(1, i, kind)
    assert gt.expected_status in (Status.APPROVE, Status.EXCEPTION)
    if gt.expected_status == Status.EXCEPTION:
        assert gt.expected_reason_codes
    assert 1 <= len(gt.po.lines) <= 15


@pytest.mark.parametrize("i", range(15))
def test_clean_is_arithmetically_consistent(i):
    gt = generate_triplet(2, i, Discrepancy.CLEAN)
    assert gt.expected_status == Status.APPROVE
    inv = gt.invoice
    assert gt.po.total == inv.total
    assert sum(ln.line_total for ln in inv.lines) == inv.subtotal
    assert inv.subtotal + inv.tax_total == inv.total
    for ln in inv.lines:
        assert abs(ln.quantity * ln.unit_price - ln.line_total) <= Decimal("0.01")


@pytest.mark.parametrize("i", range(25))
def test_price_variance_matches_tolerance(i):
    gt = generate_triplet(3, i, Discrepancy.PRICE_VARIANCE)
    worst = max(
        abs(iv.unit_price - p.unit_price) / p.unit_price * 100
        for p, iv in zip(gt.po.lines, gt.invoice.lines, strict=True)
    )
    assert (worst > PRICE_TOLERANCE_PCT) == (gt.expected_status == Status.EXCEPTION)


@pytest.mark.parametrize("i", range(10))
def test_duplicate_has_prior_and_missing_po_ref(i):
    dup = generate_triplet(4, i, Discrepancy.DUPLICATE_INVOICE)
    assert dup.prior_invoices[0].doc_number == dup.invoice.doc_number
    assert generate_triplet(4, i, Discrepancy.MISSING_PO_REF).invoice.po_reference is None


def test_render_all_degradations(tmp_path):
    from threeway.synth.render import render_triplet

    for level in ("clean", "scanned", "photo"):
        gt = generate_triplet(5, 0, Discrepancy.CLEAN, level)
        files = render_triplet(gt, tmp_path)
        assert len(files) == 3
        assert all((tmp_path / gt.triplet_id / f).stat().st_size > 1000 for f in files.values())
        assert (tmp_path / gt.triplet_id / "truth.json").exists()
