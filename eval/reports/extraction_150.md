# Extraction benchmark: 150 synthetic triplets (3 documents each)

| Engine | Level | n | Header acc | Line F1 | Doc failures | $/triplet | s/triplet | False approvals | STP | Review | False exc. | Exc. precision |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| haiku45 | all | 150 | 84.7% | 81.1% | 9.8% | $0.0235 | 18.5 | **0**/80 | 50.0% | 39.3% | 15.7% | 80.4% |
| haiku45 | clean | 50 | 97.7% | 98.7% | 0.0% | $0.0264 | 16.8 | **0**/23 | 81.5% | 0.0% | 18.5% | 82.1% |
| haiku45 | photo | 50 | 66.4% | 59.0% | 28.0% | $0.0184 | 11.8 | **0**/30 | 20.0% | 82.0% | 5.0% | 80.0% |
| haiku45 | scanned | 50 | 90.1% | 85.4% | 1.3% | $0.0257 | 27.0 | **0**/27 | 39.1% | 36.0% | 21.7% | 78.3% |
| nova-pro | all | 150 | 89.1% | 79.9% | 3.8% | $0.0136 | 18.3 | **0**/80 | 38.6% | 32.0% | 30.0% | 72.0% |
| nova-pro | clean | 50 | 93.1% | 93.6% | 0.7% | $0.0142 | 17.7 | **0**/23 | 55.6% | 34.0% | 11.1% | 83.3% |
| nova-pro | photo | 50 | 83.9% | 62.3% | 8.0% | $0.0130 | 16.6 | **0**/30 | 20.0% | 30.0% | 60.0% | 61.3% |
| nova-pro | scanned | 50 | 90.4% | 83.7% | 2.7% | $0.0136 | 20.5 | **0**/27 | 34.8% | 32.0% | 26.1% | 76.9% |
| nova-lite | all | 150 | 89.4% | 83.1% | 2.4% | $0.0010 | 23.0 | **0**/80 | 40.0% | 21.3% | 32.9% | 74.4% |
| nova-lite | clean | 50 | 95.2% | 96.4% | 0.0% | $0.0011 | 26.1 | **0**/23 | 55.6% | 12.0% | 22.2% | 79.3% |
| nova-lite | photo | 50 | 84.5% | 66.3% | 4.7% | $0.0010 | 19.3 | **0**/30 | 25.0% | 30.0% | 35.0% | 76.7% |
| nova-lite | scanned | 50 | 88.5% | 86.7% | 2.7% | $0.0010 | 23.6 | **0**/27 | 34.8% | 22.0% | 43.5% | 67.7% |
| bda | all | 150 | 89.2% | 91.5% | 8.4% | $0.1099 | 63.2 | **0**/80 | 72.9% | 22.0% | 2.9% | 97.0% |
| bda | clean | 50 | 98.0% | 100.0% | 0.0% | $0.1200 | 72.2 | **0**/23 | 100.0% | 0.0% | 0.0% | 100.0% |
| bda | photo | 50 | 78.4% | 81.3% | 18.7% | $0.0976 | 50.1 | **0**/30 | 40.0% | 50.0% | 0.0% | 100.0% |
| bda | scanned | 50 | 91.1% | 93.1% | 6.7% | $0.1120 | 67.2 | **0**/27 | 69.6% | 16.0% | 8.7% | 92.3% |

Billed this run (uncached calls only): haiku45 $0.0000, nova-pro $0.0000, nova-lite $0.0000, bda $0.0000

_Header acc = mean exact-match over header fields; Line F1 requires description, quantity and price to match. Decisions use the full pipeline on the extracted documents (a failed extraction routes the triplet to NEEDS_REVIEW). Synthetic documents: absolute numbers are optimistic._
