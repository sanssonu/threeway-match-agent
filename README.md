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
| Explain | `explain.py` | Deterministic text; optional LLM note, rejected if it contains any number not in the facts |
| Entry point | `agent.py` | Files in, decision out |

## Results (synthetic data; absolute numbers are optimistic, treat as a baseline)

**Decision engine, 1,000 synthetic triplets, 11 planted discrepancy types** (`python -m eval.decisions`):

| Input to the rules engine | False approvals | Bad cases caught | Clean auto-approved |
|---|---:|---:|---:|
| Perfect extraction | **0 / 514** | 100% | 100% |
| Heavy simulated OCR noise | **0 / 514** | 100% | 37% (the rest go to humans) |

**Extraction benchmark, 30 triplets, 16 with planted errors, 3 degradation levels**
(`python -m eval.extraction`; prompt v2; full table in `eval/reports/extraction_small_v2.md`):

| Engine | Header acc | Line F1 | Doc failures | $ / triplet | Straight-through | False approvals |
|---|---:|---:|---:|---:|---:|---:|
| Claude Haiku 4.5 | 86.2% | 84.9% | 7.8% | $0.0252 | 50.0% | **0 / 16** |
| Amazon Nova Pro | 90.7% | 86.9% | 3.3% | $0.0136 | 42.9% | **0 / 16** |
| Amazon Nova Lite | 89.8% | 85.6% | 3.3% | $0.0010 | 50.0% | **0 / 16** |
| Bedrock Data Automation | 85.8% | 87.8% | 12.2% | $0.1080 | 64.3% | **0 / 16** |
| Textract | _blocked by org policy in the lab account_ | | | | | |

What the numbers say:
- **Safety held.** Zero false approvals for every engine, because uncertain documents route to review.
- **Photos are the weak spot.** Line F1 is about 69% on photos against 95–99% on clean documents,
  and nearly all photo triplets go to a human.
- **BDA is the best on clean documents and the highest straight-through rate.** It scores 98.9%
  header accuracy and 100% line F1 on clean documents, but costs about $0.11 per triplet (4x
  Haiku 4.5, 100x Nova Lite) and takes about 60 s. One setup lesson: with all three blueprints in
  one project BDA classified every PO as an invoice, so each document type needs its own project.
- **Cheap models are competitive.** Nova Lite costs about 1/25th of Haiku 4.5 per triplet with
  similar accuracy on this data.
- **Prompt wording mattered more than model choice.** Prompt v2 (explaining PO-reference labels and
  day/month dates) lifted every engine and doubled Nova Pro's straight-through rate.

Limitations: 30 triplets is small, the documents are synthetic, and Textract could not be run.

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

Streamlit review queue, AWS deployment (CDK, Step Functions), tracing, a real-document subset
(DocILE), and a larger benchmark run.
