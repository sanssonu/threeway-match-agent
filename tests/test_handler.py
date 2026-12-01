"""Lambda handler and tracing, with fake S3 / DynamoDB / extractor (no AWS)."""

from __future__ import annotations

import json
from pathlib import Path

from threeway import handler as H
from threeway.extract.base import ExtractionResult
from threeway.schemas import Discrepancy
from threeway.synth.generate import generate_triplet
from threeway.tracing import add_exporter, clear_exporters, span


class FakeS3:
    def __init__(self, tmp: Path):
        self.src = tmp

    def download_file(self, bucket, key, dest):
        (self.src / "obj").mkdir(exist_ok=True)
        Path(dest).write_bytes(b"x")


class FakeTable:
    def __init__(self):
        self.items = []

    def put_item(self, Item):  # noqa: N803
        self.items.append(Item)

    def query(self, **_):
        return {"Items": [i for i in self.items if i.get("invoice")]}


class ByName:
    name = "fake"

    def __init__(self, docs):
        self.docs = docs

    def extract(self, path, doc_type):
        return ExtractionResult("fake", self.docs[path.name])


def _event(case_id="C1"):
    return {
        "case_id": case_id,
        "invoice": "in/inv.pdf",
        "pos": ["erp/po.pdf"],
        "grns": ["erp/grn.pdf"],
    }


def _run(gt, table, tmp_path, case_id="C1"):
    docs = {"inv.pdf": gt.invoice, "po.pdf": gt.po, "grn.pdf": gt.grn}
    return H.lambda_handler(
        _event(case_id), None, s3=FakeS3(tmp_path), table=table, extractor=ByName(docs), bucket="b"
    )


def test_clean_triplet_is_approved_and_stored(tmp_path):
    table = FakeTable()
    out = _run(generate_triplet(5, 0, Discrepancy.CLEAN), table, tmp_path)
    assert out["status"] == "APPROVE" and out["case_id"] == "C1"
    item = table.items[0]
    assert item["kind"] == "INVOICE" and item["status"] == "APPROVE"
    assert json.loads(item["invoice"])["doc_number"]  # stored for later duplicate checks


def test_second_submission_of_the_same_invoice_is_a_duplicate(tmp_path):
    table = FakeTable()
    gt = generate_triplet(5, 1, Discrepancy.CLEAN)
    assert _run(gt, table, tmp_path, "C1")["status"] == "APPROVE"
    again = _run(gt, table, tmp_path, "C2")
    assert again["status"] == "EXCEPTION" and "DUPLICATE_INVOICE" in again["reason_codes"]


def test_exception_is_stored_with_explanation(tmp_path):
    table = FakeTable()
    out = _run(generate_triplet(5, 2, Discrepancy.TAX_ERROR), table, tmp_path)
    assert out["status"] == "EXCEPTION" and "TAX_ERROR" in out["reason_codes"]
    assert "TAX_ERROR" in table.items[0]["explanation"]


def test_unreadable_invoice_goes_to_review_and_nothing_is_stored_as_history(tmp_path):
    table = FakeTable()

    class Broken(ByName):
        def extract(self, path, doc_type):
            return ExtractionResult("fake", None, error="boom")

    out = H.lambda_handler(
        _event(), None, s3=FakeS3(tmp_path), table=table, extractor=Broken({}), bucket="b"
    )
    assert out["status"] == "NEEDS_REVIEW" and out["reason_codes"] == ["EXTRACTION_FAILED"]
    assert table.items[0]["invoice"] == ""


def test_span_emits_json_and_exporters_cannot_break_it(capsys):
    seen = []
    add_exporter(seen.append)
    add_exporter(lambda r: 1 / 0)  # a broken exporter must not raise
    try:
        with span("step", "C9", extra=1) as rec:
            rec["x"] = 2
    finally:
        clear_exporters()
    line = json.loads(capsys.readouterr().out.strip())
    assert line["span"] == "step" and line["case_id"] == "C9" and line["x"] == 2
    assert seen and seen[0]["seconds"] >= 0
