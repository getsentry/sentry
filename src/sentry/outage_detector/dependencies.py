import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Protocol


class DependencyList(Protocol):
    def match(self, host: str) -> str | None:
        """The dependency a lowercase host belongs to, or None if it isn't on this list."""
        ...

    def names(self) -> frozenset[str]:
        """Every dependency this list can match."""
        ...


class CuratedList:
    """Vendors we name. A listed domain also matches its subdomains."""

    def __init__(self, dependencies: Mapping[str, Iterable[str]]) -> None:
        self._domains = {
            domain: dependency for dependency, domains in dependencies.items() for domain in domains
        }
        self._names = frozenset(dependencies)

    def names(self) -> frozenset[str]:
        return self._names

    def match(self, host: str) -> str | None:
        domain = host
        while True:
            dependency = self._domains.get(domain)
            if dependency is not None:
                return dependency
            dot = domain.find(".")
            if dot == -1:
                return None
            domain = domain[dot + 1 :]


@dataclass(frozen=True)
class RegionPattern:
    """
    Cloud hosts named `{cloud}/{service}/{region}`. Only listed services match, and regions we
    don't know, or hosts without one, go to `other`, so senders can't create new keys.
    """

    cloud: str
    suffixes: tuple[str, ...]
    # Needs a `service` group and can have a `region` group.
    pattern: re.Pattern[str]
    services: Mapping[str, str]
    regions: frozenset[str] = frozenset()

    def match(self, host: str) -> str | None:
        if not host.endswith(self.suffixes):
            return None
        m = self.pattern.fullmatch(host)
        if m is None:
            return None
        service = self.services.get(m["service"])
        if service is None:
            return None
        region = m.groupdict().get("region")
        return f"{self.cloud}/{service}/{region if region in self.regions else 'other'}"

    def names(self) -> frozenset[str]:
        regions = {"other"} | (self.regions if "region" in self.pattern.groupindex else set())
        return frozenset(
            f"{self.cloud}/{service}/{region}"
            for service in set(self.services.values())
            for region in regions
        )


CURATED = CuratedList(
    {
        # Payments
        "stripe": ["api.stripe.com"],
        "paypal": ["api.paypal.com", "api-m.paypal.com"],
        "braintree": ["api.braintreegateway.com"],
        # Live endpoints only. `adyen.com` hosts are test environments and the website.
        "adyen": ["adyenpayments.com"],
        "square": ["connect.squareup.com"],
        "checkout-com": ["api.checkout.com"],
        "plaid": ["production.plaid.com"],
        # LLMs
        "openai": ["api.openai.com"],
        "anthropic": ["api.anthropic.com"],
        "gemini": ["generativelanguage.googleapis.com"],
        "mistral": ["api.mistral.ai"],
        "cohere": ["api.cohere.ai", "api.cohere.com"],
        "groq": ["api.groq.com"],
        "openrouter": ["openrouter.ai"],
        "together": ["api.together.xyz", "api.together.ai"],
        "perplexity": ["api.perplexity.ai"],
        "deepseek": ["api.deepseek.com"],
        "xai": ["api.x.ai"],
        "elevenlabs": ["api.elevenlabs.io", "api.us.elevenlabs.io", "residency.elevenlabs.io"],
        "replicate": ["api.replicate.com"],
        "fireworks": ["api.fireworks.ai"],
        # Auth
        "auth0": ["auth0.com"],
        "okta": ["okta.com"],
        "clerk": ["api.clerk.com", "api.clerk.dev"],
        "workos": ["api.workos.com"],
        "firebase-auth": ["identitytoolkit.googleapis.com", "securetoken.googleapis.com"],
        "google-oauth": ["oauth2.googleapis.com"],
        "sign-in-with-apple": ["appleid.apple.com"],
        # Messaging
        "twilio": ["api.twilio.com"],
        "sendgrid": ["api.sendgrid.com"],
        "mailgun": ["api.mailgun.net", "api.eu.mailgun.net"],
        "postmark": ["api.postmarkapp.com"],
        "resend": ["api.resend.com"],
        # The Web API is `slack.com/api/*`, and we can't match on path.
        "slack": ["slack.com"],
        "discord": ["discord.com"],
        "fcm": ["fcm.googleapis.com"],
        "apns": ["api.push.apple.com"],
        # Older clients call `onesignal.com/api/v1`.
        "onesignal": ["onesignal.com"],
        "expo-push": ["exp.host"],
        # Developer services
        "github": ["api.github.com"],
        # Web, git over HTTPS, OAuth and raw content fail apart from the API. A host matches its
        # longest listed domain, so `api.github.com` stays `github`.
        "github-web": ["github.com", "githubusercontent.com"],
        "cloudflare": ["api.cloudflare.com"],
        "cloudflare-r2": ["r2.cloudflarestorage.com"],
        "algolia": ["algolia.net"],
        "supabase": ["supabase.co"],
        # Index hosts are `<index>.svc.<environment>.pinecone.io`.
        "pinecone": ["pinecone.io"],
        "segment": ["api.segment.io"],
        "google-maps": ["maps.googleapis.com"],
        # Business apps
        "microsoft-graph": ["graph.microsoft.com"],
        "google-sheets": ["sheets.googleapis.com"],
        "shopify": ["myshopify.com"],
        "hubspot": ["api.hubapi.com"],
        "salesforce": ["my.salesforce.com"],
        # Azure. These hosts have no region, so they don't get `cloud/service/region` names.
        "azure-openai": ["openai.azure.com"],
        "azure-blob": ["blob.core.windows.net"],
        "azure-service-bus": ["servicebus.windows.net"],
        "azure-cosmos-db": ["documents.azure.com"],
    }
)

AWS_REGIONS = frozenset(
    ["us-east-1", "us-east-2", "us-west-1", "us-west-2", "us-gov-east-1", "us-gov-west-1"]
    + ["af-south-1", "ap-east-1", "ap-east-2", "ap-south-1", "ap-south-2", "ap-northeast-1"]
    + ["ap-northeast-2", "ap-northeast-3", "ap-southeast-1", "ap-southeast-2", "ap-southeast-3"]
    + ["ap-southeast-4", "ap-southeast-5", "ap-southeast-7", "ca-central-1", "ca-west-1"]
    + ["eu-central-1", "eu-central-2", "eu-west-1", "eu-west-2", "eu-west-3", "eu-south-1"]
    + ["eu-south-2", "eu-north-1", "il-central-1", "me-south-1", "me-central-1", "mx-central-1"]
    + ["sa-east-1"]
)
AWS_SERVICES = {
    "s3": "s3",
    "dynamodb": "dynamodb",
    # Account-based endpoints, like `123456789012.ddb.us-east-1.amazonaws.com`.
    "ddb": "dynamodb",
    "sqs": "sqs",
    "sns": "sns",
    "kinesis": "kinesis",
    "bedrock-runtime": "bedrock",
    "sts": "sts",
    "secretsmanager": "secretsmanager",
    "cognito-idp": "cognito",
    "email": "ses",
    "lambda": "lambda",
    "logs": "cloudwatch-logs",
    "events": "eventbridge",
    "states": "step-functions",
    "firehose": "firehose",
}

GCP_REGIONS = frozenset(
    ["us-central1", "us-east1", "us-east4", "us-east5", "us-south1", "us-west1", "us-west2"]
    + ["us-west3", "us-west4", "northamerica-northeast1", "northamerica-northeast2"]
    + ["northamerica-south1", "southamerica-east1", "southamerica-west1", "europe-central2"]
    + ["europe-north1", "europe-north2", "europe-southwest1", "europe-west1", "europe-west2"]
    + ["europe-west3", "europe-west4", "europe-west6", "europe-west8", "europe-west9"]
    + ["europe-west10", "europe-west12", "me-central1", "me-central2", "me-west1"]
    + ["africa-south1", "asia-east1", "asia-east2", "asia-northeast1", "asia-northeast2"]
    + ["asia-northeast3", "asia-south1", "asia-south2", "asia-southeast1", "asia-southeast2"]
    + ["australia-southeast1", "australia-southeast2"]
)
GCP_SERVICES = {
    "aiplatform": "vertex-ai",
    "storage": "storage",
    "bigquery": "bigquery",
    "pubsub": "pubsub",
    "firestore": "firestore",
}

AZURE_REGIONS = frozenset(
    ["eastus", "eastus2", "westus", "westus2", "westus3", "centralus", "northcentralus"]
    + ["southcentralus", "westcentralus", "canadacentral", "canadaeast", "brazilsouth"]
    + ["mexicocentral", "northeurope", "westeurope", "uksouth", "ukwest", "francecentral"]
    + ["germanywestcentral", "norwayeast", "swedencentral", "switzerlandnorth", "polandcentral"]
    + ["italynorth", "spaincentral", "eastasia", "southeastasia", "japaneast", "japanwest"]
    + ["koreacentral", "australiaeast", "australiasoutheast", "centralindia", "southindia"]
    + ["uaenorth", "qatarcentral", "israelcentral", "southafricanorth"]
)

REGION_PATTERNS = (
    RegionPattern(
        cloud="aws",
        suffixes=(".amazonaws.com",),
        pattern=re.compile(
            r"(?:.+\.)?(?P<service>[^.]+)\.(?P<region>[a-z]{2}(?:-gov)?-[a-z]+-\d+)\.amazonaws\.com"
        ),
        services=AWS_SERVICES,
        regions=AWS_REGIONS,
    ),
    # Global endpoints and virtual-hosted S3 buckets, like `bucket.s3.amazonaws.com`.
    RegionPattern(
        cloud="aws",
        suffixes=(".amazonaws.com",),
        pattern=re.compile(r"(?:.+\.)?(?P<service>[^.]+)\.amazonaws\.com"),
        services=AWS_SERVICES,
    ),
    RegionPattern(
        cloud="gcp",
        suffixes=(".googleapis.com",),
        pattern=re.compile(r"(?:(?P<region>[^.]+)-)?(?P<service>[^.-]+)\.googleapis\.com"),
        services=GCP_SERVICES,
        regions=GCP_REGIONS,
    ),
    RegionPattern(
        cloud="azure",
        suffixes=(".microsoft.com",),
        pattern=re.compile(
            r"(?P<region>[^.]+)\.(?P<service>api\.cognitive|tts\.speech|stt\.speech)\.microsoft\.com"
        ),
        services={"api.cognitive": "cognitive", "tts.speech": "speech", "stt.speech": "speech"},
        regions=AZURE_REGIONS,
    ),
)

DEPENDENCY_LISTS: tuple[DependencyList, ...] = (CURATED, *REGION_PATTERNS)


def match_dependency(host: str) -> str | None:
    for dependency_list in DEPENDENCY_LISTS:
        dependency = dependency_list.match(host)
        if dependency is not None:
            return dependency
    return None


def all_dependencies() -> frozenset[str]:
    return frozenset().union(*(dependency_list.names() for dependency_list in DEPENDENCY_LISTS))
