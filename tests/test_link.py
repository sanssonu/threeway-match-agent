"""Linking: reference path, fallback path (MISSING_PO_REF) and refusal on ambiguity."""

from __future__ import annotations

import pytest

from threeway.link import link_documents, link_to_po
from threeway.schemas import Discrepancy
from threeway.synth.generate import generate_triplet

POOL = [generate_triplet(99, i, Discrepancy.CLEAN) for i in range(60)]
POOL_POS = [g.po for g in POOL]


def test_reference_links_exactly():
    gt = POOL[3]
    res = link_to_po(gt.invoice, POOL_POS)
    assert res.method == "reference" and res.po.doc_number == gt.po.doc_number


def test_reference_is_normalised():
    gt = POOL[3]
    inv = gt.invoice.model_copy(update={"po_reference": gt.po.doc_number.lower().replace("-", " ")})
    assert link_to_po(inv, POOL_POS).po.doc_number == gt.po.doc_number


def test_unknown_reference_is_not_relinked():
    inv = POOL[3].invoice.model_copy(update={"po_reference": "PO-000000"})
    res = link_to_po(inv, POOL_POS)
    assert res.po is None and "not found" in res.reason


@pytest.mark.parametrize("i", range(60))
def test_fallback_links_invoice_without_reference(i):
    gt = POOL[i]
    inv = gt.invoice.model_copy(update={"po_reference": None})
    res = link_to_po(inv, POOL_POS)
    # never link to the WRONG PO; refusing (None) is allowed, a wrong link is not
    assert res.po is None or res.po.doc_number == gt.po.doc_number


def test_fallback_recall_is_high():
    hits = 0
    for gt in POOL:
        res = link_to_po(gt.invoice.model_copy(update={"po_reference": None}), POOL_POS)
        hits += res.po is not None and res.po.doc_number == gt.po.doc_number
    assert hits / len(POOL) >= 0.9, hits


def test_missing_po_ref_discrepancy_end_to_end():
    for i in range(30):
        gt = generate_triplet(5, i, Discrepancy.MISSING_PO_REF)
        pos = [gt.po] + [g.po for g in POOL[:25]]
        res = link_to_po(gt.invoice, pos)
        assert res.po is None or res.po.doc_number == gt.po.doc_number


def test_grn_fallback_and_document_pairing():
    gt = POOL[10]
    grn = gt.grn.model_copy(update={"po_reference": None})
    inv_link, found = link_documents(gt.invoice, POOL_POS, [g.grn for g in POOL[:5]] + [grn])
    assert inv_link.po.doc_number == gt.po.doc_number
    assert found is not None and found.doc_number == gt.grn.doc_number


def test_no_candidate_from_same_vendor():
    gt = POOL[0]
    other = [p for p in POOL_POS if p.vendor.name != gt.po.vendor.name]
    res = link_to_po(gt.invoice.model_copy(update={"po_reference": None}), other)
    assert res.po is None


@pytest.mark.parametrize("decorate", ["REF {}", "PO # {}", "Your order: {}", "{}  "])
def test_decorated_reference_still_links(decorate):
    gt = POOL[7]
    inv = gt.invoice.model_copy(update={"po_reference": decorate.format(gt.po.doc_number)})
    res = link_to_po(inv, POOL_POS)
    assert res.method == "reference" and res.po.doc_number == gt.po.doc_number


def test_one_digit_misread_is_not_silently_linked():
    gt = POOL[7]
    bad = gt.po.doc_number[:-1] + ("0" if gt.po.doc_number[-1] != "0" else "1")
    res = link_to_po(gt.invoice.model_copy(update={"po_reference": bad}), POOL_POS)
    assert res.po is None  # a near-miss reference must go to a human, never auto-link
