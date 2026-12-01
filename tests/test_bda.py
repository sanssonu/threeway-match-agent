"""BDA adapter, fully offline: a fake runtime client returns customOutput JSON built from the
synthetic ground truth. The output format is ASSUMED (see bda.py); the first real response must
be checked against these fixtures."""

from __future__ import annotations

import json
from decimal import Decimal

from threeway.extract.bda import (
    FIELD_MAP,
    BdaExtractor,
    default_profile_arn,
    parse_custom_output,
)
from threeway.schemas import Discrepancy, DocType
from threeway.synth.generate import generate_triplet

PROFILE = (
    "arn:aws:bedrock:ap-southeast-2:111122223333:data-automation-profile/apac.data-automation-v1"
)
PROJECT = "arn:aws:bedrock:ap-southeast-2:111122223333:data-automation-project/abc"
BP = {
    DocType.PO: "arn:bp/po",
    DocType.GRN: "arn:bp/grn",
    DocType.INVOICE: "arn:bp/invoice",
}


def to_bda(doc, floats: bool = True) -> dict:
    """Ground-truth document -> the payload shape we expect from BDA (flat fields)."""
    num = (lambda d: float(d)) if floats else (lambda d: str(d))
    flat: dict = {}
    for key, path in FIELD_MAP.items():
        obj = doc
        for part in path.split("."):
            obj = getattr(obj, part, None)
            if obj is None:
                break
        if obj is None:
            continue
        flat[key] = num(obj) if isinstance(obj, Decimal) else str(obj)
    flat["lines"] = [
        {
            k: (num(v) if isinstance(v, Decimal) else v)
            for k, v in ln.model_dump().items()
            if v is not None
        }
        for ln in doc.lines
    ]
    conf = [{k: {"confidence": 0.93} for k in FIELD_MAP if k in flat}]
    return {"inference_result": flat, "explainability_info": conf}


class FakeS3:
    def __init__(self):
        self.objects: dict[tuple[str, str], bytes] = {}

    def put_object(self, Bucket, Key, Body):
        self.objects[(Bucket, Key)] = Body

    def get_object(self, Bucket, Key):
        import io

        return {"Body": io.BytesIO(self.objects[(Bucket, Key)])}


class FakeRuntime:
    """Emulates the async API: stores the result in the fake S3 where BDA would write it."""

    def __init__(
        self, s3, payload=None, seg_status="MATCH", statuses=("InProgress", "Success"), exc=None
    ):
        self.s3, self.payload, self.seg_status = s3, payload, seg_status
        self.statuses, self.exc = list(statuses), exc
        self.invocations: list[dict] = []
        self.polls = 0

    def invoke_data_automation_async(self, **kw):
        if self.exc:
            raise self.exc
        self.invocations.append(kw)
        out = kw["outputConfiguration"]["s3Uri"]
        bucket, _, prefix = out.removeprefix("s3://").partition("/")
        meta = {
            "output_metadata": [
                {
                    "asset_id": 0,
                    "segment_metadata": [
                        {
                            "custom_output_status": self.seg_status,
                            "custom_output_path": f"s3://{bucket}/{prefix}/0/custom/result.json",
                        }
                    ],
                }
            ]
        }
        self.s3.objects[(bucket, f"{prefix}/job_metadata.json")] = json.dumps(meta).encode()
        self.s3.objects[(bucket, f"{prefix}/0/custom/result.json")] = json.dumps(
            self.payload
        ).encode()
        self._meta_uri = f"s3://{bucket}/{prefix}/job_metadata.json"
        return {"invocationArn": "arn:inv/1"}

    def get_data_automation_status(self, invocationArn):
        self.polls += 1
        status = self.statuses.pop(0) if len(self.statuses) > 1 else self.statuses[0]
        return {
            "status": status,
            "errorMessage": "boom" if status == "ServiceError" else "",
            "outputConfiguration": {"s3Uri": self._meta_uri},
        }


def make(payload=None, **kw):
    s3 = FakeS3()
    rt = FakeRuntime(s3, payload, **kw)
    ex = BdaExtractor(
        BP, PROJECT, "bkt", profile_arn=PROFILE, client=rt, s3_client=s3, poll_s=0, timeout_s=5
    )
    return ex, rt, s3


def doc_file(tmp_path, name="invoice.pdf"):
    f = tmp_path / name
    f.write_bytes(b"%PDF-fake")
    return f


def test_async_flow_request_shape_polling_and_cost(tmp_path):
    gt = generate_triplet(8, 0, Discrepancy.CLEAN)
    ex, rt, s3 = make(to_bda(gt.invoice))
    res = ex.extract(doc_file(tmp_path), DocType.INVOICE)
    inv = rt.invocations[0]
    assert inv["dataAutomationConfiguration"] == {
        "dataAutomationProjectArn": PROJECT,
        "stage": "LIVE",
    }
    assert "blueprints" not in inv  # inline blueprints are rejected for documents
    assert inv["dataAutomationProfileArn"] == PROFILE
    uri = inv["inputConfiguration"]["s3Uri"]
    assert uri.startswith("s3://bkt/input/") and uri.endswith("/invoice.pdf")
    key = uri.removeprefix("s3://bkt/")
    assert s3.objects[("bkt", key)] == b"%PDF-fake"  # the file was uploaded
    assert rt.polls == 2  # InProgress, then Success
    assert res.doc == gt.invoice and res.cost_usd == 0.04
    assert res.field_confidence["vendor.name"] == 0.93


def test_missing_blueprint_is_an_error_not_a_crash(tmp_path):
    s3 = FakeS3()
    rt = FakeRuntime(s3)
    ex = BdaExtractor(
        {DocType.INVOICE: "arn:bp/invoice"},
        PROJECT,
        "bkt",
        profile_arn=PROFILE,
        client=rt,
        s3_client=s3,
    )
    res = ex.extract(doc_file(tmp_path, "po.pdf"), DocType.PO)
    assert res.doc is None and "no BDA blueprint" in res.error
    assert not rt.invocations and not s3.objects


def test_no_match_costs_nothing(tmp_path):
    ex, _, _ = make({}, seg_status="NO_MATCH")
    res = ex.extract(doc_file(tmp_path), DocType.INVOICE)
    assert res.doc is None and "no blueprint match" in res.error and res.cost_usd == 0


def test_job_failure_is_recorded(tmp_path):
    ex, _, _ = make({}, statuses=("ServiceError",))
    res = ex.extract(doc_file(tmp_path), DocType.INVOICE)
    assert res.doc is None and "ServiceError" in res.error and "boom" in res.error


def test_timeout_does_not_hang(tmp_path):
    ex, rt, _ = make({}, statuses=("InProgress",))
    ex.timeout_s = 0.05
    ex.poll_s = 0.01
    res = ex.extract(doc_file(tmp_path), DocType.INVOICE)
    assert res.doc is None and "timeout" in res.error and rt.polls >= 1


def test_client_exception_is_recorded(tmp_path):
    ex, _, _ = make({}, exc=RuntimeError("throttled"))
    res = ex.extract(doc_file(tmp_path), DocType.INVOICE)
    assert res.doc is None and "throttled" in res.error


def test_missing_fields_still_billed(tmp_path):
    gt = generate_triplet(8, 1, Discrepancy.CLEAN)
    payload = to_bda(gt.invoice)
    del payload["inference_result"]["doc_number"]
    ex, _, _ = make(payload)
    res = ex.extract(doc_file(tmp_path), DocType.INVOICE)
    assert res.doc is None and "doc_number" in res.error
    assert res.cost_usd == 0.04  # BDA bills the page even when our parse fails


def test_value_wrappers_and_empty_values():
    gt = generate_triplet(8, 2, Discrepancy.CLEAN)
    p = to_bda(gt.invoice)
    p["inference_result"]["total"] = {"value": str(gt.invoice.total)}
    p["inference_result"]["payment_terms"] = ""
    p["inference_result"]["vendor_tax_id"] = None
    res = parse_custom_output(p, DocType.INVOICE)
    assert res.doc.total == gt.invoice.total
    assert res.doc.payment_terms is None and res.doc.vendor.tax_id is None


def test_default_profile_arn_by_region():
    assert default_profile_arn("ap-southeast-2", "1").endswith("/apac.data-automation-v1")
    assert default_profile_arn("us-east-1", "1").endswith("/us.data-automation-v1")


def test_per_type_projects_use_the_projects_for_each_doc_type():
    from threeway.extract.bda import BdaExtractor

    class Rt:
        seen = []

        def invoke_data_automation_async(self, **kw):
            Rt.seen.append(kw["dataAutomationConfiguration"]["dataAutomationProjectArn"])
            raise RuntimeError("stop")

    class S3:
        def put_object(self, **_):
            pass

    import tempfile
    from pathlib import Path

    projects = {DocType.PO: "arn:po", DocType.INVOICE: "arn:inv"}
    ex = BdaExtractor(
        {DocType.PO: "b", DocType.INVOICE: "b"}, projects, "bucket", "arn:profile", Rt(), S3()
    )
    with tempfile.NamedTemporaryFile(suffix=".pdf") as f:
        Path(f.name).write_bytes(b"x")
        ex.extract(Path(f.name), DocType.PO)
        ex.extract(Path(f.name), DocType.INVOICE)
    assert Rt.seen == ["arn:po", "arn:inv"]
