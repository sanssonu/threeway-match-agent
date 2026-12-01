# Extraction benchmark: 30 synthetic triplets (3 documents each)

| Engine | Level | n | Header acc | Line F1 | Doc failures | $/triplet | s/triplet | False approvals | STP | Review |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| haiku45 | all | 30 | 86.2% | 84.9% | 7.8% | $0.0252 | 31.4 | **0**/16 | 50.0% | 36.7% |
| haiku45 | clean | 10 | 96.8% | 98.9% | 0.0% | $0.0241 | 17.3 | **0**/5 | 80.0% | 0.0% |
| haiku45 | photo | 10 | 70.5% | 68.6% | 23.3% | $0.0262 | 19.8 | **0**/7 | 0.0% | 80.0% |
| haiku45 | scanned | 10 | 91.2% | 87.1% | 0.0% | $0.0254 | 57.0 | **0**/4 | 50.0% | 30.0% |
| nova-pro | all | 30 | 90.7% | 86.9% | 3.3% | $0.0136 | 17.6 | **0**/16 | 42.9% | 26.7% |
| nova-pro | clean | 10 | 94.7% | 98.6% | 0.0% | $0.0132 | 14.0 | **0**/5 | 60.0% | 20.0% |
| nova-pro | photo | 10 | 84.9% | 68.8% | 10.0% | $0.0141 | 15.7 | **0**/7 | 0.0% | 30.0% |
| nova-pro | scanned | 10 | 92.7% | 93.2% | 0.0% | $0.0135 | 23.0 | **0**/4 | 50.0% | 30.0% |
| nova-lite | all | 30 | 89.8% | 85.6% | 3.3% | $0.0010 | 22.2 | **0**/16 | 50.0% | 20.0% |
| nova-lite | clean | 10 | 97.0% | 98.3% | 0.0% | $0.0010 | 17.4 | **0**/5 | 80.0% | 0.0% |
| nova-lite | photo | 10 | 80.6% | 68.6% | 10.0% | $0.0010 | 12.4 | **0**/7 | 33.3% | 30.0% |
| nova-lite | scanned | 10 | 91.7% | 90.0% | 0.0% | $0.0010 | 36.8 | **0**/4 | 33.3% | 30.0% |

Billed this run (uncached calls only): haiku45 $0.7565, nova-pro $0.4082, nova-lite $0.0303

_Header acc = mean exact-match over header fields; Line F1 requires description, quantity and price to match. Decisions use the full pipeline on the extracted documents (a failed extraction routes the triplet to NEEDS_REVIEW). Synthetic documents: absolute numbers are optimistic._
