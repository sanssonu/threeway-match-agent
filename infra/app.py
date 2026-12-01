#!/usr/bin/env python3
"""CDK app. Synthesize (free, no AWS calls):  uv run python infra/app.py   -> cdk.out/
Deploy (creates billable resources, ask first):  see infra/README.md"""

import os

import aws_cdk as cdk
from stack import ThreewayStack

app = cdk.App(outdir=os.environ.get("CDK_OUTDIR", "cdk.out"))
ThreewayStack(
    app,
    "ThreewayMatch",
    model_id=app.node.try_get_context("model_id")
    or os.environ.get("MODEL_ID", "apac.amazon.nova-lite-v1:0"),
    alert_email=app.node.try_get_context("alert_email") or os.environ.get("ALERT_EMAIL"),
    budget_usd=float(app.node.try_get_context("budget_usd") or os.environ.get("BUDGET_USD", 25)),
    env=cdk.Environment(
        account=os.environ.get("CDK_DEFAULT_ACCOUNT"),
        region=os.environ.get("CDK_DEFAULT_REGION", "ap-southeast-2"),
    ),
)
app.synth()
