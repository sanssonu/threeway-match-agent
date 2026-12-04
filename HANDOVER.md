# Handover: Multimodal 3-Way-Match Agent

> Last updated 1 Dec 2026, for someone who has not seen this repo. Read it top to bottom.
> The original design notes are kept in `HANDOVER_original.md` (data plan, evaluation targets,
> phased plan). That file names the owner's employer, so do not publish it.

**Status at a glance:** the decision core (linking, line matching, rules, routing), the
explanation step, the file-to-decision entry point and a Streamlit review queue are built and
tested (2,590 tests passing). Extraction has been benchmarked on three Bedrock vision models and BDA
(150 triplets). BDA is verified end to end on a real invoice and its full benchmark run is
recorded in section 4 (best on clean documents, highest straight-through, about 4x Haiku's cost). Textract is blocked by an organisation policy. Nothing is committed to git
yet.

---

## 1. The problem

Before paying a supplier, accounts payable does a **3-way match** of three documents:

- **Purchase Order (PO):** what was ordered, and at what price.
- **Goods Receipt Note (GRN):** what actually arrived.
- **Invoice:** what the supplier is billing.

If they agree within tolerance, the invoice is approved for payment. If not, it becomes an
exception for a human.

**Why it is hard:** the documents arrive as PDFs, scans and phone photos in endless layouts.
Line items rarely align one to one (different wording, SKU on only one document, partial
shipments). Errors cost money in both directions: a false approval pays money out wrongly, and a
false exception wastes a person's time.

**Goal:** given a PO, GRN and invoice as images or PDFs, decide APPROVE or EXCEPTION with reason
codes and a plain-English explanation. Only genuinely uncertain cases go to a human.

**Design rule: models read, rules decide.** Vision models do perception only, and a deterministic
rules engine makes every payment decision. An LLM never approves money.

**Why the project exists:** it is a public portfolio project for AI-engineer interviews. It is
meant to show vision and multimodal work, AWS (Bedrock, Textract) and rigorous evaluation. The
centrepiece is a three-way extraction benchmark: a vision-language model against Amazon Textract
against Bedrock Data Automation (BDA).

**Hard constraints**

- No client or employer data, ever. Only synthetic and public data.
- Nothing secret in the repo (`.env` is gitignored; `.env.example` is the template).
- Ask the owner before any paid AWS or API run, and before creating any AWS resource.
- Do not commit until the owner says so.

## 2. Pipeline

```
documents -> extract (VLM / Textract / BDA) -> confidence -> link PO<->GRN<->invoice
          -> align lines -> rules (tolerances) -> APPROVE / EXCEPTION / NEEDS_REVIEW
```

## 3. What exists

Python, managed with `uv`. Setup is in `README.md` (it needs `brew install pango` for WeasyPrint
and `export DYLD_FALLBACK_LIBRARY_PATH=/opt/homebrew/lib`). Test with `uv run pytest`.

### Core library: `src/threeway/`

| File | What it does |
|---|---|
| `schemas.py` | Pydantic models: PO, GRN, Invoice, line items, `MatchResult`, `GroundTruth`. Money is `Decimal`. |
| `synth/` | Synthetic data generator. Plants 11 labelled discrepancy types, renders documents from 3 HTML layouts (`templates/`) to PDF, PNG or JPG, and applies degradation (`clean`, `scanned`, `photo`). Deterministic per seed. CLI: `python -m threeway.synth`. |
| `extract/base.py` | The common extractor interface and `ExtractionResult`. |
| `extract/vlm.py` | Vision-language model on Bedrock through the Converse API, with a forced tool call. Holds the prompt (currently v2) and `CACHE_TAG`, a hash of the prompt. |
| `extract/textract.py` | Textract AnalyzeExpense adapter. Built, but cannot be run (see section 6). |
| `extract/bda.py` | BDA adapter (async flow) and the field map from BDA's flat names to our schemas. See section 5. |
| `extract/parse.py`, `confidence.py` | Tolerant number/date parsing; confidence built from arithmetic and format checks. |
| `normalize.py` | Vendor names, document numbers, amounts (`1.234,50`, `1,23,456.78`), dates, units of measure, and `canonical_ref` (strips labels: `REF PO-167074` becomes `PO167074`). |
| `link.py` | Finds which PO a document belongs to. Uses the PO reference when present; otherwise scores candidates on vendor, line overlap, amount and date. |
| `match.py` | Aligns lines across the three documents: SKU first, then a description/quantity/price score solved with Hungarian assignment. |
| `rules.py` | The deterministic decision engine. |
| `pipeline.py` | Ties the steps together and routes weak evidence to `NEEDS_REVIEW`. |
| `explain.py` | Plain-English explanation of a decision. Deterministic by default; an optional LLM note is accepted only if every number in it already appears in the rule facts, and it can never change the status or reason codes. |
| `agent.py` | File-to-decision entry point: `decide(extractor, invoice, pos, grns)` extracts every file, derives confidence, runs the pipeline, attaches the explanation. An unreadable invoice gives `NEEDS_REVIEW` (`EXTRACTION_FAILED`); an unreadable PO or GRN can never produce an approval. CLI: `python -m threeway.agent`. |
| `review.py` | Review queue: builds cases from triplets (every non-APPROVE decision), saves them as JSON, and records reviewer actions (APPROVE, REJECT, ESCALATE) in an append-only log. CLI: `python -m threeway.review build`. |
| `embed.py` | Optional Titan-embedding description similarity for `match.align_lines` (`EmbeddingSimilarity`, `--embeddings` in `agent.py`). Memoised and cached on disk. On a hard stress set (SKUs removed, equal quantities, reworded GRN) lexical misaligns 730/1,012 triplets and embedding 33/1,012, with 0/1,100 on the normal set (`eval/reports/alignment.md`, `python -m eval.alignment`). Lexical stays the default. An LLM tie-break was deliberately not built: an ambiguous pairing already routes to human review, and an LLM choosing which lines are compared would put a model inside the decision. |
| `handler.py`, `tracing.py` | AWS Lambda entry point (S3 keys in, decision stored in DynamoDB, history used for duplicate checks) and per-step JSON logging. |

**Rules detail**

- Blocking codes (force EXCEPTION): `PRICE_VARIANCE`, `QTY_OVERBILLED`, `OVER_RECEIPT`,
  `EXTRA_LINE`, `TAX_ERROR`, `TOTAL_MISMATCH`, `DUPLICATE_INVOICE`.
- Informational codes (still APPROVE): `SHORT_SHIPMENT`, `MISSING_LINE`.
- Tolerances live in `config/tolerances.yaml`: price +/-2%, no over-billing, no over-receipt, 0.05
  rounding gap on tax and totals.
- **Tax check:** uses per-line tax rates when the document prints them. Many invoices print only a
  header tax total, so with no line rates it compares the invoice's effective rate against the
  PO's. (This was a real bug, see section 4.)

**Pipeline routing:** an APPROVE becomes `NEEDS_REVIEW` when evidence is weak: a fallback link
scoring under 0.75, a similarity-based line match under 0.60, or document confidence under 0.80
(all in the YAML). An EXCEPTION is never downgraded by default.

**Design choices worth knowing**

- A PO reference that matches no known PO is not silently re-linked elsewhere; it goes to review.
  A one-digit misread (`PO-730095` for `PO-730099`) is deliberately not auto-linked either.
- The linker refuses when the best candidate scores low or is too close to the runner-up. A wrong
  link would check an invoice against someone else's PO, so refusing is safer than guessing.
- Duplicate detection compares normalised vendor and invoice number, and works even when no PO
  can be linked.
- The match threshold (0.40) was swept from 0.35 to 0.55 on a stress test with every SKU removed.

### Evaluation: `eval/`

| File | What it does |
|---|---|
| `metrics.py` | Header accuracy and DocILE-style line-item F1. |
| `decisions.py` | Runs the pipeline over N synthetic triplets with optional simulated OCR noise (`none`, `light`, `heavy`). Reports per-type recall, false approvals, straight-through rate, review rate. |
| `extraction.py` | The benchmark runner. Runs engines on rendered documents, scores them, then runs the pipeline on the extracted output. Disk cache in `data/cache/extraction`, keyed by file hash plus the engine's prompt hash (so a changed prompt never reuses stale results). Hard `--max-usd` cap. Failures are recorded and never cached. `--cache-only` re-scores without any AWS calls. Engines: `haiku`, `haiku45`, `sonnet`, `nova-pro`, `nova-lite`, `textract`, `bda`. |
| `reports/` | Generated reports (markdown and JSON). |

### Other

- `config/bda_blueprints/`: the three BDA blueprint JSON files, generated by
  `scripts/make_bda_blueprints.py` (22 / 21 / 15 fields for invoice / PO / GRN, all under BDA's
  30-field price tier).
- `scripts/download_docile.py`: download script for the real-document benchmark (DocILE). Licence
  checked on 1 Dec 2026 (see below): non-commercial research only, no redistribution, nothing about
  publishing results. Do not commit DocILE files, and do not use it for this public repo without
  asking the organisers.
- `data/eval30/`: 30 rendered triplets used by the benchmark (gitignored; regenerate with the
  command below).
- `tests/`: `test_synth`, `test_extract`, `test_docile_script`, `test_rules`, `test_match`,
  `test_normalize`, `test_link`, `test_pipeline`, `test_eval_decisions`, `test_eval_extraction`,
  `test_bda`, `test_bda_blueprints`, `test_explain_agent`, `test_review`, `test_embed`, `test_handler`, `test_infra`. 2,616 tests, all passing
  (with `DYLD_FALLBACK_LIBRARY_PATH` set); ruff is clean.
- `app/review_app.py`: the Streamlit review queue (`uv sync --extra app`, then
  `uv run streamlit run app/review_app.py`). Shows the decision, explanation, rule evidence and the
  three document images, with filters and action buttons. Build a queue first (free when
  extraction is cached):
  `uv run python -m threeway.review build --data data/eval30 --engine nova-lite`.
- `infra/`: the CDK app (`app.py`, `stack.py`) and `infra/README.md` (check, deploy, limits). Synthesise
  free with `ALERT_EMAIL=you@x.com CDK_DEFAULT_ACCOUNT=<id> uv run python infra/app.py` (needs
  `uv sync --extra infra`). `Dockerfile` builds the Lambda image. **Deployed on 3 Dec 2026**
  (stack `ThreewayMatch`, ap-southeast-2, no `ALERT_EMAIL` so no budget alarm). The image builds and
  pushes; one smoke-test run went S3 -> Step Functions -> Lambda -> DynamoDB -> review queue. The
  Bedrock call itself is refused (`Error 002: Access to Bedrock models is not allowed for this
  account`, same from CLI user and console admin role, so an account-level block), and the handler
  failed safe with NEEDS_REVIEW / EXTRACTION_FAILED. To finish: get Bedrock re-enabled, rerun the
  smoke test in `infra/README.md`, then `npx aws-cdk destroy` if not needed (~$0.10/month idle).

### Commands

```bash
uv run pytest
uv run python -m threeway.synth --n 30 --seed 42 --out data/eval30      # free, local
uv run python -m eval.decisions --n 1000 --seed 42 --noise light --out eval/reports/decisions_light.md

# paid: smoke test first (--limit 1) and keep the cap low
AWS_PROFILE=<profile> AWS_REGION=ap-southeast-2 uv run python -m eval.extraction \
  --data data/eval30 --engines haiku45,nova-pro,nova-lite --max-usd 3 \
  --out eval/reports/extraction_small_v2.md

# slow engines (BDA is ~30 s per document): run calls in parallel, ALWAYS use --workers
#   ... --engines bda --workers 8 --max-usd 4   (the cap can overshoot by up to 8 in-flight calls)

# free: re-score what is already cached (no AWS calls)
uv run python -m eval.extraction --data data/eval30 --engines nova-pro --max-usd 0 --cache-only

# BDA engine needs these environment variables
BDA_PROJECT_ARN=...  BDA_BUCKET=...  BDA_BLUEPRINT_INVOICE=...  BDA_BLUEPRINT_PO=...
BDA_BLUEPRINT_GRN=...  [BDA_PROFILE_ARN=...]
```

## 4. Results so far

### Decision eval (simulated noise), 1,000 synthetic triplets, 514 of them bad cases

| Simulated noise | False approvals | Straight-through | False exceptions | Review rate |
|---|---:|---:|---:|---:|
| none | 0 | 100% | 0% | 0% |
| light | 0 | 86.0% | 10.5% | 1.7% |
| heavy | 0 | 37.0% | 52.7% | 5.0% |

The `none` row is a regression check (perfect inputs should give perfect output).

### Extraction benchmark v1 (prompt v1, real models, 30 triplets, 16 of them bad cases)

Re-scored after the tax-rule fix. All three engines had **0 false approvals**.

| Engine | Header acc | Line F1 | Doc failures | Straight-through | Review rate | $/triplet |
|---|---:|---:|---:|---:|---:|---:|
| Claude Haiku 4.5 | 80.7% | 81.6% | 11.1% | 50.0% | 43.3% | $0.025 |
| Nova Pro | 84.9% | 85.9% | 4.4% | 21.4% | 56.7% | $0.013 |
| Nova Lite | 85.9% | 84.1% | 2.2% | 28.6% | 43.3% | $0.001 |

By level, all engines are strong on clean documents (about 90-94% header accuracy, 96-99% line
F1) and weak on photos (Haiku 4.5: 62% header accuracy, 30% of documents failed). Total spend for
this run was about $1.05.

**Caveats:** 30 triplets and 16 bad cases is far too small to quote. The data is synthetic from a
generator that keeps documents mutually consistent, and thresholds were tuned on that generator.
Treat the numbers as a baseline.

### Extraction benchmark v2 (prompt v2, same 30 triplets)

Prompt v2 explains PO-reference labels and day/month dates. Every engine improved and there were
still **0 false approvals**. Full table: `eval/reports/extraction_small_v2.md`. Cost about $1.20.

| Engine | Header acc | Line F1 | Doc failures | Straight-through | Review rate | $/triplet |
|---|---:|---:|---:|---:|---:|---:|
| Claude Haiku 4.5 | 86.2% | 84.9% | 7.8% | 50.0% | 36.7% | $0.025 |
| Nova Pro | 90.7% | 86.9% | 3.3% | 42.9% | 26.7% | $0.014 |
| Nova Lite | 89.8% | 85.6% | 3.3% | 50.0% | 20.0% | $0.001 |

Photos remain the weak spot (header 70-85%, line F1 about 69%, almost every photo triplet goes to
review) against 95-99% on clean documents. Prompt wording moved results more than model choice.

### BDA benchmark (same 30 triplets; `eval/reports/extraction_bda.md`)

| Engine | Header acc | Line F1 | Doc failures | Straight-through | Review rate | $/triplet | s/triplet |
|---|---:|---:|---:|---:|---:|---:|---:|
| BDA (one project per doc type) | 85.8% | 87.8% | 12.2% | 64.3% | 33.3% | $0.108 | 63 |

0 false approvals. By level: clean 98.9% header / 100% line F1 / 100% straight-through; scanned
81.9% / 83.3%; photo 76.5% / 80.0% (20% of photo documents failed). BDA is the most accurate on
clean documents and has the highest straight-through rate, but costs about 4x Haiku 4.5 and is slow
(about 60 s per triplet when run one at a time).

**The first BDA run was invalid and is a useful lesson.** With the three blueprints attached to
one project, BDA classified all 30 purchase orders as invoices (99% confidence) and our PO parser
rejected the output (62% header accuracy, 37% failures). The fix is one project per document type
(`threeway-invoice-only`, `threeway-po-only`, `threeway-grn-only`), so BDA has only one blueprint
to choose. The adapter now takes `BDA_PROJECT_ARN_PO`, `BDA_PROJECT_ARN_GRN` and
`BDA_PROJECT_ARN_INVOICE`. Total BDA spend so far is about $6.84 (the invalid run was $3.60).

### Bigger run: 150 triplets (80 bad cases), 4 engines (`eval/reports/extraction_150.md`)

Data: `python -m threeway.synth --n 150 --seed 42 --out data/eval150` (the first 30 triplets are
byte-identical to `data/eval30`, so their cached results were reused). All numbers include the
duplicate-detection fix below. **0 false approvals for every engine.**

| Engine | Header acc | Line F1 | Doc failures | Straight-through | Review | False exc. | Exc. precision | $/triplet |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| BDA (per-type projects) | 89.2% | 91.5% | 8.4% | 72.9% | 22.0% | 2.9% | 97.0% | $0.110 |
| Nova Lite | 89.4% | 83.1% | 2.4% | 40.0% | 21.3% | 32.9% | 74.4% | $0.001 |
| Nova Pro | 89.1% | 79.9% | 3.8% | 38.6% | 32.0% | 30.0% | 72.0% | $0.014 |
| Haiku 4.5 | 84.7% | 81.1% | 9.8% | 50.0% | 39.3% | 15.7% | 80.4% | $0.024 |

Two engines were added afterwards (`nova2-lite`, `sonnet46` in `eval/extraction.py`; prices: Sonnet
4.6 $3.30/$16.50 per M tokens via the au. profile, confirmed against the AWS price list; the Nova 2
Lite price of $0.30/$2.50 is from memory and is NOT in the price list, verify before quoting):

| Engine | Triplets | Header acc | Line F1 | Doc failures | Straight-through | False exc. | $/triplet | False approvals |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Sonnet 4.6 | 50 | 99.9% | 99.0% | 0.0% | 87.0% | 13.0% | $0.073 | 0/27 |
| Nova 2 Lite | 150 | 88.8% | 77.2% | 2.2% | 17.1% | 8.6% | $0.006 | 0/80 |

On the same 50 triplets (`eval/reports/extraction_50_compare.md`) Sonnet 4.6 beats every other engine;
on photos it scores 100% header / 97.4% line F1 with no failures. Sonnet was run on 50 triplets only
(cost $3.66); extend it with `--engines sonnet46 --workers 3` if wanted (about $7 more for the other
100). Nova 2 Lite cost $0.94. Claude Sonnet 5.5, GPT-5.6, Claude Sonnet 4.5 and Kimi were tried and
are not usable here (access denied, not found, or no image support).

Spend for this run: about $17 (BDA $13.68, vision models about $3). The earlier BDA runs on the 30
triplets cost about $6.84 more. Details of failures are in `eval/reports/failure_analysis.md` and
summarised in the README.

**The benchmark found a real bug.** Nova Lite read a vendor as "Sunrise Traders No. 7, 3rd Cross,
..." (address merged into the name). `find_duplicate` required exactly equal vendor names, so a
duplicated invoice was APPROVED (the first false approval in the project). Fixed in
`rules.find_duplicate`: vendor matching is tolerant (one name containing the other's words), and
the same number, total and date counts as a duplicate whatever the vendor reads as. Three tests
added. The 1,000-case oracle and noise evals still show 0 false approvals.

**Two infrastructure bugs found by running in parallel:** pdfium (PDF rasteriser) is not
thread-safe and segfaulted (exit 139, no output); it now has a lock in `extract/base.py`. Bedrock
rate-limits many parallel Nova calls ("reached max retries: 2"), so the client now uses 10 adaptive
retries. A run that exits 139 or prints nothing is a crash, not a result.

### Cross-engine agreement (`eval/reports/cross_check.md`, measured on the 150 triplets)

Two engines read every document; disagreement lowers confidence (any difference in line
quantities, prices or the total caps it at zero). Wired into `agent.decide(..., second=engine)`
and `eval.extraction --cross-check ENGINE [--downgrade]` (free, reads the cache). Result: still 0
false approvals. For the vision models the downgrade variant roughly halves false exceptions (Nova
Pro 30.0% to 12.9%, Haiku 15.7% to 7.1%) and lifts exception precision to 83-88%, but costs 10-15
points of straight-through rate and double the extraction cost. For BDA a second engine only lowers
straight-through (72.9% to 43-49%).

### What went wrong along the way (worth knowing)

1. **Tax rule bug.** The first benchmark showed 0% straight-through for every engine. The
   rendered documents print only a header tax total, so extractors correctly returned no line tax
   rate, and my rule recomputed tax from line rates (getting zero) and flagged every clean
   invoice. The oracle tests missed it because the ground truth had line rates. Fixed; there are
   330 tests with line rates stripped.
2. **Prompt problems, not model problems.** Nova returned no PO reference on 26 of 30 invoices
   because the three layouts label it `PO Ref`, `Your order` and `REF`, and the prompt never
   explained the field. Numeric dates (`01/04/2026`, day first) were read month first. Some
   models returned `REF PO-167074` instead of `PO-167074`. Prompt v2 and `canonical_ref` address
   these. The day-first rule suits our documents; real USD invoices may print month first.
3. **OCR noise hid an over-billing.** In the noise runs a misread GRN quantity masked a planted
   over-billing and produced a false approval. The `OVER_RECEIPT` rule (received more than
   ordered) closed it.
4. **A generator labelling bug:** rounding on tiny prices erased some planted price variances
   while the label still said EXCEPTION. The label is now computed from the price written.
5. **Downgrade experiment.** Routing EXCEPTION to NEEDS_REVIEW on low confidence did not improve
   straight-through (it relabelled cases a human sees anyway). It is behind
   `downgrade_low_conf_exceptions` and off by default. The real fix is a second extractor to
   cross-check the first.

**Known limitation:** line similarity is lexical (`rapidfuzz`). Two lines with equal quantity and
fully reworded descriptions on a price-less GRN cannot be told apart. The similarity function is
injectable, so embeddings can replace it.

## 5. Bedrock Data Automation (BDA)

**What it is.** A managed AWS service that turns a document into structured fields. You define the
fields in a **blueprint** (a JSON schema with an instruction per field), attach blueprints to a
**project**, send a file, and get JSON back with a confidence per field. It is Baseline B in the
benchmark. Price: about $0.04 per page for custom output with 30 fields or fewer (list price,
unverified).

**What we built**

- Three blueprints (`threeway-invoice`, `threeway-po`, `threeway-grn`) created in AWS from the
  JSON files in `config/bda_blueprints/`. Fields are flat (`vendor_name`, not `vendor.name`); the
  adapter maps them back to our schemas.
- Three single-blueprint `ASYNC` projects (`threeway-invoice-only`, `threeway-po-only`, `threeway-grn-only`) used by the benchmark. The original `3-way-invoicing` project has all three blueprints attached and misclassifies POs as invoices, so do not use it.
- A private S3 bucket (`threeway-bda-<account-id>-apse2`, public access blocked, objects expire
  after 7 days) for BDA input and output.
- The adapter, `extract/bda.py`, with 18 offline tests using fake clients.

**How a document flows:** upload the file to S3, call `InvokeDataAutomationAsync` against the
project, poll `GetDataAutomationStatus` until `Success`, read the job metadata from S3, follow it
to the custom-output JSON, and parse it into a PO, GRN or Invoice.

**API rules learned the hard way (AWS rejected each with a clear error)**

- The synchronous API rejects inline blueprints for documents.
- A SYNC project does not support document blueprints at all.
- So async (S3 in, S3 out, poll) is the only route to custom fields on documents.

**Verified on 1 Dec 2026** with a real invoice (`T0042-00000`, $0.04, about 26 s): the parsed
output matched ground truth and returned 14 field confidences. All three assumptions held:

- the job-metadata layout (`output_metadata[].segment_metadata[]` with `custom_output_status` and
  `custom_output_path`);
- the custom-output JSON fields (`inference_result`, `explainability_info`);
- the profile ARN pattern (`...:data-automation-profile/apac.data-automation-v1`; override with
  `BDA_PROFILE_ARN`).

With three blueprints in one project, BDA must choose which fits each file. A wrong pick would
show up as a field mismatch, and is worth measuring.

## 6. AWS state and blockers

Region `ap-southeast-2` (Sydney), using a lab profile in the owner's own AWS Organization.

| Item | State |
|---|---|
| Nova Pro, Nova Lite, Claude Haiku 4.5 | Work. Used in the benchmark. |
| Claude Haiku 5.5 | The Marketplace agreement was created and shows `AVAILABLE`, but calls still fail with `not available for this account`. Retry later; it may be propagation. |
| Textract | **Blocked.** A service control policy in the owner's AWS Organization explicitly denies `textract:AnalyzeExpense`, and the owner cannot edit it. |
| BDA | Set up (section 5); no successful real call yet. |

Do not try to get around the policy (other regions, other profiles or roles). The owner has other
AWS profiles that are off-limits to this project. The account also has an Anthropic use-case form
that appears to name the owner's employer; the owner should confirm that is acceptable.

**Model IDs:** `au.anthropic.claude-haiku-4-5-20251001-v1:0`, `amazon.nova-pro-v1:0`,
`amazon.nova-lite-v1:0`, and (not yet working) `au.anthropic.claude-haiku-5-5`. Engines and prices
are registered in `ENGINES` in `eval/extraction.py`.

**Prices, Sydney, per 1M tokens (AWS Price List API, 23 Nov 2026; re-check before quoting):**

| Model | Input | Output |
|---|---:|---:|
| Claude Haiku 5.5 (global profile) | $0.10 | $0.50 |
| Claude Haiku 4.5 (`au.` profile) | $1.10 | $5.50 |
| Claude Sonnet 5.5 (global profile) | $2.00 | $10.00 |
| Nova Lite | $0.063 | $0.252 |
| Nova Pro | $0.84 | $3.36 |

Textract AnalyzeExpense is $0.01 per page. BDA is about $0.04 per page, so about $0.12 per triplet
on its own, over the $0.10 target.

## 7. What to do next

In order:

Done since the last update: benchmark v2 reviewed, BDA verified on a real invoice and run on the
30 triplets, `explain.py`, `agent.py`, the review queue and the README.

1. **Textract replacement** (optional). The owner ruled out Tesseract for now. The alternative is
   a standalone AWS account without the policy. Until then the README says Textract is blocked.
2. **Retry Haiku 5.5** (one call); if it works, run it on the same 30 triplets (about $0.80).
3. **Real documents or a larger/harder synthetic run.** 150 synthetic triplets is done; the next
   step is DocILE real documents (below) rather than more of the same generator.
4. **Cross-engine agreement:** built and measured on the 150 triplets (see section 4).
5. **Review queue:** done, including `python -m threeway.review export` (reviewer actions become eval
   cases and an agreement report) and `--audit 0.1` (a deterministic sample of APPROVEs is queued so
   a reviewer can find a wrongly approved invoice). Do not use SageMaker A2I (closed to new customers).
6. **Line matching:** embeddings done (above). Possible: use them by default if the cost is acceptable.
7. **Real documents:** none used so far. DocILE's dataset terms (from the access-request form's
   legal notice; the repo's MIT licence covers only the code): "The dataset can only be used for
   non-commercial research purposes", "You must not provide or otherwise allow access to the
   content to any third party", "All rights not expressly granted to you are reserved". Publishing
   evaluation results is not addressed, and a public portfolio is not an expressly granted use.
   Access needs the request form (email, affiliation, purpose) and a token. Ask
   docile-2023-organizers@googlegroups.com before publishing anything derived from it, or find an
   openly licensed invoice dataset instead.
8. **Phase 4:** CDK stack deployed once, working up to the Bedrock call (blocked at account level);
    Langfuse exporter not wired; README done; a 2-minute demo recording is still to do.

**Original targets** (from `HANDOVER_original.md`, recalibrate after a real run): header accuracy
>=95% clean and >=88% degraded; line-item F1 >=90% clean; exception recall >=95% per type; zero
false approvals; cost under $0.10 and latency under 30 s per triplet.

## 8. Housekeeping

- **Git:** the git root is currently `ath_projects`, not this project folder, and there are no
  commits. Run `git init` inside this folder. The owner will host it on GitHub; suggested name
  `threeway-match` (it matches the package and the README title). Do not commit until the owner
  says so.
- **Before publishing:** keep `HANDOVER_original.md` out of the repo (add it to `.gitignore` or
  delete it). `data/` and `.env` are already gitignored. Check that no AWS account IDs or ARNs
  have crept into committed files.
- **`README.md`** has the results tables and an ASCII architecture diagram. Replace the diagram
  with an image if you want a polished look.
