"""Review queue: building, persistence and the action log (no AWS, no rendering)."""

from __future__ import annotations

import pytest

from threeway.explain import attach
from threeway.extract.base import ExtractionResult
from threeway.pipeline import process_ground_truth
from threeway.review import (
    build_queue,
    latest_actions,
    load_queue,
    make_case,
    pending,
    record_action,
    save_queue,
)
from threeway.schemas import Discrepancy, Status
from threeway.synth.generate import generate_triplet


def _case(i, kind):
    gt = generate_triplet(9, i, kind)
    res = attach(process_ground_truth(gt))
    return make_case(gt.triplet_id, res, {}, gt.expected_status, gt.degradation), res


def test_make_case_copies_decision():
    case, res = _case(0, Discrepancy.QTY_OVERBILLED)
    assert case.status == res.status and case.reason_codes == res.reason_codes
    assert case.explanation == res.explanation


def test_queue_roundtrip(tmp_path):
    cases = [_case(i, Discrepancy.TAX_ERROR)[0] for i in range(3)]
    save_queue(cases, tmp_path / "sub" / "q.json")
    assert load_queue(tmp_path / "sub" / "q.json") == cases


def test_action_log_latest_wins_and_pending(tmp_path):
    cases = [_case(i, Discrepancy.TAX_ERROR)[0] for i in range(3)]
    log = tmp_path / "actions.jsonl"
    record_action(log, cases[0].case_id, "ESCALATE", "unsure", "sam")
    record_action(log, cases[0].case_id, "REJECT", "confirmed", "sam")
    record_action(log, cases[1].case_id, "APPROVE")
    last = latest_actions(log)
    assert last[cases[0].case_id].action == "REJECT"
    assert [c.case_id for c in pending(cases, log)] == [cases[2].case_id]


def test_unknown_action_rejected(tmp_path):
    with pytest.raises(ValueError):
        record_action(tmp_path / "a.jsonl", "X", "PAY_NOW")


def test_build_queue_keeps_only_cases_needing_a_human(tmp_path):
    clean = generate_triplet(9, 100, Discrepancy.CLEAN)
    bad = generate_triplet(9, 101, Discrepancy.TAX_ERROR)
    folders = []
    for gt in (clean, bad):
        d = tmp_path / gt.triplet_id
        d.mkdir()
        (d / "truth.json").write_text(gt.model_dump_json())
        for key in ("po", "grn", "invoice"):
            f = d / f"{key}.pdf"
            f.write_bytes(b"x")
        folders.append(d)

    class PerFolder:
        name = "fake"

        def extract(self, path, doc_type):
            gt = next(g for g in (clean, bad) if g.triplet_id == path.parent.name)
            doc = {"po": gt.po, "grn": gt.grn, "invoice": gt.invoice}[path.stem]
            return ExtractionResult("fake", doc)

    cases = build_queue(folders, PerFolder())
    assert [c.case_id for c in cases] == [bad.triplet_id]
    assert cases[0].status == Status.EXCEPTION and cases[0].explanation
    assert len(build_queue(folders, PerFolder(), include_approved=True)) == 2


def test_corrections_label_agreement_and_audited_false_approval(tmp_path):
    from threeway.review import correction_report, export_corrections

    flagged, _ = _case(0, Discrepancy.TAX_ERROR)
    other, _ = _case(1, Discrepancy.QTY_OVERBILLED)
    audited, _ = _case(2, Discrepancy.CLEAN)
    audited = audited.model_copy(update={"audit": True, "status": Status.APPROVE})
    cases = [flagged, other, audited]
    log = tmp_path / "actions.jsonl"
    record_action(log, flagged.case_id, "REJECT", "tax is wrong")  # agrees with EXCEPTION
    record_action(log, other.case_id, "APPROVE", "fine actually")  # a false alarm
    record_action(log, audited.case_id, "REJECT", "should not have been paid")
    cs = export_corrections(cases, log)
    assert [c.agrees for c in cs] == [True, False, False]
    rep = correction_report(cs)
    assert rep["reviewed"] == 3 and rep["false_alarms"] == 1 and rep["confirmed_problems"] == 1
    assert rep["audited"] == 1 and rep["false_approvals_found"] == 1


def test_audit_sample_is_stable_and_proportional():
    from threeway.review import _in_sample

    ids = [f"T{i:05d}" for i in range(5000)]
    picks = [_in_sample(i, 0.1) for i in ids]
    assert picks == [_in_sample(i, 0.1) for i in ids]
    assert 0.07 < sum(picks) / len(ids) < 0.13
    assert not any(_in_sample(i, 0.0) for i in ids)
