"""Common extractor interface so engines are interchangeable in the eval harness."""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

import pypdfium2 as pdfium

from threeway.schemas import DocType, GoodsReceipt, Invoice, PurchaseOrder

Doc = PurchaseOrder | GoodsReceipt | Invoice

_PDFIUM_LOCK = threading.Lock()


@dataclass
class ExtractionResult:
    engine: str
    doc: Doc | None  # None if the engine output could not be parsed into the schema
    field_confidence: dict[str, float] = field(default_factory=dict)  # engine-native, 0..1
    cost_usd: float = 0.0
    latency_s: float = 0.0
    error: str | None = None
    raw: dict = field(default_factory=dict)


class Extractor(Protocol):
    name: str

    def extract(self, path: Path, doc_type: DocType) -> ExtractionResult: ...


def image_bytes(path: Path, dpi: int = 150) -> tuple[bytes, str]:
    """Return (bytes, format) for an image; rasterise page 1 of a PDF to PNG."""
    import io

    if path.suffix.lower() == ".pdf":
        with _PDFIUM_LOCK:  # pdfium is not thread-safe: parallel rendering segfaulted
            page = pdfium.PdfDocument(str(path))[0].render(scale=dpi / 72).to_pil().convert("RGB")
        buf = io.BytesIO()
        page.save(buf, format="PNG")
        return buf.getvalue(), "png"
    fmt = {"jpg": "jpeg", "jpeg": "jpeg", "png": "png"}[path.suffix.lower().lstrip(".")]
    return path.read_bytes(), fmt
