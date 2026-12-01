"""Extraction runner: cache, hard spend cap and failure handling, with a fake (free) engine."""

from __future__ import annotations

import pytest
from eval.decisions import _distractor_pool
from eval.extraction import BudgetExceeded, Runner, evaluate_engine, summarise

from threeway.extract.base import ExtractionResult
from threeway.schemas import Discrepancy, DocType, Status
from threeway.synth.generate import generate_triplet
from threeway.synth.render import render_triplet


class OracleEngine:
    """Returns the ground truth for whichever doc it is asked about: perfect extraction."""

    name = "fake:oracle"
    cost = 0.01

    def __init__(self, folder_truth, fail_on: DocType | None = None):
        self.calls = 0
        self.truth = folder_truth
        self.fail_on = fail_on

    def extract(self, path, doc_type):
        self.calls += 1
        if doc_type == self.fail_on:
            return ExtractionResult(self.name, None, cost_usd=self.cost, error="boom")
        gt = self.truth[path.parent.name]
        doc = {DocType.PO: gt.po, DocType.GRN: gt.grn, DocType.INVOICE: gt.invoice}[doc_type]
        return ExtractionResult(self.name, doc, cost_usd=self.cost, latency_s=0.1)


@pytest.fixture(scope="module")
def folders(tmp_path_factory):
    root = tmp_path_factory.mktemp("eval")
    truths = {}
    for i, kind in enumerate(
        [Discrepancy.CLEAN, Discrepancy.TAX_ERROR, Discrepancy.QTY_OVERBILLED]
    ):
        gt = generate_triplet(3, i, kind, "clean")
        render_triplet(gt, root)
        truths[gt.triplet_id] = gt
    return sorted(p.parent for p in root.glob("*/truth.json")), truths


def test_oracle_extraction_gives_perfect_scores(folders, tmp_path):
    fs, truths = folders
    eng = OracleEngine(truths)
    rows = evaluate_engine(Runner(eng, tmp_path, max_usd=10), fs, _distractor_pool(42))
    s = summarise(rows)["all"]
    assert s["header_acc"] == 1.0 and s["line_f1"] == 1.0 and s["doc_failure_rate"] == 0
    assert s["false_approvals"] == 0


def test_cache_makes_reruns_free(folders, tmp_path):
    fs, truths = folders
    eng = OracleEngine(truths)
    r1 = Runner(eng, tmp_path, max_usd=10)
    evaluate_engine(r1, fs, _distractor_pool(42))
    assert eng.calls == 9 and r1.cached == 0 and r1.spent == pytest.approx(0.09)
    r2 = Runner(eng, tmp_path, max_usd=0.0)  # zero budget: must be served entirely from cache
    evaluate_engine(r2, fs, _distractor_pool(42))
    assert eng.calls == 9 and r2.cached == 9 and r2.spent == 0


def test_hard_spend_cap_stops_before_the_next_call(folders, tmp_path):
    fs, truths = folders
    eng = OracleEngine(truths)
    runner = Runner(eng, tmp_path, max_usd=0.025)
    with pytest.raises(BudgetExceeded):
        evaluate_engine(runner, fs, _distractor_pool(42))
    assert eng.calls == 3  # 0.01 each: stops once spent >= cap, never overshoots by a batch


def test_engine_failure_routes_to_review_not_approval(folders, tmp_path):
    fs, truths = folders
    eng = OracleEngine(truths, fail_on=DocType.GRN)
    rows = evaluate_engine(Runner(eng, tmp_path, max_usd=10), fs, _distractor_pool(42))
    assert all(r.got == Status.NEEDS_REVIEW and r.failed_docs == 1 for r in rows)
    assert summarise(rows)["all"]["false_approvals"] == 0


def test_failures_are_not_cached(folders, tmp_path):
    fs, truths = folders
    broken = OracleEngine(truths, fail_on=DocType.GRN)
    evaluate_engine(Runner(broken, tmp_path, max_usd=10), fs, _distractor_pool(42))
    fixed = OracleEngine(truths)  # access fixed: the GRN calls must be retried, not replayed
    r = Runner(fixed, tmp_path, max_usd=10)
    rows = evaluate_engine(r, fs, _distractor_pool(42))
    assert fixed.calls == 3 and all(x.failed_docs == 0 for x in rows)


def test_cache_only_mode_never_calls_the_engine(folders, tmp_path):
    fs, truths = folders
    eng = OracleEngine(truths)
    evaluate_engine(Runner(eng, tmp_path, max_usd=10), fs, _distractor_pool(42))  # fill cache
    calls = eng.calls
    rows = evaluate_engine(
        Runner(eng, tmp_path, max_usd=0, cache_only=True), fs, _distractor_pool(42)
    )
    assert eng.calls == calls and all(r.failed_docs == 0 for r in rows)
    empty = evaluate_engine(
        Runner(eng, tmp_path / "other", max_usd=0, cache_only=True), fs, _distractor_pool(42)
    )
    assert eng.calls == calls and all(r.got == Status.NEEDS_REVIEW for r in empty)


def test_changed_prompt_tag_invalidates_cache(folders, tmp_path):
    fs, truths = folders
    eng = OracleEngine(truths)
    eng.cache_tag = "v1"
    evaluate_engine(Runner(eng, tmp_path, max_usd=10), fs, _distractor_pool(42))
    assert eng.calls == 9
    eng.cache_tag = "v2"  # prompt changed: must call the engine again, not replay stale results
    evaluate_engine(Runner(eng, tmp_path, max_usd=10), fs, _distractor_pool(42))
    assert eng.calls == 18
    evaluate_engine(Runner(eng, tmp_path, max_usd=0), fs, _distractor_pool(42))  # same tag: cached
    assert eng.calls == 18


def test_parallel_prefetch_matches_sequential_and_calls_each_document_once(folders, tmp_path):
    from eval.extraction import prefetch

    fs, truths = folders
    pool = _distractor_pool(42)
    seq = Runner(OracleEngine(truths), tmp_path / "a", max_usd=10)
    expected = summarise(evaluate_engine(seq, fs, pool))

    eng = OracleEngine(truths)
    par = Runner(eng, tmp_path / "b", max_usd=10)
    prefetch(par, fs, workers=4)
    got = summarise(evaluate_engine(par, fs, pool))
    assert got == expected
    assert eng.calls == 3 * len(fs) == par.calls  # scoring pass served from memory
    assert par.spent == pytest.approx(0.01 * eng.calls)


def test_parallel_failures_are_not_retried_in_the_scoring_pass(folders, tmp_path):
    from eval.extraction import prefetch

    fs, truths = folders
    eng = OracleEngine(truths, fail_on=DocType.GRN)
    par = Runner(eng, tmp_path / "c", max_usd=10)
    prefetch(par, fs, workers=4)
    evaluate_engine(par, fs, _distractor_pool(42))
    assert eng.calls == 3 * len(fs)


def test_parallel_budget_cap_raises(folders, tmp_path):
    from eval.extraction import prefetch

    fs, truths = folders
    par = Runner(OracleEngine(truths), tmp_path / "d", max_usd=0.02)
    with pytest.raises(BudgetExceeded):
        prefetch(par, fs, workers=1)
