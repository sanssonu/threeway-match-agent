"""Eval harness: determinism, metric arithmetic, and the safety invariant under noise."""

from __future__ import annotations

import json

from eval.decisions import Row, run

from threeway.schemas import Status


def test_clean_run_is_perfect():
    o = run(300, seed=1, noise="none").overall()
    assert o["false_approvals"] == 0 and o["stp_rate"] == 1.0 and o["exact_recall"] == 1.0


def test_runs_are_deterministic():
    a, b = run(120, 5, "light"), run(120, 5, "light")
    assert a.to_json() == b.to_json()


def test_noise_never_causes_false_approval():
    for lv in ("light", "heavy"):
        rep = run(400, seed=2, noise=lv)
        assert rep.overall()["false_approvals"] == 0, (lv, [r.triplet_id for r in rep.failures()])


def test_noise_costs_straight_through_not_safety():
    clean, heavy = run(300, 3, "none").overall(), run(300, 3, "heavy").overall()
    assert heavy["stp_rate"] < clean["stp_rate"]
    assert heavy["exception_recall"] >= 0.99


def test_metric_arithmetic_and_report_render(tmp_path):
    rep = run(10, 1, "none")
    rep.rows = [
        Row("a", "CLEAN", Status.APPROVE, [], Status.APPROVE, []),
        Row("b", "CLEAN", Status.APPROVE, [], Status.NEEDS_REVIEW, ["X"]),
        Row("c", "TAX_ERROR", Status.EXCEPTION, ["TAX_ERROR"], Status.EXCEPTION, ["TAX_ERROR"]),
        Row("d", "TAX_ERROR", Status.EXCEPTION, ["TAX_ERROR"], Status.APPROVE, []),
    ]
    o = rep.overall()
    assert o["false_approvals"] == 1 and o["stp_rate"] == 0.5 and o["exception_recall"] == 0.5
    assert o["review_rate"] == 0.25
    assert "False approvals (investigate)" in rep.to_markdown() and "`d`" in rep.to_markdown()
    assert json.loads(rep.to_json())["false_approval_ids"] == ["d"]
