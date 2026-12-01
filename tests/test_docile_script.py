import importlib.util
import io
import zipfile
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location(
    "download_docile", Path(__file__).parents[1] / "scripts" / "download_docile.py"
)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


def test_choose_ids_deterministic_and_order_independent():
    ids = [f"d{i}" for i in range(100)]
    assert mod.choose_ids(ids, 10, 1) == mod.choose_ids(list(reversed(ids)), 10, 1)
    assert mod.choose_ids(ids, 10, 1) != mod.choose_ids(ids, 10, 2)
    assert len(mod.choose_ids(ids[:3], 10, 1)) == 3


def test_safe_extract_blocks_zip_slip(tmp_path):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("../evil.txt", "x")
    with zipfile.ZipFile(buf) as zf, pytest.raises(ValueError):
        mod.safe_extract(zf, tmp_path / "out")


def test_sample_copies_files(tmp_path):
    raw = tmp_path / "raw" / "ds"
    for sub, ext in (("pdfs", "pdf"), ("annotations", "json"), ("ocr", "json")):
        (raw / sub).mkdir(parents=True)
        for i in range(5):
            (raw / sub / f"doc{i}.{ext}").write_text("x")
    out, man = tmp_path / "out", tmp_path / "m.json"
    mod.sample(tmp_path / "raw", 3, 42, out, man)
    assert len(list((out / "pdfs").glob("*.pdf"))) == 3
    assert man.exists()


def test_download_requires_token(monkeypatch, tmp_path):
    monkeypatch.delenv("DOCILE_TOKEN", raising=False)
    with pytest.raises(SystemExit):
        mod.download("annotated-trainval", tmp_path)
