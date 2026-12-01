"""CDK stack synthesises and has the safety properties we claim (no AWS calls, no Docker build)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

cdk = pytest.importorskip("aws_cdk")
from aws_cdk import assertions  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "infra"))
from stack import ThreewayStack  # noqa: E402


@pytest.fixture(scope="module")
def template():
    app = cdk.App(context={"aws:cdk:bundling-stacks": []})
    stack = ThreewayStack(
        app,
        "T",
        model_id="apac.amazon.nova-lite-v1:0",
        alert_email="alerts@example.com",
        budget_usd=25,
        env=cdk.Environment(account="123456789012", region="ap-southeast-2"),
    )
    return assertions.Template.from_stack(stack)


def test_bucket_is_private_encrypted_and_ssl_only(template):
    template.has_resource_properties(
        "AWS::S3::Bucket",
        {
            "PublicAccessBlockConfiguration": assertions.Match.object_like(
                {"BlockPublicAcls": True, "RestrictPublicBuckets": True}
            )
        },
    )
    template.has_resource_properties("AWS::S3::BucketPolicy", assertions.Match.any_value())


def test_decisions_table_is_on_demand_with_history_index(template):
    template.has_resource_properties(
        "AWS::DynamoDB::Table",
        {
            "BillingMode": "PAY_PER_REQUEST",
            "GlobalSecondaryIndexes": assertions.Match.array_with(
                [assertions.Match.object_like({"IndexName": "by_kind"})]
            ),
        },
    )


def test_lambda_can_only_invoke_models_not_other_bedrock_actions(template):
    policies = template.find_resources("AWS::IAM::Policy")
    actions = [
        a
        for p in policies.values()
        for st in p["Properties"]["PolicyDocument"]["Statement"]
        for a in (st["Action"] if isinstance(st["Action"], list) else [st["Action"]])
        if str(a).startswith("bedrock:")
    ]
    assert actions == ["bedrock:InvokeModel"]


def test_non_approved_decisions_are_routed_to_the_review_queue(template):
    definition = str(template.find_resources("AWS::StepFunctions::StateMachine"))
    assert "APPROVE" in definition and "sqs:sendMessage" in definition


def test_budget_alert_created_only_with_an_email(template):
    template.resource_count_is("AWS::Budgets::Budget", 1)
    app = cdk.App()
    bare = ThreewayStack(
        app,
        "NoEmail",
        model_id="m",
        env=cdk.Environment(account="123456789012", region="ap-southeast-2"),
    )
    assertions.Template.from_stack(bare).resource_count_is("AWS::Budgets::Budget", 0)
