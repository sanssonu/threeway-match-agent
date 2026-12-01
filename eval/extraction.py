"""Extraction benchmark: run engines over rendered synthetic documents and score them.

    # free: render documents locally
    python -m threeway.synth --n 30 --seed 42 --out data/eval30
    # paid (needs AWS creds): smoke test first, then the full set
    AWS_PROFILE=<profile> AWS_REGION=ap-southeast-2 \
      python -m eval.extraction --data data/eval30 --engines haiku,nova-pro,textract \
        --limit 1 --max-usd 0.50
    ... --max-usd 3 --out eval/reports/extraction_small.md

Safety: every engine response is cached on disk (keyed by engine + file hash), so re-running is
free; a hard ``--max-usd`` cap stops the run before the next uncached call; engine errors are
recorded per document, never raised.

Reported per engine and degradation level: header accuracy, line-item F1, parse-failure rate,
cost and latency; then the *decision* the pipeline reaches on the extracted documents (false
approvals, straight-through, review) versus ground truth.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import statistics
import threading
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from pathlib import Path

from eval.decisions import _distractor_pool
from eval.metrics import header_accuracy, line_item_f1
from threeway.extract.base import ExtractionResult, Extractor
from threeway.extract.confidence import document_confidence
from threeway.pipeline import process
from threeway.rules import Tolerances
from threeway.schemas import (
    DocType,
    GoodsReceipt,
    GroundTruth,
    Invoice,
    PurchaseOrder,
    Status,
)

_CLS = {DocType.PO: PurchaseOrder, DocType.GRN: GoodsReceipt, DocType.INVOICE: Invoice}
_FILES = {DocType.PO: "po", DocType.GRN: "grn", DocType.INVOICE: "invoice"}

# Prices in USD per 1M tokens (VLM) or per page (Textract), ap-southeast-2, read from the AWS
# Price List API on 2026-11-23. Re-check before quoting numbers: they change.
ENGINES = {
    "haiku": ("vlm", "au.anthropic.claude-haiku-5-5", 0.11, 0.55),
    "haiku45": ("vlm", "au.anthropic.claude-haiku-4-5-20251001-v1:0", 1.10, 5.50),
    "sonnet": ("vlm", "au.anthropic.claude-sonnet-5-5", 2.20, 11.00),
    "nova-pro": ("vlm", "amazon.nova-pro-v1:0", 0.84, 3.36),
    "nova-lite": ("vlm", "amazon.nova-lite-v1:0", 0.063, 0.252),
    # Sonnet 4.6 via the au. profile: list $3/$15 plus the ~10% regional premium seen on Haiku 4.5.
    # Nova 2 Lite: price NOT found in the AWS price list; 0.30/2.50 is from memory, so verify.
    "sonnet46": ("vlm", "au.anthropic.claude-sonnet-4-6", 3.30, 16.50),
    "nova2-lite": ("vlm", "global.amazon.nova-2-lite-v1:0", 0.30, 2.50),
    "textract": ("textract", None, 0.01, 0.0),
    "bda": ("bda", None, 0.04, 0.0),
}


def make_engine(key: str, region: str) -> Extractor:
    kind, model, p_in, p_out = ENGINES[key]
    if kind == "textract":
        from threeway.extract.textract import TextractExtractor

        return TextractExtractor(region=region, price_per_page=p_in)
    if kind == "bda":
        from threeway.extract.bda import BdaExtractor

        blueprints = {
            dt: os.environ[var]
            for dt, var in (
                (DocType.PO, "BDA_BLUEPRINT_PO"),
                (DocType.GRN, "BDA_BLUEPRINT_GRN"),
                (DocType.INVOICE, "BDA_BLUEPRINT_INVOICE"),
            )
            if os.environ.get(var)
        }
        per_type = {
            dt: os.environ[var]
            for dt, var in (
                (DocType.PO, "BDA_PROJECT_ARN_PO"),
                (DocType.GRN, "BDA_PROJECT_ARN_GRN"),
                (DocType.INVOICE, "BDA_PROJECT_ARN_INVOICE"),
            )
            if os.environ.get(var)
        }
        return BdaExtractor(
            blueprints,
            per_type or os.environ["BDA_PROJECT_ARN"],
            os.environ["BDA_BUCKET"],
            cache_tag="per-type" if per_type else "",
            profile_arn=os.environ.get("BDA_PROFILE_ARN"),
            region=region,
            price_per_page=p_in,
        )
    from threeway.extract.vlm import VlmExtractor

    ex = VlmExtractor(model, region=region, price_in_per_mtok=p_in, price_out_per_mtok=p_out)
    ex.name = f"vlm:{key}"
    return ex


class BudgetExceeded(Exception):
    pass


@dataclass
class Runner:
    engine: Extractor
    cache_dir: Path
    max_usd: float
    cache_only: bool = False  # never call the engine; uncached documents count as failed
    spent: float = 0.0
    calls: int = 0
    cached: int = 0
    _dir: Path = field(init=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, init=False, repr=False)
    _memo: dict = field(default_factory=dict, init=False, repr=False)  # this run's results

    def __post_init__(self) -> None:
        self._dir = self.cache_dir / self.engine.name.replace(":", "_").replace("/", "_")
        self._dir.mkdir(parents=True, exist_ok=True)

    def run(self, path: Path, doc_type: DocType) -> ExtractionResult:
        """Thread-safe. The budget is checked before each call, so with N workers the cap can be
        overshot by at most N in-flight calls."""
        tag = getattr(self.engine, "cache_tag", "")  # e.g. prompt hash: new prompt => fresh results
        key = hashlib.sha1(path.read_bytes() + doc_type.value.encode() + tag.encode()).hexdigest()
        f = self._dir / f"{key}.json"
        with self._lock:
            if key in self._memo:  # already fetched this run (failures included: no re-spend)
                return self._memo[key]
            if f.exists():
                self.cached += 1
                return self._memo.setdefault(key, _load(f, self.engine.name, doc_type))
            if self.cache_only:
                return ExtractionResult(
                    self.engine.name, None, error="not cached (cache-only mode)"
                )
            if self.spent >= self.max_usd:
                raise BudgetExceeded(f"spent ${self.spent:.4f} >= cap ${self.max_usd:.2f}")
        res = self.engine.extract(path, doc_type)
        with self._lock:
            self.calls += 1
            self.spent += res.cost_usd
            self._memo[key] = res
        if res.error is None:  # never cache failures: fixing access must make a rerun work
            _save(f, res)
        return res


def prefetch(runner: Runner, folders: list[Path], workers: int) -> None:
    """Fetch every document of every triplet with ``workers`` parallel calls, so the scoring pass
    that follows is served from memory. Slow engines (BDA ~30 s per document) need this."""
    jobs = [
        (path, dt)
        for folder in folders
        for dt, stem in _FILES.items()
        if (path := find_doc(folder, stem)) is not None
    ]
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for fut in [pool.submit(runner.run, p, dt) for p, dt in jobs]:
            fut.result()  # re-raises BudgetExceeded


def _save(f: Path, r: ExtractionResult) -> None:
    f.write_text(
        json.dumps(
            {
                "doc": r.doc.model_dump(mode="json") if r.doc else None,
                "cost_usd": r.cost_usd,
                "latency_s": r.latency_s,
                "error": r.error,
                "field_confidence": r.field_confidence,
            }
        )
    )


def _load(f: Path, engine: str, doc_type: DocType) -> ExtractionResult:
    d = json.loads(f.read_text())
    doc = _CLS[doc_type].model_validate(d["doc"]) if d["doc"] else None
    return ExtractionResult(
        engine,
        doc,
        d.get("field_confidence") or {},
        d["cost_usd"],
        d["latency_s"],
        d["error"],
    )


def find_doc(folder: Path, stem: str) -> Path | None:
    return next((p for p in sorted(folder.glob(f"{stem}.*")) if p.suffix != ".json"), None)


@dataclass
class TripletOutcome:
    triplet_id: str
    degradation: str
    expected: Status
    got: Status
    got_codes: list[str]
    header_acc: dict[str, float]  # per doc type
    line_f1: dict[str, float]
    failed_docs: int
    cost: float
    latency: float


def evaluate_engine(
    runner: Runner,
    folders: list[Path],
    pool: list[GroundTruth],
    second: Runner | None = None,
    tol: Tolerances | None = None,
) -> list[TripletOutcome]:
    """Score one engine. With ``second`` (a cache-only runner for another engine) the two
    extractions are compared field by field and disagreement lowers document confidence."""
    out: list[TripletOutcome] = []
    for n, folder in enumerate(folders):
        gt = GroundTruth.model_validate_json((folder / "truth.json").read_text())
        truth = {DocType.PO: gt.po, DocType.GRN: gt.grn, DocType.INVOICE: gt.invoice}
        docs, hacc, lf1, failed, cost, lat = {}, {}, {}, 0, 0.0, 0.0
        other: dict[DocType, object] = {}
        for dt, stem in _FILES.items():
            path = find_doc(folder, stem)
            res = runner.run(path, dt) if path else None
            if res is None or res.doc is None:
                failed += 1
                docs[dt] = None
            else:
                docs[dt] = res.doc
            if res:
                cost, lat = cost + res.cost_usd, lat + res.latency_s
            if second and path:
                r2 = second.run(path, dt)
                other[dt] = r2.doc
                cost += r2.cost_usd  # cross-checking pays for both engines
            hdr = header_accuracy(docs[dt], truth[dt])
            hacc[dt.value] = sum(hdr.values()) / len(hdr) if hdr else 0.0
            lf1[dt.value] = line_item_f1(docs[dt], truth[dt])["f1"]
        if failed:
            status, codes = Status.NEEDS_REVIEW, ["EXTRACTION_FAILED"]
        else:
            others = [d for j, d in enumerate(pool) if j != n % len(pool)][:25]
            conf = {
                k.value.lower(): document_confidence(v, other.get(k))[0] for k, v in docs.items()
            }
            r = process(
                docs[DocType.INVOICE],
                [docs[DocType.PO], *(d.po for d in others)],
                [docs[DocType.GRN], *(d.grn for d in others)],
                gt.prior_invoices,
                tol=tol,
                doc_confidence=conf,
            )
            status, codes = r.status, r.reason_codes
        out.append(
            TripletOutcome(
                gt.triplet_id, gt.degradation, gt.expected_status, status, codes,
                hacc, lf1, failed, cost, lat,
            )
        )  # fmt: skip
    return out


def summarise(rows: list[TripletOutcome]) -> dict:
    def block(rs: list[TripletOutcome]) -> dict:
        bad = [r for r in rs if r.expected != Status.APPROVE]
        good = [r for r in rs if r.expected == Status.APPROVE]
        mean = lambda xs: statistics.fmean(xs) if xs else float("nan")  # noqa: E731
        return {
            "n": len(rs),
            "header_acc": mean([mean(list(r.header_acc.values())) for r in rs]),
            "line_f1": mean([mean(list(r.line_f1.values())) for r in rs]),
            "doc_failure_rate": sum(r.failed_docs for r in rs) / (3 * len(rs)) if rs else 0,
            "cost_per_triplet": mean([r.cost for r in rs]),
            "latency_per_triplet": mean([r.latency for r in rs]),
            "false_approvals": sum(r.got == Status.APPROVE for r in bad),
            "bad_cases": len(bad),
            "stp": sum(r.got == Status.APPROVE for r in good) / len(good) if good else None,
            "review": sum(r.got == Status.NEEDS_REVIEW for r in rs) / len(rs) if rs else 0,
            # clean triplets wrongly flagged EXCEPTION (an extraction error shown as a discrepancy)
            "false_exc": sum(r.got == Status.EXCEPTION for r in good) / len(good) if good else None,
            # of everything flagged EXCEPTION, the share that really was bad
            "exc_precision": (
                sum(r.expected != Status.APPROVE for r in rs if r.got == Status.EXCEPTION) / n_exc
                if (n_exc := sum(r.got == Status.EXCEPTION for r in rs))
                else None
            ),
        }

    by_level: dict[str, list[TripletOutcome]] = defaultdict(list)
    for r in rows:
        by_level[r.degradation].append(r)
    return {"all": block(rows), **{k: block(v) for k, v in sorted(by_level.items())}}


def to_markdown(results: dict[str, dict], n: int, spent: dict[str, float]) -> str:
    pct = lambda x: "n/a" if x is None or x != x else f"{100 * x:.1f}%"  # noqa: E731
    lines = [
        f"# Extraction benchmark: {n} synthetic triplets (3 documents each)",
        "",
        "| Engine | Level | n | Header acc | Line F1 | Doc failures | $/triplet | s/triplet "
        "| False approvals | STP | Review | False exc. | Exc. precision |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for eng, summ in results.items():
        for level, m in summ.items():
            lines.append(
                f"| {eng} | {level} | {m['n']} | {pct(m['header_acc'])} | {pct(m['line_f1'])} | "
                f"{pct(m['doc_failure_rate'])} | ${m['cost_per_triplet']:.4f} | "
                f"{m['latency_per_triplet']:.1f} | **{m['false_approvals']}**/{m['bad_cases']} | "
                f"{pct(m['stp'])} | {pct(m['review'])} | {pct(m.get('false_exc'))} | "
                f"{pct(m.get('exc_precision'))} |"
            )
    lines += [
        "",
        "Billed this run (uncached calls only): "
        + ", ".join(f"{e} ${v:.4f}" for e, v in spent.items()),
        "",
        "_Header acc = mean exact-match over header fields; Line F1 requires description, "
        "quantity and price to match. Decisions use the full pipeline on the extracted documents "
        "(a failed extraction routes the triplet to NEEDS_REVIEW). Synthetic documents: absolute "
        "numbers are optimistic._",
    ]
    return "\n".join(lines) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--data", type=Path, required=True)
    ap.add_argument("--engines", default="haiku,nova-pro,textract")
    ap.add_argument("--limit", type=int, default=None, help="only the first N triplets (smoke)")
    ap.add_argument("--max-usd", type=float, required=True, help="hard cap on NEW spend this run")
    ap.add_argument("--cache", type=Path, default=Path("data/cache/extraction"))
    ap.add_argument("--region", default=os.environ.get("AWS_REGION", "ap-southeast-2"))
    ap.add_argument("--cache-only", action="store_true", help="re-score from cache; no AWS calls")
    ap.add_argument("--out", type=Path)
    ap.add_argument(
        "--cross-check",
        default=None,
        help="second engine (cache-only, free): disagreement lowers confidence",
    )
    ap.add_argument(
        "--downgrade",
        action="store_true",
        help="with --cross-check: a low-confidence EXCEPTION becomes NEEDS_REVIEW",
    )
    ap.add_argument(
        "--workers", type=int, default=1, help="parallel calls per engine (try 8 for BDA)"
    )
    a = ap.parse_args()

    folders = sorted(p.parent for p in a.data.glob("*/truth.json"))[: a.limit]
    pool = _distractor_pool(42)
    results, spent, remaining = {}, {}, a.max_usd
    for key in a.engines.split(","):
        runner = Runner(
            make_engine(key, a.region), a.cache, max_usd=remaining, cache_only=a.cache_only
        )
        try:
            if a.workers > 1 and not a.cache_only:
                prefetch(runner, folders, a.workers)
            second = None
            if a.cross_check:
                second = Runner(
                    make_engine(a.cross_check, a.region), a.cache, max_usd=0.0, cache_only=True
                )
            tol = replace(Tolerances.from_yaml(), downgrade_low_conf_exceptions=a.downgrade)
            rows = evaluate_engine(runner, folders, pool, second, tol if second else None)
            if second:
                key = f"{key}+{a.cross_check}" + ("+dg" if a.downgrade else "")
        except BudgetExceeded as e:
            print(f"[{key}] STOPPED: {e}")
            break
        results[key], spent[key] = summarise(rows), runner.spent
        remaining -= runner.spent
        print(f"[{key}] done: {runner.calls} calls, {runner.cached} cached, ${runner.spent:.4f}")
    md = to_markdown(results, len(folders), spent)
    print(md)
    if a.out:
        a.out.parent.mkdir(parents=True, exist_ok=True)
        a.out.write_text(md)
        a.out.with_suffix(".json").write_text(json.dumps(results, indent=2, default=str))


if __name__ == "__main__":
    main()
