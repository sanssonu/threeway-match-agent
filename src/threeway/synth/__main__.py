"""CLI: python -m threeway.synth --n 300 --seed 42 --out data/synthetic"""

from __future__ import annotations

import argparse
from pathlib import Path

from threeway.schemas import Discrepancy
from threeway.synth.generate import generate_triplet
from threeway.synth.render import render_triplet

LEVELS = ["clean", "scanned", "photo"]


def main() -> None:
    ap = argparse.ArgumentParser(description="Generate synthetic PO/GRN/Invoice triplets.")
    ap.add_argument("--n", type=int, default=30)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--out", type=Path, default=Path("data/synthetic"))
    ap.add_argument("--degradation", choices=[*LEVELS, "mixed"], default="mixed")
    ap.add_argument(
        "--kind",
        choices=[d.value for d in Discrepancy],
        default=None,
        help="force one discrepancy type (default: weighted random mix)",
    )
    ap.add_argument("--no-render", action="store_true", help="write truth.json only")
    args = ap.parse_args()

    for i in range(args.n):
        level = LEVELS[i % 3] if args.degradation == "mixed" else args.degradation
        gt = generate_triplet(args.seed, i, Discrepancy(args.kind) if args.kind else None, level)
        if args.no_render:
            d = args.out / gt.triplet_id
            d.mkdir(parents=True, exist_ok=True)
            (d / "truth.json").write_text(gt.model_dump_json(indent=2))
        else:
            render_triplet(gt, args.out)
    print(f"wrote {args.n} triplets to {args.out}")


if __name__ == "__main__":
    main()
