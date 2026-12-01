"""File-to-decision entry point: PDFs/images in, a decision with an explanation out.

    uv run python -m threeway.agent --invoice inv.pdf --pos po1.pdf po2.pdf --grns grn1.pdf \
        --engine nova-lite --max-usd 0.50

Flow: extract every document with the chosen engine -> derive document confidence from arithmetic
and format checks -> ``pipeline.process`` (link, align, rules, routing) -> explanation.
Models read the pages; rules decide. A document that cannot be read never produces an approval.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from threeway.explain import LlmExplainer, attach
from threeway.extract.base import Extractor
from threeway.extract.confidence import document_confidence
from threeway.link import link_documents
from threeway.match import Similarity, lexical_similarity
from threeway.pipeline import process
from threeway.rules import Tolerances
from threeway.schemas import (
    DocType,
    GoodsReceipt,
    Invoice,
    MatchResult,
    PurchaseOrder,
    Status,
)

EXTRACTION_FAILED = "EXTRACTION_FAILED"


def decide(
    extractor: Extractor,
    invoice_path: Path,
    po_paths: list[Path],
    grn_paths: list[Path],
    prior_invoices: list[Invoice] | None = None,
    explainer: LlmExplainer | None = None,
    extra_pos: list[PurchaseOrder] | None = None,
    extra_grns: list[GoodsReceipt] | None = None,
    second: Extractor | None = None,
    tol: Tolerances | None = None,
    sim: Similarity = lexical_similarity,
) -> MatchResult:
    """Extract the documents and return the match decision.

    ``second`` is an optional second engine: both read every document and any disagreement lowers
    that document's confidence (more review; set ``tol.downgrade_low_conf_exceptions`` to turn an
    exception that may be a misread into a review). It never changes a decision to APPROVE.
    ``extra_pos`` / ``extra_grns`` are already-known candidate documents (e.g. from an ERP) that
    join the extracted ones in linking.
    """
    failed: list[str] = []

    def read(path: Path, doc_type: DocType):
        res = extractor.extract(path, doc_type)
        if res.doc is None:
            failed.append(f"{path.name}: {res.error}")
        return res.doc

    invoice = read(invoice_path, DocType.INVOICE)
    pos = [d for p in po_paths if (d := read(p, DocType.PO)) is not None]
    grns = [d for p in grn_paths if (d := read(p, DocType.GRN)) is not None]
    pos += extra_pos or []
    grns += extra_grns or []

    if invoice is None:  # nothing to decide without the invoice
        result = MatchResult(
            status=Status.NEEDS_REVIEW,
            reason_codes=[EXTRACTION_FAILED],
            evidence={"extraction_errors": failed},
        )
        return attach(result, explainer)

    link, grn = link_documents(invoice, pos, grns)
    twin: dict[int, object] = {}  # id(document) -> the same document read by the second engine
    if second is not None:
        for doc, path, dt in [
            (invoice, invoice_path, DocType.INVOICE),
            *((d, p, DocType.PO) for d, p in zip(pos, po_paths, strict=False) if d is link.po),
            *((d, p, DocType.GRN) for d, p in zip(grns, grn_paths, strict=False) if d is grn),
        ]:
            twin[id(doc)] = second.extract(path, dt).doc
    conf = {"invoice": document_confidence(invoice, twin.get(id(invoice)))[0]}
    if link.po is not None:
        conf["po"] = document_confidence(link.po, twin.get(id(link.po)))[0]
    if grn is not None:
        conf["grn"] = document_confidence(grn, twin.get(id(grn)))[0]

    result = process(invoice, pos, grns, prior_invoices, tol=tol, sim=sim, doc_confidence=conf)
    if failed:
        # An unreadable PO/GRN might have been the right one, so a missing link is not "unmatched".
        result.evidence["extraction_errors"] = failed
        if result.status == Status.NEEDS_REVIEW:
            result.reason_codes = sorted({*result.reason_codes, EXTRACTION_FAILED})
    return attach(result, explainer)


def _engine(key: str, region: str) -> Extractor:
    from eval.extraction import make_engine

    return make_engine(key, region)


def main() -> None:
    ap = argparse.ArgumentParser(description="Decide one invoice from document files.")
    ap.add_argument("--invoice", type=Path, required=True)
    ap.add_argument("--pos", type=Path, nargs="+", required=True, help="candidate POs")
    ap.add_argument("--grns", type=Path, nargs="+", required=True, help="candidate GRNs")
    ap.add_argument("--engine", default="nova-lite", help="key from eval.extraction.ENGINES")
    ap.add_argument("--region", default="ap-southeast-2")
    ap.add_argument("--cross-check", default=None, help="second engine key; disagreement => review")
    ap.add_argument(
        "--embeddings",
        action="store_true",
        help="pair lines with Titan embeddings (far better when descriptions are reworded)",
    )
    ap.add_argument("--llm-explain", default=None, help="Bedrock model id for the LLM note")
    args = ap.parse_args()

    explainer = LlmExplainer(args.llm_explain, region=args.region) if args.llm_explain else None
    sim = lexical_similarity
    if args.embeddings:
        from threeway.embed import EmbeddingSimilarity, TitanEmbedder

        sim = EmbeddingSimilarity(TitanEmbedder(region=args.region), "embedding")
    second = _engine(args.cross_check, args.region) if args.cross_check else None
    result = decide(_engine(args.engine, args.region), args.invoice, args.pos, args.grns,
                    explainer=explainer, second=second, sim=sim)  # fmt: skip
    print(result.explanation)
    print(json.dumps({"status": result.status.value, "reason_codes": result.reason_codes}))


if __name__ == "__main__":
    main()
