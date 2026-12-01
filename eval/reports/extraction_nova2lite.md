# Extraction benchmark: 150 synthetic triplets (3 documents each)

| Engine | Level | n | Header acc | Line F1 | Doc failures | $/triplet | s/triplet | False approvals | STP | Review | False exc. | Exc. precision |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| nova2-lite | all | 150 | 88.8% | 77.2% | 2.2% | $0.0063 | 15.6 | **0**/80 | 17.1% | 67.3% | 8.6% | 83.8% |
| nova2-lite | clean | 50 | 93.6% | 88.1% | 0.0% | $0.0064 | 14.1 | **0**/23 | 29.6% | 64.0% | 0.0% | 100.0% |
| nova2-lite | photo | 50 | 84.0% | 65.7% | 4.7% | $0.0061 | 12.7 | **0**/30 | 5.0% | 80.0% | 10.0% | 77.8% |
| nova2-lite | scanned | 50 | 88.6% | 77.7% | 2.0% | $0.0062 | 20.0 | **0**/27 | 13.0% | 58.0% | 17.4% | 77.8% |

Billed this run (uncached calls only): nova2-lite $0.9394

_Header acc = mean exact-match over header fields; Line F1 requires description, quantity and price to match. Decisions use the full pipeline on the extracted documents (a failed extraction routes the triplet to NEEDS_REVIEW). Synthetic documents: absolute numbers are optimistic._
