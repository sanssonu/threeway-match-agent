# Decision eval: 1000 synthetic triplets, seed 42, noise `heavy`, downgrade ON

| Metric | Value |
|---|---|
| **False approvals** (critical, target 0) | **0** of 514 bad cases |
| Exception recall (bad cases not approved) | 100.0% |
| Exact recall (EXCEPTION with every planted code) | 87.2% |
| Straight-through rate (clean cases auto-approved) | 37.0% |
| False-exception rate (clean cases wrongly flagged) | 40.7% |
| EXCEPTION precision (flagged exceptions that are real) | 69.4% |
| NEEDS_REVIEW rate (all cases) | 17.2% |

## Per planted discrepancy type

| Type | n | Approved | Exception | Review | False appr. | Recall | Exact recall |
|---|---:|---:|---:|---:|---:|---:|---:|
| CLEAN | 213 | 91 | 84 | 38 | 0 | n/a | n/a |
| DESCRIPTION_DRIFT | 58 | 14 | 28 | 16 | 0 | n/a | n/a |
| DUPLICATE_INVOICE | 83 | 0 | 83 | 0 | 0 | 100.0% | 100.0% |
| EXTRA_LINE | 91 | 0 | 69 | 22 | 0 | 100.0% | 75.8% |
| MISSING_LINE | 68 | 27 | 27 | 14 | 0 | n/a | n/a |
| MISSING_PO_REF | 65 | 18 | 29 | 18 | 0 | n/a | n/a |
| PRICE_VARIANCE | 92 | 16 | 47 | 29 | 0 | 100.0% | 68.0% |
| QTY_OVERBILLED | 82 | 0 | 64 | 18 | 0 | 100.0% | 75.6% |
| SHORT_SHIPMENT | 78 | 14 | 47 | 17 | 0 | 100.0% | 78.9% |
| TAX_ERROR | 80 | 0 | 80 | 0 | 0 | 100.0% | 100.0% |
| TOTAL_MISMATCH | 90 | 0 | 90 | 0 | 0 | 100.0% | 100.0% |

_Recall counts any non-APPROVE outcome (human review also protects payment). Synthetic data: the generator keeps documents mutually consistent, so treat absolute numbers as a regression baseline, not a production estimate._
