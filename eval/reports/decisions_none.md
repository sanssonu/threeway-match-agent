# Decision eval: 1000 synthetic triplets, seed 42, noise `none`

| Metric | Value |
|---|---|
| **False approvals** (critical, target 0) | **0** of 514 bad cases |
| Exception recall (bad cases not approved) | 100.0% |
| Exact recall (EXCEPTION with every planted code) | 100.0% |
| Straight-through rate (clean cases auto-approved) | 100.0% |
| False-exception rate (clean cases wrongly flagged) | 0.0% |
| EXCEPTION precision (flagged exceptions that are real) | 100.0% |
| NEEDS_REVIEW rate (all cases) | 0.0% |

## Per planted discrepancy type

| Type | n | Approved | Exception | Review | False appr. | Recall | Exact recall |
|---|---:|---:|---:|---:|---:|---:|---:|
| CLEAN | 213 | 213 | 0 | 0 | 0 | n/a | n/a |
| DESCRIPTION_DRIFT | 58 | 58 | 0 | 0 | 0 | n/a | n/a |
| DUPLICATE_INVOICE | 83 | 0 | 83 | 0 | 0 | 100.0% | 100.0% |
| EXTRA_LINE | 91 | 0 | 91 | 0 | 0 | 100.0% | 100.0% |
| MISSING_LINE | 68 | 68 | 0 | 0 | 0 | n/a | n/a |
| MISSING_PO_REF | 65 | 65 | 0 | 0 | 0 | n/a | n/a |
| PRICE_VARIANCE | 92 | 42 | 50 | 0 | 0 | 100.0% | 100.0% |
| QTY_OVERBILLED | 82 | 0 | 82 | 0 | 0 | 100.0% | 100.0% |
| SHORT_SHIPMENT | 78 | 40 | 38 | 0 | 0 | 100.0% | 100.0% |
| TAX_ERROR | 80 | 0 | 80 | 0 | 0 | 100.0% | 100.0% |
| TOTAL_MISMATCH | 90 | 0 | 90 | 0 | 0 | 100.0% | 100.0% |

_Recall counts any non-APPROVE outcome (human review also protects payment). Synthetic data: the generator keeps documents mutually consistent, so treat absolute numbers as a regression baseline, not a production estimate._
