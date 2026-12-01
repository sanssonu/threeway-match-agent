"""AWS Lambda entry point: documents in S3 -> decision in DynamoDB.

Event (Step Functions passes it through):
    {"case_id": "INV-1", "invoice": "incoming/inv.pdf",
     "pos": ["erp/po1.pdf", ...], "grns": ["erp/grn1.pdf", ...]}   # keys in DOCUMENT_BUCKET

Reads the files with a Bedrock vision model (MODEL_ID), runs the same ``agent.decide`` the CLI
uses, stores the decision, and returns it. Models read, rules decide: the handler adds no logic
of its own. Duplicate detection needs history, so earlier invoices are loaded from the table.
"""

from __future__ import annotations

import json
import os
import tempfile
from datetime import UTC, datetime
from pathlib import Path

from threeway.agent import decide
from threeway.schemas import DocType, Invoice
from threeway.tracing import span

HISTORY_LIMIT = 1000  # recent invoices checked for duplicates (see infra README for scaling)
GSI = "by_kind"


def _default_clients():
    import boto3

    return boto3.client("s3"), boto3.resource("dynamodb").Table(os.environ["DECISIONS_TABLE"])


def _default_extractor():
    from threeway.extract.vlm import VlmExtractor

    return VlmExtractor(os.environ.get("MODEL_ID", "apac.amazon.nova-lite-v1:0"))


class _Recording:
    """Wraps an extractor and remembers the invoice it read (stored for later duplicate checks)."""

    def __init__(self, inner):
        self.inner, self.name, self.invoice = inner, inner.name, None

    def extract(self, path, doc_type):
        res = self.inner.extract(path, doc_type)
        if doc_type == DocType.INVOICE:
            self.invoice = res.doc
        return res


def _fetch(s3, bucket: str, key: str, dest: Path) -> Path:
    path = dest / Path(key).name
    s3.download_file(bucket, key, str(path))
    return path


def load_history(table) -> list[Invoice]:
    """Invoices decided earlier, newest first, for duplicate detection."""
    from boto3.dynamodb.conditions import Key

    resp = table.query(
        IndexName=GSI,
        KeyConditionExpression=Key("kind").eq("INVOICE"),
        ScanIndexForward=False,
        Limit=HISTORY_LIMIT,
    )
    out = []
    for item in resp.get("Items", []):
        try:
            out.append(Invoice.model_validate_json(item["invoice"]))
        except Exception:  # an unreadable old record must not block new decisions
            continue
    return out


def lambda_handler(event, context=None, *, s3=None, table=None, extractor=None, bucket=None):
    if s3 is None or table is None:
        s3, table = _default_clients()
    extractor = _Recording(extractor or _default_extractor())
    bucket = bucket or os.environ["DOCUMENT_BUCKET"]
    case_id = event["case_id"]

    with tempfile.TemporaryDirectory() as tmp, span("decide", case_id):
        d = Path(tmp)
        invoice = _fetch(s3, bucket, event["invoice"], d)
        pos = [_fetch(s3, bucket, k, d) for k in event["pos"]]
        grns = [_fetch(s3, bucket, k, d) for k in event["grns"]]
        with span("history", case_id):
            prior = load_history(table)
        result = decide(extractor, invoice, pos, grns, prior_invoices=prior)

    decision = {
        "case_id": case_id,
        "status": result.status.value,
        "reason_codes": result.reason_codes,
        "explanation": result.explanation,
    }
    table.put_item(
        Item={
            **decision,
            "kind": "INVOICE",
            "created_at": datetime.now(UTC).isoformat(timespec="milliseconds"),
            "evidence": json.dumps(result.evidence, default=str),
            # the invoice as read, so later invoices can be checked against it for duplicates
            "invoice": extractor.invoice.model_dump_json() if extractor.invoice else "",
        }
    )
    return decision
