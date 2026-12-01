# Line alignment without SKUs (100 triplets x 11 discrepancy types)

**Normal**: SKUs removed. **Hard**: SKUs removed, every quantity equal, GRN and invoice
descriptions fully reworded (only the meaning of the description can pair the GRN lines).

| Similarity | Normal: misaligned | Hard: misaligned | Hard: DESCRIPTION_DRIFT | False approvals |
|---|---:|---:|---:|---:|
| lexical (default) | 0/1100 | 730/1012 | 66/92 | 0 |
| embedding: embedding | 0/1100 | 33/1012 | 0/92 | 0 |
| embedding: blend | 0/1100 | 197/1012 | 16/92 | 0 |
| embedding: max | 0/1100 | 291/1012 | 25/92 | 0 |
| embedding: blend, floor 0.3 | 1/1100 | 31/1012 | 0/92 | 0 |

Embedding calls made: 0 (distinct descriptions; cached in data/cache/embeddings.json).
