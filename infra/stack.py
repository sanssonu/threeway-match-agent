"""Serverless stack: S3 -> Step Functions -> Lambda (Bedrock) -> DynamoDB, review SQS, budget.

    start execution {"case_id", "invoice", "pos", "grns"}
      -> Lambda `decide` reads the documents and decides (rules engine)
      -> APPROVE: done.  EXCEPTION / NEEDS_REVIEW: message to the review queue.

Nothing here can approve payment: the stack only stores and routes the rules engine's decision.
"""

from pathlib import Path

from aws_cdk import CfnOutput, Duration, RemovalPolicy, Stack
from aws_cdk import aws_budgets as budgets
from aws_cdk import aws_dynamodb as dynamodb
from aws_cdk import aws_iam as iam
from aws_cdk import aws_lambda as _lambda
from aws_cdk import aws_s3 as s3
from aws_cdk import aws_sqs as sqs
from aws_cdk import aws_stepfunctions as sfn
from aws_cdk import aws_stepfunctions_tasks as tasks
from constructs import Construct

ROOT = Path(__file__).resolve().parents[1]


class ThreewayStack(Stack):
    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        model_id: str,
        alert_email: str | None = None,
        budget_usd: float = 25,
        **kwargs,
    ):
        super().__init__(scope, construct_id, **kwargs)

        bucket = s3.Bucket(
            self,
            "Documents",
            block_public_access=s3.BlockPublicAccess.BLOCK_ALL,
            encryption=s3.BucketEncryption.S3_MANAGED,
            enforce_ssl=True,
            removal_policy=RemovalPolicy.RETAIN,
            lifecycle_rules=[s3.LifecycleRule(expiration=Duration.days(30))],
        )

        table = dynamodb.Table(
            self,
            "Decisions",
            partition_key=dynamodb.Attribute(name="case_id", type=dynamodb.AttributeType.STRING),
            billing_mode=dynamodb.BillingMode.PAY_PER_REQUEST,
            point_in_time_recovery_specification=dynamodb.PointInTimeRecoverySpecification(
                point_in_time_recovery_enabled=True
            ),
            removal_policy=RemovalPolicy.RETAIN,
        )
        # one partition of all invoices, newest first: the duplicate check reads recent history
        table.add_global_secondary_index(
            index_name="by_kind",
            partition_key=dynamodb.Attribute(name="kind", type=dynamodb.AttributeType.STRING),
            sort_key=dynamodb.Attribute(name="created_at", type=dynamodb.AttributeType.STRING),
        )

        review_dlq = sqs.Queue(self, "ReviewDlq", retention_period=Duration.days(14))
        review_queue = sqs.Queue(
            self,
            "ReviewQueue",
            visibility_timeout=Duration.minutes(5),
            dead_letter_queue=sqs.DeadLetterQueue(max_receive_count=5, queue=review_dlq),
        )

        fn = _lambda.DockerImageFunction(
            self,
            "Decide",
            code=_lambda.DockerImageCode.from_image_asset(str(ROOT), file="Dockerfile"),
            architecture=_lambda.Architecture.X86_64,
            memory_size=1024,
            timeout=Duration.minutes(5),
            tracing=_lambda.Tracing.ACTIVE,
            environment={
                "DOCUMENT_BUCKET": bucket.bucket_name,
                "DECISIONS_TABLE": table.table_name,
                "MODEL_ID": model_id,
            },
        )
        bucket.grant_read(fn)
        table.grant_read_write_data(fn)
        fn.add_to_role_policy(  # least privilege: invoke models only, no other Bedrock actions
            iam.PolicyStatement(
                actions=["bedrock:InvokeModel"],
                resources=[
                    "arn:aws:bedrock:*::foundation-model/*",
                    f"arn:aws:bedrock:*:{self.account}:inference-profile/*",
                ],
            )
        )

        decide = tasks.LambdaInvoke(
            self,
            "Decide invoice",
            lambda_function=fn,
            payload_response_only=True,
            result_path="$.decision",
            retry_on_service_exceptions=True,
        )
        to_review = tasks.SqsSendMessage(
            self,
            "Queue for human review",
            queue=review_queue,
            message_body=sfn.TaskInput.from_json_path_at("$.decision"),
        ).next(sfn.Succeed(self, "Queued for review"))
        definition = decide.next(
            sfn.Choice(self, "Approved?")
            .when(
                sfn.Condition.string_equals("$.decision.status", "APPROVE"),
                sfn.Succeed(self, "Approved"),
            )
            .otherwise(to_review)
        )
        machine = sfn.StateMachine(
            self,
            "Workflow",
            definition_body=sfn.DefinitionBody.from_chainable(definition),
            timeout=Duration.minutes(10),
            tracing_enabled=True,
        )

        if alert_email:  # a spend alarm is the cheapest safety net; set it before using Bedrock
            budgets.CfnBudget(
                self,
                "MonthlyBudget",
                budget=budgets.CfnBudget.BudgetDataProperty(
                    budget_type="COST",
                    time_unit="MONTHLY",
                    budget_limit=budgets.CfnBudget.SpendProperty(amount=budget_usd, unit="USD"),
                ),
                notifications_with_subscribers=[
                    budgets.CfnBudget.NotificationWithSubscribersProperty(
                        notification=budgets.CfnBudget.NotificationProperty(
                            notification_type=kind,
                            comparison_operator="GREATER_THAN",
                            threshold=threshold,
                            threshold_type="PERCENTAGE",
                        ),
                        subscribers=[
                            budgets.CfnBudget.SubscriberProperty(
                                subscription_type="EMAIL", address=alert_email
                            )
                        ],
                    )
                    for kind, threshold in (("ACTUAL", 50), ("ACTUAL", 80), ("FORECASTED", 100))
                ],
            )

        CfnOutput(self, "DocumentBucket", value=bucket.bucket_name)
        CfnOutput(self, "StateMachineArn", value=machine.state_machine_arn)
        CfnOutput(self, "ReviewQueueUrl", value=review_queue.queue_url)
        CfnOutput(self, "DecisionsTable", value=table.table_name)
