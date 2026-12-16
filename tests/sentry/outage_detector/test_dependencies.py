import pytest

from sentry.outage_detector.dependencies import all_dependencies, match_dependency


@pytest.mark.parametrize(
    "host,dependency",
    [
        ("api.stripe.com", "stripe"),
        ("abc123.r2.cloudflarestorage.com", "cloudflare-r2"),
        ("abc123.eu.r2.cloudflarestorage.com", "cloudflare-r2"),
        ("files.stripe.com", None),
        ("api.openai.com", "openai"),
        ("tenant.eu.auth0.com", "auth0"),
        ("hooks.slack.com", "slack"),
        ("api.slack.com", "slack"),
        ("slack.com", "slack"),
        ("app.slack.com", "slack"),
        ("abc-checkout-live.adyenpayments.com", "adyen"),
        ("checkout-test.adyen.com", None),
        ("myslack.com", None),
        ("generativelanguage.googleapis.com", "gemini"),
        ("fcm.googleapis.com", "fcm"),
        ("dynamodb.us-east-1.amazonaws.com", "aws/dynamodb/us-east-1"),
        ("123456789012.ddb.us-east-1.amazonaws.com", "aws/dynamodb/us-east-1"),
        ("bedrock-runtime.eu-west-1.amazonaws.com", "aws/bedrock/eu-west-1"),
        ("bucket.s3.us-west-2.amazonaws.com", "aws/s3/us-west-2"),
        ("my.bucket.s3.us-west-2.amazonaws.com", "aws/s3/us-west-2"),
        ("abc123.execute-api.ap-south-1.amazonaws.com", None),
        ("lambda.us-east-1.amazonaws.com", "aws/lambda/us-east-1"),
        ("logs.eu-west-1.amazonaws.com", "aws/cloudwatch-logs/eu-west-1"),
        ("events.us-west-2.amazonaws.com", "aws/eventbridge/us-west-2"),
        ("states.ap-south-1.amazonaws.com", "aws/step-functions/ap-south-1"),
        ("firehose.us-east-2.amazonaws.com", "aws/firehose/us-east-2"),
        ("dynamodb.us-gov-west-1.amazonaws.com", "aws/dynamodb/us-gov-west-1"),
        ("bucket.s3.amazonaws.com", "aws/s3/other"),
        ("s3.amazonaws.com", "aws/s3/other"),
        ("sqs.xx-madeup-9.amazonaws.com", "aws/sqs/other"),
        # Bucket names that look like a service are still S3.
        ("email.s3.amazonaws.com", "aws/s3/other"),
        ("my.sqs.s3.amazonaws.com", "aws/s3/other"),
        ("ec2.us-east-1.amazonaws.com", None),
        ("made-up.us-east-1.amazonaws.com", None),
        ("amazonaws.com", None),
        ("us-central1-aiplatform.googleapis.com", "gcp/vertex-ai/us-central1"),
        ("made-up1-aiplatform.googleapis.com", "gcp/vertex-ai/other"),
        ("storage.googleapis.com", "gcp/storage/other"),
        ("maps.googleapis.com", "google-maps"),
        ("oauth2.googleapis.com", "google-oauth"),
        ("sheets.googleapis.com", "google-sheets"),
        ("www.googleapis.com", None),
        ("eastus.api.cognitive.microsoft.com", "azure/cognitive/eastus"),
        ("westeurope.tts.speech.microsoft.com", "azure/speech/westeurope"),
        ("nowhere.api.cognitive.microsoft.com", "azure/cognitive/other"),
        ("my-resource.openai.azure.com", "azure-openai"),
        ("account.blob.core.windows.net", "azure-blob"),
        ("namespace.servicebus.windows.net", "azure-service-bus"),
        ("account.documents.azure.com", "azure-cosmos-db"),
        ("account.queue.core.windows.net", None),
        ("graph.microsoft.com", "microsoft-graph"),
        ("appleid.apple.com", "sign-in-with-apple"),
        ("shop.myshopify.com", "shopify"),
        ("x.myshopify.com.evil.com", None),
        ("production.plaid.com", "plaid"),
        ("sandbox.plaid.com", None),
        ("api.hubapi.com", "hubspot"),
        ("org.my.salesforce.com", "salesforce"),
        ("api.segment.io", "segment"),
        ("api.x.ai", "xai"),
        ("api.elevenlabs.io", "elevenlabs"),
        ("api.eu.residency.elevenlabs.io", "elevenlabs"),
        ("api.replicate.com", "replicate"),
        ("api.fireworks.ai", "fireworks"),
        ("api.pinecone.io", "pinecone"),
        ("my-index-abc123.svc.aped-4627-b74a.pinecone.io", "pinecone"),
        ("project.supabase.co", "supabase"),
        ("api.onesignal.com", "onesignal"),
        ("onesignal.com", "onesignal"),
        ("exp.host", "expo-push"),
        ("login.microsoftonline.com", None),
        ("example.com", None),
        ("localhost", None),
    ],
)
def test_match_dependency(host: str, dependency: str | None) -> None:
    assert match_dependency(host) == dependency


def test_every_name_is_listed_and_every_match_is_a_name() -> None:
    names = all_dependencies()
    assert {"stripe", "aws/s3/us-east-1", "aws/s3/other", "gcp/storage/other"} <= names
    for host in ["api.stripe.com", "bucket.s3.us-west-2.amazonaws.com", "storage.googleapis.com"]:
        assert match_dependency(host) in names
