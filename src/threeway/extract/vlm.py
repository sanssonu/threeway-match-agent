"""Main extractor: vision-language model on Bedrock via the Converse API.

A forced tool call (toolChoice) with a JSON schema derived from our Pydantic models gives
structured output. The model returns no confidence; see confidence.py for how we build it.
"""

from __future__ import annotations

import hashlib
import time
from pathlib import Path

from pydantic import ValidationError

from threeway.extract.base import ExtractionResult, image_bytes
from threeway.extract.parse import to_date, to_decimal
from threeway.schemas import DocType, GoodsReceipt, Invoice, PurchaseOrder

_MODELS = {DocType.PO: PurchaseOrder, DocType.GRN: GoodsReceipt, DocType.INVOICE: Invoice}

PROMPT = (
    "You are extracting data from a {kind} document image. Call the tool with exactly what is "
    "printed. Rules: copy numbers exactly as printed (no recalculation, no rounding); use null "
    "for anything not present; do not invent line items; keep line_no as printed. Quantities on "
    "a goods receipt are the quantities received. "
    "po_reference is the purchase order number this document refers to; it may be labelled "
    "'PO Ref', 'PO No', 'Your order', 'Order ref' or 'REF'. Return just the number (for example "
    "PO-123456), without the label. doc_number is this document's own number, not the PO's. "
    "Dates: return YYYY-MM-DD. A numeric date such as 01/04/2026 is DAY/MONTH/YEAR (1 April "
    "2026), not month first; a date with a month name is unambiguous. Currency as an ISO code "
    "(INR, USD, EUR). Read every digit of numbers and dates carefully."
)
# changes whenever the prompt changes, so cached results from an older prompt are never reused
CACHE_TAG = hashlib.sha1(PROMPT.encode()).hexdigest()[:8]


def tool_schema(doc_type: DocType) -> dict:
    schema = _MODELS[doc_type].model_json_schema()
    schema.pop("title", None)
    return schema


class VlmExtractor:
    def __init__(
        self,
        model_id: str,
        client=None,
        region: str | None = None,
        price_in_per_mtok: float = 0.0,
        price_out_per_mtok: float = 0.0,
    ):
        if client is None:
            import boto3
            from botocore.config import Config

            # parallel workers hit Bedrock rate limits: back off rather than fail the document
            client = boto3.client(
                "bedrock-runtime",
                region_name=region,
                config=Config(retries={"max_attempts": 10, "mode": "adaptive"}),
            )
        self.client = client
        self.model_id = model_id
        self.name = f"vlm:{model_id}"
        self.p_in, self.p_out = price_in_per_mtok, price_out_per_mtok
        self.cache_tag = CACHE_TAG

    def extract(self, path: Path, doc_type: DocType) -> ExtractionResult:
        data, fmt = image_bytes(path)
        tool = {
            "toolSpec": {
                "name": "record_document",
                "description": "Record the extracted document.",
                "inputSchema": {"json": tool_schema(doc_type)},
            }
        }
        t0 = time.perf_counter()
        try:
            resp = self.client.converse(
                modelId=self.model_id,
                messages=[
                    {
                        "role": "user",
                        "content": [
                            {"text": PROMPT.format(kind=doc_type.value)},
                            {"image": {"format": fmt, "source": {"bytes": data}}},
                        ],
                    }
                ],
                toolConfig={"tools": [tool], "toolChoice": {"tool": {"name": "record_document"}}},
                inferenceConfig={"temperature": 0.0, "maxTokens": 4096},
            )
        except Exception as e:  # network/throttle/validation: record, don't crash the batch
            return ExtractionResult(
                self.name, None, latency_s=time.perf_counter() - t0, error=repr(e)
            )
        latency = time.perf_counter() - t0
        usage = resp.get("usage", {})
        cost = (
            usage.get("inputTokens", 0) * self.p_in + usage.get("outputTokens", 0) * self.p_out
        ) / 1e6
        payload = next(
            (b["toolUse"]["input"] for b in resp["output"]["message"]["content"] if "toolUse" in b),
            None,
        )
        if payload is None:
            return ExtractionResult(
                self.name,
                None,
                cost_usd=cost,
                latency_s=latency,
                error="no tool call in response",
                raw=resp.get("output", {}),
            )
        try:
            doc = _MODELS[doc_type].model_validate(_clean(payload))
        except ValidationError as e:
            return ExtractionResult(
                self.name,
                None,
                cost_usd=cost,
                latency_s=latency,
                error=f"schema validation: {e.error_count()} errors",
                raw=payload,
            )
        return ExtractionResult(self.name, doc, cost_usd=cost, latency_s=latency, raw=payload)


def _clean(p: dict) -> dict:
    """Normalise numeric/date strings the model may return before strict validation."""
    money = ("subtotal", "tax_total", "total")
    for k in money:
        if k in p:
            p[k] = to_decimal(p[k])
    if "issue_date" in p:
        p["issue_date"] = to_date(p["issue_date"])
    for ln in p.get("lines") or []:
        for k in ("quantity", "unit_price", "line_total", "tax_rate"):
            if k in ln:
                ln[k] = to_decimal(ln[k])
    return p
