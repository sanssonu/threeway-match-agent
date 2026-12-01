"""Failure analysis from cached extractions (free: never calls a model).

    python -m eval.failures --data data/eval150 --engines haiku45,nova-pro,nova-lite,bda \
        --out eval/reports/failure_analysis.md

Answers: which fields break, on which degradation level, which reason codes drive human review,
and what a false exception on a clean invoice is actually caused by.
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from pathlib import Path

from eval.decisions import _distractor_pool
from eval.extraction import _FILES, Runner, evaluate_engine, find_doc, make_engine
from eval.metrics import header_accuracy
from threeway.schemas import GroundTruth, Status


def _pct(n: int, d: int) -> str:
    return f"{100 * n / d:.0f}%" if d else "n/a"


def analyse(runner: Runner, folders: list[Path], pool: list[GroundTruth]) -> dict:
    field_err: dict[str, Counter] = defaultdict(Counter)  # level -> field -> wrong
    field_n: dict[str, Counter] = defaultdict(Counter)
    doc_fail: Counter = Counter()  # (level, doc type) -> failures
    doc_n: Counter = Counter()
    for folder in folders:
        gt = GroundTruth.model_validate_json((folder / "truth.json").read_text())
        truth = {"po": gt.po, "grn": gt.grn, "invoice": gt.invoice}
        for dt, stem in _FILES.items():
            path = find_doc(folder, stem)
            res = runner.run(path, dt) if path else None
            doc_n[(gt.degradation, stem)] += 1
            if res is None or res.doc is None:
                doc_fail[(gt.degradation, stem)] += 1
                continue
            for f, ok in header_accuracy(res.doc, truth[stem]).items():
                field_n[gt.degradation][f] += 1
                field_err[gt.degradation][f] += not ok

    rows = evaluate_engine(runner, folders, pool)
    spurious: Counter = Counter()  # codes on clean triplets (expected APPROVE)
    caught: Counter = Counter()  # codes on bad triplets that were not approved
    outcome: Counter = Counter()  # (kind, got) -> n
    for r in rows:
        kind = "clean" if r.expected == Status.APPROVE else "bad"
        outcome[(kind, r.got.value)] += 1
        for code in r.got_codes:
            (spurious if kind == "clean" else caught)[code] += 1
    return {
        "field_err": field_err,
        "field_n": field_n,
        "doc_fail": doc_fail,
        "doc_n": doc_n,
        "spurious": spurious,
        "caught": caught,
        "outcome": outcome,
    }


def to_markdown(name: str, a: dict) -> str:
    out = [f"## {name}", ""]
    levels = sorted(a["field_n"])
    fields = sorted({f for lv in levels for f in a["field_n"][lv]})
    out += [
        "**Header field error rate by degradation level** (documents that were read)",
        "",
        "| Field | " + " | ".join(levels) + " |",
        "|---|" + "---:|" * len(levels),
    ]
    for f in fields:
        cells = [_pct(a["field_err"][lv][f], a["field_n"][lv][f]) for lv in levels]
        out.append(f"| {f} | " + " | ".join(cells) + " |")
    out += ["", "**Documents that could not be read (share by level and type)**", ""]
    out += ["| Level | po | grn | invoice |", "|---|---:|---:|---:|"]
    for lv in levels:
        cells = [
            _pct(a["doc_fail"][(lv, t)], a["doc_n"][(lv, t)]) for t in ("po", "grn", "invoice")
        ]
        out.append(f"| {lv} | " + " | ".join(cells) + " |")
    clean_n = sum(v for (k, _), v in a["outcome"].items() if k == "clean")
    bad_n = sum(v for (k, _), v in a["outcome"].items() if k == "bad")
    out += [
        "",
        "**What happens to each kind of triplet**",
        "",
        "| | APPROVE | EXCEPTION | NEEDS_REVIEW |",
    ]
    out += ["|---|---:|---:|---:|"]
    for kind, n in (("clean", clean_n), ("bad", bad_n)):
        states = ("APPROVE", "EXCEPTION", "NEEDS_REVIEW")
        cells = [_pct(a["outcome"][(kind, s)], n) for s in states]
        out.append(f"| {kind} (n={n}) | " + " | ".join(cells) + " |")
    out += [
        "",
        "**Reason codes raised on clean triplets** (false alarms, except the informational",
        "SHORT_SHIPMENT / MISSING_LINE, which are legitimate on an approvable triplet)",
        "",
    ]
    out.append(", ".join(f"{c} x{n}" for c, n in a["spurious"].most_common()) or "none")
    out += ["", "**Reason codes raised on bad triplets**", ""]
    out.append(", ".join(f"{c} x{n}" for c, n in a["caught"].most_common()) or "none")
    return "\n".join(out) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--data", type=Path, required=True)
    ap.add_argument("--engines", default="haiku45,nova-pro,nova-lite")
    ap.add_argument("--cache", type=Path, default=Path("data/cache/extraction"))
    ap.add_argument("--region", default="ap-southeast-2")
    ap.add_argument("--out", type=Path)
    a = ap.parse_args()

    folders = sorted(p.parent for p in a.data.glob("*/truth.json"))
    pool = _distractor_pool(42)
    parts = [f"# Failure analysis: {len(folders)} synthetic triplets\n"]
    for key in a.engines.split(","):
        runner = Runner(make_engine(key, a.region), a.cache, max_usd=0.0, cache_only=True)
        parts.append(to_markdown(key, analyse(runner, folders, pool)))
    md = "\n".join(parts)
    print(md)
    if a.out:
        a.out.parent.mkdir(parents=True, exist_ok=True)
        a.out.write_text(md)


if __name__ == "__main__":
    main()
