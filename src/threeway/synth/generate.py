"""Deterministic synthetic PO / GRN / Invoice triplet generator with planted discrepancies.

Everything is derived from ``random.Random(seed)`` so a (seed, index) pair always yields the
same triplet. Expected decisions follow the default tolerances (price +-2%).
"""

from __future__ import annotations

import random
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from threeway.schemas import (
    Currency,
    Discrepancy,
    GoodsReceipt,
    GroundTruth,
    Invoice,
    LineItem,
    Party,
    PurchaseOrder,
    Status,
)

PRICE_TOLERANCE_PCT = Decimal("2")
TAX_RATES = {Currency.INR: Decimal("18"), Currency.USD: Decimal("8"), Currency.EUR: Decimal("20")}
UOMS = ["EA", "BOX", "KG", "M", "SET"]

# (sku, [wording variants]); variant 2 is deliberately very different (DESCRIPTION_DRIFT).
CATALOG: list[tuple[str, list[str], float]] = [
    (
        "FAS-1001",
        [
            "Hex bolt M8 x 40mm zinc plated",
            "M8x40 hex bolt, ZP",
            "Zinc screw with six-sided head, 8mm dia",
        ],
        0.45,
    ),
    ("FAS-1002", ["Hex nut M8 stainless", "Nut M8 SS304", "Stainless fastening nut, 8mm"], 0.2),
    ("FAS-1003", ["Flat washer 8mm", "Washer M8 flat", "Round spacer disc for 8mm bolts"], 0.08),
    (
        "ELE-2001",
        [
            "Copper cable 2.5 sqmm, 100m roll",
            "Cu wire 2.5mm2 (100 m)",
            "Electrical conductor reel, 2.5 sq mm",
        ],
        62.0,
    ),
    (
        "ELE-2002",
        ["Circuit breaker 16A 2-pole", "MCB 16A DP", "Overload protection switch, 16 amp"],
        14.5,
    ),
    ("ELE-2003", ["LED panel light 18W", "18W LED panel", "Flat ceiling luminaire, 18 watt"], 11.0),
    (
        "PLM-3001",
        ["PVC pipe 50mm x 3m", "50mm PVC pipe, 3 metre", "Plastic conduit tube, 5cm bore, 3m"],
        9.8,
    ),
    (
        "PLM-3002",
        ["Ball valve 1 inch brass", '1" brass ball valve', "Quarter-turn shutoff, brass, 25mm"],
        18.0,
    ),
    (
        "OFC-4001",
        [
            "A4 copier paper 75gsm, ream",
            "Paper A4 75 GSM (500 sh)",
            "Printing sheets, standard size, 500 pack",
        ],
        4.2,
    ),
    (
        "OFC-4002",
        [
            "Ballpoint pen blue, box of 50",
            "Pens blue BP x50",
            "Blue writing instruments, bulk carton",
        ],
        13.0,
    ),
    ("OFC-4003", ["Stapler heavy duty", "HD stapler", "Industrial paper fastening tool"], 22.0),
    (
        "SAF-5001",
        ["Safety helmet yellow", "Hard hat, yellow, ISI", "Head protection, construction grade"],
        7.5,
    ),
    (
        "SAF-5002",
        [
            "Nitrile gloves L, box of 100",
            "Gloves nitrile size L x100",
            "Disposable hand protection, large, 100 ct",
        ],
        9.0,
    ),
    (
        "SAF-5003",
        ["Safety goggles clear", "Clear eye protection goggles", "Transparent shield spectacles"],
        5.6,
    ),
    (
        "MCH-6001",
        ["Ball bearing 6204-2RS", "Bearing 6204 2RS sealed", "Sealed rolling element, 20x47x14mm"],
        6.9,
    ),
    ("MCH-6002", ["V-belt B-62", "Belt B62 V-type", "Drive belt, trapezoid section, 62 inch"], 8.4),
    (
        "MCH-6003",
        [
            "Hydraulic oil ISO 46, 20L",
            "Oil hyd. ISO VG46 20 ltr",
            "Fluid for hydraulic systems, 20 litre can",
        ],
        48.0,
    ),
    (
        "CLN-7001",
        ["Floor cleaner 5L", "Floor cleaning liquid 5 ltr", "Mopping solution, 5 litre jug"],
        6.0,
    ),
    (
        "CLN-7002",
        ["Microfibre cloth pack of 10", "MF cloth x10", "Lint-free wipes, ten-piece bundle"],
        5.0,
    ),
    (
        "PKG-8001",
        [
            "Corrugated box 12x12x12 in",
            'Carton 12" cube',
            "Cardboard shipping container, 30cm cube",
        ],
        1.1,
    ),
    (
        "PKG-8002",
        ["Packing tape 48mm x 100m", "BOPP tape 48mm/100m", "Parcel sealing roll, 4.8cm wide"],
        1.8,
    ),
    (
        "TLS-9001",
        ["Cordless drill 18V", "18V cordless drill driver", "Battery powered boring tool, 18 volt"],
        79.0,
    ),
    (
        "TLS-9002",
        ["Adjustable spanner 12 in", "Spanner adj. 300mm", "Wrench with movable jaw, 12 inch"],
        12.0,
    ),
]

VENDORS = [
    (
        "Apex Industrial Supplies Pvt Ltd",
        "27AAACA1234F1Z5",
        "Plot 14, MIDC Bhosari, Pune, MH 411026",
    ),
    ("Greenfield Components LLC", "US-84-1234567", "2200 Commerce Blvd, Dayton, OH 45402"),
    ("Nordwerk Handels GmbH", "DE811234567", "Industriestrasse 12, 70565 Stuttgart"),
    ("Sunrise Traders", "29AABCS5678K1Z2", "No. 7, 3rd Cross, Peenya, Bengaluru, KA 560058"),
    ("Brightline Wholesale Inc", "US-52-7654321", "415 Harbor St, Long Beach, CA 90802"),
    ("Maison Dupont SARL", "FR12345678901", "18 Rue des Entrepots, 69007 Lyon"),
    ("Vikram Hardware & Tools", "07AAFCV9012M1Z9", "B-22, Okhla Phase II, New Delhi, DL 110020"),
    ("Pacific Rim Supply Co", "US-91-2468013", "900 Terminal Way, Seattle, WA 98134"),
]
BUYERS = [
    ("Orchid Manufacturing Ltd", "29AAECO4321P1Z7", "Survey 55, Hosur Road, Bengaluru, KA 560100"),
    ("Lakeview Assembly Inc", "US-36-9988776", "1 Lakeview Park, Cleveland, OH 44114"),
    ("Rheinbau Maschinen AG", "DE299887766", "Hafenstrasse 3, 50678 Koln"),
]
TERMS = ["Net 30", "Net 45", "Net 15", "2/10 Net 30", "Due on receipt"]
LAYOUTS = ["classic", "modern", "compact"]


def q2(x: Decimal) -> Decimal:
    return x.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _party(t: tuple[str, str, str]) -> Party:
    return Party(name=t[0], tax_id=t[1], address=t[2])


def _currency_for(vendor: tuple[str, str, str]) -> Currency:
    if vendor[1].startswith("US"):
        return Currency.USD
    if vendor[1].startswith(("DE", "FR")):
        return Currency.EUR
    return Currency.INR


def _fx(cur: Currency) -> float:
    return {Currency.INR: 80.0, Currency.USD: 1.0, Currency.EUR: 0.95}[cur]


def _totals(lines: list[LineItem], rate: Decimal) -> tuple[Decimal, Decimal, Decimal]:
    subtotal = q2(sum((ln.line_total or Decimal(0) for ln in lines), Decimal(0)))
    tax = q2(subtotal * rate / 100)
    return subtotal, tax, subtotal + tax


def _mk_line(
    no: int,
    sku: str | None,
    desc: str,
    qty: Decimal,
    uom: str,
    price: Decimal | None,
    rate: Decimal | None,
) -> LineItem:
    total = q2(qty * price) if price is not None else None
    return LineItem(
        line_no=no,
        sku=sku,
        description=desc,
        quantity=qty,
        uom=uom,
        unit_price=price,
        line_total=total,
        tax_rate=rate,
    )


def _pick_discrepancies(rng: random.Random, kind: Discrepancy | None) -> Discrepancy:
    if kind is not None:
        return kind
    weights = {Discrepancy.CLEAN: 3}
    pool = list(Discrepancy)
    return rng.choices(pool, weights=[weights.get(d, 1) for d in pool])[0]


def generate_triplet(
    seed: int, index: int, kind: Discrepancy | None = None, degradation: str = "clean"
) -> GroundTruth:
    rng = random.Random(f"{seed}:{index}")
    disc = _pick_discrepancies(rng, kind)

    vendor_t = rng.choice(VENDORS)
    cur = _currency_for(vendor_t)
    buyer_t = {Currency.INR: BUYERS[0], Currency.USD: BUYERS[1], Currency.EUR: BUYERS[2]}[cur]
    rate = TAX_RATES[cur]
    n_lines = rng.randint(1, 15)
    items = rng.sample(CATALOG, k=min(n_lines, len(CATALOG)))
    n_lines = len(items)

    po_date = date(2026, 1, 1) + timedelta(days=rng.randint(0, 250))
    grn_date = po_date + timedelta(days=rng.randint(3, 20))
    inv_date = grn_date + timedelta(days=rng.randint(0, 10))
    po_no = f"PO-{rng.randint(100000, 999999)}"
    grn_no = f"GRN-{rng.randint(100000, 999999)}"
    inv_no = f"INV-{rng.randint(10000, 99999)}"

    po_lines: list[LineItem] = []
    grn_lines: list[LineItem] = []
    inv_lines: list[LineItem] = []
    codes: list[str] = []
    status = Status.APPROVE

    for i, (sku, variants, base) in enumerate(items, start=1):
        uom = rng.choice(UOMS)
        qty = Decimal(rng.randint(1, 200))
        price = q2(Decimal(str(base * _fx(cur) * rng.uniform(0.9, 1.1))))
        if price <= 0:
            price = Decimal("0.05")
        po_lines.append(_mk_line(i, sku, variants[0], qty, uom, price, rate))
        grn_lines.append(_mk_line(i, sku, variants[rng.choice([0, 1])], qty, uom, None, None))
        inv_lines.append(_mk_line(i, sku, variants[rng.choice([0, 1])], qty, uom, price, rate))

    links: list[tuple[int | None, int | None, int | None]] = [
        (i, i, i) for i in range(1, n_lines + 1)
    ]
    po_ref_on_invoice: str | None = po_no
    prior: list[Invoice] = []
    pick = rng.randrange(n_lines)

    def reprice(ln: LineItem, price: Decimal) -> LineItem:
        return _mk_line(ln.line_no, ln.sku, ln.description, ln.quantity, ln.uom, price, ln.tax_rate)

    def requantity(ln: LineItem, qty: Decimal) -> LineItem:
        return _mk_line(ln.line_no, ln.sku, ln.description, qty, ln.uom, ln.unit_price, ln.tax_rate)

    tax_override: Decimal | None = None
    total_override: Decimal | None = None

    if disc == Discrepancy.PRICE_VARIANCE:
        outside = rng.random() < 0.6
        pct = Decimal(str(rng.uniform(3.5, 12))) if outside else Decimal(str(rng.uniform(0.3, 1.5)))
        sign = rng.choice([1, -1]) if outside else 1
        new_price = q2(po_lines[pick].unit_price * (1 + sign * pct / 100))
        inv_lines[pick] = reprice(inv_lines[pick], new_price)
        # Only overcharges count as exceptions; price decreases are favourable but still flagged
        # for review in the rules engine, so outside-tolerance in either direction is EXCEPTION.
        # Label from the price actually written (rounding can erase a variance on tiny prices).
        actual_pct = abs(new_price - po_lines[pick].unit_price) / po_lines[pick].unit_price * 100
        if actual_pct > 2:
            status, codes = Status.EXCEPTION, ["PRICE_VARIANCE"]
        else:
            codes = []
    elif disc == Discrepancy.QTY_OVERBILLED:
        extra = Decimal(rng.randint(1, max(2, int(inv_lines[pick].quantity * Decimal("0.3")))))
        inv_lines[pick] = requantity(inv_lines[pick], inv_lines[pick].quantity + extra)
        status, codes = Status.EXCEPTION, ["QTY_OVERBILLED"]
    elif disc == Discrepancy.SHORT_SHIPMENT:
        qty = grn_lines[pick].quantity
        short = max(Decimal(1), (qty * Decimal(str(rng.uniform(0.2, 0.6)))).to_integral_value())
        short = min(short, qty - 1) if qty > 1 else Decimal(0)
        grn_lines[pick] = requantity(grn_lines[pick], qty - short)
        if rng.random() < 0.5:  # supplier bills what arrived: fine, just log it
            inv_lines[pick] = requantity(inv_lines[pick], qty - short)
            codes = ["SHORT_SHIPMENT"]
        else:  # supplier bills the full order: overbilled vs received
            status, codes = Status.EXCEPTION, ["QTY_OVERBILLED", "SHORT_SHIPMENT"]
        if short == 0:  # qty==1 can't be short; degrade to clean
            disc, codes, status = Discrepancy.CLEAN, [], Status.APPROVE
    elif disc == Discrepancy.EXTRA_LINE:
        spare = [c for c in CATALOG if c[0] not in {i[0] for i in items}]
        sku, variants, base = rng.choice(spare)
        price = q2(Decimal(str(base * _fx(cur))))
        inv_lines.append(
            _mk_line(n_lines + 1, sku, variants[0], Decimal(rng.randint(1, 20)), "EA", price, rate)
        )
        links.append((None, None, n_lines + 1))
        status, codes = Status.EXCEPTION, ["EXTRA_LINE"]
    elif disc == Discrepancy.MISSING_LINE and n_lines > 1:
        # PO line never delivered nor invoiced: remove from GRN and invoice.
        del grn_lines[pick]
        del inv_lines[pick]
        links[pick] = (pick + 1, None, None)
        codes = ["MISSING_LINE"]
    elif disc == Discrepancy.MISSING_LINE:
        disc = Discrepancy.CLEAN
    elif disc == Discrepancy.TAX_ERROR:
        subtotal, tax, _ = _totals(inv_lines, rate)
        bump = q2(tax * Decimal(str(rng.uniform(0.05, 0.4))) + Decimal("1.00"))
        tax_override = tax + bump * rng.choice([1, -1]) if tax > bump else tax + bump
        status, codes = Status.EXCEPTION, ["TAX_ERROR"]
    elif disc == Discrepancy.TOTAL_MISMATCH:
        subtotal, tax, total = _totals(inv_lines, rate)
        total_override = total + q2(Decimal(str(rng.uniform(5, 500))))
        status, codes = Status.EXCEPTION, ["TOTAL_MISMATCH"]
    elif disc == Discrepancy.DUPLICATE_INVOICE:
        status, codes = Status.EXCEPTION, ["DUPLICATE_INVOICE"]
    elif disc == Discrepancy.MISSING_PO_REF:
        po_ref_on_invoice = None
    elif disc == Discrepancy.DESCRIPTION_DRIFT:
        for k in rng.sample(range(n_lines), k=max(1, n_lines // 2)):
            sku, variants, _ = items[k]
            drifted = variants[2]
            inv_lines[k] = inv_lines[k].model_copy(update={"description": drifted, "sku": None})
            grn_lines[k] = grn_lines[k].model_copy(update={"description": variants[2]})

    # Invoice header totals (with optional planted errors); PO totals always consistent.
    po_sub, po_tax, po_total = _totals(po_lines, rate)
    inv_sub, inv_tax, inv_total = _totals(inv_lines, rate)
    if tax_override is not None:
        inv_tax = tax_override
        inv_total = inv_sub + inv_tax
    if total_override is not None:
        inv_total = total_override

    vendor, buyer = _party(vendor_t), _party(buyer_t)
    terms = rng.choice(TERMS)
    po = PurchaseOrder(
        doc_number=po_no,
        vendor=vendor,
        buyer=buyer,
        issue_date=po_date,
        currency=cur,
        lines=po_lines,
        subtotal=po_sub,
        tax_total=po_tax,
        total=po_total,
        payment_terms=terms,
    )
    grn = GoodsReceipt(
        doc_number=grn_no,
        vendor=vendor,
        buyer=buyer,
        issue_date=grn_date,
        currency=cur,
        lines=grn_lines,
        po_reference=po_no,
    )
    inv = Invoice(
        doc_number=inv_no,
        vendor=vendor,
        buyer=buyer,
        issue_date=inv_date,
        currency=cur,
        lines=inv_lines,
        po_reference=po_ref_on_invoice,
        subtotal=inv_sub,
        tax_total=inv_tax,
        total=inv_total,
        payment_terms=terms,
    )
    if disc == Discrepancy.DUPLICATE_INVOICE:
        prior = [inv.model_copy(deep=True)]

    layouts = {
        "PO": rng.choice(LAYOUTS),
        "GRN": rng.choice(LAYOUTS),
        "INVOICE": rng.choice(LAYOUTS),
    }
    return GroundTruth(
        triplet_id=f"T{seed:04d}-{index:05d}",
        seed=seed,
        discrepancies=[disc],
        expected_status=status,
        expected_reason_codes=codes,
        po=po,
        grn=grn,
        invoice=inv,
        line_links=links,
        prior_invoices=prior,
        layouts=layouts,
        degradation=degradation,
    )
