# threeway-match

A multimodal **3-way-match agent** for accounts payable. It reads a purchase order, a goods receipt
and a supplier invoice (PDFs, scans or phone photos), checks them against each other, and returns
**APPROVE / EXCEPTION / NEEDS_REVIEW** with a plain-English reason.

> **Models read, rules decide.** Vision-language models and document-AI services *extract* and
> *explain*. A deterministic, tested rules engine *decides*. An LLM never approves money, and weak
> evidence can only add human review, never remove it.

The centrepiece is a **three-way extraction benchmark** (vision-language model vs document-AI
services) scored on what matters for AP: not just field accuracy, but **false approvals** (a bad
invoice that gets paid), which must be zero.

## How it works

```
 invoice.pdf ─┐
 po.pdf ──────┼─► EXTRACT ─► CONFIDENCE ─► LINK ─► ALIGN LINES ─► RULES ─► ROUTE ─► EXPLAIN
 grn.pdf ─────┘   (models)   (arithmetic,   PO↔GRN   (SKU, then    (tolerances,  (downgrade   (text only,
                              format)       ↔invoice  Hungarian)    reason codes) APPROVE→     never changes
                                                                                  REVIEW)      the decision)
        models read ───────────────────────►◄──────────── rules decide ───────────►◄── models explain
```

| Stage | Module | Notes |
|---|---|---|
| Extract | `extract/vlm.py`, `bda.py`, `textract.py` | Same Pydantic schema out of every engine, so they are swappable |
| Confidence | `extract/confidence.py` | Derived from arithmetic and format checks (raw VLM output has none) |
| Normalise | `normalize.py` | Vendor names, PO references, UoM, amounts (`1.234,56`), dates |
| Link | `link.py` | PO reference first; fuzzy fallback (vendor, lines, amount, date) with a margin; unknown reference is never re-linked |
| Align lines | `match.py` | SKU match, then description + qty + price scored and solved as a 1:1 assignment |
| Rules | `rules.py`, `config/tolerances.yaml` | Price, quantity, over-receipt, extra line, tax, totals, duplicates |
| Route | `pipeline.py` | Weak link / alignment / extraction confidence downgrades APPROVE to NEEDS_REVIEW only |
| Embeddings (optional) | `embed.py` | Titan text embeddings as the description similarity: on reworded lines with equal quantities, misaligned triplets drop from 72% to 3.3% (`eval/reports/alignment.md`) |
| Explain | `explain.py` | Deterministic text; optional LLM note, rejected if it contains any number not in the facts |
| Entry point | `agent.py` | Files in, decision out (`--cross-check`, `--embeddings`, `--llm-explain` are optional) |
| Review | `review.py`, `app/review_app.py` | Streamlit queue; reviewer actions are exported as eval cases; a sample of APPROVEs is audited so false approvals can be found |
| Deploy | `infra/`, `handler.py` | CDK: S3, Step Functions, Lambda (container), DynamoDB, SQS, budget alert. Deployed once and tested up to the model call (`infra/README.md`) |

## Results (synthetic data; absolute numbers are optimistic, treat as a baseline)

**Decision engine, 1,000 synthetic triplets, 11 planted discrepancy types** (`python -m eval.decisions`):

| Input to the rules engine | False approvals | Bad cases caught | Clean auto-approved |
|---|---:|---:|---:|
| Perfect extraction | **0 / 514** | 100% | 100% |
| Heavy simulated OCR noise | **0 / 514** | 100% | 37% (the rest go to humans) |

**Extraction benchmark, 150 triplets, 80 with planted errors, 3 degradation levels**
(`python -m eval.extraction --workers 6`; full tables in `eval/reports/extraction_150.md`):

| Engine | Header acc | Line F1 | Doc failures | $ / triplet | Straight-through | False exceptions | False approvals |
|---|---:|---:|---:|---:|---:|---:|---:|
| Bedrock Data Automation | 89.2% | **91.5%** | 8.4% | $0.110 | **72.9%** | **2.9%** | **0 / 80** |
| Amazon Nova Lite | 89.4% | 83.1% | 2.4% | **$0.001** | 40.0% | 32.9% | **0 / 80** |
| Amazon Nova Pro | 89.1% | 79.9% | 3.8% | $0.014 | 38.6% | 30.0% | **0 / 80** |
| Claude Haiku 4.5 | 84.7% | 81.1% | 9.8% | $0.024 | 50.0% | 15.7% | **0 / 80** |
| Amazon Nova 2 Lite | 88.8% | 77.2% | 2.2% | $0.006 | 17.1% | 8.6% | **0 / 80** |
| Textract | _blocked by org policy in the lab account_ | | | | | | |

"False exceptions" is the share of clean triplets wrongly flagged EXCEPTION because of an
extraction error. By degradation level (header acc / line F1): BDA clean 98% / 100%, scanned 91% /
93%, photo 78% / 81%; the vision models are 93-98% / 94-99% on clean documents, 89-90% / 84-87% on scans, and fall to
66-85% header accuracy and 59-66% line F1 on photos.

**Adding Claude Sonnet 4.6 (first 50 triplets only, 27 bad cases, all engines re-scored on the same 50;
`eval/reports/extraction_50_compare.md`):**

| Engine | Header acc | Line F1 | Doc failures | Straight-through | False exceptions | $ / triplet | False approvals |
|---|---:|---:|---:|---:|---:|---:|---:|
| **Claude Sonnet 4.6** | **99.9%** | **99.0%** | **0.0%** | **87.0%** | 13.0% | $0.073 | **0 / 27** |
| Bedrock Data Automation | 87.7% | 89.9% | 10.0% | 73.9% | 4.3% | $0.108 | **0 / 27** |
| Amazon Nova Lite | 91.1% | 81.6% | 1.3% | 47.8% | 43.5% | $0.001 | **0 / 27** |
| Amazon Nova Pro | 90.5% | 84.2% | 2.7% | 47.8% | 30.4% | $0.014 | **0 / 27** |
| Claude Haiku 4.5 | 82.3% | 80.9% | 12.7% | 52.2% | 21.7% | $0.023 | **0 / 27** |

Sonnet 4.6 reads **photos** at 100% header accuracy and 97.4% line F1 with no failures, where the other
engines manage 57-86% header accuracy. It was run on 50 triplets rather than 150 to stay in budget,
so treat it as strong but small.

What the numbers say:
- **Safety held across 1,800 document reads (450 per engine).** Zero false approvals for every engine, because
  uncertain documents route to review. (The benchmark did find one real hole on the way, below.)
- **Sonnet 4.6 is the most accurate engine and is cheaper than BDA** ($0.07 vs $0.11 per triplet),
  and the only one that handles photos well. **BDA is the best of the rest on line items** and has
  the fewest false exceptions, but costs about 110x Nova Lite per triplet and takes about a minute
  per triplet. One setup lesson: with all three blueprints in one project
  BDA classified every PO as an invoice, so each document type needs its own project.
- **Newer is not better:** Nova 2 Lite scores below the older Nova Lite (line F1 77% vs 83%) and
  sends two thirds of triplets to review.
- **Nova Lite is the cost champion.** About $0.001 per triplet with header accuracy equal to BDA,
  but its misread quantities and references cause many false exceptions (33%).
- **Cross-checking two engines** (`--cross-check`) never produced a false approval and roughly
  halves the vision models' false exceptions, at a 10-15 point cost in straight-through rate and
  double the extraction cost (`eval/reports/cross_check.md`). BDA gains nothing from a second engine.
- **Prompt wording mattered more than model choice** among the vision models: prompt v2 (explaining
  PO-reference labels and day/month dates) lifted every engine on the earlier 30-triplet run.

## Failure analysis

Full per-engine tables: `eval/reports/failure_analysis.md` (`python -m eval.failures`).

1. **Photos are the hard case, and each engine fails differently.** Haiku 4.5 fails to return a
   readable document for 28% of photo documents (GRNs worst, 40%). BDA fails on 46% of photo
   invoices but reads the rest accurately. Nova Pro and Lite return something for nearly every
   photo but get fields wrong. Almost every photo triplet ends up in human review.
2. **False exceptions come from misread references and quantities, not from the rules.** For the
   Nova models and Haiku, a wrong PO reference (7-22% of documents) gives `PO_NOT_LINKED`, and a
   wrong GRN or invoice quantity gives `QTY_OVERBILLED` / `OVER_RECEIPT` on a clean triplet. BDA's
   field errors sit in dates and currency (5-13%), which do not drive a decision; its money,
   reference and vendor fields are essentially error-free.
3. **Haiku's weak spot is document numbers and dates on degraded pages** (19% and 11% wrong on
   photos), which matters for duplicate detection and linking.
4. **The one false approval the benchmark found was a missed duplicate.** Nova Lite read the vendor
   as `Sunrise Traders No. 7, 3rd Cross, ...` (address merged into the name), and the duplicate
   rule required exactly equal vendor names, so a duplicated invoice was approved. Fixed: vendor
   matching is now tolerant, and the same number, total and date is a duplicate whatever the vendor
   reads as. Regression tests added. A systematic benchmark found what 1,000 synthetic oracle
   cases and 30 real triplets had not.
5. **Informational codes are not errors.** `SHORT_SHIPMENT` and `MISSING_LINE` appear on triplets
   that are correctly approved.

Limitations: 150 triplets is still small, the documents are synthetic (a generator that keeps
documents mutually consistent), and Textract could not be run. Treat absolute numbers as a baseline.

## Try it (about 5 minutes, about $0.01 of Bedrock)

`bash scripts/demo.sh` walks through the same steps with pauses, for a screen recording.

```bash
export DYLD_FALLBACK_LIBRARY_PATH=/opt/homebrew/lib AWS_PROFILE=<profile> AWS_REGION=ap-southeast-2
uv run python -m threeway.synth --n 150 --seed 42 --out data/eval150
D=data/eval150

# 1. a clean triplet: approved
uv run python -m threeway.agent --invoice $D/T0042-00000/invoice.pdf \
  --pos $D/T0042-00000/po.pdf --grns $D/T0042-00000/grn.pdf --engine nova-lite
# 2. an over-billed invoice: exception, with the reason in plain English
uv run python -m threeway.agent --invoice $D/T0042-00021/invoice.pdf \
  --pos $D/T0042-00021/po.pdf --grns $D/T0042-00021/grn.pdf --engine nova-lite
# 3. an invoice with an extra line that is not on the PO
uv run python -m threeway.agent --invoice $D/T0042-00033/invoice.pdf \
  --pos $D/T0042-00033/po.pdf --grns $D/T0042-00033/grn.pdf --engine nova-lite

# 4. the human review queue (free once the extraction is cached)
uv sync --extra app
uv run python -m threeway.review build --data $D --engine nova-lite --audit 0.1
uv run streamlit run app/review_app.py
uv run python -m threeway.review export          # reviewer actions -> eval cases + agreement report
```

## Quick start

```bash
brew install pango                                   # WeasyPrint dependency (macOS)
export DYLD_FALLBACK_LIBRARY_PATH=/opt/homebrew/lib
uv sync --extra dev
uv run pytest                                        # ~2,600 tests, no AWS needed

uv run python -m threeway.synth --n 30 --seed 42 --out data/eval30    # render documents
uv run python -m eval.decisions --n 1000 --seed 42 --noise heavy --out eval/reports/decisions_heavy

# paid (needs AWS credentials with Bedrock access; every call is cached and capped)
AWS_PROFILE=<profile> AWS_REGION=ap-southeast-2 \
  uv run python -m eval.extraction --data data/eval30 --engines nova-lite --max-usd 1 --workers 8 \
  --out eval/reports/extraction_nova_lite

# decide one invoice from files
AWS_PROFILE=<profile> uv run python -m threeway.agent \
  --invoice data/eval30/T0042-00000/invoice.pdf \
  --pos data/eval30/T0042-00000/po.pdf --grns data/eval30/T0042-00000/grn.pdf --engine nova-lite
```

## Repo map

- `src/threeway/` the library (schemas, extract, normalize, link, match, rules, pipeline, explain, agent, synth)
- `eval/` the decision evaluation and extraction benchmark harnesses, and `eval/reports/`
- `config/` tolerances and the generated Bedrock Data Automation blueprints
- `scripts/` blueprint generation and helpers
- `HANDOVER.md` the full project story for a newcomer: decisions, lessons, AWS setup, what is left

## Not done yet

- **Live Bedrock call from the deployed stack:** the CDK stack deploys and the image builds, but the
  account's Bedrock access was switched off after the benchmark runs, so no real extraction has run
  in AWS yet. It failed safe (NEEDS_REVIEW, never APPROVE). See `infra/README.md`.
- **Tracing** is structured logs plus X-Ray; no Langfuse exporter is wired.
- **Real documents:** none used. DocILE's terms allow only non-commercial research use and forbid
  redistribution, and say nothing about publishing results, so it was not used.
- **Blocked in the lab account:** Textract (organisation policy) and Claude Haiku 5.5 (Marketplace
  agreement).

## Licence

MIT (see `LICENSE`). The synthetic documents are generated by this repo; no third-party documents
or datasets are included.
