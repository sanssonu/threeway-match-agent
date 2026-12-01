"""Baseline B: Amazon Bedrock Data Automation (BDA) with a custom blueprint.

Uses the *asynchronous* API (S3 in, S3 out, poll for the job): AWS rejects document blueprints on
SYNC projects and on inline blueprints in the sync call, so async is the only route to custom
fields on documents.

BDA returns flat field names (see ``scripts/make_bda_blueprints.py``); ``parse_custom_output``
maps them back onto our Pydantic schemas so every engine feeds the same pipeline.

ASSUMPTIONS TO VERIFY against the first real response (everything is isolated in
``parse_custom_output`` so a fix is one function):
- job metadata (``job_metadata.json``) lists ``output_metadata[].segment_metadata[]`` with
  ``custom_output_status`` and ``custom_output_path``.
- the custom output JSON has ``inference_result`` (field -> value; ``lines`` -> list of dicts) and
  ``explainability_info`` (list whose first item maps field -> {"confidence": float, ...}).
- the default data-automation-profile ARN pattern in ``default_profile_arn``.
"""

from __future__ import annotations

import json
import time
import uuid
from pathlib import Path

from pydantic import ValidationError

from threeway.extract.base import ExtractionResult
from threeway.extract.parse import to_date, to_decimal
from threeway.schemas import DocType, GoodsReceipt, Invoice, PurchaseOrder

_MODELS = {DocType.PO: PurchaseOrder, DocType.GRN: GoodsReceipt, DocType.INVOICE: Invoice}

# BDA flat field -> path in our schemas (also used to generate the blueprints)
FIELD_MAP = {
    "doc_number": "doc_number",
    "vendor_name": "vendor.name",
    "vendor_tax_id": "vendor.tax_id",
    "vendor_address": "vendor.address",
    "buyer_name": "buyer.name",
    "buyer_tax_id": "buyer.tax_id",
    "buyer_address": "buyer.address",
    "issue_date": "issue_date",
    "currency": "currency",
    "po_reference": "po_reference",
    "payment_terms": "payment_terms",
    "subtotal": "subtotal",
    "tax_total": "tax_total",
    "total": "total",
}
_MONEY = {"subtotal", "tax_total", "total"}
_LINE_NUMERIC = ("quantity", "unit_price", "line_total", "tax_rate")
_NO_VALUE = (None, "", "null", "None")

# BDA price per page for custom output with <=30 fields (list price, verify before quoting)
PRICE_PER_PAGE = 0.04


def default_profile_arn(region: str, account_id: str) -> str:
    """Cross-region data-automation profile ARN. The prefix follows the region group."""
    prefix = {"ap": "apac", "us": "us", "eu": "eu"}.get(region.split("-")[0], "us")
    return (
        f"arn:aws:bedrock:{region}:{account_id}:data-automation-profile/{prefix}.data-automation-v1"
    )


def _val(v: object) -> object | None:
    """BDA sometimes wraps a scalar as {"value": ...}; empty values become None."""
    if isinstance(v, dict) and "value" in v:
        v = v["value"]
    return None if v in _NO_VALUE else v


def _int(v: object) -> int | None:
    d = to_decimal(_val(v))
    return int(d) if d is not None else None


def _nest(flat: dict[str, object]) -> dict:
    """Flat BDA fields -> the nested dict our schemas expect."""
    out: dict = {"vendor": {}, "buyer": {}}
    for key, path in FIELD_MAP.items():
        v = _val(flat.get(key))
        if v is None:
            continue
        if key in _MONEY:
            v = to_decimal(v)
        elif key == "issue_date":
            v = to_date(v)
        elif key == "currency":
            v = str(v).strip().upper()
        else:
            v = str(v).strip()
        head, _, tail = path.partition(".")
        (out[head].__setitem__(tail, v) if tail else out.__setitem__(head, v))
    return out


def _lines(raw: object) -> list[dict]:
    lines = []
    for i, ln in enumerate(raw if isinstance(raw, list) else [], start=1):
        item: dict = {"line_no": _int(ln.get("line_no")) or i}
        for k in ("sku", "description", "uom"):
            v = _val(ln.get(k))
            if v is not None:
                item[k] = str(v).strip()
        for k in _LINE_NUMERIC:
            v = to_decimal(_val(ln.get(k)))
            if v is not None:
                item[k] = v
        lines.append(item)
    return lines


def _confidences(payload: dict) -> dict[str, float]:
    info = payload.get("explainability_info") or []
    first = info[0] if info and isinstance(info[0], dict) else {}
    out = {}
    for flat, path in FIELD_MAP.items():
        c = first.get(flat)
        if isinstance(c, dict) and isinstance(c.get("confidence"), int | float):
            out[path] = float(c["confidence"])
    return out


def parse_custom_output(payload: dict, doc_type: DocType, engine: str = "bda") -> ExtractionResult:
    """Turn one parsed ``customOutput`` JSON object into an ExtractionResult."""
    flat = payload.get("inference_result") or {}
    data = _nest(flat)
    data["lines"] = _lines(flat.get("lines"))
    if not data["vendor"]:
        data.pop("vendor")
    if not data["buyer"]:
        data.pop("buyer")
    if doc_type == DocType.GRN:
        for k in _MONEY:
            data.pop(k, None)
    try:
        doc = _MODELS[doc_type].model_validate(data)
    except ValidationError as e:
        missing = sorted({".".join(map(str, err["loc"])) for err in e.errors()})[:6]
        return ExtractionResult(
            engine,
            None,
            error=f"schema validation: {e.error_count()} errors {missing}",
            raw=payload,
        )
    return ExtractionResult(engine, doc, field_confidence=_confidences(payload), raw=payload)


class BdaExtractor:
    """Async BDA flow (the only one that supports custom blueprints on documents):
    upload to S3 -> InvokeDataAutomationAsync -> poll status -> read result JSON from S3.

    ``project_arn`` is one ARN, or a dict doc type -> ARN (recommended: one project per type).
    ``blueprints`` maps doc type -> blueprint ARN and only gates which doc types we attempt; the
    blueprints themselves must be attached to the (ASYNC) project. Sync projects reject document
    blueprints and the sync API rejects inline ones (both verified against AWS).
    """

    def __init__(
        self,
        blueprints: dict[DocType, str],
        project_arn: str | dict[DocType, str],
        bucket: str,
        profile_arn: str | None = None,
        client=None,
        s3_client=None,
        region: str | None = None,
        price_per_page: float = PRICE_PER_PAGE,
        stage: str = "LIVE",
        poll_s: float = 2.0,
        timeout_s: float = 300.0,
        cache_tag: str = "",
    ):
        if client is None:
            import boto3

            client = boto3.client("bedrock-data-automation-runtime", region_name=region)
            if profile_arn is None:
                account = boto3.client("sts", region_name=region).get_caller_identity()["Account"]
                profile_arn = default_profile_arn(client.meta.region_name, account)
        if s3_client is None:
            import boto3

            s3_client = boto3.client("s3", region_name=region)
        if profile_arn is None:
            raise ValueError("profile_arn is required when a client is injected")
        self.client, self.s3 = client, s3_client
        self.blueprints = blueprints
        # One project per document type forces the right blueprint: with several blueprints in
        # one project BDA classified every PO as an invoice (verified, 30 of 30).
        self.project_arn, self.bucket, self.profile_arn = project_arn, bucket, profile_arn
        self.cache_tag = cache_tag
        self.price, self.stage = price_per_page, stage
        self.poll_s, self.timeout_s = poll_s, timeout_s
        self.name = "bda"

    def _fail(self, t0: float, error: str, cost: float = 0.0) -> ExtractionResult:
        return ExtractionResult(
            self.name, None, cost_usd=cost, latency_s=time.perf_counter() - t0, error=error
        )

    def _read_json(self, uri: str) -> dict:
        bucket, _, key = uri.removeprefix("s3://").partition("/")
        return json.loads(self.s3.get_object(Bucket=bucket, Key=key)["Body"].read())

    def extract(self, path: Path, doc_type: DocType) -> ExtractionResult:
        if doc_type not in self.blueprints:
            return ExtractionResult(self.name, None, error=f"no BDA blueprint for {doc_type.value}")
        t0 = time.perf_counter()
        job = uuid.uuid4().hex
        in_key = f"input/{job}/{path.name}"
        try:
            self.s3.put_object(Bucket=self.bucket, Key=in_key, Body=path.read_bytes())
            arn = self.client.invoke_data_automation_async(
                inputConfiguration={"s3Uri": f"s3://{self.bucket}/{in_key}"},
                outputConfiguration={"s3Uri": f"s3://{self.bucket}/output/{job}"},
                dataAutomationConfiguration={
                    "dataAutomationProjectArn": (
                        self.project_arn[doc_type]
                        if isinstance(self.project_arn, dict)
                        else self.project_arn
                    ),
                    "stage": self.stage,
                },
                dataAutomationProfileArn=self.profile_arn,
            )["invocationArn"]
            while True:
                st = self.client.get_data_automation_status(invocationArn=arn)
                if st["status"] not in ("Created", "InProgress"):
                    break
                if time.perf_counter() - t0 > self.timeout_s:
                    return self._fail(t0, f"timeout after {self.timeout_s:.0f}s waiting for BDA")
                time.sleep(self.poll_s)
            if st["status"] != "Success":
                return self._fail(t0, f"BDA {st['status']}: {st.get('errorMessage', '')}")
            meta = self._read_json(st["outputConfiguration"]["s3Uri"])
        except Exception as e:  # throttle / access / network: record, don't crash the batch
            return self._fail(t0, repr(e))
        latency = time.perf_counter() - t0
        path_uri = _custom_output_uri(meta)
        if path_uri is None:
            return self._fail(t0, f"no blueprint match (job metadata: {json.dumps(meta)[:200]})")
        try:
            payload = self._read_json(path_uri)
        except Exception as e:
            return self._fail(t0, f"cannot read custom output: {e!r}", cost=self.price)
        res = parse_custom_output(payload, doc_type, self.name)
        res.cost_usd, res.latency_s = self.price, latency  # billed per page, even if parse fails
        return res


def _custom_output_uri(meta: dict) -> str | None:
    """First custom-output path whose status is MATCH in the job metadata (format assumed:
    output_metadata[].segment_metadata[].{custom_output_status, custom_output_path})."""
    for asset in meta.get("output_metadata") or []:
        for seg in asset.get("segment_metadata") or []:
            if seg.get("custom_output_status") == "MATCH" and seg.get("custom_output_path"):
                return seg["custom_output_path"]
    return None
