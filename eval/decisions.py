"""Decision-level evaluation: synthetic triplets -> (optional extraction noise) -> pipeline.

Usage:
    python -m eval.decisions --n 1000 --seed 42 --noise none  --out eval/reports/decisions_none.md
    python -m eval.decisions --n 1000 --seed 42 --noise heavy --out eval/reports/decisions_heavy.md

Noise levels simulate extraction errors (OCR digit misreads, dropped SKUs, description typos) so
the routing and confidence logic is actually exercised. With ``none`` the inputs are perfect and
the pipeline is expected to be perfect: that run is a regression check, not a result.

Metric definitions (a decision "protects payment" if it is anything but APPROVE):
- false approval:   APPROVE where the ground truth is EXCEPTION            (critical; target 0)
- exception recall: share of truly-bad cases that are not approved
- exact recall:     share of truly-bad cases that are EXCEPTION *and* carry every planted code
- STP rate:         share of truly-clean cases auto-approved with no human
- review rate:      share of all cases sent to NEEDS_REVIEW
- false exception:  EXCEPTION where the ground truth is APPROVE
"""

from __future__ import annotations

import argparse
import json
import random
from collections import defaultdict
from dataclasses import dataclass, field, replace
from decimal import Decimal
from pathlib import Path

from threeway.extract.confidence import document_confidence
from threeway.pipeline import process
from threeway.rules import Tolerances
from threeway.schemas import GroundTruth, Status
from threeway.synth.generate import generate_triplet

NOISE_LEVELS = {
    #          sku_drop, digit_misread (per doc), desc_typo (per line), header_total_misread
    "none": (0.0, 0.0, 0.0, 0.0),
    "light": (0.10, 0.05, 0.10, 0.02),
    "heavy": (0.40, 0.25, 0.30, 0.10),
}
_MISREAD = {"0": "8", "1": "7", "3": "8", "5": "6", "6": "5", "7": "1", "8": "0", "9": "4"}


def _misread(value: Decimal, rng: random.Random) -> Decimal:
    s = str(value)
    spots = [i for i, ch in enumerate(s) if ch in _MISREAD]
    if not spots:
        return value
    i = rng.choice(spots)
    return Decimal(s[:i] + _MISREAD[s[i]] + s[i + 1 :])


def _typo(text: str, rng: random.Random) -> str:
    if len(text) < 4:
        return text
    i = rng.randrange(1, len(text) - 2)
    return text[:i] + text[i + 1] + text[i] + text[i + 2 :]  # swap two adjacent characters


def perturb(doc, rng: random.Random, level: str):
    """Simulate extraction errors on one document. Never touches the ground truth itself."""
    sku_p, misread_p, typo_p, total_p = NOISE_LEVELS[level]
    lines = []
    for ln in doc.lines:
        upd: dict = {}
        if ln.sku and rng.random() < sku_p:
            upd["sku"] = None
        if rng.random() < typo_p:
            upd["description"] = _typo(ln.description, rng)
        lines.append(ln.model_copy(update=upd) if upd else ln)
    if lines and rng.random() < misread_p:  # one OCR digit error in a number, total NOT recomputed
        k = rng.randrange(len(lines))
        field_name = rng.choice(["quantity", "unit_price"] if lines[k].unit_price else ["quantity"])
        lines[k] = lines[k].model_copy(
            update={field_name: _misread(getattr(lines[k], field_name), rng)}
        )
    update: dict = {"lines": lines}
    if hasattr(doc, "total") and rng.random() < total_p:
        update["total"] = _misread(doc.total, rng)
    return doc.model_copy(update=update)


@dataclass
class Row:
    triplet_id: str
    kind: str
    expected: Status
    expected_codes: list[str]
    got: Status
    got_codes: list[str]


@dataclass
class Report:
    n: int
    seed: int
    noise: str
    downgrade: bool = False
    rows: list[Row] = field(default_factory=list)

    # ---- aggregate metrics -------------------------------------------------------------
    def overall(self) -> dict[str, float | int]:
        bad = [r for r in self.rows if r.expected != Status.APPROVE]
        good = [r for r in self.rows if r.expected == Status.APPROVE]
        c = len(self.rows) or 1
        return {
            "n": len(self.rows),
            "expected_exceptions": len(bad),
            "expected_approvals": len(good),
            "false_approvals": sum(r.got == Status.APPROVE for r in bad),
            "exception_recall": _rate(sum(r.got != Status.APPROVE for r in bad), len(bad)),
            "exact_recall": _rate(sum(_exact(r) for r in bad), len(bad)),
            "stp_rate": _rate(sum(r.got == Status.APPROVE for r in good), len(good)),
            "false_exception_rate": _rate(sum(r.got == Status.EXCEPTION for r in good), len(good)),
            "exception_precision": _rate(
                sum(r.expected != Status.APPROVE for r in self.rows if r.got == Status.EXCEPTION),
                sum(r.got == Status.EXCEPTION for r in self.rows),
            ),
            "review_rate": sum(r.got == Status.NEEDS_REVIEW for r in self.rows) / c,
        }

    def per_type(self) -> dict[str, dict[str, float | int]]:
        by: dict[str, list[Row]] = defaultdict(list)
        for r in self.rows:
            by[r.kind].append(r)
        out = {}
        for kind, rs in sorted(by.items()):
            bad = [r for r in rs if r.expected != Status.APPROVE]
            out[kind] = {
                "n": len(rs),
                "approved": sum(r.got == Status.APPROVE for r in rs),
                "exception": sum(r.got == Status.EXCEPTION for r in rs),
                "review": sum(r.got == Status.NEEDS_REVIEW for r in rs),
                "false_approvals": sum(r.got == Status.APPROVE for r in bad),
                "recall": _rate(sum(r.got != Status.APPROVE for r in bad), len(bad))
                if bad
                else None,
                "exact_recall": _rate(sum(_exact(r) for r in bad), len(bad)) if bad else None,
            }
        return out

    def failures(self) -> list[Row]:
        return [r for r in self.rows if r.got == Status.APPROVE and r.expected != Status.APPROVE]

    # ---- rendering ---------------------------------------------------------------------
    def to_markdown(self) -> str:
        o = self.overall()
        dg = ", downgrade ON" if self.downgrade else ""
        pct = lambda x: "n/a" if x is None else f"{100 * x:.1f}%"  # noqa: E731
        lines = [
            f"# Decision eval: {self.n} synthetic triplets, seed {self.seed}, "
            f"noise `{self.noise}`{dg}",
            "",
            "| Metric | Value |",
            "|---|---|",
            f"| **False approvals** (critical, target 0) | **{o['false_approvals']}** "
            f"of {o['expected_exceptions']} bad cases |",
            f"| Exception recall (bad cases not approved) | {pct(o['exception_recall'])} |",
            f"| Exact recall (EXCEPTION with every planted code) | {pct(o['exact_recall'])} |",
            f"| Straight-through rate (clean cases auto-approved) | {pct(o['stp_rate'])} |",
            f"| False-exception rate (clean cases wrongly flagged) | "
            f"{pct(o['false_exception_rate'])} |",
            f"| EXCEPTION precision (flagged exceptions that are real) | "
            f"{pct(o['exception_precision'])} |",
            f"| NEEDS_REVIEW rate (all cases) | {pct(o['review_rate'])} |",
            "",
            "## Per planted discrepancy type",
            "",
            "| Type | n | Approved | Exception | Review | False appr. | Recall | Exact recall |",
            "|---|---:|---:|---:|---:|---:|---:|---:|",
        ]
        for kind, m in self.per_type().items():
            lines.append(
                f"| {kind} | {m['n']} | {m['approved']} | {m['exception']} | {m['review']} | "
                f"{m['false_approvals']} | {pct(m['recall'])} | {pct(m['exact_recall'])} |"
            )
        fails = self.failures()
        if fails:
            lines += ["", "## False approvals (investigate)", ""]
            lines += [f"- `{r.triplet_id}` {r.kind}: expected {r.expected_codes}" for r in fails]
        lines += [
            "",
            "_Recall counts any non-APPROVE outcome (human review also protects payment). "
            "Synthetic data: the generator keeps documents mutually consistent, so treat absolute "
            "numbers as a regression baseline, not a production estimate._",
        ]
        return "\n".join(lines) + "\n"

    def to_json(self) -> str:
        return json.dumps(
            {
                "n": self.n,
                "seed": self.seed,
                "noise": self.noise,
                "downgrade": self.downgrade,
                "overall": self.overall(),
                "per_type": self.per_type(),
                "false_approval_ids": [r.triplet_id for r in self.failures()],
            },
            indent=2,
        )


def _rate(num: int, den: int) -> float:
    return num / den if den else 1.0


def _exact(r: Row) -> bool:
    return r.got == Status.EXCEPTION and set(r.expected_codes) <= set(r.got_codes)


def _distractor_pool(seed: int, size: int = 40) -> list[GroundTruth]:
    return [generate_triplet(seed + 100_000, j) for j in range(size)]


def run(n: int, seed: int, noise: str = "none", downgrade: bool = False) -> Report:
    pool = _distractor_pool(seed)
    tol = replace(Tolerances.from_yaml(), downgrade_low_conf_exceptions=downgrade)
    report = Report(n=n, seed=seed, noise=noise, downgrade=downgrade)
    for i in range(n):
        gt = generate_triplet(seed, i)
        rng = random.Random(f"{seed}:{i}:noise")
        po = perturb(gt.po, rng, noise)
        grn = perturb(gt.grn, rng, noise)
        inv = perturb(gt.invoice, rng, noise)
        others = [d for j, d in enumerate(pool) if j != i % len(pool)][:25]
        conf = {
            "po": document_confidence(po)[0],
            "grn": document_confidence(grn)[0],
            "invoice": document_confidence(inv)[0],
        }
        res = process(
            inv,
            [po, *(d.po for d in others)],
            [grn, *(d.grn for d in others)],
            gt.prior_invoices,
            tol=tol,
            doc_confidence=conf,
        )
        report.rows.append(
            Row(
                gt.triplet_id,
                gt.discrepancies[0].value,
                gt.expected_status,
                gt.expected_reason_codes,
                res.status,
                res.reason_codes,
            )
        )
    return report


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--n", type=int, default=1000)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--noise", choices=list(NOISE_LEVELS), default="none")
    ap.add_argument(
        "--downgrade", action="store_true", help="EXCEPTION -> NEEDS_REVIEW on low confidence"
    )
    ap.add_argument("--out", type=Path, help="write markdown here (and a .json beside it)")
    a = ap.parse_args()
    rep = run(a.n, a.seed, a.noise, a.downgrade)
    md = rep.to_markdown()
    print(md)
    if a.out:
        a.out.parent.mkdir(parents=True, exist_ok=True)
        a.out.write_text(md)
        a.out.with_suffix(".json").write_text(rep.to_json())


if __name__ == "__main__":
    main()
