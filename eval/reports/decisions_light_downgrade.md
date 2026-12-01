# Decision eval: 1000 synthetic triplets, seed 42, noise `light`, downgrade ON

| Metric | Value |
|---|---|
| **False approvals** (critical, target 0) | **0** of 514 bad cases |
| Exception recall (bad cases not approved) | 100.0% |
| Exact recall (EXCEPTION with every planted code) | 96.5% |
| Straight-through rate (clean cases auto-approved) | 86.0% |
| False-exception rate (clean cases wrongly flagged) | 10.1% |
| EXCEPTION precision (flagged exceptions that are real) | 91.0% |
| NEEDS_REVIEW rate (all cases) | 3.5% |

## Per planted discrepancy type

| Type | n | Approved | Exception | Review | False appr. | Recall | Exact recall |
|---|---:|---:|---:|---:|---:|---:|---:|
| CLEAN | 213 | 181 | 25 | 7 | 0 | n/a | n/a |
| DESCRIPTION_DRIFT | 58 | 54 | 3 | 1 | 0 | n/a | n/a |
| DUPLICATE_INVOICE | 83 | 0 | 83 | 0 | 0 | 100.0% | 100.0% |
| EXTRA_LINE | 91 | 0 | 84 | 7 | 0 | 100.0% | 92.3% |
| MISSING_LINE | 68 | 60 | 6 | 2 | 0 | n/a | n/a |
| MISSING_PO_REF | 65 | 54 | 8 | 3 | 0 | n/a | n/a |
| PRICE_VARIANCE | 92 | 35 | 49 | 8 | 0 | 100.0% | 92.0% |
| QTY_OVERBILLED | 82 | 0 | 78 | 4 | 0 | 100.0% | 92.7% |
| SHORT_SHIPMENT | 78 | 34 | 41 | 3 | 0 | 100.0% | 97.4% |
| TAX_ERROR | 80 | 0 | 80 | 0 | 0 | 100.0% | 100.0% |
| TOTAL_MISMATCH | 90 | 0 | 90 | 0 | 0 | 100.0% | 100.0% |

_Recall counts any non-APPROVE outcome (human review also protects payment). Synthetic data: the generator keeps documents mutually consistent, so treat absolute numbers as a regression baseline, not a production estimate._
