"""End-to-end decision pipeline: link -> align lines -> rules -> route.

Input is already-extracted documents (extraction is a separate, swappable stage). Principle:
models read, rules decide. The only thing this module adds on top of ``rules.evaluate`` is
*routing*: a decision may be downgraded from APPROVE to NEEDS_REVIEW when the evidence behind it
is weak (uncertain link, uncertain line alignment, low extraction confidence). It never upgrades:
an EXCEPTION stays an EXCEPTION, so weak evidence can only add human review, never remove it.
"""

from __future__ import annotations

from threeway.link import link_documents
from threeway.match import Similarity, align_lines, lexical_similarity
from threeway.rules import Tolerances, evaluate, find_duplicate
from threeway.schemas import (
    GoodsReceipt,
    GroundTruth,
    Invoice,
    MatchResult,
    PurchaseOrder,
    Status,
)

# review-routing reason codes (distinct from the blocking/informational rule codes)
PO_NOT_LINKED = "PO_NOT_LINKED"
GRN_NOT_FOUND = "GRN_NOT_FOUND"
LOW_LINK_CONFIDENCE = "LOW_LINK_CONFIDENCE"
LOW_ALIGNMENT_CONFIDENCE = "LOW_ALIGNMENT_CONFIDENCE"
LOW_EXTRACTION_CONFIDENCE = "LOW_EXTRACTION_CONFIDENCE"

# Codes that must stay EXCEPTION even on a low-confidence document:
# - TAX_ERROR / TOTAL_MISMATCH are *found by* the same arithmetic that lowers the confidence
#   score, so a low score is the symptom, not independent evidence of an extraction error.
# - DUPLICATE_INVOICE is a positive identity match; an OCR error would hide it, not create it.
NOT_DOWNGRADABLE = {"TAX_ERROR", "TOTAL_MISMATCH", "DUPLICATE_INVOICE"}


def process(
    invoice: Invoice,
    pos: list[PurchaseOrder],
    grns: list[GoodsReceipt],
    prior_invoices: list[Invoice] | None = None,
    tol: Tolerances | None = None,
    sim: Similarity = lexical_similarity,
    doc_confidence: dict[str, float] | None = None,
) -> MatchResult:
    """Decide one invoice. ``doc_confidence`` maps "po"/"grn"/"invoice" to a 0..1 score."""
    tol = tol or Tolerances.from_yaml()
    prior = prior_invoices or []

    link, grn = link_documents(invoice, pos, grns)
    link_info = {"method": link.method, "score": round(link.score, 3), "reason": link.reason}

    if link.po is None or grn is None:
        # A duplicate is decidable without a PO; anything else needs a human.
        dup = find_duplicate(invoice, prior)
        if dup is not None:
            return MatchResult(
                status=Status.EXCEPTION,
                reason_codes=["DUPLICATE_INVOICE"],
                evidence={"link": link_info, "prior_invoice": dup.doc_number},
            )
        code = PO_NOT_LINKED if link.po is None else GRN_NOT_FOUND
        return MatchResult(
            status=Status.NEEDS_REVIEW, reason_codes=[code], evidence={"link": link_info}
        )

    alignments = align_lines(link.po, grn, invoice, sim=sim)
    result = evaluate(link.po, grn, invoice, alignments, prior, tol)
    result.evidence["link"] = link_info

    if result.status == Status.APPROVE:
        weak = _weak_evidence(link.method, link.score, alignments, doc_confidence, tol)
        if weak:
            result.status = Status.NEEDS_REVIEW
            result.reason_codes = sorted({*result.reason_codes, *weak})
    elif (
        result.status == Status.EXCEPTION
        and tol.downgrade_low_conf_exceptions
        and _low_confidence(doc_confidence, tol)
        and not set(result.reason_codes) & NOT_DOWNGRADABLE
    ):
        # The "discrepancy" may just be an extraction error (misread digit), so don't assert it
        # as fact: ask a human to look. Blocking codes are kept as evidence for the reviewer.
        result.status = Status.NEEDS_REVIEW
        result.reason_codes = sorted({*result.reason_codes, LOW_EXTRACTION_CONFIDENCE})
    return result


def _low_confidence(doc_confidence: dict[str, float] | None, tol: Tolerances) -> bool:
    return bool(doc_confidence) and any(
        c < float(tol.min_doc_confidence) for c in doc_confidence.values()
    )


def _weak_evidence(method, link_score, alignments, doc_confidence, tol: Tolerances) -> list[str]:
    weak: list[str] = []
    if method == "fallback" and link_score < float(tol.min_fallback_link_score):
        weak.append(LOW_LINK_CONFIDENCE)
    if any(
        a.method == "similarity" and a.score < float(tol.min_alignment_score) for a in alignments
    ):
        weak.append(LOW_ALIGNMENT_CONFIDENCE)
    if _low_confidence(doc_confidence, tol):
        weak.append(LOW_EXTRACTION_CONFIDENCE)
    return weak


def process_ground_truth(
    gt: GroundTruth,
    distractors: list[GroundTruth] | None = None,
    tol: Tolerances | None = None,
) -> MatchResult:
    """Run the pipeline on a synthetic triplet as if extraction were perfect.

    ``distractors`` add other triplets' POs/GRNs to the candidate pool, so linking has to work.
    """
    others = distractors or []
    pos = [gt.po, *(d.po for d in others)]
    grns = [gt.grn, *(d.grn for d in others)]
    return process(gt.invoice, pos, grns, gt.prior_invoices, tol)
