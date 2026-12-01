"""Explanations and the file-to-decision entry point (no AWS: fake extractor / fake LLM)."""

from __future__ import annotations

from pathlib import Path

from threeway.agent import EXTRACTION_FAILED, decide
from threeway.explain import LlmExplainer, attach, explain, grounded
from threeway.extract.base import ExtractionResult
from threeway.pipeline import process_ground_truth
from threeway.schemas import Discrepancy, DocType, Status
from threeway.synth.generate import generate_triplet


class FakeLlm:
    def __init__(self, text=None, boom=False):
        self.text, self.boom = text, boom

    def converse(self, **_):
        if self.boom:
            raise RuntimeError("throttled")
        return {"output": {"message": {"content": [{"text": self.text}]}}}


class FakeExtractor:
    """Returns the ground-truth document registered for a file name."""

    name = "fake"

    def __init__(self, docs: dict[str, object], fail: set[str] = frozenset()):
        self.docs, self.fail = docs, fail

    def extract(self, path: Path, doc_type: DocType) -> ExtractionResult:
        if path.name in self.fail:
            return ExtractionResult("fake", None, error="unreadable")
        return ExtractionResult("fake", self.docs[path.name])


def test_explain_mentions_evidence():
    res = next(
        r
        for i in range(10)
        if (r := process_ground_truth(generate_triplet(5, i, Discrepancy.PRICE_VARIANCE))).status
        == Status.EXCEPTION
    )
    text = explain(res)
    assert res.status == Status.EXCEPTION
    assert "PRICE_VARIANCE" in text and "unit price" in text


def test_explain_clean_approval():
    res = process_ground_truth(generate_triplet(5, 2, Discrepancy.CLEAN))
    assert explain(res).startswith("Approved")


def test_grounding_rejects_invented_numbers():
    assert grounded("billed 12 but 10 received", "billed 12, received 10")
    assert not grounded("billed 99 but 10 received", "billed 12, received 10")


def test_llm_note_used_when_grounded_and_status_untouched():
    res = process_ground_truth(generate_triplet(5, 3, Discrepancy.QTY_OVERBILLED))
    before = (res.status, list(res.reason_codes))
    inv = res.evidence["QTY_OVERBILLED"][0]
    note = f"Invoice billed {inv['invoiced']} but only {inv['received']} arrived."
    attach(res, LlmExplainer("m", client=FakeLlm(note)))
    assert note in res.explanation
    assert (res.status, res.reason_codes) == before


def test_llm_invented_number_or_error_falls_back_to_deterministic():
    res = process_ground_truth(generate_triplet(5, 3, Discrepancy.QTY_OVERBILLED))
    base = explain(res)
    attach(res, LlmExplainer("m", client=FakeLlm("Billed 987654 units.")))
    assert res.explanation == base
    attach(res, LlmExplainer("m", client=FakeLlm(boom=True)))
    assert res.explanation == base


def _files(gt):
    docs = {"inv.pdf": gt.invoice, "po.pdf": gt.po, "grn.pdf": gt.grn}
    return docs, Path("inv.pdf"), [Path("po.pdf")], [Path("grn.pdf")]


def test_agent_clean_triplet_approves_with_explanation():
    docs, inv, pos, grns = _files(generate_triplet(7, 0, Discrepancy.CLEAN))
    res = decide(FakeExtractor(docs), inv, pos, grns)
    assert res.status == Status.APPROVE and res.explanation


def test_agent_flags_exception():
    docs, inv, pos, grns = _files(generate_triplet(7, 1, Discrepancy.TAX_ERROR))
    res = decide(FakeExtractor(docs), inv, pos, grns)
    assert res.status == Status.EXCEPTION and "TAX_ERROR" in res.reason_codes


def test_agent_unreadable_invoice_goes_to_review():
    docs, inv, pos, grns = _files(generate_triplet(7, 2, Discrepancy.CLEAN))
    res = decide(FakeExtractor(docs, fail={"inv.pdf"}), inv, pos, grns)
    assert res.status == Status.NEEDS_REVIEW and res.reason_codes == [EXTRACTION_FAILED]


def test_agent_unreadable_po_never_approves():
    docs, inv, pos, grns = _files(generate_triplet(7, 3, Discrepancy.CLEAN))
    res = decide(FakeExtractor(docs, fail={"po.pdf"}), inv, pos, grns)
    assert res.status == Status.NEEDS_REVIEW and EXTRACTION_FAILED in res.reason_codes


def test_field_agreement_flags_a_misread_quantity():
    from decimal import Decimal

    from threeway.extract.confidence import field_agreement

    gt = generate_triplet(7, 4, Discrepancy.CLEAN)
    a = gt.invoice
    b = a.model_copy(deep=True)
    assert all(field_agreement(a, b).values())
    b.lines[0].quantity += Decimal(1)
    assert not field_agreement(a, b)["line_values"]


def test_agent_second_engine_disagreement_never_approves():
    gt = generate_triplet(7, 5, Discrepancy.CLEAN)
    docs, inv, pos, grns = _files(gt)
    twin = gt.invoice.model_copy(deep=True)
    twin.lines[0].quantity += 1  # second engine misreads a quantity
    other = FakeExtractor({**docs, "inv.pdf": twin})
    assert decide(FakeExtractor(docs), inv, pos, grns, second=FakeExtractor(docs)).status == (
        Status.APPROVE
    )
    res = decide(FakeExtractor(docs), inv, pos, grns, second=other)
    assert res.status == Status.NEEDS_REVIEW and "LOW_EXTRACTION_CONFIDENCE" in res.reason_codes
