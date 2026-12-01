# Extraction benchmark: 50 synthetic triplets (3 documents each)

| Engine | Level | n | Header acc | Line F1 | Doc failures | $/triplet | s/triplet | False approvals | STP | Review | False exc. | Exc. precision |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| sonnet46 | all | 50 | 99.9% | 99.0% | 0.0% | $0.0732 | 27.8 | **0**/27 | 87.0% | 0.0% | 13.0% | 90.0% |
| sonnet46 | clean | 17 | 100.0% | 100.0% | 0.0% | $0.0702 | 21.4 | **0**/7 | 100.0% | 0.0% | 0.0% | 100.0% |
| sonnet46 | photo | 16 | 100.0% | 97.4% | 0.0% | $0.0754 | 23.4 | **0**/13 | 66.7% | 0.0% | 33.3% | 92.9% |
| sonnet46 | scanned | 17 | 99.7% | 99.5% | 0.0% | $0.0740 | 38.2 | **0**/7 | 80.0% | 0.0% | 20.0% | 77.8% |

Billed this run (uncached calls only): sonnet46 $3.6588

_Header acc = mean exact-match over header fields; Line F1 requires description, quantity and price to match. Decisions use the full pipeline on the extracted documents (a failed extraction routes the triplet to NEEDS_REVIEW). Synthetic documents: absolute numbers are optimistic._
