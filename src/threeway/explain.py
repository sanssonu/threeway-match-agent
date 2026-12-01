"""Plain-English explanations of a decision. Models explain; they never decide.

``explain`` is deterministic: it turns the reason codes and rule evidence into sentences, so every
claim is traceable to a rule. ``LlmExplainer`` optionally rewrites those facts into a short
reviewer-friendly note. Safety rails, so an LLM can never change or invent anything:

- it receives only the facts already produced by the rules engine, never the documents;
- ``attach`` writes ``result.explanation`` and nothing else (status and codes are untouched);
- every number in its answer must already appear in the facts, otherwise the deterministic text
  is used instead (any error or empty answer falls back the same way).
"""

from __future__ import annotations

import re

from threeway.schemas import MatchResult, Status

_MESSAGES = {
    "PRICE_VARIANCE": "invoice line {invoice_line}: unit price {invoice_price} vs PO price "
    "{po_price} ({pct}% over tolerance)",
    "QTY_OVERBILLED": "invoice line {invoice_line}: billed {invoiced} but only {received} received",
    "OVER_RECEIPT": "PO line {po_line}: received {received} but only {ordered} ordered",
    "SHORT_SHIPMENT": "PO line {po_line}: ordered {ordered}, received {received} (informational)",
    "EXTRA_LINE": "invoice line {invoice_line} (SKU {sku}) is not on the PO",
    "MISSING_LINE": "PO line {po_line} (SKU {sku}) is neither invoiced nor received "
    "(informational)",
    "TAX_ERROR": "stated tax {stated} vs recomputed {recomputed} (basis: {basis})",
    "TOTAL_MISMATCH": "invoice arithmetic does not add up ({reason})",
    "DUPLICATE_INVOICE": "looks like a duplicate of invoice {prior_invoice}",
    "prior_invoice": "looks like a duplicate of invoice {prior_invoice}",
}

_ROUTING = {
    "PO_NOT_LINKED": "the invoice could not be linked to a purchase order",
    "GRN_NOT_FOUND": "no goods receipt was found for the linked purchase order",
    "LOW_LINK_CONFIDENCE": "the PO link rests on a weak fuzzy match",
    "LOW_ALIGNMENT_CONFIDENCE": "at least one line was paired by weak similarity",
    "LOW_EXTRACTION_CONFIDENCE": "a document read with low confidence (possible misread digit)",
    "EXTRACTION_FAILED": "at least one document could not be read",
}

_HEADLINE = {
    Status.APPROVE: "Approved: all checks passed.",
    Status.EXCEPTION: "Exception: the documents disagree.",
    Status.NEEDS_REVIEW: "Needs review: the evidence is not strong enough to decide automatically.",
}


def facts(result: MatchResult) -> list[str]:
    """One sentence per piece of rule evidence / routing reason."""
    out: list[str] = []
    for code in result.reason_codes:
        if code in _ROUTING:
            out.append(f"{code}: {_ROUTING[code]}")
            continue
        items = result.evidence.get(code) or [{}]
        template = _MESSAGES.get(code)
        for item in items if isinstance(items, list) else [items]:
            if template is None:
                out.append(code)
                continue
            try:
                out.append(f"{code}: {template.format(**item)}")
            except KeyError:  # evidence lacked a field: still say the code
                out.append(f"{code}")
    return out


def explain(result: MatchResult) -> str:
    """Deterministic explanation (always available, no model)."""
    lines = [_HEADLINE[result.status]]
    lines += [f"- {f}" for f in facts(result)]
    return "\n".join(lines)


_NUM = re.compile(r"\d+(?:[.,]\d+)*")


def _numbers(text: str) -> set[str]:
    return {n.replace(",", "") for n in _NUM.findall(text)}


def grounded(answer: str, source: str) -> bool:
    """True if every number in ``answer`` also appears in ``source``."""
    return _numbers(answer) <= _numbers(source)


_PROMPT = (
    "You write one short note (max 3 sentences) for an accounts-payable reviewer. Use ONLY the "
    "facts below. Do not add numbers, causes or advice that are not in the facts. Do not say "
    "whether to pay.\n\nDecision: {status}\nFacts:\n{facts}"
)


class LlmExplainer:
    """Rewrites the deterministic facts as a short note via the Bedrock Converse API."""

    def __init__(self, model_id: str, client=None, region: str | None = None):
        if client is None:
            import boto3

            client = boto3.client("bedrock-runtime", region_name=region)
        self.client, self.model_id = client, model_id

    def explain(self, result: MatchResult) -> str:
        base = explain(result)
        if not result.reason_codes:
            return base
        prompt = _PROMPT.format(status=result.status.value, facts="\n".join(facts(result)))
        try:
            resp = self.client.converse(
                modelId=self.model_id,
                messages=[{"role": "user", "content": [{"text": prompt}]}],
                inferenceConfig={"temperature": 0.0, "maxTokens": 300},
            )
            text = "".join(b.get("text", "") for b in resp["output"]["message"]["content"]).strip()
        except Exception:
            return base
        if not text or not grounded(text, prompt):
            return base
        return f"{_HEADLINE[result.status]} {text}"


def attach(result: MatchResult, explainer: LlmExplainer | None = None) -> MatchResult:
    """Set ``result.explanation``. Status and reason codes are never modified."""
    result.explanation = explainer.explain(result) if explainer else explain(result)
    return result
