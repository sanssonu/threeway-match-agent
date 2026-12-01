"""Generate Bedrock Data Automation (BDA) custom blueprints for PO / GRN / Invoice.

    python scripts/make_bda_blueprints.py            # writes config/bda_blueprints/*.json

Fields are flat (vendor_name, not vendor.name): fewer nested objects, and the leaf-field count
stays under 30, which is BDA's cheaper pricing tier. The BDA adapter maps these names back to
our Pydantic schemas (see FIELD_MAP). Every field is "explicit": extract exactly what is printed,
with no inference, matching the VLM prompt ("copy numbers exactly, never recalculate").
"""

from __future__ import annotations

import json
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "config" / "bda_blueprints"

from threeway.extract.bda import FIELD_MAP  # noqa: E402,F401  (single source of truth)

_S, _N = "string", "number"

HEADER = {
    "doc_number": (_S, "The document number printed on the {kind} (not the PO number)."),
    "vendor_name": (_S, "Name of the supplier / vendor, exactly as printed."),
    "vendor_tax_id": (_S, "Supplier tax ID (GSTIN, VAT or EIN), exactly as printed."),
    "vendor_address": (_S, "Supplier address as printed, on one line."),
    "buyer_name": (_S, "Name of the buyer / customer company, exactly as printed."),
    "buyer_tax_id": (_S, "Buyer tax ID, exactly as printed."),
    "buyer_address": (_S, "Buyer address as printed, on one line."),
    "issue_date": (_S, "The document date in YYYY-MM-DD format."),
    "currency": (_S, "ISO currency code: INR, USD or EUR."),
}
PO_REF = {"po_reference": (_S, "The purchase order number this document refers to, if printed.")}
TERMS = {"payment_terms": (_S, "Payment terms such as 'Net 30', if printed.")}
TOTALS = {
    "subtotal": (_N, "Subtotal before tax, exactly as printed. Do not recalculate."),
    "tax_total": (_N, "Total tax amount, exactly as printed. Do not recalculate."),
    "total": (_N, "Grand total, exactly as printed. Do not recalculate."),
}
LINE_BASE = {
    "line_no": (_N, "Line number as printed."),
    "sku": (_S, "Item code / SKU as printed; leave empty if the line has none."),
    "description": (_S, "Item description as printed."),
    "quantity": (_N, "Quantity as printed. On a goods receipt this is the quantity received."),
    "uom": (_S, "Unit of measure as printed, e.g. EA, BOX, KG."),
}
LINE_PRICE = {
    "unit_price": (_N, "Unit price as printed. Do not recalculate."),
    "line_total": (_N, "Line total as printed. Do not recalculate."),
    "tax_rate": (_N, "Tax rate in percent for this line, e.g. 18 for 18%, if printed."),
}

SPECS = {
    "po": (
        "PurchaseOrder",
        "purchase order",
        {**HEADER, **TERMS, **TOTALS},
        {**LINE_BASE, **LINE_PRICE},
    ),
    "grn": ("GoodsReceipt", "goods receipt note", {**HEADER, **PO_REF}, LINE_BASE),
    "invoice": (
        "Invoice",
        "supplier invoice",
        {**HEADER, **PO_REF, **TERMS, **TOTALS},
        {**LINE_BASE, **LINE_PRICE},
    ),
}


def _prop(kind: str, typ: str, instruction: str) -> dict:
    return {"type": typ, "inferenceType": "explicit", "instruction": instruction.format(kind=kind)}


def build(key: str) -> dict:
    cls, kind, header, line = SPECS[key]
    return {
        "$schema": "http://json-schema.org/draft-07/schema#",
        "description": f"A {kind} with header fields and a table of line items.",
        "class": cls,
        "type": "object",
        "definitions": {
            "LineItem": {
                "type": "object",
                "properties": {k: _prop(kind, t, i) for k, (t, i) in line.items()},
            }
        },
        "properties": {
            **{k: _prop(kind, t, i) for k, (t, i) in header.items()},
            "lines": {
                "type": "array",
                "instruction": f"Every line item row in the {kind} table, in order.",
                "items": {"$ref": "#/definitions/LineItem"},
            },
        },
    }


def leaf_count(bp: dict) -> int:
    n = len([k for k in bp["properties"] if k != "lines"])
    return n + len(bp["definitions"]["LineItem"]["properties"])


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for key in SPECS:
        bp = build(key)
        (OUT / f"{key}.json").write_text(json.dumps(bp, indent=2) + "\n")
        print(f"{key}.json  class={bp['class']}  leaf fields={leaf_count(bp)}")


if __name__ == "__main__":
    main()
