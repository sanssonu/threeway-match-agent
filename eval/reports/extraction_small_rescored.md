# Extraction benchmark: 30 synthetic triplets (3 documents each)

| Engine | Level | n | Header acc | Line F1 | Doc failures | $/triplet | s/triplet | False approvals | STP | Review |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| haiku45 | all | 30 | 80.7% | 81.6% | 11.1% | $0.0216 | 29.8 | **0**/16 | 50.0% | 43.3% |
| haiku45 | clean | 10 | 93.7% | 98.9% | 0.0% | $0.0237 | 18.9 | **0**/5 | 80.0% | 0.0% |
| haiku45 | photo | 10 | 62.1% | 61.9% | 30.0% | $0.0168 | 12.4 | **0**/7 | 0.0% | 90.0% |
| haiku45 | scanned | 10 | 86.5% | 84.0% | 3.3% | $0.0242 | 58.0 | **0**/4 | 50.0% | 40.0% |
| nova-pro | all | 30 | 84.9% | 85.9% | 4.4% | $0.0126 | 29.1 | **0**/16 | 21.4% | 56.7% |
| nova-pro | clean | 10 | 90.0% | 96.7% | 0.0% | $0.0125 | 16.4 | **0**/5 | 20.0% | 50.0% |
| nova-pro | photo | 10 | 75.6% | 65.3% | 13.3% | $0.0118 | 15.8 | **0**/7 | 0.0% | 70.0% |
| nova-pro | scanned | 10 | 88.9% | 95.9% | 0.0% | $0.0134 | 55.1 | **0**/4 | 33.3% | 50.0% |
| nova-lite | all | 30 | 85.9% | 84.1% | 2.2% | $0.0010 | 10.3 | **0**/16 | 28.6% | 43.3% |
| nova-lite | clean | 10 | 90.6% | 95.8% | 0.0% | $0.0009 | 9.6 | **0**/5 | 40.0% | 30.0% |
| nova-lite | photo | 10 | 80.6% | 66.9% | 6.7% | $0.0009 | 9.8 | **0**/7 | 0.0% | 50.0% |
| nova-lite | scanned | 10 | 86.5% | 89.7% | 0.0% | $0.0010 | 11.5 | **0**/4 | 33.3% | 50.0% |

Billed this run (uncached calls only): haiku45 $0.0000, nova-pro $0.0000, nova-lite $0.0000

_Header acc = mean exact-match over header fields; Line F1 requires description, quantity and price to match. Decisions use the full pipeline on the extracted documents (a failed extraction routes the triplet to NEEDS_REVIEW). Synthetic documents: absolute numbers are optimistic._
