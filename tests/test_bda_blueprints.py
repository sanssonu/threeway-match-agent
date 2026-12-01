"""BDA blueprints stay in sync with our schemas and inside BDA's cheaper pricing tier."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

from threeway.schemas import GoodsReceipt, Invoice, LineItem, PurchaseOrder

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "make_bda_blueprints.py"
spec = importlib.util.spec_from_file_location("make_bda_blueprints", SCRIPT)
mk = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mk)

MODELS = {"po": PurchaseOrder, "grn": GoodsReceipt, "invoice": Invoice}


@pytest.mark.parametrize("key", ["po", "grn", "invoice"])
def test_blueprint_is_valid_and_cheap(key):
    bp = mk.build(key)
    json.dumps(bp)  # serialisable
    assert bp["type"] == "object" and "class" in bp and "$schema" in bp
    assert bp["properties"]["lines"]["items"] == {"$ref": "#/definitions/LineItem"}
    assert mk.leaf_count(bp) <= 30  # BDA's 30-field pricing tier


@pytest.mark.parametrize("key", ["po", "grn", "invoice"])
def test_fields_map_onto_our_schema(key):
    bp = mk.build(key)
    model_fields = set(MODELS[key].model_fields)
    for name in bp["properties"]:
        if name == "lines":
            continue
        top = mk.FIELD_MAP[name].split(".")[0]
        assert top in model_fields, (key, name)
    line_fields = set(LineItem.model_fields)
    assert set(bp["definitions"]["LineItem"]["properties"]) <= line_fields


def test_grn_has_no_money_fields():
    bp = mk.build("grn")
    assert not {"subtotal", "tax_total", "total"} & set(bp["properties"])
    assert "unit_price" not in bp["definitions"]["LineItem"]["properties"]
