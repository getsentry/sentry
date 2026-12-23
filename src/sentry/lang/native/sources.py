from __future__ import annotations

import base64
import logging
import os
from collections.abc import Callable, Iterator, Mapping, Sequence
from copy import deepcopy
from functools import cache
from typing import Any

import google.auth
import jsonschema
import meteorjson as orjson
import sentry_sdk
from cachetools.func import ttl_cache
from django.conf import settings
from django.urls import reverse
from google.auth import impersonated_credentials
from google.auth.transport.requests import Request
from jsonschema.protocols import Validator
from sentry_redis_tools.clients import RedisCluster

from sentry import features, options
from sentry.auth.system import get_system_token
from sentry.models.organization import Organization
from sentry.models.project import Project
from sentry.utils import redis
from sentry.utils.dates import deprecated_utcnow
from sentry.utils.http import get_origins

logger = logging.getLogger(__name__)

INTERNAL_SOURCE_NAME = "sentry:project"

VALID_LAYOUTS = (
    "native",
    "symstore",
    "symstore_index2",
    "ssqp",
    "unified",
    "debuginfod",
    "slashsymbols",
    "nnsymstore",
)

VALID_FILE_TYPES = (
    "pe",
    "pdb",
    "portablepdb",
    "mach_debug",
    "mach_code",
    "elf_debug",
    "elf_code",
    "wasm_debug",
    "wasm_code",
    "breakpad",
    "sourcebundle",
    "uuidmap",
    "bcsymbolmap",
    "il2cpp",
    "proguard",
    "dartsymbolmap",
)

VALID_CASINGS = ("lowercase", "uppercase", "default")

LAYOUT_SCHEMA = {
    "type": "object",
    "description": "The directory layout the source uses to store debug files.",
    "properties": {
        "type": {
            "type": "string",
            "enum": list(VALID_LAYOUTS),
            "description": "The directory layout, for example `native` or `symstore`.",
        },
        "casing": {
            "type": "string",
            "enum": list(VALID_CASINGS),
            "description": "The casing applied to file paths on the source.",
        },
    },
    "required": ["type"],
    "additionalProperties": False,
}

FILTERS_SCHEMA = {
    "type": "object",
    "description": "Restrictions on which debug files are requested from the source.",
    "properties": {
        "filetypes": {
            "type": "array",
            "items": {"type": "string", "enum": list(VALID_FILE_TYPES)},
            "description": "The file types requested from the source. Empty means all file types.",
        },
        "path_patterns": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Glob patterns matched against debug and code file paths. Only matching files are requested. Empty means no path filtering.",
        },
        "requires_checksum": {
            "type": "boolean",
            "description": "Whether requests to the source must include a debug checksum.",
        },
    },
    "additionalProperties": False,
}

_SOURCE_ID = {"type": "string", "minLength": 1, "description": "The ID of the source."}
_SOURCE_NAME = {"type": "string", "description": "The human-readable name of the source."}
_SOURCE_PREFIX = {
    "type": "string",
    "description": "The path prefix under which debug files are stored in the bucket or container.",
}

COMMON_SOURCE_PROPERTIES = {
    "id": _SOURCE_ID,
    "name": _SOURCE_NAME,
    "layout": LAYOUT_SCHEMA,
    "filters": FILTERS_SCHEMA,
    "is_public": {
        "type": "boolean",
        "description": "Whether the source is a public symbol server.",
    },
    "has_index": {
        "type": "boolean",
        "description": "Whether the source provides an index of its debug files to Symbolicator.",
    },
    "platforms": {
        "type": "array",
        "items": {"type": "string"},
        "description": "The platforms an organization needs access to before the source is used.",
    },
}

APP_STORE_CONNECT_SCHEMA = {
    "type": "object",
    "properties": {
        "type": {
            "type": "string",
            "enum": ["appStoreConnect"],
            "description": "The source type, always `appStoreConnect`.",
        },
        "id": _SOURCE_ID,
        "name": _SOURCE_NAME,
        "appconnectIssuer": {
            "type": "string",
            "minLength": 36,
            "maxLength": 36,
            "description": "The issuer ID of the App Store Connect API key.",
        },
        "appconnectKey": {
            "type": "string",
            "minLength": 2,
            "maxLength": 20,
            "description": "The key ID of the App Store Connect API key.",
        },
        "appconnectPrivateKey": {
            "type": "string",
            "description": "The private key of the App Store Connect API key.",
        },
        "appName": {
            "type": "string",
            "minLength": 1,
            "maxLength": 512,
            "description": "The name of the app in App Store Connect.",
        },
        "appId": {
            "type": "string",
            "minLength": 1,
            "description": "The ID of the app in App Store Connect.",
        },
        "bundleId": {
            "type": "string",
            "minLength": 1,
            "description": "The bundle ID of the app.",
        },
    },
    "required": [
        "type",
        "id",
        "name",
        "appconnectIssuer",
        "appconnectKey",
        "appconnectPrivateKey",
        "appName",
        "appId",
        "bundleId",
    ],
    "additionalProperties": False,
}

# Abstract out commonalities between HTTP_SOURCE_SCHEMA
# and BUILTIN_HTTP_SOURCE_SCHEMA
HTTP_SOURCE_SCHEMA_INNER = {
    "type": {"type": "string", "enum": ["http"], "description": "The source type, always `http`."},
    "url": {"type": "string", "description": "The base URL of the symbol server."},
    "username": {
        "type": "string",
        "description": "The user name for HTTP basic authentication with the symbol server.",
    },
    "password": {
        "type": "string",
        "description": "The password for HTTP basic authentication with the symbol server.",
    },
    **COMMON_SOURCE_PROPERTIES,
}

HTTP_SOURCE_SCHEMA = {
    "type": "object",
    "properties": HTTP_SOURCE_SCHEMA_INNER,
    "required": ["type", "id", "url", "layout"],
    "additionalProperties": False,
}

# Like HTTP_SOURCE_SCHEMA, but also allows a map of headers.
# We don't want to expose that functionality via the API.
BUILTIN_HTTP_SOURCE_SCHEMA = {
    "type": "object",
    "properties": dict(
        headers={"type": "object", "patternProperties": {".*": {"type": "string"}}},
        accept_invalid_certs={"type": "boolean"},
        **HTTP_SOURCE_SCHEMA_INNER,
    ),
    "required": ["type", "id", "url", "layout"],
    "additionalProperties": False,
}

S3_SOURCE_SCHEMA = {
    "type": "object",
    "properties": dict(
        type={"type": "string", "enum": ["s3"], "description": "The source type, always `s3`."},
        bucket={"type": "string", "description": "The name of the S3 bucket."},
        region={"type": "string", "description": "The AWS region of the S3 bucket."},
        access_key={"type": "string", "description": "The AWS access key ID."},
        secret_key={"type": "string", "description": "The AWS secret access key."},
        prefix=_SOURCE_PREFIX,
        **COMMON_SOURCE_PROPERTIES,
    ),
    "required": ["type", "id", "bucket", "region", "access_key", "secret_key", "layout"],
    "additionalProperties": False,
}

GCS_SOURCE_SCHEMA = {
    "type": "object",
    "properties": dict(
        type={"type": "string", "enum": ["gcs"], "description": "The source type, always `gcs`."},
        bucket={"type": "string", "description": "The name of the Google Cloud Storage bucket."},
        client_email={
            "type": "string",
            "description": "The email address of the service account used for authentication.",
        },
        private_key={
            "type": "string",
            "description": "The private key of the service account used for authentication.",
        },
        prefix=_SOURCE_PREFIX,
        **COMMON_SOURCE_PROPERTIES,
    ),
    "required": ["type", "id", "bucket", "client_email", "private_key", "layout"],
    "additionalProperties": False,
}

AZURE_SOURCE_SCHEMA = {
    "type": "object",
    "properties": dict(
        type={
            "type": "string",
            "enum": ["azure"],
            "description": "The source type, always `azure`.",
        },
        account={
            "type": "string",
            "pattern": "^[a-z0-9]{3,24}$",
            "description": "The name of the Azure storage account.",
        },
        container={"type": "string", "description": "The name of the Azure blob container."},
        tenant_id={"type": "string", "description": "The Microsoft Entra tenant ID."},
        client_id={
            "type": "string",
            "description": "The Microsoft Entra application (client) ID.",
        },
        client_secret={"type": "string", "description": "The Microsoft Entra client secret."},
        prefix=_SOURCE_PREFIX,
        **COMMON_SOURCE_PROPERTIES,
    ),
    "required": [
        "type",
        "id",
        "account",
        "container",
        "tenant_id",
        "client_id",
        "client_secret",
        "layout",
    ],
    "additionalProperties": False,
}

SOURCE_SCHEMA = {
    "oneOf": [
        HTTP_SOURCE_SCHEMA,
        S3_SOURCE_SCHEMA,
        GCS_SOURCE_SCHEMA,
        AZURE_SOURCE_SCHEMA,
        APP_STORE_CONNECT_SCHEMA,
    ]
}

BUILTIN_SOURCE_SCHEMA = {
    "oneOf": [
        BUILTIN_HTTP_SOURCE_SCHEMA,
        S3_SOURCE_SCHEMA,
        GCS_SOURCE_SCHEMA,
        APP_STORE_CONNECT_SCHEMA,
    ]
}

SOURCES_SCHEMA = {
    "type": "array",
    "items": SOURCE_SCHEMA,
}

SOURCES_WITHOUT_APPSTORE_CONNECT = {
    "type": "array",
    "items": {
        "oneOf": [
            HTTP_SOURCE_SCHEMA,
            S3_SOURCE_SCHEMA,
            GCS_SOURCE_SCHEMA,
            AZURE_SOURCE_SCHEMA,
        ]
    },
}


# Schemas for sources with redacted secrets
HIDDEN_SECRET_SCHEMA = {
    "type": "object",
    "description": "A secret that is set. Its value is never returned.",
    "properties": {
        "hidden-secret": {
            "type": "boolean",
            "enum": [True],
            "description": "Always `true`. Marks a stored secret whose value is hidden.",
        }
    },
}


# The header in which to send the project ID to custom symbol sources.
PROJECT_ID_HEADER = "x-sentry-project-id"

# The header in which to send the event ID to custom symbol sources.
EVENT_ID_HEADER = "x-sentry-event-id"


def _redact_schema(schema: dict[str, Any], keys_to_redact: list[str]) -> dict[str, Any]:
    """
    Returns a deepcopy of the input schema, overriding any keys in keys_to_redact
    with HIDDEN_SECRET_SCHEMA. Works on nested dictionaries.
    """

    def override_key(schema: dict[str, Any], keys_to_redact: list[str]) -> None:
        for key, value in schema.items():
            if key in keys_to_redact:
                schema[key] = HIDDEN_SECRET_SCHEMA
            elif isinstance(value, dict):
                override_key(value, keys_to_redact)

    copy = deepcopy(schema)
    override_key(copy, keys_to_redact)
    return copy


REDACTED_APP_STORE_CONNECT_SCHEMA = _redact_schema(
    APP_STORE_CONNECT_SCHEMA, ["appConnectPrivateKey"]
)
REDACTED_HTTP_SOURCE_SCHEMA = _redact_schema(HTTP_SOURCE_SCHEMA, ["password"])
REDACTED_S3_SOURCE_SCHEMA = _redact_schema(S3_SOURCE_SCHEMA, ["secret_key"])
REDACTED_GCS_SOURCE_SCHEMA = _redact_schema(GCS_SOURCE_SCHEMA, ["private_key"])
REDACTED_AZURE_SOURCE_SCHEMA = _redact_schema(AZURE_SOURCE_SCHEMA, ["client_secret"])

REDACTED_SOURCE_SCHEMA = {
    "oneOf": [
        REDACTED_HTTP_SOURCE_SCHEMA,
        REDACTED_S3_SOURCE_SCHEMA,
        REDACTED_GCS_SOURCE_SCHEMA,
        REDACTED_AZURE_SOURCE_SCHEMA,
        REDACTED_APP_STORE_CONNECT_SCHEMA,
    ]
}

REDACTED_SOURCES_SCHEMA = {
    "type": "array",
    "items": REDACTED_SOURCE_SCHEMA,
}

LAST_UPLOAD_TTL = 24 * 3600

TOKEN_TTL_SECONDS = 3600


def _get_cluster() -> RedisCluster:
    cluster_key = settings.SENTRY_DEBUG_FILES_REDIS_CLUSTER
    return redis.redis_clusters.get(cluster_key)


def _last_upload_key(project_id: int) -> str:
    return f"symbols:last_upload:{project_id}"


def record_last_upload(project: Project) -> None:
    timestamp = int(deprecated_utcnow().timestamp() * 1000)
    _get_cluster().setex(_last_upload_key(project.id), LAST_UPLOAD_TTL, timestamp)


def get_last_upload(project_id: int) -> str | None:
    return _get_cluster().get(_last_upload_key(project_id))


class InvalidSourcesError(Exception):
    pass


def get_internal_url_prefix() -> str:
    """
    Returns the `internal-url-prefix` normalized in such a way that it works in local
    development environments.
    """
    internal_url_prefix = settings.SENTRY_SYSTEM_INTERNAL_URL_PREFIX
    if not internal_url_prefix:
        internal_url_prefix = options.get("system.url-prefix")

        replacements = ["localhost", "127.0.0.1"]
        if "DJANGO_LIVE_TEST_SERVER_ADDRESS" in os.environ:
            replacements.append(os.environ["DJANGO_LIVE_TEST_SERVER_ADDRESS"])

        for replacement in replacements:
            internal_url_prefix = internal_url_prefix.replace(replacement, "host.docker.internal")

    assert internal_url_prefix
    return internal_url_prefix.rstrip("/")


def get_internal_source(project: Project) -> dict[str, str]:
    """
    Returns the source configuration for a Sentry project.
    """
    sentry_source_url = "{}{}".format(
        get_internal_url_prefix(),
        reverse(
            "sentry-api-0-dsym-files",
            kwargs={
                "organization_id_or_slug": project.organization.slug,
                "project_id_or_slug": project.slug,
            },
        ),
    )

    if last_upload := get_last_upload(project.id):
        # Adding a random query string parameter here makes sure that the
        # Symbolicator-internal `list_files` cache that is querying this API
        # is not being hit. This means that uploads will be immediately visible
        # to Symbolicator, and not depending on its internal cache TTL.
        sentry_source_url += f"?_last_upload={last_upload}"

    return {
        "type": "sentry",
        "id": INTERNAL_SOURCE_NAME,
        "url": sentry_source_url,
        "token": get_system_token(),
    }


def get_internal_artifact_lookup_source_url(project: Project) -> str:
    """
    Returns the url used as a part of source configuration for the Sentry artifact-lookup API.
    """
    return "{}{}".format(
        get_internal_url_prefix(),
        reverse(
            "sentry-api-0-project-artifact-lookup",
            kwargs={
                "organization_id_or_slug": project.organization.slug,
                "project_id_or_slug": project.slug,
            },
        ),
    )


def get_scraping_config(project: Project) -> dict[str, Any]:
    allow_scraping_org_level = project.organization.get_option("sentry:scrape_javascript", True)
    allow_scraping_project_level = project.get_option("sentry:scrape_javascript", True)
    allow_scraping = allow_scraping_org_level and allow_scraping_project_level
    verify_ssl = project.get_option("sentry:verify_ssl", True)

    allowed_origins = []
    scraping_headers = {}
    if allow_scraping:
        allowed_origins = list(get_origins(project))

        if "*" not in allowed_origins:
            token = project.get_option("sentry:token")
            if token:
                token_header = project.get_option("sentry:token_header") or "X-Sentry-Token"
                scraping_headers[token_header] = token

    return {
        "enabled": allow_scraping,
        "headers": scraping_headers,
        "allowed_origins": allowed_origins,
        "verify_ssl": verify_ssl,
    }


def get_internal_artifact_lookup_source(project: Project) -> dict[str, str]:
    """
    Returns the source configuration for the Sentry artifact-lookup API.
    """
    return {
        "type": "sentry",
        "id": INTERNAL_SOURCE_NAME,
        "url": get_internal_artifact_lookup_source_url(project),
        "token": get_system_token(),
    }


def is_internal_source_id(source_id: str) -> bool:
    """Determines if a DIF object source identifier is reserved for internal sentry use.

    This is trivial, but multiple functions in this file need to use the same definition.
    """
    return source_id.startswith("sentry")


def normalize_user_source(
    source: dict[str, Any], project_id: int | None = None, event_id: str | None = None
) -> dict[str, Any]:
    """Sources supplied from the user frontend might not match the format that
    symbolicator expects.  For instance we currently do not permit headers to be
    configured in the UI, but we allow basic auth to be configured for HTTP.
    This means that we need to convert from username/password into the HTTP
    basic auth header.

    Moreover, this inserts the project and event ID into the `x-sentry-project-id`
    and `x-sentry-event-id` headers, respectively.
    """
    if source.get("type") == "http":
        headers = {}

        # Auth
        username = source.pop("username", None)
        password = source.pop("password", None)
        if username or password:
            auth = base64.b64encode(
                ("{}:{}".format(username or "", password or "")).encode("utf-8")
            )
            headers["authorization"] = "Basic %s" % auth.decode("ascii")

        # Event & project ID
        if project_id:
            headers[PROJECT_ID_HEADER] = str(project_id)
        if event_id:
            headers[EVENT_ID_HEADER] = event_id

        if headers:
            source["headers"] = headers
    return source


def secret_fields(source_type: str) -> Iterator[str]:
    """
    Returns a string list of all of the fields that contain a secret in a given source.
    """
    if source_type == "appStoreConnect":
        yield from ["appconnectPrivateKey"]
    elif source_type == "http":
        yield "password"
    elif source_type == "s3":
        yield "secret_key"
    elif source_type == "gcs":
        yield "private_key"
    elif source_type == "azure":
        yield "client_secret"
    yield from []


@cache
def _sources_validator() -> Validator:
    # `parse_sources` runs for every symbolication request of a project with custom sources, and
    # `jsonschema.validate` checks the schema against its metaschema on every call, which is slow.
    # So build the validator once: the class `jsonschema.validate` would pick, with no format
    # checker. An invalid schema raises `SchemaError` on every call, since `cache` doesn't store
    # exceptions.
    schema = SOURCES_WITHOUT_APPSTORE_CONNECT
    validator_cls: type[Validator] = jsonschema.validators.validator_for(schema)
    validator_cls.check_schema(schema)
    return validator_cls(schema)


def validate_sources(
    sources: list[dict[str, Any]], schema: dict[str, Any] = SOURCES_WITHOUT_APPSTORE_CONNECT
) -> None:
    """
    Validates sources against the JSON schema and checks that
    their IDs are ok.
    """
    try:
        if schema is SOURCES_WITHOUT_APPSTORE_CONNECT:
            # The stubs type instances as dicts, but any JSON value works.
            instance: Any = sources
            # Raise the error `jsonschema.validate` would: the most relevant, not the first.
            error = jsonschema.exceptions.best_match(_sources_validator().iter_errors(instance))
            if error is not None:
                raise error
        else:
            jsonschema.validate(sources, schema)
    except jsonschema.ValidationError:
        raise InvalidSourcesError(f"Failed to validate source {redact_source_secrets(sources)}")

    ids = set()
    for source in sources:
        if is_internal_source_id(source["id"]):
            raise InvalidSourcesError('Source ids must not start with "sentry:"')
        if source["id"] in ids:
            raise InvalidSourcesError("Duplicate source id: {}".format(source["id"]))
        ids.add(source["id"])


def parse_sources(config: Any, filter_appconnect: bool) -> list[dict[str, Any]]:
    """
    Parses the given sources in the config string (from JSON).
    """

    if not config:
        return []

    try:
        sources = orjson.loads(config)
    except Exception as e:
        raise InvalidSourcesError("Sources are not valid serialised JSON") from e

    # remove App Store Connect sources (we don't need them in Symbolicator)
    if filter_appconnect:
        sources = [src for src in sources if src.get("type") != "appStoreConnect"]

    validate_sources(sources)

    return sources


def parse_backfill_sources(
    sources_json: str | None, original_sources: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """
    Parses a json string of sources passed in from a client and backfills any redacted secrets by
    finding their previous values stored in original_sources.
    """

    if not sources_json:
        return []

    try:
        sources = orjson.loads(sources_json)
    except Exception as e:
        raise InvalidSourcesError("Sources are not valid serialised JSON") from e

    orig_by_id = {src["id"]: src for src in original_sources}

    for source in sources:
        backfill_source(source, orig_by_id.get(source.get("id")))

    validate_sources(sources, schema=SOURCES_SCHEMA)

    return sources


def secret_binding_fields(source_type: str) -> Iterator[str]:
    """
    Returns the fields of a source that determine where its secrets are sent.

    A redacted secret may only be backfilled if none of these fields differ from the stored
    source. Otherwise a client that can write, but not read, the secret could redirect it to a
    destination of its choosing.
    """
    yield "type"
    if source_type == "http":
        yield from ["url", "username"]
    elif source_type == "s3":
        yield from ["bucket", "region", "access_key"]
    elif source_type == "gcs":
        yield from ["bucket", "client_email"]
    elif source_type == "azure":
        yield from ["account", "container", "tenant_id", "client_id"]
    elif source_type == "appStoreConnect":
        yield from ["appconnectIssuer", "appconnectKey"]


def backfill_source(source: dict[str, Any], original_source: dict[str, Any] | None) -> None:
    """
    Backfills redacted secrets in a source by finding their previous values
    stored in original_sources_by_id.

    Raises InvalidSourcesError if a secret is redacted but has no stored value, or if a
    destination-related field is changed.
    """
    redacted = [
        secret
        for secret in secret_fields(source["type"])
        if source.get(secret) == {"hidden-secret": True}
    ]
    if not redacted:
        return

    for field in secret_binding_fields(source["type"]):
        if original_source is not None and source.get(field) != original_source.get(field):
            raise InvalidSourcesError(
                f"Hidden symbol source secret must be provided again when changing `{field}`"
            )

    for secret in redacted:
        secret_value = original_source.get(secret) if original_source is not None else None
        if secret_value is None:
            with sentry_sdk.isolation_scope():
                sentry_sdk.set_tag("missing_secret", secret)
                sentry_sdk.set_tag("source_id", source.get("id"))
                sentry_sdk.capture_message(
                    "Obfuscated symbol source secret does not have a corresponding saved value in project options"
                )
            raise InvalidSourcesError("Hidden symbol source secret is missing a value")
        source[secret] = secret_value


def redact_source_secrets(config_sources: Any) -> Any:
    """
    Returns a json data with all of the secrets redacted from every source.

    The original value is not mutated in the process; A clone is created
    and returned by this function.
    """

    redacted_sources = deepcopy(config_sources)
    for source in redacted_sources:
        for secret in secret_fields(source["type"]):
            if secret in source:
                source[secret] = {"hidden-secret": True}

    return redacted_sources


def get_custom_sources(project: Project, event_id: str | None = None) -> list[dict[str, Any]]:
    """
    Returns the project's own symbol sources (Custom Repositories), in their
    order and normalized for symbolication. Empty when the feature is off or the
    stored config is invalid.
    """
    organization = project.organization

    # Custom sources have their own feature flag. Check them independently.
    if not features.has("organizations:custom-symbol-sources", organization):
        return []
    sources_config = project.get_option("sentry:symbol_sources")
    if not sources_config:
        return []

    try:
        custom_sources = parse_sources(sources_config, filter_appconnect=True)
    except InvalidSourcesError:
        # Source configs should be validated when they are saved. If this
        # did not happen, this indicates a bug. Record this, but do not stop
        # processing at this point.
        logger.exception("Invalid symbolicator source config")
        return []
    azure_enabled = features.has("organizations:azure-symbol-sources", organization)
    return [
        normalize_user_source(source, project.id, event_id)
        for source in custom_sources
        if source["type"] != "appStoreConnect" and (source["type"] != "azure" or azure_enabled)
    ]


def get_sources_for_project(project: Project, event_id: str | None = None) -> list[dict[str, Any]]:
    """
    Returns a list of symbol sources for this project.
    """

    # The symbolicator evaluates sources in the order they are declared. Always
    # try to download symbols from Sentry first.
    sources = [get_internal_source(project), *get_custom_sources(project, event_id)]

    organization = project.organization

    def resolve_alias(
        source: dict[str, Any], organization: Organization
    ) -> Iterator[dict[str, Any]]:
        for key in source.get("sources") or ():
            other_source = settings.SENTRY_BUILTIN_SOURCES.get(key)
            if other_source:
                if other_source.get("type") == "alias":
                    yield from resolve_alias(other_source, organization)
                else:
                    yield fetch_token_for_gcp_source_if_necessary(other_source, organization)

    def fetch_token_for_gcp_source_if_necessary(
        source: dict[str, Any], organization: Organization
    ) -> dict[str, Any]:
        if source.get("type") == "gcs":
            if "client_email" in source and "private_key" in source:
                return source
            else:
                client_email = source.get("client_email")
                token = get_gcp_token(client_email)
                # if target_credentials.token is None it means that the
                # token could not be fetched successfully
                if token is not None:
                    # Create a new dict to avoid reference issues
                    source = deepcopy(source)
                    source["bearer_token"] = token

                    # Remove other credentials if we have a token
                    if "client_email" in source:
                        del source["client_email"]
                    if "private_key" in source:
                        del source["private_key"]

        return source

    # Add builtin sources last to ensure that custom sources have precedence
    # over our defaults.
    builtin_sources = project.get_option("sentry:builtin_symbol_sources")
    for key, source in settings.SENTRY_BUILTIN_SOURCES.items():
        if key not in builtin_sources:
            continue

        # special internal alias type expands to more than one item.  This
        # is used to make `apple` expand to `ios`/`macos` and other
        # sources if configured as such.
        if source.get("type") == "alias":
            sources.extend(resolve_alias(source, organization))
        else:
            sources.append(fetch_token_for_gcp_source_if_necessary(source, organization))

    return sources


# Expire the cached token 10 minutes earlier so that we can confidently pass it
# to symbolicator with its configured timeout of 5 minutes
@ttl_cache(ttl=TOKEN_TTL_SECONDS - 600)
def get_gcp_token(client_email: str | None) -> str | None:
    # Fetch the regular credentials for GCP
    source_credentials, _ = google.auth.default()

    if source_credentials is None:
        return None

    # Impersonate the service account to give the token for symbolicator a proper scope
    target_credentials = impersonated_credentials.Credentials(
        source_credentials=source_credentials,
        target_principal=client_email,
        target_scopes=["https://www.googleapis.com/auth/cloud-platform"],
        lifetime=TOKEN_TTL_SECONDS,
    )

    target_credentials.refresh(Request())

    token = target_credentials.token
    return token


def reverse_aliases_map(builtin_sources: dict[str, dict[str, Any]]) -> dict[str, str]:
    """Returns a map of source IDs to their original un-aliased source ID.

    :param builtin_sources: The value of `settings.SENTRY_BUILTIN_SOURCES`.
    """
    reverse_aliases = dict()
    for key, source in builtin_sources.items():
        if source.get("type") != "alias":
            continue
        try:
            self_id = source["id"]
        except KeyError:
            continue
        for aliased_source in source.get("sources", []):
            try:
                aliased_source = builtin_sources[aliased_source]
                aliased_id = aliased_source["id"]
            except KeyError:
                continue
            reverse_aliases[aliased_id] = self_id
    return reverse_aliases


def filter_ignored_sources(
    sources: list[dict[str, Any]], reversed_alias_map: dict[str, str] | None = None
) -> list[dict[str, Any]]:
    """
    Filters out sources that are meant to be blocked based on a global killswitch. If any sources
    were de-aliased, a reverse mapping of { unaliased id: alias } should be provided for this to
    also recognize and filter out aliased sources.
    """

    ignored_source_ids = options.get("symbolicator.ignored_sources")
    if not ignored_source_ids:
        return sources

    filtered = []
    for src in sources:
        resolved = src["id"]
        alias = reversed_alias_map is not None and reversed_alias_map.get(resolved) or resolved
        # This covers three scenarios:
        # 1. The source had an alias, and the config may have used that alias to block it (alias map
        #    lookup resolved)
        # 2. The source had no alias, and the config may have used the source's ID to block it
        #    (alias map lookup returned None and fell back to resolved)
        # 3. The source had an alias, but the config used the source's internal unaliased ID to
        #    block it (alias map lookup resolved but not in ignored_source_ids, resolved is in
        #    ignored_source_ids)
        if alias not in ignored_source_ids and resolved not in ignored_source_ids:
            filtered.append(src)
    return filtered


def redact_internal_sources(response: dict[str, Any]) -> None:
    """Redacts information about internal sources from a response.

    Symbolicator responses can contain a section about DIF object file candidates where were
    attempted to be downloaded from the sources.  This includes a full URI of where the
    download was attempted from.  For internal sources we want to redact this in order to
    not leak any internal details.

    Note that this modifies the argument passed in, thus redacting in-place.  It still
    returns the modified response.
    """
    for module in response.get("modules", []):
        redact_internal_sources_from_module(module)


def redact_internal_sources_from_module(module: dict[str, Any]) -> None:
    """Redacts information about internal sources from a single module.

    This in-place redacts candidates from only a single module of the symbolicator response.

    The strategy here is for each internal source to replace the location with the DebugID.
    Furthermore if there are any "notfound" entries collapse them into a single entry and
    only show this entry if there are no entries with another status.
    """
    sources_notfound = set()
    sources_other = set()
    new_candidates = []

    for candidate in module.get("candidates", []):
        source_id = candidate["source"]
        if is_internal_source_id(source_id):
            # Only keep location for sentry:project.
            if source_id != "sentry:project":
                candidate.pop("location", None)

            # Collapse nofound statuses, collect info on sources which both have a notfound
            # as well as other statusses.  This allows us to later filter the notfound ones.
            try:
                status = candidate.get("download", {})["status"]
            except KeyError:
                pass
            else:
                if status == "notfound":
                    candidate.pop("location", None)  # This location is bogus, remove it.
                    if source_id in sources_notfound:
                        continue
                    else:
                        sources_notfound.add(source_id)
                else:
                    sources_other.add(source_id)
        new_candidates.append(candidate)

    def should_keep(candidate: dict[str, Any]) -> bool:
        """Returns `False` if the candidate should be kept in the list of candidates.

        This removes the candidates with a status of ``notfound`` *if* they also have
        another status.
        """
        source_id = candidate["source"]
        status = candidate.get("download", {}).get("status")
        return status != "notfound" or source_id not in sources_other

    if "candidates" in module:
        module["candidates"] = [c for c in new_candidates if should_keep(c)]


def get_source_names(sources: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """The name the UI shows for each source id: the source's own name, and
    "Sentry" for the project's debug files."""
    names = {source["id"]: source.get("name", "unknown") for source in sources}
    names[INTERNAL_SOURCE_NAME] = "Sentry"
    return names


def sources_for_symbolication(
    project: Project, event_id: str | None = None
) -> tuple[list[dict[str, Any]], Callable[[dict[str, Any]], dict[str, Any]]]:
    """
    Returns a list of symbol sources to attach to a native symbolication request,
    as well as a closure to post-process the resulting JSON response.
    """

    sources = get_sources_for_project(project, event_id) or []

    # Build some maps for use in _process_response()
    reverse_source_aliases = reverse_aliases_map(settings.SENTRY_BUILTIN_SOURCES)
    # Builtin source ids below are not typed as str.
    source_names: dict[Any, Any] = get_source_names(sources)

    # Add names for aliased sources.
    for source in settings.SENTRY_BUILTIN_SOURCES.values():
        if source.get("type") == "alias":
            source_names[source["id"]] = source.get("name", "unknown")

    # Remove sources that should be ignored. This leaves a few extra entries in the alias
    # maps and source names maps, but that's fine. The orphaned entries in the maps will just
    # never be used.
    sources = filter_ignored_sources(sources, reverse_source_aliases)

    def _process_response(json: dict[str, Any]) -> dict[str, Any]:
        """Post-processes the JSON response.

        This modifies the candidates list from Symbolicator responses to undo aliased
        sources, hide information about unknown sources and add names to sources rather then
        just have their IDs.
        """
        try:
            collect_apple_symbol_stats(json)
        except Exception as e:
            sentry_sdk.capture_exception(e)
        for module in json.get("modules") or ():
            for candidate in module.get("candidates") or ():
                # Reverse internal source aliases from the response.
                source_id = candidate["source"]
                original_source_id = reverse_source_aliases.get(source_id)
                if original_source_id is not None:
                    candidate["source"] = original_source_id
                    source_id = original_source_id

                # Add a "source_name" field to save the UI a lookup.
                candidate["source_name"] = source_names.get(source_id, "unknown")

        redact_internal_sources(json)
        return json

    return (sources, _process_response)


def collect_apple_symbol_stats(json: dict[str, Any]) -> None:
    eligible_symbols = 0
    neither_has_symbol = 0
    both_have_symbol = 0
    # Done to temporally collect information about the events for which we don't find symbols in symx:
    old_has_symbol = []
    symx_has_symbol = 0

    for module in json.get("modules") or ():
        if (
            module.get("debug_status", "unused") == "unused"
            and module.get("unwind_status", "unused") == "unused"
        ):
            continue

        if module["type"] != "macho":
            continue

        eligible_symbols += 1

        old_found_source = None
        symx_has_this_symbol = False
        for candidate in module.get("candidates") or ():
            if candidate["download"]["status"] == "ok":
                source_id = candidate["source"]
                if source_id.startswith("sentry:symx"):
                    symx_has_this_symbol = True
                # only compare symx to the system symbol source
                elif (
                    source_id.startswith("sentry:")
                    and not source_id.startswith("sentry:symbol-collector")
                    and source_id.endswith("os-source")
                ):
                    old_found_source = source_id

        if symx_has_this_symbol:
            if old_found_source:
                both_have_symbol += 1
            else:
                symx_has_symbol += 1
        elif old_found_source:
            old_has_symbol.append(
                {
                    "arch": module.get("arch"),
                    "code_file": module.get("code_file"),
                    "debug_id": module.get("debug_id"),
                    "found_in": old_found_source,
                }
            )
        else:
            neither_has_symbol += 1
            # NOTE: It might be possible to apply a heuristic based on `code_file` here to figure out if this is
            # supposed to be a system symbol, and maybe also log those cases specifically as internal messages. For
            # now, we are only interested in rough numbers.

    if eligible_symbols:
        apple_symbol_stats = {
            "both": both_have_symbol,
            "neither": neither_has_symbol,
            "symx": symx_has_symbol,
            "old": old_has_symbol,
        }

        json["apple_symbol_stats"] = apple_symbol_stats
