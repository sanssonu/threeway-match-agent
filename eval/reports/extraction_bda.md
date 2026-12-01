# Extraction benchmark: 30 synthetic triplets (3 documents each)

| Engine | Level | n | Header acc | Line F1 | Doc failures | $/triplet | s/triplet | False approvals | STP | Review |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| bda | all | 30 | 85.8% | 87.8% | 12.2% | $0.1080 | 63.3 | **0**/16 | 64.3% | 33.3% |
| bda | clean | 10 | 98.9% | 100.0% | 0.0% | $0.1200 | 66.9 | **0**/5 | 100.0% | 0.0% |
| bda | photo | 10 | 76.5% | 80.0% | 20.0% | $0.0960 | 50.9 | **0**/7 | 33.3% | 60.0% |
| bda | scanned | 10 | 81.9% | 83.3% | 16.7% | $0.1080 | 72.0 | **0**/4 | 50.0% | 40.0% |

Billed this run (uncached calls only): bda $3.1200

_Header acc = mean exact-match over header fields; Line F1 requires description, quantity and price to match. Decisions use the full pipeline on the extracted documents (a failed extraction routes the triplet to NEEDS_REVIEW). Synthetic documents: absolute numbers are optimistic._
