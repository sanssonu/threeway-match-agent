from datetime import date
from decimal import Decimal

import pytest

from threeway.normalize import (
    normalize_doc_number,
    normalize_uom,
    normalize_vendor,
    parse_amount,
    parse_date,
)


def test_vendor_variants_collapse():
    a = normalize_vendor("Apex Industrial Supplies Pvt. Ltd.")
    assert (
        a
        == normalize_vendor("APEX INDUSTRIAL SUPPLIES PRIVATE LIMITED")
        == "apex industrial supplies"
    )
    assert normalize_vendor("Vikram Hardware & Tools") == "vikram hardware and tools"


@pytest.mark.parametrize("raw", ["PO-730099", "po 730099", "PO730099", "PO/730099"])
def test_doc_number(raw):
    assert normalize_doc_number(raw) == "PO730099"


def test_doc_number_none():
    assert normalize_doc_number(None) is None and normalize_doc_number("--") is None


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("1,234.50", "1234.50"),
        ("1.234,50", "1234.50"),
        ("₹1,23,456.78", "123456.78"),
        ("€ 1 234,56", "1234.56"),
        ("12,5", "12.5"),
        ("1,234", "1234"),
        ("(12.50)", "-12.50"),
        ("-7.00", "-7.00"),
        ("$99", "99"),
    ],
)
def test_parse_amount(raw, expected):
    assert parse_amount(raw) == Decimal(expected)


def test_parse_amount_rejects_garbage():
    with pytest.raises(ValueError):
        parse_amount("n/a")


def test_parse_date_day_vs_month_first():
    assert parse_date("03/04/2026") == date(2026, 4, 3)
    assert parse_date("03/04/2026", day_first=False) == date(2026, 3, 4)
    assert parse_date("2026-04-03") == date(2026, 4, 3)
    assert parse_date("3 Apr 2026") == date(2026, 4, 3)
    assert parse_date("April 3, 2026") == date(2026, 4, 3)
    with pytest.raises(ValueError):
        parse_date("someday")


def test_uom_synonyms():
    assert normalize_uom("pcs") == "EA" and normalize_uom("Boxes") == "BOX"
    assert normalize_uom("Kgs.") == "KG" and normalize_uom(None) is None


@pytest.mark.parametrize(
    "raw",
    [
        "PO-362658",
        "REF PO-362658",
        "PO # PO-362658",
        "po 362658",
        "Your order: PO/362658",
        "PO362658",
    ],
)
def test_canonical_ref_strips_label_decoration(raw):
    from threeway.normalize import canonical_ref

    assert canonical_ref(raw) == "PO362658"


def test_canonical_ref_edge_cases():
    from threeway.normalize import canonical_ref

    assert canonical_ref(None) is None
    assert canonical_ref("n/a") == "NA"  # no digits: plain normalising
