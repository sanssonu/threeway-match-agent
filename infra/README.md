# AWS deployment (CDK, Python)

What it builds (all pay-per-use, so an idle stack costs about $0):

```
 documents in S3 ──► Step Functions ──► Lambda `decide` (container, Bedrock vision model)
                                          │  same agent.decide() as the CLI: models read, rules decide
                                          ▼
                                   DynamoDB `Decisions`  (also the invoice history for duplicate checks)
        APPROVE ──► done          EXCEPTION / NEEDS_REVIEW ──► SQS review queue (+ dead-letter queue)
```

Also: a monthly AWS Budget with email alerts (50% and 80% actual, 100% forecast), X-Ray tracing on the
Lambda and the state machine, structured per-step logs (`threeway/tracing.py`) in CloudWatch, and a
least-privilege role (the Lambda may only `bedrock:InvokeModel`, read the bucket, and use its table).

## Check it without deploying (free)

```bash
uv sync --extra dev --extra infra
export JSII_SILENCE_WARNING_UNTESTED_NODE_VERSION=1
ALERT_EMAIL=you@example.com CDK_DEFAULT_ACCOUNT=<account-id> uv run python infra/app.py
uv run pytest tests/test_infra.py tests/test_handler.py
```

## Deploy (creates billable resources: get the owner's approval first)

Needs Docker running, Node, and AWS credentials. The Bedrock model in `MODEL_ID` must be enabled.

```bash
export AWS_PROFILE=<profile> AWS_REGION=ap-southeast-2 ALERT_EMAIL=you@example.com BUDGET_USD=25
npx aws-cdk bootstrap                       # once per account and region
npx aws-cdk deploy --app "uv run python infra/app.py"
```

Run one case (keys are inside the `DocumentBucket` output):

```bash
aws s3 cp inv.pdf s3://<bucket>/incoming/inv.pdf   # and the PO / GRN under erp/
aws stepfunctions start-execution --state-machine-arn <StateMachineArn> \
  --input '{"case_id":"INV-1","invoice":"incoming/inv.pdf","pos":["erp/po.pdf"],"grns":["erp/grn.pdf"]}'
```

Tear down: `npx aws-cdk destroy` (the bucket and table are retained on purpose; delete them by hand).

## Known limits
- Duplicate detection reads the 1,000 most recent invoices from one index partition. That is fine up
  to a few thousand invoices; beyond that, partition the history by vendor and by a hash of
  invoice number + total + date.
- The candidate POs and GRNs are passed in the event. A real deployment would fetch them from the
  ERP by vendor.
- Tracing is structured logs plus X-Ray. A Langfuse exporter can be attached with
  `tracing.add_exporter`, but none is wired (it needs an account and keys).
- Deployed once (3 Dec 2026, ap-southeast-2): the container image builds and pushes, and a Step
  Functions run reached Lambda, DynamoDB and the review queue. The live Bedrock call has not
  succeeded, because the lab account's Bedrock access was switched off (`Error 002: Access to
  Bedrock models is not allowed for this account`). With no readable documents the handler failed
  safe: NEEDS_REVIEW with EXTRACTION_FAILED, never an approval. The stack was deployed without
  `ALERT_EMAIL`, so it has no budget alarm.
