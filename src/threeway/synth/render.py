"""Render ground-truth documents to PDF (WeasyPrint) and optionally degraded PNGs."""

from __future__ import annotations

import zlib
from pathlib import Path

import jinja2
import numpy as np
from PIL import Image

from threeway.schemas import GroundTruth
from threeway.synth.degrade import degrade

_ENV = jinja2.Environment(
    loader=jinja2.FileSystemLoader(Path(__file__).parent / "templates"),
    autoescape=True,
)

# Per-layout label wording so field labels vary between templates, not just styling.
LABELS = {
    "classic": {
        "PO": ("PURCHASE ORDER", "PO No.", "Qty"),
        "GRN": ("GOODS RECEIPT NOTE", "GRN No.", "Qty Received"),
        "INVOICE": ("TAX INVOICE", "Invoice No.", "Qty"),
        "from": "Supplier",
        "to": "Bill To",
    },
    "modern": {
        "PO": ("Purchase Order", "PO #", "Ordered"),
        "GRN": ("Delivery Receipt", "Receipt #", "Received"),
        "INVOICE": ("Invoice", "Invoice #", "Billed"),
        "from": "From",
        "to": "Customer",
    },
    "compact": {
        "PO": ("P.O.", "PO", "QTY"),
        "GRN": ("RECEIVING REPORT", "RR", "QTY"),
        "INVOICE": ("BILL", "BILL NO", "QTY"),
        "from": "Vendor",
        "to": "Ship/Bill to",
    },
}


def render_html(doc, doc_type: str, layout: str) -> str:
    title, number, qty = LABELS[layout][doc_type]
    labels = {
        "title": title,
        "number": number,
        "qty": qty,
        "from": LABELS[layout]["from"],
        "to": LABELS[layout]["to"],
    }
    tpl = _ENV.get_template(f"{layout}.html.j2")
    return tpl.render(d=doc, L=labels, priced=doc_type != "GRN")


def render_triplet(gt: GroundTruth, out_dir: Path, dpi: int = 150) -> dict[str, str]:
    """Write <out_dir>/<id>/{po,grn,invoice}.{pdf|png} + truth.json; return file names."""
    import pypdfium2 as pdfium
    from weasyprint import HTML

    out = out_dir / gt.triplet_id
    out.mkdir(parents=True, exist_ok=True)
    files: dict[str, str] = {}
    docs = {"PO": gt.po, "GRN": gt.grn, "INVOICE": gt.invoice}
    for k, (dt, doc) in enumerate(docs.items()):
        pdf_bytes = HTML(string=render_html(doc, dt, gt.layouts[dt])).write_pdf()
        stem = {"PO": "po", "GRN": "grn", "INVOICE": "invoice"}[dt]
        if gt.degradation == "clean":
            (out / f"{stem}.pdf").write_bytes(pdf_bytes)
            files[dt] = f"{stem}.pdf"
        else:
            page = pdfium.PdfDocument(pdf_bytes)[0].render(scale=dpi / 72).to_pil().convert("RGB")
            img = degrade(
                np.asarray(page), gt.degradation, seed=zlib.crc32(f"{gt.triplet_id}:{k}".encode())
            )
            suffix = "jpg" if gt.degradation == "photo" else "png"
            Image.fromarray(img).save(
                out / f"{stem}.{suffix}", quality=70 if suffix == "jpg" else None
            )
            files[dt] = f"{stem}.{suffix}"
    (out / "truth.json").write_text(gt.model_dump_json(indent=2))
    return files
