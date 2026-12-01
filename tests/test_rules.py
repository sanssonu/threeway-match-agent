"""Rules engine vs. synthetic ground truth (oracle alignment, perfect extraction)."""

from __future__ import annotations

import pytest

from threeway.rules import BLOCKING, Tolerances, alignments_from_links, evaluate
from threeway.schemas import Discrepancy, GroundTruth
from threeway.synth.generate import generate_triplet


def run(gt: GroundTruth):
    return evaluate(
        gt.po, gt.grn, gt.invoice, alignments_from_links(gt.line_links), gt.prior_invoices
    )


@pytest.mark.parametrize("kind", list(Discrepancy))
@pytest.mark.parametrize("i", range(40))
def test_rules_match_ground_truth(kind, i):
    gt = generate_triplet(7, i, kind)
    res = run(gt)
    assert res.status == gt.expected_status, (gt.triplet_id, kind, res.reason_codes)
    # every code the generator planted must be reported; the engine must not invent blocking ones
    assert set(gt.expected_reason_codes) <= set(res.reason_codes)
    extra = set(res.reason_codes) - set(gt.expected_reason_codes)
    assert not extra & BLOCKING, extra


def test_tolerances_load_from_yaml():
    t = Tolerances.from_yaml()
    assert t.price_variance_pct == 2


def test_over_receipt_is_blocking():
    gt = generate_triplet(3, 0, Discrepancy.CLEAN)
    grn = gt.grn.model_copy(
        update={
            "lines": [
                gt.grn.lines[0].model_copy(update={"quantity": gt.po.lines[0].quantity + 5}),
                *gt.grn.lines[1:],
            ]
        }
    )
    res = evaluate(gt.po, grn, gt.invoice, alignments_from_links(gt.line_links))
    assert "OVER_RECEIPT" in res.reason_codes and res.status.value == "EXCEPTION"


def _strip_line_tax(doc):
    return doc.model_copy(
        update={"lines": [ln.model_copy(update={"tax_rate": None}) for ln in doc.lines]}
    )


@pytest.mark.parametrize("kind", list(Discrepancy))
@pytest.mark.parametrize("i", range(30))
def test_rules_work_when_documents_print_no_line_tax_rate(kind, i):
    """Real invoices often show only a header tax total: TAX_ERROR must still be right."""
    gt = generate_triplet(17, i, kind)
    po, grn, inv = (_strip_line_tax(d) for d in (gt.po, gt.grn, gt.invoice))
    res = evaluate(po, grn, inv, alignments_from_links(gt.line_links), gt.prior_invoices)
    assert res.status == gt.expected_status, (gt.triplet_id, kind, res.reason_codes)
    assert set(gt.expected_reason_codes) <= set(res.reason_codes)
    assert not (set(res.reason_codes) - set(gt.expected_reason_codes)) & BLOCKING
