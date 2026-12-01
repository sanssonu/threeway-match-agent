"""Line-alignment stress test: does embedding similarity beat lexical similarity?

    AWS_PROFILE=<profile> python -m eval.alignment --n 100 --out eval/reports/alignment.md

Every SKU is stripped so only description, quantity and price can pair the lines. Scored against
the generator's ground-truth line links over all 11 discrepancy types. Reports misaligned
triplets and (the critical metric) false approvals when the alignment feeds the rules engine.
Cost: one embedding call per distinct description, i.e. a few cents at most.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from threeway.embed import EmbeddingSimilarity, TitanEmbedder
from threeway.match import THRESHOLD, align_lines, lexical_similarity
from threeway.rules import evaluate
from threeway.schemas import Discrepancy, Status
from threeway.synth.generate import CATALOG, generate_triplet

_REWORDED = {sku: variants[2] for sku, variants, _ in CATALOG}


def _strip(doc):
    return doc.model_copy(
        update={"lines": [ln.model_copy(update={"sku": None}) for ln in doc.lines]}
    )


def _triples(als):
    return {(a.po_line, a.grn_line, a.invoice_line) for a in als}


def _harden(gt):
    """Worst case for a matcher: every quantity equal (so quantity says nothing) and the GRN and
    invoice descriptions fully reworded, with no SKUs. The price-less GRN can then only be paired
    by what the description means."""
    qty = gt.po.lines[0].quantity

    def lines(doc, reword):
        return [
            ln.model_copy(
                update={
                    "sku": None,
                    "quantity": qty,
                    "description": _REWORDED.get(ln.sku, ln.description)
                    if reword
                    else ln.description,
                }
            )
            for ln in doc.lines
        ]

    return (
        gt.po.model_copy(update={"lines": lines(gt.po, False)}),
        gt.grn.model_copy(update={"lines": lines(gt.grn, True)}),
        gt.invoice.model_copy(update={"lines": lines(gt.invoice, True)}),
    )


def run(sim, n: int, seed: int = 11, threshold: float = THRESHOLD, hard: bool = False) -> dict:
    total = bad = false_approvals = drift_total = drift_bad = 0
    for kind in Discrepancy:
        for i in range(n):
            gt = generate_triplet(seed, i, kind)
            if hard and len(gt.po.lines) < 2:
                continue
            po, grn, inv = (
                _harden(gt) if hard else (_strip(gt.po), _strip(gt.grn), _strip(gt.invoice))
            )
            als = align_lines(po, grn, inv, sim=sim, threshold=threshold)
            wrong = _triples(als) != set(gt.line_links)
            total += 1
            bad += wrong
            if kind == Discrepancy.DESCRIPTION_DRIFT:
                drift_total += 1
                drift_bad += wrong
            if not hard:  # hard mode changes quantities, so the planted labels no longer apply
                res = evaluate(po, grn, inv, als, gt.prior_invoices)
                false_approvals += (
                    res.status == Status.APPROVE and gt.expected_status != Status.APPROVE
                )
    return {
        "n": total,
        "misaligned": bad,
        "drift_n": drift_total,
        "drift_misaligned": drift_bad,
        "false_approvals": false_approvals,
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--n", type=int, default=100, help="triplets per discrepancy type")
    ap.add_argument("--region", default="ap-southeast-2")
    ap.add_argument("--cache", type=Path, default=Path("data/cache/embeddings.json"))
    ap.add_argument("--out", type=Path)
    a = ap.parse_args()

    emb = TitanEmbedder(region=a.region, cache_path=a.cache)
    variants = {"lexical (default)": lexical_similarity}
    for mode in ("embedding", "blend", "max"):
        variants[f"embedding: {mode}"] = EmbeddingSimilarity(emb, mode, floor=0.0)
    variants["embedding: blend, floor 0.3"] = EmbeddingSimilarity(emb, "blend", floor=0.3)

    lines = [
        f"# Line alignment without SKUs ({a.n} triplets x {len(Discrepancy)} discrepancy types)",
        "",
        "**Normal**: SKUs removed. **Hard**: SKUs removed, every quantity equal, GRN and invoice",
        "descriptions fully reworded (only what a description means can pair the GRN lines).",
        "",
        "| Similarity | Normal: misaligned | Hard: misaligned | Hard: drift | False approvals |",
        "|---|---:|---:|---:|---:|",
    ]
    for name, sim in variants.items():
        r, h = run(sim, a.n), run(sim, a.n, hard=True)
        lines.append(
            f"| {name} | {r['misaligned']}/{r['n']} | {h['misaligned']}/{h['n']} "
            f"| {h['drift_misaligned']}/{h['drift_n']} | {r['false_approvals']} |"
        )
        print(lines[-1])
    emb.save()
    lines += [
        "",
        f"Embedding calls made: {emb.calls} (distinct descriptions; cached in {a.cache}).",
    ]
    if a.out:
        a.out.parent.mkdir(parents=True, exist_ok=True)
        a.out.write_text("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
