# Failure analysis: 150 synthetic triplets

## haiku45

**Header field error rate by degradation level** (documents that were read)

| Field | clean | photo | scanned |
|---|---:|---:|---:|
| buyer | 1% | 6% | 12% |
| currency | 3% | 7% | 3% |
| doc_number | 1% | 19% | 15% |
| issue_date | 1% | 11% | 16% |
| po_reference | 1% | 13% | 14% |
| subtotal | 1% | 1% | 4% |
| tax_total | 0% | 3% | 3% |
| total | 0% | 1% | 4% |
| vendor | 9% | 2% | 2% |

**Documents that could not be read (share by level and type)**

| Level | po | grn | invoice |
|---|---:|---:|---:|
| clean | 0% | 0% | 0% |
| photo | 20% | 40% | 24% |
| scanned | 0% | 4% | 0% |

**What happens to each kind of triplet**

| | APPROVE | EXCEPTION | NEEDS_REVIEW |
|---|---:|---:|---:|
| clean (n=70) | 50% | 16% | 34% |
| bad (n=80) | 0% | 56% | 44% |

**Reason codes raised on clean triplets** (false alarms, except the informational
SHORT_SHIPMENT / MISSING_LINE, which are legitimate on an approvable triplet)

PO_NOT_LINKED x12, SHORT_SHIPMENT x11, EXTRACTION_FAILED x8, QTY_OVERBILLED x6, OVER_RECEIPT x6, TOTAL_MISMATCH x5, MISSING_LINE x4, GRN_NOT_FOUND x3, PRICE_VARIANCE x2, TAX_ERROR x2, LOW_EXTRACTION_CONFIDENCE x1

**Reason codes raised on bad triplets**

EXTRACTION_FAILED x24, QTY_OVERBILLED x17, TOTAL_MISMATCH x16, SHORT_SHIPMENT x12, TAX_ERROR x8, OVER_RECEIPT x7, PO_NOT_LINKED x7, EXTRA_LINE x7, DUPLICATE_INVOICE x6, GRN_NOT_FOUND x4, PRICE_VARIANCE x4

## nova-pro

**Header field error rate by degradation level** (documents that were read)

| Field | clean | photo | scanned |
|---|---:|---:|---:|
| buyer | 21% | 28% | 22% |
| currency | 4% | 1% | 0% |
| doc_number | 5% | 4% | 5% |
| issue_date | 4% | 10% | 9% |
| po_reference | 11% | 7% | 10% |
| subtotal | 1% | 9% | 5% |
| tax_total | 1% | 7% | 4% |
| total | 0% | 1% | 2% |
| vendor | 5% | 7% | 4% |

**Documents that could not be read (share by level and type)**

| Level | po | grn | invoice |
|---|---:|---:|---:|
| clean | 0% | 0% | 2% |
| photo | 2% | 12% | 10% |
| scanned | 2% | 4% | 2% |

**What happens to each kind of triplet**

| | APPROVE | EXCEPTION | NEEDS_REVIEW |
|---|---:|---:|---:|
| clean (n=70) | 39% | 30% | 31% |
| bad (n=80) | 0% | 68% | 32% |

**Reason codes raised on clean triplets** (false alarms, except the informational
SHORT_SHIPMENT / MISSING_LINE, which are legitimate on an approvable triplet)

SHORT_SHIPMENT x17, PO_NOT_LINKED x14, QTY_OVERBILLED x12, TOTAL_MISMATCH x9, OVER_RECEIPT x7, MISSING_LINE x6, PRICE_VARIANCE x6, EXTRACTION_FAILED x5, EXTRA_LINE x5, TAX_ERROR x1, GRN_NOT_FOUND x1, LOW_ALIGNMENT_CONFIDENCE x1, LOW_LINK_CONFIDENCE x1

**Reason codes raised on bad triplets**

QTY_OVERBILLED x28, SHORT_SHIPMENT x22, TAX_ERROR x18, TOTAL_MISMATCH x17, EXTRACTION_FAILED x12, OVER_RECEIPT x12, EXTRA_LINE x12, DUPLICATE_INVOICE x11, PRICE_VARIANCE x10, PO_NOT_LINKED x10, GRN_NOT_FOUND x4, MISSING_LINE x2

## nova-lite

**Header field error rate by degradation level** (documents that were read)

| Field | clean | photo | scanned |
|---|---:|---:|---:|
| buyer | 4% | 17% | 18% |
| currency | 7% | 12% | 7% |
| doc_number | 1% | 3% | 5% |
| issue_date | 13% | 8% | 13% |
| po_reference | 11% | 22% | 19% |
| subtotal | 2% | 13% | 4% |
| tax_total | 0% | 14% | 4% |
| total | 0% | 7% | 0% |
| vendor | 1% | 8% | 8% |

**Documents that could not be read (share by level and type)**

| Level | po | grn | invoice |
|---|---:|---:|---:|
| clean | 0% | 0% | 0% |
| photo | 2% | 8% | 4% |
| scanned | 0% | 2% | 6% |

**What happens to each kind of triplet**

| | APPROVE | EXCEPTION | NEEDS_REVIEW |
|---|---:|---:|---:|
| clean (n=70) | 40% | 33% | 27% |
| bad (n=80) | 0% | 84% | 16% |

**Reason codes raised on clean triplets** (false alarms, except the informational
SHORT_SHIPMENT / MISSING_LINE, which are legitimate on an approvable triplet)

SHORT_SHIPMENT x20, QTY_OVERBILLED x19, PO_NOT_LINKED x12, OVER_RECEIPT x11, TOTAL_MISMATCH x11, MISSING_LINE x7, PRICE_VARIANCE x6, TAX_ERROR x4, EXTRACTION_FAILED x4, EXTRA_LINE x3, LOW_EXTRACTION_CONFIDENCE x2, LOW_LINK_CONFIDENCE x1

**Reason codes raised on bad triplets**

QTY_OVERBILLED x37, SHORT_SHIPMENT x30, TOTAL_MISMATCH x30, TAX_ERROR x24, EXTRA_LINE x19, OVER_RECEIPT x18, PRICE_VARIANCE x17, DUPLICATE_INVOICE x10, PO_NOT_LINKED x6, EXTRACTION_FAILED x6, MISSING_LINE x3, GRN_NOT_FOUND x1

## bda

**Header field error rate by degradation level** (documents that were read)

| Field | clean | photo | scanned |
|---|---:|---:|---:|
| buyer | 0% | 0% | 1% |
| currency | 7% | 13% | 7% |
| doc_number | 0% | 1% | 1% |
| issue_date | 5% | 10% | 8% |
| po_reference | 0% | 0% | 0% |
| subtotal | 0% | 0% | 0% |
| tax_total | 0% | 0% | 0% |
| total | 0% | 0% | 0% |
| vendor | 0% | 0% | 0% |

**Documents that could not be read (share by level and type)**

| Level | po | grn | invoice |
|---|---:|---:|---:|
| clean | 0% | 0% | 0% |
| photo | 2% | 8% | 46% |
| scanned | 6% | 8% | 6% |

**What happens to each kind of triplet**

| | APPROVE | EXCEPTION | NEEDS_REVIEW |
|---|---:|---:|---:|
| clean (n=70) | 73% | 3% | 24% |
| bad (n=80) | 0% | 80% | 20% |

**Reason codes raised on clean triplets** (false alarms, except the informational
SHORT_SHIPMENT / MISSING_LINE, which are legitimate on an approvable triplet)

EXTRACTION_FAILED x17, MISSING_LINE x8, SHORT_SHIPMENT x6, OVER_RECEIPT x2

**Reason codes raised on bad triplets**

EXTRACTION_FAILED x16, QTY_OVERBILLED x15, EXTRA_LINE x13, DUPLICATE_INVOICE x11, TAX_ERROR x10, TOTAL_MISMATCH x9, PRICE_VARIANCE x6, SHORT_SHIPMENT x5
