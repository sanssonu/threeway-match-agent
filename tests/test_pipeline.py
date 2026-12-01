"""Pipeline: link -> align -> rules -> routing, against synthetic ground truth."""

from __future__ import annotations

import pytest

from threeway.pipeline import (
    GRN_NOT_FOUND,
    LOW_ALIGNMENT_CONFIDENCE,
    LOW_EXTRACTION_CONFIDENCE,
    PO_NOT_LINKED,
    process,
    process_ground_truth,
)
from threeway.rules import find_duplicate
from threeway.schemas import Discrepancy, Status
from threeway.synth.generate import generate_triplet

POOL = [generate_triplet(21, i) for i in range(40)]


def _distractors(i: int):
    return [g for j, g in enumerate(POOL) if j != i][:25]


@pytest.mark.parametrize("kind", list(Discrepancy))
@pytest.mark.parametrize("i", range(30))
def test_never_a_false_approval(kind, i):
    gt = generate_triplet(31, i, kind)
    res = process_ground_truth(gt, _distractors(i))
    if gt.expected_status != Status.APPROVE:
        assert res.status != Status.APPROVE, (gt.triplet_id, kind, res.reason_codes)
    if res.status == Status.EXCEPTION:  # no spurious exceptions on truly clean-ish cases
        assert gt.expected_status == Status.EXCEPTION, (gt.triplet_id, res.reason_codes)


def test_straight_through_rate_is_reasonable():
    approvals = stp = 0
    for i in range(150):
        gt = generate_triplet(41, i)
        if gt.expected_status != Status.APPROVE:
            continue
        approvals += 1
        stp += process_ground_truth(gt, _distractors(i % 40)).status == Status.APPROVE
    assert stp / approvals >= 0.85, (stp, approvals)


def test_unlinked_po_goes_to_review():
    gt = generate_triplet(5, 0, Discrepancy.CLEAN)
    inv = gt.invoice.model_copy(update={"po_reference": "PO-000000"})
    res = process(inv, [gt.po], [gt.grn])
    assert res.status == Status.NEEDS_REVIEW and res.reason_codes == [PO_NOT_LINKED]


def test_missing_grn_goes_to_review():
    gt = generate_triplet(5, 1, Discrepancy.CLEAN)
    res = process(gt.invoice, [gt.po], [])
    assert res.status == Status.NEEDS_REVIEW and res.reason_codes == [GRN_NOT_FOUND]


def test_duplicate_caught_even_when_unlinked():
    gt = generate_triplet(5, 2, Discrepancy.DUPLICATE_INVOICE)
    res = process(gt.invoice, [], [], gt.prior_invoices)
    assert res.status == Status.EXCEPTION and res.reason_codes == ["DUPLICATE_INVOICE"]


def test_duplicate_detection_is_normalised():
    gt = generate_triplet(5, 3, Discrepancy.DUPLICATE_INVOICE)
    prior = gt.prior_invoices[0]
    renamed = gt.invoice.model_copy(
        update={
            "doc_number": gt.invoice.doc_number.lower().replace("-", " "),
            "vendor": gt.invoice.vendor.model_copy(update={"name": gt.invoice.vendor.name.upper()}),
            "total": gt.invoice.total + 1,  # force the number to be what matches
        }
    )
    assert find_duplicate(renamed, [prior]) is not None


def test_low_extraction_confidence_downgrades_approve():
    gt = generate_triplet(5, 4, Discrepancy.CLEAN)
    ok = process(gt.invoice, [gt.po], [gt.grn], doc_confidence={"invoice": 0.95})
    low = process(gt.invoice, [gt.po], [gt.grn], doc_confidence={"invoice": 0.5})
    assert ok.status == Status.APPROVE
    assert low.status == Status.NEEDS_REVIEW and LOW_EXTRACTION_CONFIDENCE in low.reason_codes


def test_low_confidence_never_downgrades_an_exception():
    gt = generate_triplet(5, 5, Discrepancy.TAX_ERROR)
    res = process(gt.invoice, [gt.po], [gt.grn], doc_confidence={"invoice": 0.1})
    assert res.status == Status.EXCEPTION


def test_weak_alignment_downgrades_approve():
    """With SKUs stripped and a similarity that says nothing, only qty/price carry the match:
    the price-less GRN pairs score 0.5, below min_alignment_score, so APPROVE must go to review."""
    gt = generate_triplet(5, 6, Discrepancy.CLEAN)

    def strip(d):
        return d.model_copy(
            update={"lines": [ln.model_copy(update={"sku": None}) for ln in d.lines]}
        )

    res = process(strip(gt.invoice), [strip(gt.po)], [strip(gt.grn)], sim=lambda a, b: 0.0)
    assert res.status == Status.NEEDS_REVIEW
    assert LOW_ALIGNMENT_CONFIDENCE in res.reason_codes


def _on():
    from dataclasses import replace

    from threeway.rules import Tolerances

    return replace(Tolerances.from_yaml(), downgrade_low_conf_exceptions=True)


def test_downgrade_is_off_by_default():
    gt = generate_triplet(5, 7, Discrepancy.QTY_OVERBILLED)
    res = process(gt.invoice, [gt.po], [gt.grn], doc_confidence={"invoice": 0.1})
    assert res.status == Status.EXCEPTION


def test_downgrade_routes_low_confidence_exception_to_review():
    gt = generate_triplet(5, 7, Discrepancy.QTY_OVERBILLED)
    res = process(gt.invoice, [gt.po], [gt.grn], tol=_on(), doc_confidence={"invoice": 0.1})
    assert res.status == Status.NEEDS_REVIEW
    assert {"QTY_OVERBILLED", LOW_EXTRACTION_CONFIDENCE} <= set(res.reason_codes)  # evidence kept
    high = process(gt.invoice, [gt.po], [gt.grn], tol=_on(), doc_confidence={"invoice": 0.95})
    assert high.status == Status.EXCEPTION


@pytest.mark.parametrize("kind", [Discrepancy.TAX_ERROR, Discrepancy.TOTAL_MISMATCH])
def test_arithmetic_codes_are_never_downgraded(kind):
    gt = generate_triplet(5, 8, kind)
    res = process(gt.invoice, [gt.po], [gt.grn], tol=_on(), doc_confidence={"invoice": 0.1})
    assert res.status == Status.EXCEPTION


def test_downgrade_never_creates_a_false_approval():
    from eval.decisions import run

    assert run(300, 9, "heavy", downgrade=True).overall()["false_approvals"] == 0
