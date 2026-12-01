"""Review queue: the cases a human must look at, and the log of what they decided.

    # build a queue from rendered triplets (free when extraction is already cached)
    uv run python -m threeway.review build --data data/eval30 --engine nova-lite \
        --cache data/cache/extraction --out data/review/queue.json
    # browse and act on it
    uv run streamlit run app/review_app.py

A case is every triplet whose decision is not APPROVE. The human's action is recorded in an
append-only JSONL log (the latest action per case wins). The queue is advisory: this module never
pays anything, it only records what the reviewer decided.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel, Field

from threeway.agent import decide
from threeway.extract.base import Extractor
from threeway.schemas import GroundTruth, MatchResult, Status

ACTIONS = ("APPROVE", "REJECT", "ESCALATE")


class Case(BaseModel):
    case_id: str
    status: Status
    reason_codes: list[str]
    explanation: str
    evidence: dict[str, object] = Field(default_factory=dict)
    files: dict[str, str] = Field(default_factory=dict)  # "po" | "grn" | "invoice" -> path
    expected_status: Status | None = None  # known only for synthetic data
    degradation: str | None = None
    audit: bool = False  # an APPROVE the system made, sampled so a human can check it


class Action(BaseModel):
    case_id: str
    action: str
    note: str = ""
    reviewer: str = ""
    at: str = ""


def make_case(
    case_id: str,
    result: MatchResult,
    files: dict[str, Path],
    expected: Status | None = None,
    degradation: str | None = None,
    audit: bool = False,
) -> Case:
    return Case(
        case_id=case_id,
        status=result.status,
        reason_codes=result.reason_codes,
        explanation=result.explanation,
        evidence=result.evidence,
        files={k: str(v) for k, v in files.items()},
        expected_status=expected,
        degradation=degradation,
        audit=audit,
    )


def build_queue(
    folders: list[Path],
    extractor: Extractor,
    pool: list[GroundTruth] | None = None,
    include_approved: bool = False,
    audit_fraction: float = 0.0,
) -> list[Case]:
    """Decide every triplet folder; keep the ones that need a human (all, if asked).

    ``audit_fraction`` also queues a deterministic sample of the system's APPROVEs. Reviewers
    otherwise never see approvals, so a wrongly approved invoice could never be discovered.
    """
    pool = pool or []
    cases: list[Case] = []
    for n, folder in enumerate(folders):
        gt = GroundTruth.model_validate_json((folder / "truth.json").read_text())
        files = {
            k: next(p for p in sorted(folder.glob(f"{k}.*")) if p.suffix != ".json")
            for k in ("po", "grn", "invoice")
        }
        others = [d for j, d in enumerate(pool) if j != n % max(len(pool), 1)][:25]
        result = decide(
            extractor,
            files["invoice"],
            [files["po"]],
            [files["grn"]],
            gt.prior_invoices,
            extra_pos=[d.po for d in others],
            extra_grns=[d.grn for d in others],
        )
        audited = result.status == Status.APPROVE and _in_sample(gt.triplet_id, audit_fraction)
        if include_approved or result.status != Status.APPROVE or audited:
            cases.append(
                make_case(
                    gt.triplet_id,
                    result,
                    files,
                    gt.expected_status,
                    gt.degradation,
                    audit=audited and not include_approved,
                )
            )
    return cases


def _in_sample(case_id: str, fraction: float) -> bool:
    """Stable pseudo-random membership: the same case is always in or out of the sample."""
    if fraction <= 0:
        return False
    return int(hashlib.sha1(case_id.encode()).hexdigest(), 16) % 10_000 < fraction * 10_000


def save_queue(cases: list[Case], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps([c.model_dump(mode="json") for c in cases], indent=1))


def load_queue(path: Path) -> list[Case]:
    return [Case.model_validate(c) for c in json.loads(path.read_text())]


def record_action(
    log: Path, case_id: str, action: str, note: str = "", reviewer: str = ""
) -> Action:
    if action not in ACTIONS:
        raise ValueError(f"action must be one of {ACTIONS}, got {action!r}")
    entry = Action(
        case_id=case_id,
        action=action,
        note=note,
        reviewer=reviewer,
        at=datetime.now(UTC).isoformat(timespec="seconds"),
    )
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("a") as f:
        f.write(entry.model_dump_json() + "\n")
    return entry


def latest_actions(log: Path) -> dict[str, Action]:
    """case_id -> the most recent action (later lines win)."""
    if not log.exists():
        return {}
    out: dict[str, Action] = {}
    for line in log.read_text().splitlines():
        if line.strip():
            a = Action.model_validate_json(line)
            out[a.case_id] = a
    return out


def pending(cases: list[Case], log: Path) -> list[Case]:
    done = latest_actions(log)
    return [c for c in cases if c.case_id not in done]


LABELS = {"APPROVE": Status.APPROVE, "REJECT": Status.EXCEPTION, "ESCALATE": Status.NEEDS_REVIEW}


class Correction(BaseModel):
    """One reviewed case as an eval case: what the system said and what a human decided."""

    case_id: str
    system_status: Status
    reason_codes: list[str]
    reviewer_action: str
    label: Status  # the human's decision as a Status (APPROVE / EXCEPTION / NEEDS_REVIEW)
    agrees: bool
    audit: bool
    note: str = ""
    files: dict[str, str] = Field(default_factory=dict)
    expected_status: Status | None = None  # synthetic ground truth, when known


def export_corrections(cases: list[Case], log: Path) -> list[Correction]:
    done = latest_actions(log)
    out = []
    for c in cases:
        a = done.get(c.case_id)
        if a is None:
            continue
        label = LABELS[a.action]
        out.append(
            Correction(
                case_id=c.case_id,
                system_status=c.status,
                reason_codes=c.reason_codes,
                reviewer_action=a.action,
                label=label,
                agrees=label == c.status,
                audit=c.audit,
                note=a.note,
                files=c.files,
                expected_status=c.expected_status,
            )
        )
    return out


def correction_report(corrections: list[Correction]) -> dict:
    """How well the system matched the humans. A reviewer overturning an audited APPROVE is a
    *false approval found in production*, the one number that must stay at zero."""
    n = len(corrections)
    audited = [c for c in corrections if c.audit]
    flagged = [c for c in corrections if not c.audit]
    return {
        "reviewed": n,
        "agree_rate": sum(c.agrees for c in corrections) / n if n else None,
        "false_alarms": sum(c.label == Status.APPROVE for c in flagged),  # flagged, human approved
        "confirmed_problems": sum(c.label == Status.EXCEPTION for c in flagged),
        "escalated": sum(c.label == Status.NEEDS_REVIEW for c in flagged),
        "audited": len(audited),
        "false_approvals_found": sum(c.label != Status.APPROVE for c in audited),
    }


def main() -> None:
    ap = argparse.ArgumentParser(description="Build a review queue from rendered triplets.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("--data", type=Path, required=True)
    b.add_argument("--engine", default="nova-lite")
    b.add_argument("--cache", type=Path, default=Path("data/cache/extraction"))
    b.add_argument("--region", default="ap-southeast-2")
    b.add_argument("--out", type=Path, default=Path("data/review/queue.json"))
    b.add_argument("--seed", type=int, default=42, help="seed of the distractor pool")
    b.add_argument("--all", action="store_true", help="include approved cases")
    b.add_argument("--audit", type=float, default=0.0, help="share of APPROVEs to queue (0-1)")
    e = sub.add_parser("export", help="turn reviewer actions into eval cases and a report")
    e.add_argument("--queue", type=Path, default=Path("data/review/queue.json"))
    e.add_argument("--out", type=Path, default=Path("data/review/corrections.jsonl"))
    args = ap.parse_args()

    if args.cmd == "export":
        qpath = args.queue
        corrections = export_corrections(load_queue(qpath), qpath.with_name("actions.jsonl"))
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text("".join(c.model_dump_json() + "\n" for c in corrections))
        print(f"{len(corrections)} corrections -> {args.out}")
        print(json.dumps(correction_report(corrections), indent=1))
        return

    from eval.decisions import _distractor_pool
    from eval.extraction import Runner, make_engine

    engine = make_engine(args.engine, args.region)
    runner = Runner(engine, args.cache, max_usd=0.0, cache_only=True)  # never calls the model

    class CachedOnly:
        name = engine.name

        def extract(self, path, doc_type):
            return runner.run(path, doc_type)

    folders = sorted(p for p in args.data.iterdir() if (p / "truth.json").exists())
    cases = build_queue(folders, CachedOnly(), _distractor_pool(args.seed), args.all, args.audit)
    save_queue(cases, args.out)
    print(f"{len(cases)} of {len(folders)} triplets need review -> {args.out}")


if __name__ == "__main__":
    main()
