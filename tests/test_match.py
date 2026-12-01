"""Line alignment + end-to-end decision (matcher -> rules) against synthetic ground truth."""

from __future__ import annotations

import pytest

from threeway.match import align_lines
from threeway.rules import evaluate
from threeway.schemas import Discrepancy, Status
from threeway.synth.generate import generate_triplet


def _strip_skus(doc):
    return doc.model_copy(
        update={"lines": [ln.model_copy(update={"sku": None}) for ln in doc.lines]}
    )


def _triples(alignments):
    return {(a.po_line, a.grn_line, a.invoice_line) for a in alignments}


@pytest.mark.parametrize("kind", list(Discrepancy))
@pytest.mark.parametrize("i", range(60))
def test_alignment_with_skus_is_exact(kind, i):
    gt = generate_triplet(11, i, kind)
    assert _triples(align_lines(gt.po, gt.grn, gt.invoice)) == set(gt.line_links)


def test_alignment_without_skus_stress():
    """Strip every SKU so only description/qty/price drive the match.

    Known limit: lexical similarity can't split two lines with equal qty and fully reworded
    descriptions on a price-less GRN. Allow <=1% misalignment, but never a false approval.
    """
    n = bad = false_approvals = 0
    for kind in Discrepancy:
        for i in range(100):
            gt = generate_triplet(11, i, kind)
            po, grn, inv = _strip_skus(gt.po), _strip_skus(gt.grn), _strip_skus(gt.invoice)
            al = align_lines(po, grn, inv)
            n += 1
            bad += _triples(al) != set(gt.line_links)
            res = evaluate(po, grn, inv, al, gt.prior_invoices)
            if res.status == Status.APPROVE and gt.expected_status != Status.APPROVE:
                false_approvals += 1
    assert false_approvals == 0
    assert bad / n <= 0.01, f"{bad}/{n} misaligned"


@pytest.mark.parametrize("kind", list(Discrepancy))
@pytest.mark.parametrize("i", range(40))
def test_end_to_end_decision_matches_truth(kind, i):
    gt = generate_triplet(13, i, kind)
    al = align_lines(gt.po, gt.grn, gt.invoice)
    res = evaluate(gt.po, gt.grn, gt.invoice, al, gt.prior_invoices)
    assert res.status == gt.expected_status
    assert set(gt.expected_reason_codes) <= set(res.reason_codes)
