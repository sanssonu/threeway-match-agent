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
    )


def build_queue(
    folders: list[Path],
    extractor: Extractor,
    pool: list[GroundTruth] | None = None,
    include_approved: bool = False,
) -> list[Case]:
    """Decide every triplet folder; keep the ones that need a human (all, if asked)."""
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
        if include_approved or result.status != Status.APPROVE:
            cases.append(
                make_case(gt.triplet_id, result, files, gt.expected_status, gt.degradation)
            )
    return cases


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
    args = ap.parse_args()

    from eval.decisions import _distractor_pool
    from eval.extraction import Runner, make_engine

    engine = make_engine(args.engine, args.region)
    runner = Runner(engine, args.cache, max_usd=0.0, cache_only=True)  # never calls the model

    class CachedOnly:
        name = engine.name

        def extract(self, path, doc_type):
            return runner.run(path, doc_type)

    folders = sorted(p for p in args.data.iterdir() if (p / "truth.json").exists())
    cases = build_queue(folders, CachedOnly(), _distractor_pool(args.seed), args.all)
    save_queue(cases, args.out)
    print(f"{len(cases)} of {len(folders)} triplets need review -> {args.out}")


if __name__ == "__main__":
    main()
