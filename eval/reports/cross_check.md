# Cross-engine agreement (150 synthetic triplets, 80 with planted errors; free, from cached extractions)

Two engines read every document. Disagreement lowers that document's confidence: any difference in
line quantities/prices or the total sets agreement to zero; other fields count by fraction. Low
confidence turns an APPROVE into NEEDS_REVIEW. With `+dg`, an EXCEPTION that might be a misread
also becomes NEEDS_REVIEW (never when the code is TAX_ERROR, TOTAL_MISMATCH or DUPLICATE_INVOICE).
Command: `python -m eval.extraction --engines A --cross-check B [--downgrade] --cache-only --max-usd 0`

| Engines | False approvals | Straight-through | Review rate | False exceptions | Exception precision |
|---|---:|---:|---:|---:|---:|
| haiku45 alone | 0/80 | 50.0% | 39.3% | 15.7% | 80.4% |
| haiku45 + nova-lite, downgrade | 0/80 | 38.6% | 54.0% | 7.1% | 88.1% |
| haiku45 + bda, downgrade | 0/80 | 48.6% | 47.3% | 8.6% | 86.7% |
| nova-pro alone | 0/80 | 38.6% | 32.0% | 30.0% | 72.0% |
| nova-pro + nova-lite | 0/80 | 30.0% | 36.0% | 30.0% | 72.0% |
| nova-pro + nova-lite, downgrade | 0/80 | 30.0% | 51.3% | 12.9% | 82.7% |
| nova-lite alone | 0/80 | 40.0% | 21.3% | 32.9% | 74.4% |
| bda alone | 0/80 | 72.9% | 22.0% | 2.9% | 97.0% |
| bda + nova-lite | 0/80 | 42.9% | 36.0% | 2.9% | 97.0% |
| bda + nova-lite, downgrade | 0/80 | 42.9% | 48.7% | 0.0% | 100.0% |
| bda + haiku45, downgrade | 0/80 | 48.6% | 46.7% | 0.0% | 100.0% |

Reading: cross-checking never created a false approval. For the vision models, the downgrade
variant roughly halves false exceptions (Nova Pro 30.0% to 12.9%, Haiku 15.7% to 7.1%) and raises
exception precision, but it costs 10 to 15 points of straight-through rate and doubles extraction
cost. BDA is already accurate on money and references, so a second engine only lowers its
straight-through rate (72.9% to 43-49%).
