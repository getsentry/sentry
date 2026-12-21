"""
These settings act as the default (base) settings for the Sentry-provided web-server
"""

from __future__ import annotations

import os
import os.path
import re
import socket
import sys
from collections.abc import Callable, Mapping, MutableSequence, Sequence
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any, Literal, NotRequired, TypedDict, Union, overload
from urllib.parse import urlparse

import click
import meteorjson as orjson
from taskbroker_client.scheduler.config import ScheduleConfigMap, crontab

import sentry
import sentry.utils.types as env_types
from sentry.conf import api_base_path
from sentry.conf.api_pagination_allowlist_do_not_modify import (
    SENTRY_API_PAGINATION_ALLOWLIST_DO_NOT_MODIFY,
)
from sentry.conf.types.bgtask import BgTaskConfig
from sentry.conf.types.cell_config import CellConfig, LocalityConfig
from sentry.conf.types.encrypted_field import EncryptedFieldSettings
from sentry.conf.types.kafka_definition import ConsumerDefinition, Topic
from sentry.conf.types.logging_config import LoggingConfig
from sentry.conf.types.role_dict import RoleDict
from sentry.conf.types.sdk_config import ServerSdkConfig
from sentry.conf.types.sentry_config import SentryMode
from sentry.conf.types.service_options import ServiceOptions
from sentry.conf.types.uptime import UptimeRegionConfig

if TYPE_CHECKING:
    from django.utils.functional import _StrOrPromise
    from django_stubs_ext.settings import TemplatesSetting


def gettext_noop(s: str) -> str:
    return s


socket.setdefaulttimeout(5)


_EnvTypes = Union[str, float, int, list[object], dict[str, object]]


@overload
def env(key: str) -> str: ...


@overload
def env(
    key: str, default: _EnvTypes, type: env_types.Type[_EnvTypes] | None = None
) -> _EnvTypes: ...


def env(
    key: str,
    default: str | _EnvTypes = "",
    type: env_types.Type[_EnvTypes] | None = None,
) -> _EnvTypes:
    """
    Extract an environment variable for use in configuration

    :param key: The environment variable to be extracted.
    :param default: The value to be returned if `key` is not found.
    :param type: The type of the returned object (defaults to the type of `default`).
       Type parsers must come from sentry.utils.types and not python stdlib.
    :return: The environment variable if it exists, else `default`.
    """

    # First check an internal cache, so we can `pop` multiple times
    # without actually losing the value.
    try:
        rv = _env_cache[key]
    except KeyError:
        # TODO: check this is actually still correct, since granian doesn't fork
        if "SENTRY_RUNNING_GRANIAN" in os.environ:
            # We do this so when the process forks off into uwsgi
            # we want to actually be popping off values. This is so that
            # at runtime, the variables aren't actually available.
            fn: Callable[[str], str] = os.environ.pop
        else:
            fn = os.environ.__getitem__

        try:
            rv = fn(key)
            _env_cache[key] = rv
        except KeyError:
            rv = default

    if type is None:
        type = env_types.type_from_value(default)

    return type(rv)


_env_cache: dict[str, object] = {}

ENVIRONMENT = os.environ.get("SENTRY_ENVIRONMENT", "production")

IS_DEV = ENVIRONMENT == "development"
SPOTLIGHT_ENV_VAR = os.environ.get("SENTRY_SPOTLIGHT", "")
SPOTLIGHT = IS_DEV and SPOTLIGHT_ENV_VAR.lower() not in ("0", "false", "n", "no")

DEBUG = IS_DEV
# override the settings dumped in the debug view
DEFAULT_EXCEPTION_REPORTER_FILTER = (
    "sentry.debug.utils.exception_reporter_filter.NoSettingsExceptionReporterFilter"
)

ENFORCE_PAGINATION = True if DEBUG else False

ADMINS = ()

# Hosts that are considered in the same network (including VPNs).
INTERNAL_IPS: tuple[str, ...] = ()

# List of IP subnets which should not be accessible
SENTRY_DISALLOWED_IPS: tuple[str, ...] = (
    # https://en.wikipedia.org/wiki/Reserved_IP_addresses#IPv4
    "0.0.0.0/8",
    "10.0.0.0/8",
    "100.64.0.0/10",
    "127.0.0.0/8",
    "169.254.0.0/16",
    "172.16.0.0/12",
    "192.0.0.0/24",
    "192.0.2.0/24",
    "192.88.99.0/24",
    "192.168.0.0/16",
    "198.18.0.0/15",
    "198.51.100.0/24",
    "203.0.113.0/24",
    "224.0.0.0/4",
    "240.0.0.0/4",
    "255.255.255.255/32",
    # https://en.wikipedia.org/wiki/Reserved_IP_addresses#IPv6
    # plus the deprecated IPv4-compatible (::/96), IPv4-translated
    # (::ffff:0:0:0/96) and site-local (fec0::/10) ranges
    "::/96",
    "::ffff:0:0/96",
    "::ffff:0:0:0/96",
    "64:ff9b::/96",
    "64:ff9b:1::/48",
    "100::/64",
    "2001:0000::/32",
    "2001:20::/28",
    "2001:db8::/32",
    "2002::/16",
    "3fff::/20",
    "5f00::/16",
    "fc00::/7",
    "fe80::/10",
    "fec0::/10",
    "ff00::/8",
)

SENTRY_ALLOWED_IPS: tuple[str, ...] = ()

# When resolving DNS for external sources (source map fetching, webhooks, etc),
# ensure that domains are fully resolved first to avoid poking internal
# search domains.
SENTRY_ENSURE_FQDN = False

# When running in an air gap environment, set this to True to disable external
# network calls and features that require internet connectivity.
SENTRY_AIR_GAP = False

# XXX [!!]: When adding a new key here BE SURE to configure it in getsentry, as
#           it can not be `default`. The default cluster in sentry.io
#           production is NOT a true redis cluster and WILL error in prod.
SENTRY_DYNAMIC_SAMPLING_RULES_REDIS_CLUSTER = "default"
SENTRY_INCIDENT_RULES_REDIS_CLUSTER = "default"
SENTRY_RATE_LIMIT_REDIS_CLUSTER = "default"
SENTRY_TRANSACTION_NAMES_REDIS_CLUSTER = "default"
SENTRY_WEBHOOK_LOG_REDIS_CLUSTER = "default"
SENTRY_ARTIFACT_BUNDLES_INDEXING_REDIS_CLUSTER = "default"
SENTRY_DEBUG_FILES_REDIS_CLUSTER = "default"
SENTRY_MONITORS_REDIS_CLUSTER = "default"
SENTRY_STATISTICAL_DETECTORS_REDIS_CLUSTER = "default"
SENTRY_ESCALATION_THRESHOLDS_REDIS_CLUSTER = "default"
SENTRY_ANOMALY_DETECTION_REDIS_CLUSTER = "default"
# Redis cluster for span buffer data and flush locks. Flush locks must remain
# on this cluster because add-buffer.lua checks lock existence atomically.
SENTRY_SPAN_BUFFER_CLUSTER = "default"
# Redis cluster for span deduplication keys in the process_segment task.
# Falls back to SENTRY_SPAN_BUFFER_CLUSTER if not set.
SENTRY_SPAN_DEDUPE_CLUSTER: str | None = None
SENTRY_ASSEMBLE_CLUSTER = "default"
SENTRY_UPTIME_DETECTOR_CLUSTER = "default"
SENTRY_WORKFLOW_ENGINE_REDIS_CLUSTER = "default"
SENTRY_WEEKLY_REPORTS_REDIS_CLUSTER = "default"
SENTRY_SESSION_STORE_REDIS_CLUSTER = "default"
SENTRY_AUTH_IDPMIGRATION_REDIS_CLUSTER = "default"
SENTRY_SNOWFLAKE_REDIS_CLUSTER = "default"
SENTRY_SCM_REDIS_CLUSTER = "default"
SENTRY_OUTAGE_DETECTOR_REDIS_CLUSTER = "default"
# Ephemeral dedup markers for self-chaining tasks (e.g. merge_groups, unmerge).
SENTRY_SELFCHAIN_IDEMPOTENCY_REDIS_CLUSTER = "default"

# Hosts that are allowed to use system token authentication.
# http://en.wikipedia.org/wiki/Reserved_IP_addresses
INTERNAL_SYSTEM_IPS: Sequence[str] = (
    "0.0.0.0/8",
    "10.0.0.0/8",
    "100.64.0.0/10",
    "127.0.0.0/8",
    "169.254.0.0/16",
    "172.16.0.0/12",
    "192.0.0.0/29",
    "192.0.2.0/24",
    "192.88.99.0/24",
    "192.168.0.0/16",
    "198.18.0.0/15",
    "198.51.100.0/24",
    "224.0.0.0/4",
    "240.0.0.0/4",
    "255.255.255.255/32",
)

MANAGERS = ADMINS

APPEND_SLASH = True

PROJECT_ROOT = os.path.normpath(os.path.join(os.path.dirname(__file__), os.pardir))

CONF_DIR = os.path.abspath(os.path.dirname(__file__))

# XXX(dcramer): handle case when we've installed from source vs just running
# this straight out of the repository
if "site-packages" in __file__:
    NODE_MODULES_ROOT = os.path.join(PROJECT_ROOT, "node_modules")
else:
    NODE_MODULES_ROOT = os.path.join(PROJECT_ROOT, os.pardir, os.pardir, "node_modules")

NODE_MODULES_ROOT = os.path.normpath(NODE_MODULES_ROOT)

SENTRY_DISTRIBUTED_CLICKHOUSE_TABLES = False

sys.path.insert(0, os.path.normpath(os.path.join(PROJECT_ROOT, os.pardir)))

DATABASES = {
    "default": {
        "ENGINE": "sentry.db.postgres",
        "NAME": "sentry",
        "USER": "postgres",
        "PASSWORD": "",
        "HOST": "127.0.0.1",
        "PORT": "",
        "AUTOCOMMIT": True,
        "ATOMIC_REQUESTS": False,
    }
}

if "DATABASE_URL" in os.environ:
    url = urlparse(os.environ["DATABASE_URL"])

    # Update with environment configuration.
    DATABASES["default"].update(
        {
            "NAME": url.path[1:],
            "USER": url.username,
            "PASSWORD": url.password,
            "HOST": url.hostname,
            "PORT": url.port,
        }
    )


# This should always be UTC.
TIME_ZONE = "UTC"

# Language code for this installation. All choices can be found here:
# http://www.i18nguy.com/unicode/language-identifiers.html
LANGUAGE_CODE = "en-us"

LANGUAGES: tuple[tuple[str, str], ...] = (
    ("af", gettext_noop("Afrikaans")),
    ("ar", gettext_noop("Arabic")),
    ("az", gettext_noop("Azerbaijani")),
    ("bg", gettext_noop("Bulgarian")),
    ("be", gettext_noop("Belarusian")),
    ("bn", gettext_noop("Bengali")),
    ("br", gettext_noop("Breton")),
    ("bs", gettext_noop("Bosnian")),
    ("ca", gettext_noop("Catalan")),
    ("cs", gettext_noop("Czech")),
    ("cy", gettext_noop("Welsh")),
    ("da", gettext_noop("Danish")),
    ("de", gettext_noop("German")),
    ("el", gettext_noop("Greek")),
    ("en", gettext_noop("English")),
    ("eo", gettext_noop("Esperanto")),
    ("es", gettext_noop("Spanish")),
    ("et", gettext_noop("Estonian")),
    ("eu", gettext_noop("Basque")),
    ("fa", gettext_noop("Persian")),
    ("fi", gettext_noop("Finnish")),
    ("fr", gettext_noop("French")),
    ("ga", gettext_noop("Irish")),
    ("gl", gettext_noop("Galician")),
    ("he", gettext_noop("Hebrew")),
    ("hi", gettext_noop("Hindi")),
    ("hr", gettext_noop("Croatian")),
    ("hu", gettext_noop("Hungarian")),
    ("ia", gettext_noop("Interlingua")),
    ("id", gettext_noop("Indonesian")),
    ("is", gettext_noop("Icelandic")),
    ("it", gettext_noop("Italian")),
    ("ja", gettext_noop("Japanese")),
    ("ka", gettext_noop("Georgian")),
    ("kk", gettext_noop("Kazakh")),
    ("km", gettext_noop("Khmer")),
    ("kn", gettext_noop("Kannada")),
    ("ko", gettext_noop("Korean")),
    ("lb", gettext_noop("Luxembourgish")),
    ("lt", gettext_noop("Lithuanian")),
    ("lv", gettext_noop("Latvian")),
    ("mk", gettext_noop("Macedonian")),
    ("ml", gettext_noop("Malayalam")),
    ("mn", gettext_noop("Mongolian")),
    ("my", gettext_noop("Burmese")),
    ("nb", gettext_noop("Norwegian Bokmal")),
    ("ne", gettext_noop("Nepali")),
    ("nl", gettext_noop("Dutch")),
    ("nn", gettext_noop("Norwegian Nynorsk")),
    ("os", gettext_noop("Ossetic")),
    ("pa", gettext_noop("Punjabi")),
    ("pl", gettext_noop("Polish")),
    ("pt", gettext_noop("Portuguese")),
    ("pt-br", gettext_noop("Brazilian Portuguese")),
    ("ro", gettext_noop("Romanian")),
    ("ru", gettext_noop("Russian")),
    ("sk", gettext_noop("Slovak")),
    ("sl", gettext_noop("Slovenian")),
    ("sq", gettext_noop("Albanian")),
    ("sr", gettext_noop("Serbian")),
    ("sv-se", gettext_noop("Swedish")),
    ("sw", gettext_noop("Swahili")),
    ("ta", gettext_noop("Tamil")),
    ("te", gettext_noop("Telugu")),
    ("th", gettext_noop("Thai")),
    ("tr", gettext_noop("Turkish")),
    ("tt", gettext_noop("Tatar")),
    ("udm", gettext_noop("Udmurt")),
    ("uk", gettext_noop("Ukrainian")),
    ("ur", gettext_noop("Urdu")),
    ("vi", gettext_noop("Vietnamese")),
    ("zh-cn", gettext_noop("Simplified Chinese")),
    ("zh-tw", gettext_noop("Traditional Chinese")),
)

from .locale import CATALOGS

LANGUAGES = tuple((code, name) for code, name in LANGUAGES if code in CATALOGS)

SUPPORTED_LANGUAGES = frozenset(CATALOGS)

SITE_ID = 1

# If you set this to False, Django will make some optimizations so as not
# to load the internationalization machinery.
USE_I18N = True

USE_TZ = True

# CAVEAT: If you're adding a middleware that modifies a response's content,
# and appears before CommonMiddleware, you must either reorder your middleware
# so that responses aren't modified after Content-Length is set, or have the
# response modifying middleware reset the Content-Length header.
# This is because CommonMiddleware Sets the Content-Length header for non-streaming responses.
APIGW_WARN_REQS = os.environ.get("SENTRY_APIGW_WARN_REQS", "").lower() in ("1", "true", "y", "yes")
MIDDLEWARE: tuple[str, ...] = (
    "csp.middleware.CSPMiddleware",
    "sentry.middleware.health.HealthCheck",
    "sentry.middleware.security.SecurityHeadersMiddleware",
    "sentry.middleware.env.SentryEnvMiddleware",
    "sentry.middleware.request_memory.RequestMemoryMiddleware",
    "sentry.middleware.proxy.SetRemoteAddrFromForwardedFor",
    "sentry.middleware.stats.RequestTimingMiddleware",
    "sentry.middleware.access_log.access_log_middleware",
    "sentry.middleware.stats.ResponseCodeMiddleware",
    "sentry.middleware.subdomain.SubdomainMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "sentry.middleware.auth.AuthenticationMiddleware",
    "sentry.middleware.suspended.SuspendedUserMiddleware",
    "sentry.middleware.viewer_context.ViewerContextMiddleware",
    "sentry.middleware.ai_agent.AIAgentMiddleware",
    "sentry.middleware.integrations.IntegrationControlMiddleware",
    "sentry.hybridcloud.apigateway.middleware.ApiGatewayMiddleware",
    "sentry.middleware.notification_tracking.NotificationTrackingMiddleware",
    "sentry.middleware.demo_mode_guard.DemoModeGuardMiddleware",
    "sentry.middleware.customer_domain.CustomerDomainMiddleware",
    "sentry.middleware.sudo.SudoMiddleware",
    "sentry.middleware.superuser.SuperuserMiddleware",
    "sentry.middleware.staff.StaffMiddleware",
    "sentry.middleware.locale.SentryLocaleMiddleware",
    "sentry.middleware.ratelimit.RatelimitMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "sentry.middleware.devtoolbar.DevToolbarAnalyticsMiddleware",
    "sentry.middleware.agent_discovery.AgentDiscoveryMiddleware",
)

ROOT_URLCONF = "sentry.conf.urls"

# TODO(joshuarli): Django 1.10 introduced this option, which restricts the size of a
# request body. We have some middleware in sentry.middleware.proxy that sets the
# Content Length to max uint32 in certain cases related to minidump.
# Once relay's fully rolled out, that can be deleted.
# Until then, the safest and easiest thing to do is to disable this check
# to leave things the way they were with Django <1.9.
DATA_UPLOAD_MAX_MEMORY_SIZE: int | None = None

TEMPLATES: list[TemplatesSetting] = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [os.path.join(PROJECT_ROOT, "templates")],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "django.template.context_processors.csrf",
                "django.template.context_processors.request",
            ]
        },
    }
]

SENTRY_HYBRIDCLOUD_OUTBOX_MODELS: Mapping[str, list[str]] = {
    "CONTROL": ["sentry.ControlOutbox"],
    "CELL": ["sentry.CellOutbox"],
}

# Do not modify reordering
# The applications listed first in INSTALLED_APPS have precedence
INSTALLED_APPS: tuple[str, ...] = (
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.humanize",
    "django.contrib.messages",
    "django.contrib.postgres",
    "django.contrib.sessions",
    "django.contrib.sites",
    "drf_spectacular",
    "crispy_forms",
    "rest_framework",
    "sentry",
    "sentry.analytics",
    "sentry.auth_v2",
    "sentry.incidents.apps.Config",
    "sentry.deletions",
    "sentry.discover",
    "sentry.analytics.events",
    "sentry.services.nodestore",
    "sentry.users",
    "sentry.sentry_apps",
    "sentry.integrations",
    "sentry.notifications",
    "sentry.inbox",
    "sentry.flags",
    "sentry.monitors",
    "sentry.processing_errors",
    "sentry.uptime",
    "sentry.tempest",
    "sentry.ai_monitoring",
    "sentry.replays",
    "sentry.release_health",
    "sentry.search",
    "sentry.sentry_metrics",
    "sentry.sentry_metrics.indexer.postgres.apps.Config",
    "sentry.telemetry_classifiers",
    "sentry.snuba",
    "social_auth",
    "sudo",
    "sentry.eventstream",
    "sentry.auth.providers.google.apps.Config",
    "sentry.auth.providers.fly.apps.Config",
    "django.contrib.staticfiles",
    "sentry.issues.apps.Config",
    "sentry.feedback",
    "sentry.hybridcloud",
    "sentry.relocation",
    "sentry.remote_subscriptions.apps.Config",
    "sentry.data_secrecy",
    "sentry.workflow_engine",
    "sentry.explore",
    "sentry.investigations.apps.InvestigationsConfig",
    "sentry.notebooks.apps.NotebooksConfig",
    "sentry.seer_workflow_outputs.apps.SeerWorkflowOutputsConfig",
    "sentry.service_accounts.apps.ServiceAccountsConfig",
    "sentry.agent_handoff.apps.AgentHandoffConfig",
    "sentry.insights",
    "sentry.preprod",
    "sentry.releases",
    "sentry.timeseries_annotations",
    "sentry.seer",
    "sentry.scm",
    "sentry.cadence",
    "sentry.security",
)

# Silence internal hints from Django's system checks
SILENCED_SYSTEM_CHECKS = (
    # Django recommends to use OneToOneField over ForeignKey(unique=True)
    # however this changes application behavior in ways that break association
    # loading
    "fields.W342",
    # We have a "catch-all" react_page_view that we only want to match on URLs
    # ending with a `/` to allow APPEND_SLASHES to kick in for the ones lacking
    # the trailing slash. This confuses the warning as the regex is `/$` which
    # looks like it starts with a slash but it doesn't.
    "urls.W002",
    # Our own AuthenticationMiddleware suffices as a replacement for
    # django.contrib.auth.middleware.AuthenticationMiddleware; both add the
    # authenticated user to the HttpRequest which is what's needed here.
    "admin.E408",
    # This is fixed in Django@7c08f26bf0439c1ed593b51b51ad847f7e262bc1.
    # It's not our problem; refer to Django issue 32260.
    "urls.E007",
)

CSP_INCLUDE_NONCE_IN = [
    "script-src",
]

CSP_DEFAULT_SRC = [
    "'none'",
]
CSP_SCRIPT_SRC = [
    "'self'",
    "'unsafe-inline'",
    "'report-sample'",
    "'strict-dynamic'",  # Trust scripts loaded by nonce'd scripts
]
CSP_FONT_SRC = [
    "data:",
    "*",  # required for replays
]
CSP_CONNECT_SRC = [
    "'self'",
    "*.algolia.net",
    "*.algolianet.com",
    "*.algolia.io",
    "browser.sentry-cdn.com",
]
CSP_FRAME_ANCESTORS = [
    "'none'",
]
CSP_FRAME_SRC = [
    "demo.arcade.software",
]
CSP_OBJECT_SRC = [
    "'none'",
]
CSP_WORKER_SRC = [
    "'self'",  # service worker
    "blob:",  # session replay workers
]
CSP_BASE_URI = [
    "'none'",
]
CSP_STYLE_SRC = [
    "'unsafe-inline'",
    "*",  # required for replays
]
CSP_IMG_SRC = [
    "blob:",
    "data:",
    "*",  # required for replays
]
CSP_MEDIA_SRC = [
    "*",  # required for replays
]

if ENVIRONMENT == "development":
    CSP_SCRIPT_SRC += [
        "'unsafe-eval'",
    ]
    CSP_CONNECT_SRC += [
        "ws://127.0.0.1:8000",
        "http://localhost:8969/stream",
        "webpack-internal:",
    ]

# Before enforcing Content Security Policy, we recommend creating a separate
# Sentry project and collecting CSP violations in report only mode:
# https://docs.sentry.io/product/security-policy-reporting/

# Point this parameter to your Sentry installation:
# CSP_REPORT_URI = "https://example.com/api/{PROJECT_ID}/security/?sentry_key={SENTRY_KEY}"

# To enforce CSP (block violated resources), update the following parameter to False
CSP_REPORT_ONLY = True

COOP_ENABLED = False
COOP_REPORT_ONLY = True
COOP_REPORT_TO: str | None = None

NEL_REPORT_TO: str | None = None
NEL_SUCCESS_FRACTION = 0.0
NEL_FAILURE_FRACTION = 1.0

TRUSTED_TYPES_ENABLED = False
TRUSTED_TYPES_POLICIES: list[str] = []
TRUSTED_TYPES_REPORT_URI: str | None = None

REPORTING_ENDPOINTS: dict[str, str] = {}

STATIC_ROOT = os.path.realpath(os.path.join(PROJECT_ROOT, "static"))
STATIC_URL = "/_static/{version}/"
# webpack assets live at a different URL that is unversioned
# as we configure webpack to include file content based hash in the filename
STATIC_FRONTEND_APP_URL = "/_static/dist/"

# URL origin from where the static files are served.
STATIC_ORIGIN: str | None = None

# The webpack output directory
STATICFILES_DIRS = [
    os.path.join(STATIC_ROOT, "sentry", "dist"),
]

# various middleware will use this to identify resources which should not access
# cookies
ANONYMOUS_STATIC_PREFIXES = (
    "/_static/",
    "/avatar/",
    "/organization-avatar/",
    "/team-avatar/",
    "/project-avatar/",
    "/js-sdk-loader/",
)

STATICFILES_FINDERS = (
    "django.contrib.staticfiles.finders.FileSystemFinder",
    "django.contrib.staticfiles.finders.AppDirectoriesFinder",
)

ASSET_VERSION = 0

# setup a default media root to somewhere useless
MEDIA_ROOT = "/tmp/sentry-files"
MEDIA_URL = "_media/"

LOCALE_PATHS = (os.path.join(PROJECT_ROOT, "locale"),)

CSRF_FAILURE_VIEW = "sentry.web.frontend.csrf_failure.view"
CSRF_COOKIE_NAME = "sc"

# Auth configuration

from django.urls import reverse_lazy

LOGIN_REDIRECT_URL: _StrOrPromise = reverse_lazy("sentry-login-redirect")
LOGIN_URL: _StrOrPromise = reverse_lazy("sentry-login")

AUTHENTICATION_BACKENDS = (
    "sentry.utils.auth.EmailAuthBackend",
    # The following authentication backends are used by social auth only.
    # We don't use them for user authentication.
    "social_auth.backends.asana.AsanaBackend",
    "social_auth.backends.github.GithubBackend",
    "social_auth.backends.bitbucket.BitbucketBackend",
    "social_auth.backends.visualstudio.VisualStudioBackend",
)

AUTH_PASSWORD_VALIDATORS: list[dict[str, Any]] = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": 8},
    },
    {
        "NAME": "sentry.auth.password_validation.MaximumLengthValidator",
        "OPTIONS": {"max_length": 256},
    },
    {
        "NAME": "django.contrib.auth.password_validation.CommonPasswordValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.NumericPasswordValidator",
    },
    {
        "NAME": "sentry.auth.password_validation.PwnedPasswordsValidator",
        "OPTIONS": {"threshold": 20},
    },
]

SOCIAL_AUTH_USER_MODEL = AUTH_USER_MODEL = "sentry.User"

SESSION_ENGINE = "django.contrib.sessions.backends.signed_cookies"
SESSION_COOKIE_NAME = "sentrysid"

# setting SESSION_COOKIE_SAMESITE to None below for now because
# Django's default in 2.1 now `Lax`.
# this breaks certain IDP flows where we need cookies sent to us on a redirected POST
# request, and `Lax` doesnt permit this.
# See here: https://docs.djangoproject.com/en/2.1/ref/settings/#session-cookie-samesite
SESSION_COOKIE_SAMESITE: Literal["Strict", "Lax", None] = None

BITBUCKET_CONSUMER_KEY = ""
BITBUCKET_CONSUMER_SECRET = ""

ASANA_CLIENT_ID = ""
ASANA_CLIENT_SECRET = ""

VISUALSTUDIO_APP_ID = ""
VISUALSTUDIO_APP_SECRET = ""
VISUALSTUDIO_CLIENT_SECRET = ""
VISUALSTUDIO_SCOPES = ["vso.work_write", "vso.project", "vso.code", "vso.release"]

# Linear integration (OAuth app credentials)
LINEAR_CLIENT_ID = ""
LINEAR_CLIENT_SECRET = ""

# Supabase integration (OAuth app credentials)
SUPABASE_FOR_SEER_CLIENT_ID = ""
SUPABASE_FOR_SEER_CLIENT_SECRET = ""

# PlanetScale integration (OAuth app credentials)
PLANETSCALE_FOR_SEER_CLIENT_ID = ""
PLANETSCALE_FOR_SEER_CLIENT_SECRET = ""

SOCIAL_AUTH_PIPELINE = (
    "social_auth.backends.pipeline.user.get_username",
    "social_auth.backends.pipeline.social.social_auth_user",
    "social_auth.backends.pipeline.associate.associate_by_email",
    "social_auth.backends.pipeline.misc.save_status_to_session",
    "social_auth.backends.pipeline.social.associate_user",
    "social_auth.backends.pipeline.social.load_extra_data",
    "social_auth.backends.pipeline.user.update_user_details",
    "social_auth.backends.pipeline.misc.save_status_to_session",
)
SOCIAL_AUTH_REVOKE_TOKENS_ON_DISCONNECT = True
SOCIAL_AUTH_LOGIN_REDIRECT_URL = "/account/settings/identities/"
SOCIAL_AUTH_ASSOCIATE_ERROR_URL = SOCIAL_AUTH_LOGIN_REDIRECT_URL

INITIAL_CUSTOM_USER_MIGRATION = "0108_fix_user"

# Protect login/registration endpoints during development phase
AUTH_V2_SECRET = os.environ.get("AUTH_V2_SECRET", None)

# Used when signing signup email-verification links
SIGNUP_VERIFICATION_EMAIL_SALT = os.environ.get(
    "SIGNUP_VERIFICATION_EMAIL_SALT", "signup-verification-email-salt"
)

# Auth engines and the settings required for them to be listed
AUTH_PROVIDERS = {
    "github": ("GITHUB_APP_ID", "GITHUB_API_SECRET"),
    "bitbucket": ("BITBUCKET_CONSUMER_KEY", "BITBUCKET_CONSUMER_SECRET"),
    "asana": ("ASANA_CLIENT_ID", "ASANA_CLIENT_SECRET"),
    "visualstudio": (
        "VISUALSTUDIO_APP_ID",
        "VISUALSTUDIO_APP_SECRET",
        "VISUALSTUDIO_CLIENT_SECRET",
    ),
}

AUTH_PROVIDER_LABELS = {
    "github": "GitHub",
    "bitbucket": "Bitbucket",
    "asana": "Asana",
    "visualstudio": "Visual Studio",
}

import random


def SOCIAL_AUTH_DEFAULT_USERNAME() -> str:
    return random.choice(["Darth Vader", "Obi-Wan Kenobi", "R2-D2", "C-3PO", "Yoda"])


SOCIAL_AUTH_PROTECTED_USER_FIELDS = ["email"]
SOCIAL_AUTH_FORCE_POST_DISCONNECT = True

# Hybrid cloud multi-silo configuration #

# Defined by `sentry devserver` to enable siloed local development
SILO_DEVSERVER = os.environ.get("SENTRY_SILO_DEVSERVER", False)

# Which silo this instance runs as (CONTROL|REGION|MONOLITH|None) are the expected values
SILO_MODE = os.environ.get("SENTRY_SILO_MODE", None)

# This supersedes SENTRY_SINGLE_TENANT and SENTRY_SELF_HOSTED.
# An enum is better because there shouldn't be multiple "modes".
SENTRY_MODE = SentryMode.SELF_HOSTED

# If this instance is a cell silo, which cell is it running in?
SENTRY_LOCAL_CELL = os.environ.get("SENTRY_REGION", None)

# Returns the customer single tenant ID.
CUSTOMER_ID = os.environ.get("CUSTOMER_ID", None)

# List of the available cells (e.g. "us1", "us2", "de1")
SENTRY_CELLS: list[CellConfig] = []

# Mapping of localities (e.g. "us", "de") to their constituent cells (e.g. "us1", "us2")
SENTRY_LOCALITIES: list[LocalityConfig] = []

# Shared secret used to sign cross-region RPC requests.
RPC_SHARED_SECRET: list[str] | None = None

# Timeout for RPC requests between regions
RPC_TIMEOUT = 5.0

# TODO: Replace both of these secrets with mutual TLS and simplify our rpc channels.
# Shared secret used to sign cross-region RPC requests from the seer microservice.
SEER_RPC_SHARED_SECRET: list[str] | None = None
# Shared secret used to sign cross-region RPC requests to the seer microservice.
SEER_API_SHARED_SECRET: str = ""

# TTL in seconds for ViewerContext JWT tokens.
VIEWER_CONTEXT_JWT_TTL: int = 900

# Sign requests to the SCM RPC endpoint
# First element is used to sign requests; request is accepted if signed with any element in the list.
SCM_RPC_SHARED_SECRET: list[str] | None = None

# Ed25519 public keys, as SubjectPublicKeyInfo PEM strings, that verify the grants Seer signs for
# the SCM git endpoint. Only Seer holds a private key, so these aren't secret. A grant is accepted
# if any listed key verifies it. To rotate, add the new public key here, switch Seer to the new
# private key, wait 15 minutes for its old grants to expire, then remove the old public key.
SCM_GIT_GRANT_PUBLIC_KEYS: list[str] = []

# Shared secret used to sign cross-region RPC requests from the launchpad microservice.
LAUNCHPAD_RPC_SHARED_SECRET: list[str] | None = None
if (val := os.environ.get("LAUNCHPAD_RPC_SHARED_SECRET")) is not None:
    LAUNCHPAD_RPC_SHARED_SECRET = [s.strip() for s in val.split(",") if s.strip()]

# The protocol, host and port for control silo
# Usecases include sending requests to the Integration Proxy Endpoint and RPC requests.
SENTRY_CONTROL_ADDRESS: str | None = os.environ.get("SENTRY_CONTROL_ADDRESS", None)

# Fallback cell name for monolith deployments
# This cell name is also used by the ApiGateway to proxy org-less region
# requests.
SENTRY_FALLBACK_CELL: str = "--monolith--"

# The key used for generating or verifying the HMAC signature for Integration Proxy Endpoint requests.
SENTRY_SUBNET_SECRET = os.environ.get("SENTRY_SUBNET_SECRET", None)


# We prefer using crontab, as the time for timedelta will reset on each deployment.
TIMEDELTA_ALLOW_LIST = {
    "cadence-tick",
    "outage-detector-detect",
    "deliver-from-outbox-control",
    "deliver-webhooks-control",
    "flush-buffers",
    "flush-delayed-workflows",
    "sync-options",
    "sync-options-control",
    "schedule-digests",
    "snuba-broken-subscription-recheck",
}

BGTASKS: dict[str, BgTaskConfig] = {
    "sentry.bgtasks.clean_dsymcache:clean_dsymcache": {
        "interval": 5 * 60,
        "roles": ["worker"],
    },
}

# Settings for encrypted database fields.
DATABASE_ENCRYPTION_SETTINGS: EncryptedFieldSettings = {
    "method": "plaintext",
    "fernet_primary_key_id": os.getenv("DATABASE_ENCRYPTION_FERNET_PRIMARY_KEY_ID"),
    "fernet_keys_location": os.getenv("DATABASE_ENCRYPTION_FERNET_KEYS_LOCATION"),
}


#######################
# Taskworker settings #
#######################

# If true, tasks will be run immediately.
# Used primarily in tests.
TASKWORKER_ALWAYS_EAGER = False

# Shared secrets used to sign RPC requests to taskbrokers
# The first secret is used for signing.
# Environment variable is expected to be a JSON encoded list
TASKWORKER_SHARED_SECRET = os.getenv("TASKWORKER_SHARED_SECRET")

TASKWORKER_ROUTER: str = "sentry.taskworker.adapters.SentryRouter"

# Expected to be a JSON encoded dictionary of namespace:topic
TASKWORKER_ROUTES = os.getenv("TASKWORKER_ROUTES")

# The topic a namespace produces to when it is not explicitly routed via
# TASKWORKER_ROUTES. When unset, region silos fall back to the `taskworker`
# topic (control silos always use `taskworker-control`). Set per-region to make
# a different pool the catch-all, e.g. `taskworker-push` in s4s2.
TASKWORKER_DEFAULT_TOPIC = os.getenv("TASKWORKER_DEFAULT_TOPIC")

# The list of modules that workers will import after starting up
# Taskworkers need to import task modules to make tasks
# accessible to the worker.
# This list includes all tasks even if they are imported transitively by other modules.
TASKWORKER_IMPORTS: tuple[str, ...] = (
    "sentry.ai_monitoring.tasks",
    "sentry.anomaly_detection.schedule",
    "sentry.cadence.tasks",
    "sentry.conduit.tasks",
    "sentry.data_export.tasks",
    "sentry.debug_files.objectstore_migration.tasks",
    "sentry.debug_files.tasks",
    "sentry.deletions.tasks.groups",
    "sentry.deletions.tasks.hybrid_cloud",
    "sentry.deletions.tasks.nodestore",
    "sentry.deletions.tasks.scheduled",
    "sentry.deletions.tasks.seer",
    "sentry.demo_mode.tasks",
    "sentry.outage_detector.detector_tasks",
    "sentry.outage_detector.domain_tasks",
    "sentry.dynamic_sampling.per_org.feature_cache",
    "sentry.dynamic_sampling.per_org.scheduler",
    "sentry.feedback.tasks.spam_shadow",
    "sentry.feedback.tasks.update_user_reports",
    "sentry.hybridcloud.tasks.deliver_from_outbox",
    "sentry.hybridcloud.tasks.deliver_webhooks",
    "sentry.hybridcloud.tasks.webhook_backlog_metrics",
    "sentry.inbox.event_retention",
    "sentry.inbox.item_retention",
    "sentry.ingest.consumer.simple_event",
    "sentry.ingest.transaction_clusterer.tasks",
    "sentry.integrations.bitbucket.tasks",
    "sentry.integrations.bitbucket_server.tasks",
    "sentry.integrations.data_forwarding.tasks",
    "sentry.integrations.github.tasks.link_all_repos",
    "sentry.integrations.github.tasks.pr_comment",
    "sentry.integrations.github.tasks.query_commit_author_public_emails",
    "sentry.integrations.github.tasks.sync_repos",
    "sentry.integrations.github.tasks.sync_repos_on_install_change",
    "sentry.integrations.source_code_management.sync_repos",
    "sentry.integrations.gitlab.tasks",
    "sentry.integrations.jira.tasks",
    "sentry.integrations.slack.tasks.link_slack_user_identities",
    "sentry.integrations.slack.tasks.post_message",
    "sentry.integrations.slack.tasks.send_notifications_on_activity",
    "sentry.integrations.source_code_management.tasks",
    "sentry.integrations.tasks.create_comment",
    "sentry.integrations.tasks.kick_off_status_syncs",
    "sentry.integrations.tasks.migrate_repo",
    "sentry.integrations.tasks.sync_assignee_outbound",
    "sentry.integrations.tasks.sync_status_inbound",
    "sentry.integrations.tasks.sync_status_outbound",
    "sentry.integrations.tasks.update_comment",
    "sentry.integrations.vsts.tasks.kickoff_subscription_check",
    "sentry.integrations.vsts.tasks.subscription_check",
    "sentry.investigations.tasks",
    "sentry.issues.action_log.tasks",
    "sentry.issues.derived.tasks",
    "sentry.issues.escalating.forecasts",
    "sentry.issues.impact.tasks",
    "sentry.middleware.integrations.tasks",
    "sentry.models.counter",
    "sentry.monitors.tasks.clock_pulse",
    "sentry.monitors.tasks.detect_broken_monitor_envs",
    "sentry.notebooks.tasks",
    "sentry.notifications.platform.service",
    "sentry.notifications.utils.tasks",
    "sentry.preprod.size_analysis.tasks",
    "sentry.preprod.snapshots.tasks",
    "sentry.preprod.snapshots.zip_tasks",
    "sentry.preprod.tasks",
    "sentry.preprod.vcs.pr_comments.size_tasks",
    "sentry.preprod.vcs.pr_comments.snapshot_tasks",
    "sentry.preprod.vcs.pr_comments.tasks",
    "sentry.preprod.vcs.status_checks.size.tasks",
    "sentry.preprod.vcs.status_checks.snapshots.tasks",
    "sentry.pr_metrics.tasks",
    "sentry.processing_errors.tasks",
    "sentry.profiles.task",
    "sentry.release_health.tasks",
    "sentry.relocation.tasks.process",
    "sentry.relocation.tasks.transfer",
    "sentry.replays.data_export",
    "sentry.replays.tasks",
    "sentry.scm.private.ipc",
    "sentry.sentry_apps.tasks.sentry_apps",
    "sentry.sentry_apps.tasks.service_hooks",
    "sentry.sentry_apps.services.legacy_webhook.tasks",
    "sentry.seer.autofix.issue_summary",
    "sentry.seer.autofix.pr_iteration.feedback_reactions",
    "sentry.seer.code_review.webhooks.task",
    "sentry.seer.entrypoints.operator",
    "sentry.seer.entrypoints.slack.messaging",
    "sentry.seer.entrypoints.slack.tasks",
    "sentry.seer.workflows.scheduled",
    "sentry.seer.workflows.slack",
    "sentry.seer.workflows.tasks",
    "sentry.seer_workflow_outputs.tasks",
    "sentry.snuba.query_subscriptions.run",
    "sentry.snuba.tasks",
    "sentry.security.secret_scanning.tasks",
    "sentry.spans.consumers.process_segments.tasks",
    "sentry.tasks.activity",
    "sentry.tasks.assemble",
    "sentry.tasks.auth.auth",
    "sentry.tasks.auth.check_auth",
    "sentry.tasks.auth.cleanup_pending_users",
    "sentry.tasks.auto_ongoing_issues",
    "sentry.tasks.backfill_group_action_log",
    "sentry.tasks.backfill_pr_lifecycle_action_log",
    "sentry.tasks.auto_resolve_issues",
    "sentry.tasks.auto_source_code_config",
    "sentry.tasks.seer.autofix",
    "sentry.tasks.seer.pr_iteration",
    "sentry.tasks.beacon",
    "sentry.tasks.clear_expired_resolutions",
    "sentry.tasks.clear_expired_snoozes",
    "sentry.tasks.codeowners.code_owners_auto_sync",
    "sentry.tasks.codeowners.update_code_owners_schema",
    "sentry.tasks.collect_project_platforms",
    "sentry.tasks.commit_context",
    "sentry.tasks.commits",
    "sentry.tasks.console_platform_cleanup",
    "sentry.tasks.delete_pending_groups",
    "sentry.tasks.seer.delete_seer_grouping_records",
    "sentry.tasks.digests",
    "sentry.tasks.email",
    "sentry.tasks.files",
    "sentry.tasks.gpu_crash",
    "sentry.tasks.groupowner",
    "sentry.tasks.llm_issue_detection.detection",
    "sentry.tasks.llm_issue_detection",
    "sentry.tasks.maintain_issue_merge_and_unmerge_operations",
    "sentry.tasks.merge",
    "sentry.tasks.on_demand_metrics",
    "sentry.tasks.organization_contributors",
    "sentry.tasks.options",
    "sentry.tasks.ping",
    "sentry.tasks.post_process",
    "sentry.tasks.process_buffer",
    "sentry.tasks.refresh_unmerge_source",
    "sentry.tasks.relay",
    "sentry.tasks.ai_agent_monitoring",
    "sentry.tasks.release_registry",
    "sentry.tasks.reprocessing2",
    "sentry.tasks.run_merge_operation",
    "sentry.tasks.run_unmerge_operation",
    "sentry.tasks.scim.privilege_sync",
    "sentry.tasks.statistical_detectors",
    "sentry.tasks.store",
    "sentry.tasks.summaries.weekly_reports",
    "sentry.tasks.symbolication",
    "sentry.tasks.unmerge",
    "sentry.tasks.user_report",
    "sentry.tasks.weekly_escalating_forecast",
    "sentry.tempest.tasks",
    "sentry.uptime.autodetect.tasks",
    "sentry.uptime.consumers.tasks",
    "sentry.uptime.rdap.tasks",
    "sentry.uptime.subscriptions.tasks",
    "sentry.workflow_engine.tasks.delayed_workflows",
    "sentry.workflow_engine.tasks.health_check",
    "sentry.workflow_engine.tasks.workflows",
    "sentry.workflow_engine.tasks.seer_investigation",
    "sentry.workflow_engine.tasks.actions",
    "sentry.tasks.seer.explorer_index",
    "sentry.tasks.seer.context_engine_index",
    "sentry.tasks.seer.lightweight_rca_cluster",
    "sentry.tasks.seer.investigation",
    "sentry.tasks.seer.agentic_triage.cron",
    "sentry.tasks.seer.autofix_issue_data",
    "sentry.tasks.seer.backfill_supergroups_lightweight",
    "sentry.telemetry_classifiers.tasks",
    # Used for tests
    "sentry.taskworker.tasks.examples",
)


# Schedules for taskworker tasks to be spawned on.
TASKWORKER_REGION_SCHEDULES: ScheduleConfigMap = {
    "send-beacon": {
        "task": "selfhosted:sentry.tasks.send_beacon",
        "schedule": crontab("0", "*/1", "*", "*", "*"),
    },
    "backfill-bitbucket-repository-webhooks": {
        "task": "integrations:sentry.integrations.bitbucket.tasks.backfill_repository_webhooks",
        "schedule": crontab("15", "*", "*", "*", "*"),
    },
    "cadence-tick": {
        "task": "cadence:sentry.cadence.tasks.cadence_tick",
        "schedule": timedelta(seconds=10),
    },
    "cadence-sweep": {
        "task": "cadence:sentry.cadence.tasks.cadence_sweep",
        "schedule": crontab("*/1", "*", "*", "*", "*"),
    },
    "outage-detector-trim-domain-ranking": {
        "task": "outage_detector:sentry.outage_detector.domain_tasks.trim_domain_ranking",
        "schedule": crontab("0", "*/1", "*", "*", "*"),
    },
    "outage-detector-log-domain-ranking": {
        "task": "outage_detector:sentry.outage_detector.domain_tasks.log_domain_ranking",
        "schedule": crontab("0", "15", "*", "*", "*"),
    },
    "flush-buffers": {
        "task": "buffer:sentry.tasks.process_buffer.process_pending",
        "schedule": timedelta(seconds=10),
    },
    "outage-detector-detect": {
        "task": "outage_detector:sentry.outage_detector.detector_tasks.detect_dependency_outages",
        "schedule": timedelta(seconds=10),
    },
    "flush-delayed-workflows": {
        "task": "workflow_engine:sentry.workflow_engine.tasks.workflows.schedule_delayed_workflows",
        "schedule": timedelta(seconds=15),
    },
    "health-check-organization-detectors": {
        "task": "workflow_engine:sentry.workflow_engine.tasks.health_check.health_check_organization_detectors",
        "schedule": crontab("*/30", "*", "*", "*", "*"),
    },
    "schedule-anomaly-detectors": {
        "task": "workflow_engine:sentry.anomaly_detection.schedule.schedule_anomaly_detectors",
        "schedule": timedelta(minutes=1),
    },
    "cleanup-anomaly-detection-state": {
        "task": "workflow_engine:sentry.anomaly_detection.schedule.cleanup_anomaly_detection_state",
        "schedule": crontab("0", "*", "*", "*", "*"),
    },
    "resolve-stale-sourcemap-detectors": {
        "task": "workflow_engine:sentry.processing_errors.tasks.resolve_stale_sourcemap_detectors",
        "schedule": crontab("*/5", "*", "*", "*", "*"),
    },
    "sync-options": {
        "task": "options:sentry.tasks.options.sync_options",
        "schedule": timedelta(seconds=10),
    },
    "schedule-digests": {
        "task": "digests:sentry.tasks.digests.schedule_digests",
        "schedule": timedelta(seconds=30),
    },
    "monitors-clock-pulse": {
        "task": "crons:sentry.monitors.tasks.clock_pulse",
        "schedule": crontab("*/1", "*", "*", "*", "*"),
    },
    "monitors-detect-broken-monitor-envs": {
        "task": "crons:sentry.monitors.tasks.detect_broken_monitor_envs",
        "schedule": crontab("0", "15", "mon-fri", "*", "*"),
    },
    "clear-expired-snoozes": {
        "task": "issues:sentry.tasks.clear_expired_snoozes",
        "schedule": crontab("*/5", "*", "*", "*", "*"),
    },
    "maintain-issue-merge-and-unmerge-operations": {
        "task": "issues.merge:sentry.tasks.maintain_issue_merge_and_unmerge_operations",
        "schedule": timedelta(minutes=5),
    },
    "collect-project-platforms": {
        "task": "issues:sentry.tasks.collect_project_platforms",
        "schedule": crontab("0", "3", "*", "*", "*"),
    },
    "deliver-from-outbox": {
        "task": "hybridcloud:sentry.tasks.enqueue_outbox_jobs",
        "schedule": crontab("*/1", "*", "*", "*", "*"),
    },
    "deliver-group-action-log-outbox": {
        "task": "issues.action_log:sentry.issues.action_log.tasks.enqueue_group_action_log_outbox_jobs",
        "schedule": crontab("*/1", "*", "*", "*", "*"),
    },
    "update-user-reports": {
        "task": "issues:sentry.feedback.tasks.update_user_reports",
        "schedule": crontab("*/15", "*", "*", "*", "*"),
    },
    "schedule-auto-resolution": {
        "task": "issues:sentry.tasks.schedule_auto_resolution",
        "schedule": crontab("*/10", "*", "*", "*", "*"),
    },
    "schedule-deletions": {
        "task": "deletions:sentry.deletions.tasks.run_scheduled_deletions",
        "schedule": crontab("*/15", "*", "*", "*", "*"),
    },
    "reattempt-deletions": {
        "task": "deletions:sentry.deletions.tasks.reattempt_deletions",
        "schedule": crontab("0", "*/2", "*", "*", "*"),
    },
    "delete-pending-groups": {
        "task": "deletions:sentry.tasks.delete_pending_groups",
        # Runs every 6 hours (at 00:00, 06:00, 12:00, 18:00 UTC)
        "schedule": crontab("0", "*/6", "*", "*", "*"),
    },
    "schedule-weekly-organization-reports-new": {
        "task": "reports:sentry.tasks.summaries.weekly_reports.schedule_organizations",
        "schedule": crontab("0", "12", "sat", "*", "*"),
    },
    "schedule-hybrid-cloud-foreign-key-jobs": {
        "task": "deletions:sentry.deletions.tasks.hybrid_cloud.schedule_hybrid_cloud_foreign_key_jobs",
        "schedule": crontab("*/15", "*", "*", "*", "*"),
    },
    "monitor-release-adoption": {
        "task": "releasehealth:sentry.release_health.tasks.monitor_release_adoption",
        "schedule": crontab("0", "*", "*", "*", "*"),
    },
    "fetch-release-registry-data": {
        "task": "sdk:sentry.tasks.release_registry.fetch_release_registry_data",
        "schedule": crontab("*/5", "*", "*", "*", "*"),
    },
    "snuba-subscription-checker": {
        "task": "alerts:sentry.snuba.tasks.subscription_checker",
        "schedule": crontab("*/20", "*", "*", "*", "*"),
    },
    "snuba-broken-subscription-recheck": {
        "task": "alerts:sentry.snuba.tasks.schedule_broken_subscription_rechecks",
        "schedule": timedelta(minutes=15),
    },
    "uptime-subscription-checker": {
        "task": "uptime:sentry.uptime.tasks.subscription_checker",
        "schedule": crontab("*/10", "*", "*", "*", "*"),
    },
    "uptime-sync-stale-subscription-regions": {
        "task": "uptime:sentry.uptime.tasks.sync_stale_subscription_regions",
        "schedule": crontab("30", "*/1", "*", "*", "*"),
    },
    "uptime-broken-monitor-checker": {
        "task": "uptime:sentry.uptime.tasks.broken_monitor_checker",
        "schedule": crontab("0", "*/1", "*", "*", "*"),
    },
    "uptime-config-drift-dispatcher": {
        "task": "uptime:sentry.uptime.tasks.config_drift_dispatcher",
        "schedule": crontab("0", "*/1", "*", "*", "*"),
    },
    "poll_tempest": {
        "task": "tempest:sentry.tempest.tasks.poll_tempest",
        "schedule": crontab("*/1", "*", "*", "*", "*"),
    },
    "transaction-name-clusterer": {
        "task": "performance:sentry.ingest.transaction_clusterer.tasks.spawn_clusterers",
        "schedule": crontab("17", "*", "*", "*", "*"),
    },
    "dynamic-sampling-schedule-per-org-calculations": {
        "task": "telemetry-experience:sentry.dynamic_sampling.per_org.schedule_per_org_calculations",
        "schedule": timedelta(seconds=10),
    },
    "dynamic-sampling-cache-dynamic-sampling-feature-flags": {
        "task": "telemetry-experience:sentry.dynamic_sampling.per_org.cache_dynamic_sampling_feature_flags",
        "schedule": crontab("0", "*", "*", "*", "*"),
    },
    "telemetry-classifiers-schedule": {
        "task": "telemetry.classifiers:sentry.telemetry_classifiers.tasks.schedule_classifiers",
        "schedule": timedelta(minutes=1),
    },
    "weekly-escalating-forecast": {
        "task": "issues:sentry.tasks.weekly_escalating_forecast.run_escalating_forecast",
        "schedule": crontab("0", "0", "*", "*", "*"),
    },
    "schedule_auto_transition_to_ongoing": {
        "task": "issues:sentry.tasks.schedule_auto_transition_to_ongoing",
        "schedule": crontab("*/5", "*", "*", "*", "*"),
    },
    "statistical-detectors-detect-regressions": {
        "task": "performance:sentry.tasks.statistical_detectors.run_detection",
        "schedule": crontab("0", "*/1", "*", "*", "*"),
    },
    "statistical-detectors-detect-function-change-points": {
        "task": "profiling:sentry.tasks.statistical_detectors.detect_function_change_points",
        "schedule": crontab("0", "*/1", "*", "*", "*"),
    },
    "seer-expire-automation-executions": {
        "task": "seer:sentry.seer.workflows.tasks.expire_automation_executions",
        "schedule": crontab("*/15", "*", "*", "*", "*"),
    },
    "seer-explorer-index": {
        "task": "seer:sentry.tasks.seer_explorer_index.schedule_explorer_index",
        "schedule": crontab("0", "*/1", "*", "*", "*"),
    },
    "context-engine-index": {
        "task": "seer:sentry.tasks.seer.context_engine_index.schedule_context_engine_indexing_tasks",
        # Run Sunday, Wednesday. Offset by 30 minutes from seer-explorer-index to spread load
        "schedule": crontab("30", "*/1", "0,3", "*", "*"),
    },
    "index-sentry-knowledge": {
        "task": "seer:sentry.tasks.seer.context_engine_index.index_sentry_knowledge",
        # Run once a month at midnight
        "schedule": crontab("0", "0", "*", "1", "*"),
    },
    "seer-expire-workflow-runs": {
        "task": "seer:sentry.tasks.seer.investigation.expire_workflow_runs",
        "schedule": crontab("*/5", "*", "*", "*", "*"),
    },
    "seer-recover-workflow-nodes": {
        "task": "seer:sentry.tasks.seer.investigation.recover_workflow_nodes",
        "schedule": crontab("*", "*", "*", "*", "*"),
    },
    "seer-night-shift": {
        "task": "seer:sentry.tasks.seer.night_shift.schedule_night_shift",
        # Run every 12 hours, at 10:00 and 22:00 UTC
        "schedule": crontab("0", "10,22", "*", "*", "*"),
    },
    "issues-scheduled-impact-assessments": {
        "task": "seer:sentry.issues.impact.tasks.schedule_impact_assessments",
        # Every hour, on the hour
        "schedule": crontab("0", "*", "*", "*", "*"),
    },
    "seer-autofix-issue-data-judging": {
        "task": "seer:sentry.tasks.seer.autofix_issue_data.schedule_judging",
        # Twice daily at 08:00 and 20:00 PST (16:00 and 04:00 UTC)
        "schedule": crontab("0", "4,16", "*", "*", "*"),
    },
    "pr-metrics-reap-stuck-judge-verdicts": {
        "task": "seer.code_review:sentry.pr_metrics.tasks.reap_stuck_judge_verdicts",
        # Run once a day at 04:00 UTC, off-peak.
        "schedule": crontab("0", "4", "*", "*", "*"),
    },
    "uptime-detection-scheduler": {
        "task": "uptime:sentry.uptime.detectors.tasks.schedule_detections",
        "schedule": crontab("*/1", "*", "*", "*", "*"),
    },
    "demo_mode_sync_debug_artifacts": {
        "task": "demomode:sentry.demo_mode.tasks.sync_debug_artifacts",
        "schedule": crontab("0", "*/1", "*", "*", "*"),
    },
    "pr-metrics-detect-stale": {
        "task": "seer.code_review:sentry.pr_metrics.tasks.detect_stale_pull_requests",
        "schedule": crontab("0", "2", "*", "*", "*"),
    },
    "pr-metrics-sweep-unattributed-activity": {
        "task": "seer.code_review:sentry.pr_metrics.tasks.sweep_unattributed_pr_activity",
        # Hourly rather than daily: the sweep has to keep pace with inbound PR
        # webhooks, and small frequent batches are gentler than one daily surge.
        "schedule": crontab("20", "*", "*", "*", "*"),
    },
    "autofix-sweep-pr-iteration-details": {
        "task": "seer:sentry.tasks.autofix.sweep_pr_iteration_details",
        # Hourly: the task discards iteration rows more than a day old, so it
        # must be regular, not prompt.
        "schedule": crontab("40", "*", "*", "*", "*"),
    },
    "relocation-find-transfer-region": {
        "task": "relocation:sentry.relocation.transfer.find_relocation_transfer_region",
        "schedule": crontab("*/5", "*", "*", "*", "*"),
    },
    "fetch-ai-model-metadata": {
        "task": "ai_agent_monitoring:sentry.tasks.ai_agent_monitoring.fetch_ai_model_metadata",
        "schedule": crontab("*/30", "*", "*", "*", "*"),
    },
    "preprod-detect-expired-artifacts": {
        "task": "preprod.size:sentry.preprod.tasks.detect_expired_preprod_artifacts",
        "schedule": crontab("*/30", "*", "*", "*", "*"),
    },
    "heal-stale-derived-data": {
        "task": "issues:sentry.issues.derived.tasks.heal_stale_derived_data",
        "schedule": crontab("*/10", "*", "*", "*", "*"),
    },
}

TASKWORKER_CONTROL_SCHEDULES: ScheduleConfigMap = {
    "check-auth": {
        "task": "auth.control:sentry.tasks.check_auth",
        "schedule": crontab("*/1", "*", "*", "*", "*"),
    },
    "sync-options-control": {
        "task": "options.control:sentry.tasks.options.sync_options_control",
        "schedule": timedelta(seconds=10),
    },
    "deliver-from-outbox-control": {
        "task": "hybridcloud.control:sentry.tasks.enqueue_outbox_jobs_control",
        "schedule": timedelta(seconds=10),
    },
    "schedule-deletions-control": {
        "task": "deletions.control:sentry.deletions.tasks.run_scheduled_deletions_control",
        "schedule": crontab("*/15", "*", "*", "*", "*"),
    },
    "reattempt-deletions-control": {
        "task": "deletions.control:sentry.deletions.tasks.reattempt_deletions_control",
        "schedule": crontab("0", "*/2", "*", "*", "*"),
    },
    "schedule-hybrid-cloud-foreign-key-jobs-control": {
        "task": "deletions.control:sentry.deletions.tasks.hybrid_cloud.schedule_hybrid_cloud_foreign_key_jobs_control",
        "schedule": crontab("*/15", "*", "*", "*", "*"),
    },
    "find-stale-jira-forge-tokens": {
        "task": "integrations.control:sentry.integrations.jira.tasks.find_stale_forge_tokens",
        "schedule": crontab("0", "6", "*", "*", "*"),
    },
    "find-stale-bitbucket-forge-tokens": {
        "task": "integrations.control:sentry.integrations.bitbucket.tasks.find_stale_forge_tokens",
        "schedule": crontab("0", "6", "*", "*", "*"),
    },
    "schedule-vsts-integration-subscription-check": {
        "task": "integrations.control:sentry.integrations.vsts.tasks.kickoff_vsts_subscription_check",
        "schedule": crontab("0", "*/6", "*", "*", "*"),
    },
    "deliver-webhooks-control": {
        "task": "hybridcloud.control:sentry.hybridcloud.tasks.deliver_webhooks.schedule_webhook_delivery",
        "schedule": timedelta(seconds=10),
    },
    "webhook-backlog-metrics-control": {
        "task": "hybridcloud.control:sentry.hybridcloud.tasks.webhook_backlog_metrics.record_webhook_backlog_metrics",
        "schedule": timedelta(seconds=60),
    },
    "webhook-mailbox-depth-metrics-control": {
        "task": "hybridcloud.control:sentry.hybridcloud.tasks.webhook_backlog_metrics.record_mailbox_depth_metrics",
        "schedule": timedelta(minutes=5),
    },
    "relocation-find-transfer-control": {
        "task": "relocation.control:sentry.relocation.transfer.find_relocation_transfer_control",
        "schedule": crontab("*/5", "*", "*", "*", "*"),
    },
    "fetch-release-registry-data-control": {
        "task": "sdk.control:sentry.tasks.release_registry.fetch_release_registry_data_control",
        "schedule": crontab("*/5", "*", "*", "*", "*"),
    },
    "scm-repo-sync-beat": {
        "task": "integrations.control:sentry.integrations.source_code_management.sync_repos.scm_repo_sync_beat",
        "schedule": timedelta(minutes=1),
    },
    "cleanup-pending-users": {
        "task": "auth.control:sentry.tasks.auth.cleanup_pending_users",
        "schedule": crontab("0", "*/1", "*", "*", "*"),
    },
    "requeue-stale-partner-findings": {
        "task": "auth.control:sentry.security.secret_scanning.tasks.requeue_stale_partner_findings",
        "schedule": crontab("*/10", "*", "*", "*", "*"),
    },
    "report-overdue-partner-findings": {
        "task": "auth.control:sentry.security.secret_scanning.tasks.report_overdue_partner_findings",
        "schedule": crontab("0", "14", "*", "*", "*"),
    },
    "cleanup-partner-findings": {
        "task": "auth.control:sentry.security.secret_scanning.tasks.cleanup_partner_findings",
        "schedule": crontab("30", "3", "*", "*", "*"),
    },
}

if SILO_MODE == "CONTROL":
    TASKWORKER_SCHEDULES = TASKWORKER_CONTROL_SCHEDULES
elif SILO_MODE == "REGION":
    TASKWORKER_SCHEDULES = TASKWORKER_REGION_SCHEDULES
else:
    TASKWORKER_SCHEDULES = {
        **TASKWORKER_CONTROL_SCHEDULES,
        **TASKWORKER_REGION_SCHEDULES,
    }

# Sentry logs to two major places: stdout, and its internal project.
# To disable logging to the internal project, add a logger whose only
# handler is 'console' and disable propagating upwards.
# Additionally, Sentry has the ability to override logger levels by
# providing the cli with -l/--loglevel or the SENTRY_LOG_LEVEL env var.
# The loggers that it overrides are root and any in LOGGING.overridable.
# Be very careful with this in a production system
LOGGING: LoggingConfig = {
    "default_level": "INFO",
    "version": 1,
    "disable_existing_loggers": True,
    "handlers": {
        "null": {"class": "logging.NullHandler"},
        "console": {"class": "sentry.logging.handlers.StructLogHandler"},
        # This `internal` logger is separate from the `Logging` integration in the SDK. Since
        # we have this to record events, in `sdk.py` we set the integration's `event_level` to
        # None, so that it records breadcrumbs for all log calls but doesn't send any events.
        "internal": {
            "level": "ERROR",
            "class": "sentry_sdk.integrations.logging.EventHandler",
        },
        "metrics": {
            "level": "WARNING",
            "filters": ["important_django_request"],
            "class": "sentry.logging.handlers.MetricsLogHandler",
        },
        "django_internal": {
            "level": "WARNING",
            "filters": ["important_django_request"],
            "class": "sentry_sdk.integrations.logging.EventHandler",
        },
    },
    "filters": {
        "important_django_request": {
            "()": "sentry.logging.handlers.MessageContainsFilter",
            "contains": ["CSRF"],
        }
    },
    "root": {"level": "NOTSET", "handlers": ["console", "internal"]},
    # LOGGING.overridable is a list of loggers including root that will change
    # based on the overridden level defined above.
    "overridable": ["sentry"],
    "loggers": {
        "sentry": {"level": "INFO"},
        "sentry.files": {"level": "WARNING"},
        "sentry.minidumps": {"handlers": ["internal"], "propagate": False},
        "sentry.reprocessing": {"handlers": ["internal"], "propagate": False},
        "sentry.interfaces": {"handlers": ["internal"], "propagate": False},
        # This only needs to go to Sentry for now.
        "sentry.similarity": {"handlers": ["internal"], "propagate": False},
        "sentry.errors": {"handlers": ["console"], "propagate": False},
        "sentry_sdk.errors": {
            "handlers": ["console"],
            "level": "INFO",
            "propagate": False,
        },
        "sentry.rules": {"handlers": ["console"], "propagate": False},
        "sentry.profiles": {"level": "INFO"},
        "multiprocessing": {
            "handlers": ["console"],
            # https://github.com/celery/celery/commit/597a6b1f3359065ff6dbabce7237f86b866313df
            # This commit has not been rolled into any release and leads to a
            # large amount of errors when working with postgres.
            "level": "CRITICAL",
            "propagate": False,
        },
        "arroyo": {"level": "INFO", "handlers": ["console"], "propagate": False},
        "taskbroker_client": {
            "level": "INFO",
            "handlers": ["console", "internal"],
            "propagate": False,
        },
        # Configure grpc explicitly so its errors aren't dropped by disable_existing_loggers.
        "grpc": {"level": "ERROR", "handlers": ["console"], "propagate": False},
        "static_compiler": {"level": "INFO"},
        "django.request": {
            "level": "WARNING",
            "handlers": ["console", "metrics", "django_internal"],
            "propagate": False,
        },
        "toronado": {"level": "ERROR", "handlers": ["null"], "propagate": False},
        "toronado.cssutils": {"level": "ERROR", "handlers": ["null"], "propagate": False},
        "CSSUTILS": {"level": "ERROR", "handlers": ["null"], "propagate": False},
        "urllib3.connectionpool": {
            "level": "ERROR",
            "handlers": ["console"],
            "propagate": False,
        },
        "boto3": {"level": "WARNING", "handlers": ["console"], "propagate": False},
        "botocore": {"level": "WARNING", "handlers": ["console"], "propagate": False},
        "rediscluster": {"level": "WARNING", "handlers": ["console"], "propagate": False},
    },
}

# django-rest-framework

REST_FRAMEWORK = {
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": [
        "rest_framework.parsers.JSONParser",
        "rest_framework.parsers.MultiPartParser",
        "rest_framework.parsers.FormParser",
    ],
    "TEST_REQUEST_DEFAULT_FORMAT": "json",
    "DEFAULT_PERMISSION_CLASSES": ("sentry.api.permissions.NoPermission",),
    "EXCEPTION_HANDLER": "sentry.api.handlers.custom_exception_handler",
    "DEFAULT_SCHEMA_CLASS": "sentry.apidocs.schema.SentrySchema",
    "LIST_SERIALIZER_ERRORS_AS_DICT": False,
}


_OperationParameter = TypedDict("_OperationParameter", {"in": str, "required": NotRequired[bool]})


def custom_parameter_sort(parameter: _OperationParameter) -> tuple[str, int]:
    """
    Sort parameters by type then if the parameter is required or not.
    It should group path parameters first, then query parameters.
    In each group, required parameters should come before optional parameters.
    """
    param_type = parameter["in"]
    required = parameter.get("required", False)
    return param_type, 0 if required else 1


if os.environ.get("OPENAPIGENERATE", False):
    # The test response check bundles the deprecated docs itself, so it passes its own path.
    OLD_OPENAPI_JSON_PATH = os.environ.get(
        "SENTRY_OPENAPI_DEPRECATED_JSON", "tests/apidocs/openapi-deprecated.json"
    )
    from sentry.apidocs.build import OPENAPI_TAGS, get_old_json_components, get_old_json_paths

    SPECTACULAR_SETTINGS = {
        "APPEND_COMPONENTS": get_old_json_components(OLD_OPENAPI_JSON_PATH),
        "APPEND_PATHS": get_old_json_paths(OLD_OPENAPI_JSON_PATH),
        "AUTHENTICATION_WHITELIST": ["sentry.api.authentication.UserAuthTokenAuthentication"],
        "COMPONENT_SPLIT_PATCH": False,
        "COMPONENT_SPLIT_REQUEST": False,
        "CONTACT": {"email": "partners@sentry.io"},
        "DEFAULT_GENERATOR_CLASS": "sentry.apidocs.hooks.CustomGenerator",
        "DESCRIPTION": "Sentry Public API",
        "DISABLE_ERRORS_AND_WARNINGS": False,
        "ENUM_ADD_EXPLICIT_BLANK_NULL_CHOICE": False,
        # We override the default behavior to skip adding the choice name to the bullet point if
        # it's identical to the choice value by monkey patching build_choice_description_list.
        "ENUM_GENERATE_CHOICE_DESCRIPTION": True,
        "LICENSE": {
            "name": "Apache 2.0",
            "url": "http://www.apache.org/licenses/LICENSE-2.0.html",
        },
        "PARSER_WHITELIST": ["rest_framework.parsers.JSONParser"],
        "POSTPROCESSING_HOOKS": [
            "sentry.apidocs.hooks.custom_postprocessing_hook",
            "drf_spectacular.hooks.postprocess_schema_enum_id_removal",
            # Last, so the hooks above see full paths.
            "sentry.apidocs.hooks.relative_paths_hook",
        ],
        "PREPROCESSING_HOOKS": ["sentry.apidocs.hooks.custom_preprocessing_hook"],
        "SERVERS": [
            {
                # The path is the API base path; operation paths are relative to it.
                "url": f"https://{{region}}.sentry.io{api_base_path.API_BASE_PATH}",
                "variables": {
                    "region": {
                        "default": "us",
                        "description": "The data-storage-location for an organization",
                        "enum": ["us", "de"],
                    },
                },
            },
        ],
        "SORT_OPERATION_PARAMETERS": custom_parameter_sort,
        "TAGS": OPENAPI_TAGS,
        "TITLE": "API Reference",
        "TOS": "http://sentry.io/terms/",
        "VERSION": "v0",
    }

CRISPY_TEMPLATE_PACK = "bootstrap3"

# Sentry and internal client configuration

SENTRY_EARLY_FEATURES = {
    "organizations:profiling-global-suspect-functions": "Enable global suspect functions in profiling",
}

# NOTE: Features can have their default value set when calling
# `features.manager.add()`. Defining feature defaults here is deprecated.
# If you must add a feature here, please maintain alphabetical ordering
SENTRY_FEATURES: dict[str, bool | None] = {
    # NOTE: Don't add feature defaults down here! Please add a default to
    # the manager.add() call that defines the feature.
}

# Default time zone for localization in the UI.
# http://en.wikipedia.org/wiki/List_of_tz_zones_by_name
SENTRY_DEFAULT_TIME_ZONE = "UTC"

SENTRY_DEFAULT_LANGUAGE = "en"

# Should we send the beacon to the upstream server?
SENTRY_BEACON = True

# Instruct Sentry that this install intends to be run by a single organization
# and thus various UI optimizations should be enabled.
SENTRY_SINGLE_ORGANIZATION = False

# Login url (defaults to LOGIN_URL)
SENTRY_LOGIN_URL: str | None = None

# Default project ID (for internal errors)
SENTRY_PROJECT: int | None = 1
SENTRY_PROJECT_KEY: int | None = None

# Default organization to represent the Internal Sentry project.
# Used as a default when in SINGLE_ORGANIZATION mode.
SENTRY_ORGANIZATION: int | None = None

# Organization ID for granting superuser/staff privileges.
SUPERUSER_ORG_ID: int | None = None

# SCIM team slugs for managing privileged access.
# When set, adding/removing members from these teams will grant/revoke the corresponding privileges.
SENTRY_SCIM_STAFF_TEAM_SLUG: str | None = None
SENTRY_SCIM_SUPERUSER_READ_TEAM_SLUG: str | None = None
SENTRY_SCIM_SUPERUSER_WRITE_TEAM_SLUG: str | None = None

# Mapping of UserPermission strings to SCIM team slugs.
# Adding/removing members from these teams grants/revokes the corresponding UserPermission.
SENTRY_SCIM_PERMISSION_TEAM_SLUGS: dict[str, str] = {}

# Project ID for recording frontend (javascript) exceptions
SENTRY_FRONTEND_PROJECT: int | None = None
# DSN for the frontend to use explicitly, which takes priority
# over SENTRY_FRONTEND_PROJECT or SENTRY_PROJECT
SENTRY_FRONTEND_DSN: str | None = None

# Configuration for the JavaScript SDK's allowUrls option - defaults to ALLOWED_HOSTS
SENTRY_FRONTEND_WHITELIST_URLS: list[str] | None = None

# Configuration for the JavaScript SDK's tracePropagationTargets option - defaults to an empty array
SENTRY_FRONTEND_TRACE_PROPAGATION_TARGETS: list[str] | None = None

# ----
# APM config
# ----

# sample rate for transactions initiated from the frontend
SENTRY_FRONTEND_APM_SAMPLING: float = 1 if DEBUG else 0

# sample rate for transactions in the backend
SENTRY_BACKEND_APM_SAMPLING: float = 1 if DEBUG else 0

# Sample rate for symbolicate_event task transactions
SENTRY_SYMBOLICATE_EVENT_APM_SAMPLING: float = 1 if DEBUG else 0

# Sample rate for the process_event task transactions
SENTRY_PROCESS_EVENT_APM_SAMPLING: float = 1 if DEBUG else 0

# sample rate for relay's cache invalidation task
SENTRY_RELAY_TASK_APM_SAMPLING: float = 1 if DEBUG else 0

# sample rate for ingest consumer processing functions
SENTRY_INGEST_CONSUMER_APM_SAMPLING: float = 1 if DEBUG else 0

# sample rate for suspect commits task
SENTRY_SUSPECT_COMMITS_APM_SAMPLING: float = 1 if DEBUG else 0

# sample rate for post_process_group task
SENTRY_POST_PROCESS_GROUP_APM_SAMPLING: float = 1 if DEBUG else 0

# sample rate for all reprocessing tasks (except for the per-event ones)
SENTRY_REPROCESSING_APM_SAMPLING: float = 1 if DEBUG else 0

# sample rate for the ingest-replay-recordings task
SENTRY_REPLAY_RECORDINGS_CONSUMER_APM_SAMPLING: float = 0

# sample rate for the ingest-monitors per-check-in transaction
SENTRY_MONITORS_CHECKIN_APM_SAMPLING: float = 1 if DEBUG else 0

# ----
# end APM config
# ----

# Web Service
SENTRY_WEB_HOST = "127.0.0.1"
SENTRY_WEB_PORT = 9000
SENTRY_WEB_OPTIONS: dict[str, Any] = {}

# SMTP Service
SENTRY_SMTP_HOST = "127.0.0.1"
SENTRY_SMTP_PORT = 1025

SENTRY_INTERFACES = {
    "csp": "sentry.interfaces.security.Csp",
    "hpkp": "sentry.interfaces.security.Hpkp",
    "expectct": "sentry.interfaces.security.ExpectCT",
    "expectstaple": "sentry.interfaces.security.ExpectStaple",
    "nel": "sentry.interfaces.nel.Nel",
    "exception": "sentry.interfaces.exception.Exception",
    "logentry": "sentry.interfaces.message.Message",
    "request": "sentry.interfaces.http.Http",
    "sdk": "sentry.interfaces.sdk.Sdk",
    "stacktrace": "sentry.interfaces.stacktrace.Stacktrace",
    "template": "sentry.interfaces.template.Template",
    "user": "sentry.interfaces.user.User",
    "breadcrumbs": "sentry.interfaces.breadcrumbs.Breadcrumbs",
    "contexts": "sentry.interfaces.contexts.Contexts",
    "threads": "sentry.interfaces.threads.Threads",
    "debug_meta": "sentry.interfaces.debug_meta.DebugMeta",
    "spans": "sentry.interfaces.spans.Spans",
}

SENTRY_EMAIL_BACKEND_ALIASES = {
    "smtp": "django.core.mail.backends.smtp.EmailBackend",
    "dummy": "django.core.mail.backends.dummy.EmailBackend",
    "console": "django.core.mail.backends.console.EmailBackend",
    "preview": "sentry.utils.email.PreviewBackend",
}

SENTRY_FILESTORE_ALIASES = {
    "filesystem": "django.core.files.storage.FileSystemStorage",
    "s3": "sentry.services.filestore.s3.S3Boto3Storage",
    "gcs": "sentry.services.filestore.gcs.GoogleCloudStorage",
}

# set of backends that do not support needing SMTP mail.* settings
# This list is a bit fragile and hardcoded, but it's unlikely that
# a user will be using a different backend that also mandates SMTP
# credentials.
SENTRY_SMTP_DISABLED_BACKENDS = frozenset(
    (
        "django.core.mail.backends.dummy.EmailBackend",
        "django.core.mail.backends.console.EmailBackend",
        "django.core.mail.backends.locmem.EmailBackend",
        "django.core.mail.backends.filebased.EmailBackend",
        "sentry.utils.email.PreviewBackend",
    )
)

SENTRY_UPLOAD_RETRY_TIME = 60  # 1 min

# Should users without superuser permissions be allowed to
# make projects public
SENTRY_ALLOW_PUBLIC_PROJECTS = True

# Will an invite be sent when a member is added to an organization?
SENTRY_ENABLE_INVITES = True

# Origins allowed for session-based API access (via the Access-Control-Allow-Origin header)
SENTRY_ALLOW_ORIGIN: str | None = None

# Origins that are allowed to use credentials. This list is in addition
# to SENTRY_BASE_HOSTNAME, its locality subdomains, and its single-label
# subdomains not in SENTRY_NON_APP_SUBDOMAINS. See is_credentialed_origin.
ALLOWED_CREDENTIAL_ORIGINS: Sequence[str] = []

# Single-label subdomains of SENTRY_BASE_HOSTNAME served by something other
# than Sentry (marketing, status page, third parties). They never get
# credentialed CORS, even if an organization has the same slug.
SENTRY_NON_APP_SUBDOMAINS: frozenset[str] = frozenset()

# Buffer backend
SENTRY_BUFFER = "sentry.buffer.Buffer"
SENTRY_BUFFER_OPTIONS: dict[str, str] = {}

# Workflow Buffer backend
SENTRY_WORKFLOW_BUFFER_OPTIONS: dict[str, str] = {}

# Cache backend
# XXX: We explicitly require the cache to be configured as its not optional
# and causes serious confusion with the default django cache
SENTRY_CACHE: str | None = None
SENTRY_CACHE_OPTIONS: dict[str, Any] = {"is_default_cache": True}

# Attachment blob cache backend
SENTRY_ATTACHMENTS = "sentry.attachments.default.DefaultAttachmentCache"
SENTRY_ATTACHMENTS_OPTIONS: dict[str, str] = {}


# The internal Django cache is still used in many places
# TODO(dcramer): convert uses over to Sentry's backend
CACHES: dict[str, dict[str, Any]] = {
    "default": {"BACKEND": "django.core.cache.backends.dummy.DummyCache"}
}

# The cache version affects both Django's internal cache (at runtime) as well
# as Sentry's cache. This automatically overrides VERSION on the default
# CACHES backend.
CACHE_VERSION = 1

# Digests backend
SENTRY_DIGESTS = "sentry.digests.backends.dummy.DummyBackend"
SENTRY_DIGESTS_OPTIONS: dict[str, Any] = {}

# Quota backend
SENTRY_QUOTAS = "sentry.quotas.Quota"
SENTRY_QUOTA_OPTIONS: dict[str, str] = {}

# Partnership backend
SENTRY_PARTNERSHIPS = "sentry.partnerships.Partnership"
SENTRY_PARTNERSHIP_OPTIONS: dict[str, str] = {}

# Seer credit backend
SENTRY_SEER_CREDIT = "sentry.seer_credit.SeerCredit"
SENTRY_SEER_CREDIT_OPTIONS: dict[str, str] = {}

# Cache for Relay project configs
SENTRY_RELAY_PROJECTCONFIG_CACHE = "sentry.relay.projectconfig_cache.redis.RedisProjectConfigCache"
SENTRY_RELAY_PROJECTCONFIG_CACHE_OPTIONS: dict[str, str] = {}

# Which cache to use for debouncing cache updates to the projectconfig cache
SENTRY_RELAY_PROJECTCONFIG_DEBOUNCE_CACHE = (
    "sentry.relay.projectconfig_debounce_cache.base.ProjectConfigDebounceCache"
)
SENTRY_RELAY_PROJECTCONFIG_DEBOUNCE_CACHE_OPTIONS: dict[str, str] = {}

# Glob patterns for the custom-error inbound filter (Relay generic filters).
# Each entry is (exception_type, message); either may be None.
SENTRY_INBOUND_FILTER_CUSTOM_VALUES: list[tuple[str | None, str | None]] = []

# Rate limiting backend
SENTRY_RATELIMITER = "sentry.ratelimits.base.RateLimiter"
SENTRY_RATELIMITER_ENABLED = False
SENTRY_RATELIMITER_OPTIONS: dict[str, Any] = {}
SENTRY_RATELIMITER_DEFAULT = 999
SENTRY_CONCURRENT_RATE_LIMIT_DEFAULT = 999
ENFORCE_CONCURRENT_RATE_LIMITS = False

# Rate Limit Group Category Defaults
SENTRY_CONCURRENT_RATE_LIMIT_GROUP_CLI = 999
SENTRY_RATELIMITER_GROUP_CLI = 999

# Impersonation Rate Limiting
# Fixed rate limit applied during impersonation sessions (requests per second)
SENTRY_IMPERSONATION_RATE_LIMIT = 30

# The default value for project-level quotas
SENTRY_DEFAULT_MAX_EVENTS_PER_MINUTE: str | None = "90%"

# Snuba configuration
SENTRY_SNUBA = os.environ.get("SNUBA", "http://127.0.0.1:1218")
SENTRY_SNUBA_TIMEOUT = 30
SENTRY_SNUBA_CACHE_TTL_SECONDS = 60

# Node storage backend
SENTRY_NODESTORE = "sentry.services.nodestore.django.DjangoNodeStorage"
SENTRY_NODESTORE_OPTIONS: dict[str, Any] = {}

# Tag storage backend
SENTRY_TAGSTORE = os.environ.get("SENTRY_TAGSTORE", "sentry.tagstore.snuba.SnubaTagStorage")
SENTRY_TAGSTORE_OPTIONS: dict[str, Any] = {}

# Flag storage backend
SENTRY_FLAGSTORE = os.environ.get("SENTRY_FLAGSTORE", "sentry.tagstore.snuba.SnubaFlagStorage")
SENTRY_FLAGSTORE_OPTIONS: dict[str, Any] = {}

# Search backend
SENTRY_SEARCH = os.environ.get(
    "SENTRY_SEARCH", "sentry.search.snuba.EventsDatasetSnubaSearchBackend"
)
SENTRY_SEARCH_OPTIONS: dict[str, Any] = {}
# SENTRY_SEARCH_OPTIONS = {
#     'urls': ['http://127.0.0.1:9200/'],
#     'timeout': 5,
# }

# Time-series storage backend
SENTRY_TSDB = "sentry.tsdb.dummy.DummyTSDB"
SENTRY_TSDB_OPTIONS: dict[str, Any] = {}

SENTRY_NEWSLETTER = "sentry.newsletter.base.Newsletter"
SENTRY_NEWSLETTER_OPTIONS: dict[str, Any] = {}

SENTRY_EVENTSTREAM = "sentry.eventstream.snuba.SnubaEventStream"
SENTRY_EVENTSTREAM_OPTIONS: dict[str, Any] = {}

# rollups must be ordered from highest granularity to lowest
SENTRY_TSDB_ROLLUPS = (
    # (time in seconds, samples to keep)
    (10, 360),  # 60 minutes at 10 seconds
    (3600, 24 * 7),  # 7 days at 1 hour
    (3600 * 24, 90),  # 90 days at 1 day
)

# Internal metrics
SENTRY_METRICS_BACKEND = "sentry.metrics.dummy.DummyMetricsBackend"
SENTRY_METRICS_OPTIONS: dict[str, Any] = {}
SENTRY_METRICS_SAMPLE_RATE = 1.0
SENTRY_METRICS_PREFIX = "sentry."
SENTRY_METRICS_DISALLOW_BAD_TAGS = IS_DEV

# Metrics product
SENTRY_METRICS_INDEXER = "sentry.sentry_metrics.indexer.postgres.postgres_v2.PostgresIndexer"
SENTRY_METRICS_INDEXER_OPTIONS: dict[str, Any] = {}
SENTRY_METRICS_INDEXER_CACHE_TTL = 3600 * 2
SENTRY_METRICS_INDEXER_TRANSACTIONS_SAMPLE_RATE = 0.1  # relative to SENTRY_BACKEND_APM_SAMPLING

SENTRY_METRICS_INDEXER_REINDEXED_INTS: dict[int, str] = {}

# Rate limits during string indexing for our metrics product.
# Which cluster to use. Example: {"cluster": "default"}
# Release-health indexer only; generic metrics consumers are gone.
SENTRY_METRICS_INDEXER_WRITES_LIMITER_OPTIONS: dict[str, str] = {}

# Controls the sample rate with which we report errors to Sentry for metric messages
# dropped due to rate limits.
SENTRY_METRICS_INDEXER_DEBUG_LOG_SAMPLE_RATE = 0.01

# Render charts on the backend. This uses the Chartcuterie external service.
SENTRY_CHART_RENDERER = "sentry.charts.chartcuterie.Chartcuterie"
SENTRY_CHART_RENDERER_OPTIONS: dict[str, Any] = {}

# URI Prefixes for generating DSN URLs
# (Defaults to URL_PREFIX by default)
SENTRY_ENDPOINT: str | None = None

# Hostname prefix to add for organizations that are opted into the
# `organizations:org-ingest-subdomains` feature.
SENTRY_ORG_SUBDOMAIN_TEMPLATE = "o{organization_id}.ingest"

# Prevent variables (e.g. context locals, http data, etc) from exceeding this
# size in characters
SENTRY_MAX_VARIABLE_SIZE = 512

# Prevent variables within extra context from exceeding this size in
# characters
SENTRY_MAX_EXTRA_VARIABLE_SIZE = 4096 * 4  # 16kb

# For changing the amount of data seen in Http Response Body part.
SENTRY_MAX_HTTP_BODY_SIZE = 4096 * 4  # 16kb

# For various attributes we don't limit the entire attribute on size, but the
# individual item. In those cases we also want to limit the maximum number of
# keys
SENTRY_MAX_DICTIONARY_ITEMS = 50

SENTRY_MAX_MESSAGE_LENGTH = 1024 * 8
# How many frames are used in jira issues
SENTRY_MAX_STACKTRACE_FRAMES = 100

# Gravatar service base url
SENTRY_GRAVATAR_BASE_URL = "https://gravatar.com"

# Timeout (in seconds) for fetching remote source files (e.g. JS)
SENTRY_SOURCE_FETCH_TIMEOUT = 5

# Timeout (in seconds) for socket operations when fetching remote source files
SENTRY_SOURCE_FETCH_SOCKET_TIMEOUT = 2

# Maximum content length for source files before we abort fetching
SENTRY_SOURCE_FETCH_MAX_SIZE = 40 * 1024 * 1024

# Maximum content length for cache value.  Currently used only to avoid
# pointless compression of sourcemaps and other release files because we
# silently fail to cache the compressed result anyway.  Defaults to None which
# disables the check and allows different backends for unlimited payload.
# e.g. memcached defaults to 1MB  = 1024 * 1024
SENTRY_CACHE_MAX_VALUE_SIZE: int | None = None

# Fields which managed users cannot change via Sentry UI. Username and password
# cannot be changed by managed users. Optionally include 'email' and
# 'name' in SENTRY_MANAGED_USER_FIELDS.
SENTRY_MANAGED_USER_FIELDS = ()

# AI Suggested Fix default model
SENTRY_AI_SUGGESTED_FIX_MODEL: str = os.getenv("SENTRY_AI_SUGGESTED_FIX_MODEL", "gpt-4o-mini")

SENTRY_API_PAGINATION_ALLOWLIST = SENTRY_API_PAGINATION_ALLOWLIST_DO_NOT_MODIFY

SENTRY_SCOPES = {
    "org:read",
    "org:write",
    "org:admin",
    "org:integrations",
    "org:ci",
    "org:tokens",
    # "org:superuser",  Do not use for any type of superuser permission/access checks
    # Assigned to active SU sessions in src/sentry/auth/access.py to enable UI elements
    "member:invite",
    "member:read",
    "member:write",
    "member:admin",
    "team:read",
    "team:write",
    "team:admin",
    "project:read",
    "project:write",
    "project:admin",
    "project:releases",
    "project:distribution",
    "event:read",
    "event:write",
    "event:admin",
    "alerts:read",
    "alerts:write",
    "attachment:read",
    "attachment:write",
    "dashboard:read",
    "dashboard:write",
    "inbox:read",
    "inbox:write",
    "integration:read",
    "integration:write",
    "integration:admin",
    "member_directory:read",
    "membership:read",
    "membership:write",
    "membership:invite",
    "membership:admin",
    "organization_meta:read",
    "project_meta:read",
    "release:read",
    "release:write",
    "replay:read",
    "replay:write",
    "saved_query:read",
    "saved_query:write",
    "seer:read",
    "seer:write",
    "sentry_app:read",
    "sentry_app:write",
    "sentry_app:admin",
    "sentry_app:publish",
    "service_account:read",
    "service_account:write",
    "telemetry:read",
    "user_preference:read",
    "user_preference:write",
    "bundle:read_only",
    # openid, profile, and email aren't prefixed to maintain compliance with the OIDC spec.
    # https://auth0.com/docs/get-started/apis/scopes/openid-connect-scopes.
    "openid",
    "profile",
    "email",
}

SENTRY_READONLY_SCOPES = {
    "org:read",
    "member:read",
    "team:read",
    "project:read",
    "event:read",
    "alerts:read",
    "attachment:read",
    "dashboard:read",
    "inbox:read",
    "integration:read",
    "member_directory:read",
    "membership:read",
    "organization_meta:read",
    "project_meta:read",
    "release:read",
    "replay:read",
    "saved_query:read",
    "seer:read",
    "sentry_app:read",
    "service_account:read",
    "telemetry:read",
    "user_preference:read",
    "bundle:read_only",
}

SENTRY_SCOPE_HIERARCHY_MAPPING = {
    "org:read": {"org:read"},
    "org:write": {"org:read", "org:write"},
    "org:admin": {"org:read", "org:write", "org:admin", "org:integrations"},
    "org:integrations": {"org:integrations"},
    "org:ci": {"org:ci"},
    "org:tokens": {"org:tokens"},
    "member:invite": {"member:read", "member:invite"},
    "member:read": {"member:read"},
    "member:write": {"member:read", "member:invite", "member:write"},
    "member:admin": {"member:read", "member:invite", "member:write", "member:admin"},
    "team:read": {"team:read"},
    "team:write": {"team:read", "team:write"},
    "team:admin": {"team:read", "team:write", "team:admin"},
    "project:read": {"project:read"},
    "project:write": {"project:read", "project:write"},
    "project:admin": {"project:read", "project:write", "project:admin"},
    "project:releases": {"project:releases"},
    "project:distribution": {"project:distribution"},
    "event:read": {"event:read"},
    "event:write": {"event:read", "event:write"},
    "event:admin": {"event:read", "event:write", "event:admin"},
    "alerts:read": {"alerts:read"},
    "alerts:write": {"alerts:read", "alerts:write"},
    "dashboard:read": {"dashboard:read"},
    # Granular scopes are explicit: write does not imply read, so a token that reads
    # and writes needs both scopes.
    "dashboard:write": {"dashboard:write"},
    "inbox:read": {"inbox:read"},
    "inbox:write": {"inbox:write"},
    "integration:read": {"integration:read"},
    # Explicit by design: write does not grant read, and admin does not grant either.
    "integration:write": {"integration:write"},
    "integration:admin": {"integration:admin"},
    "member_directory:read": {"member_directory:read"},
    "membership:read": {"membership:read"},
    "membership:write": {"membership:write"},
    "membership:invite": {"membership:invite"},
    "membership:admin": {"membership:admin"},
    "attachment:read": {"attachment:read"},
    # Explicit by design: holding write does not grant read.
    "attachment:write": {"attachment:write"},
    "organization_meta:read": {"organization_meta:read"},
    "project_meta:read": {"project_meta:read"},
    "release:read": {"release:read"},
    # Explicit by design: holding write does not grant read.
    "release:write": {"release:write"},
    "replay:read": {"replay:read"},
    # Explicit by design: holding write does not grant read.
    "replay:write": {"replay:write"},
    "saved_query:read": {"saved_query:read"},
    "saved_query:write": {"saved_query:write"},
    "seer:read": {"seer:read"},
    "seer:write": {"seer:read", "seer:write"},
    "sentry_app:read": {"sentry_app:read"},
    # Explicit by design: write does not grant read, and admin does not grant either.
    "sentry_app:write": {"sentry_app:write"},
    "sentry_app:admin": {"sentry_app:admin"},
    "sentry_app:publish": {"sentry_app:publish"},
    "service_account:read": {"service_account:read"},
    # Explicit by design: holding write does not grant read.
    "service_account:write": {"service_account:write"},
    "telemetry:read": {"telemetry:read"},
    "user_preference:read": {"user_preference:read"},
    "user_preference:write": {"user_preference:write"},
    "bundle:read_only": {"bundle:read_only"},
    "openid": {"openid"},
    "profile": {"profile"},
    "email": {"email"},
}

# Specialized scopes that can be granted to integration tokens even if the
# user doesn't have them in their role. These are token-only scopes not intended
# for user roles.
SENTRY_TOKEN_ONLY_SCOPES = frozenset(
    [
        "org:ci",  # CI workflows, releases, source maps, and code mappings
        "org:tokens",  # OAuth consent to manage org auth tokens on the user's behalf
        "project:distribution",  # App distribution/preprod artifacts
    ]
)

# Scopes that endpoints already accept, but that roles only grant once
# `organizations:granular-permission-scopes` is enabled. Until that rollout finishes
# they are not universally grantable, so they stay out of the public API schema and
# out of the Seer agent token flow. Drop an entry when its rollout completes.
GRANULAR_SCOPES = frozenset(
    [
        "dashboard:read",
        "dashboard:write",
        "integration:read",
        "integration:write",
        "integration:admin",
        "sentry_app:read",
        "sentry_app:write",
        "sentry_app:admin",
        "sentry_app:publish",
        "telemetry:read",
        "release:read",
        "release:write",
        "member_directory:read",
        "organization_meta:read",
        "project_meta:read",
        # Accepted by endpoints, but not granted by any role yet.
        "membership:read",
        "membership:write",
        "membership:invite",
        "membership:admin",
    ]
)

# Broad read scopes being retired in favour of granular ones, mapped to the scopes they're
# replaced with at request time (see sentry.auth.deprecated_scope_translation). Stored token
# scopes are left unchanged. Remove an entry once callers no longer rely on the translation.
DEPRECATED_SCOPE_TRANSLATIONS: dict[str, frozenset[str]] = {
    "org:read": frozenset(
        [
            # Removed once org:read has a full 1:1 translation to granular scopes.
            "org:read",
            "dashboard:read",
            "dashboard:write",
            "saved_query:read",
            "saved_query:write",
            # Errors, spans, logs, trace metrics, profiles, sessions and issue occurrences.
            "telemetry:read",
            # Installed integrations.
            "integration:read",
            # Custom integrations (Sentry Apps).
            "sentry_app:read",
        ]
    ),
    "org:integrations": frozenset(
        [
            # Removed once repositories, code mappings and Sentry App installations, which
            # also accept org:integrations, have granular scopes.
            "org:integrations",
            # Installed integrations. Each method that accepts an integration scope also
            # accepts org:integrations.
            "integration:read",
            "integration:write",
            "integration:admin",
        ]
    ),
    "member:read": frozenset(
        [
            # Removed once member:read has a full 1:1 translation to granular scopes.
            "member:read",
            # Org and team membership reads.
            "membership:read",
        ]
    ),
    # Membership scopes don't imply each other, and each endpoint method accepts only the one
    # it needs. So each member scope translates to the membership scope of every method that
    # accepts that member scope today, e.g. member:write can read and invite as well as write.
    "member:invite": frozenset(["member:invite", "membership:invite"]),
    "member:write": frozenset(
        [
            "member:write",
            "membership:read",
            "membership:invite",
            "membership:write",
        ]
    ),
    "member:admin": frozenset(
        [
            "member:admin",
            "membership:read",
            "membership:invite",
            "membership:write",
            "membership:admin",
        ]
    ),
    "project:read": frozenset(
        [
            # Removed once project:read has a full 1:1 translation to granular scopes.
            "project:read",
            "attachment:read",
            # Release, commit and deploy details.
            "release:read",
        ]
    ),
}

# API attribution tags whether a caller still holds one (see sentry.api.caller_scopes).
DEPRECATED_SCOPES = frozenset(DEPRECATED_SCOPE_TRANSLATIONS)

# Scopes Sentry manages as bundles of other scopes. A token holding a bundle gets every scope
# in it at request time (see sentry.auth.scope_bundles), so a scope added here reaches tokens
# that already hold the bundle. Stored token scopes are never rewritten.
SENTRY_SCOPE_BUNDLES: dict[str, frozenset[str]] = {
    # Add a scope here only if it reliably means read-only: every endpoint method that accepts
    # it reads and changes nothing. A `:read` name alone isn't enough, since many read scopes
    # also allow writes (membership:read can remove a member). The only exceptions are non-safe
    # methods an endpoint adds to `read_only_methods`. tests/sentry/auth/test_scope_bundles.py
    # checks every endpoint.
    "bundle:read_only": frozenset(
        [
            "alerts:read",
            "attachment:read",
            "dashboard:read",
            "event:read",
            "inbox:read",
            "integration:read",
            "member_directory:read",
            "organization_meta:read",
            "project_meta:read",
            "release:read",
            "replay:read",
            "saved_query:read",
            "seer:read",
            "sentry_app:read",
            "team:read",
            "telemetry:read",
            "user_preference:read",
        ]
    ),
}

SENTRY_SCOPE_SETS = (
    (
        ("org:admin", "Read, write, and admin access to organization details."),
        ("org:write", "Read and write access to organization details."),
        ("org:read", "Read access to organization details."),
    ),
    (
        (
            "organization_meta:read",
            "Read access to the organization itself: its details, settings, and onboarding tasks.",
        ),
    ),
    (
        (
            "org:ci",
            "Access to CI workflows including source map uploads, release creation, and code mappings.",
        ),
    ),
    (
        (
            "org:tokens",
            (
                "Issue, list, rename, and revoke organization auth tokens with org:ci access, "
                "such as tokens for release, source map, and debug file uploads. "
                "Does not allow creating personal tokens."
            ),
        ),
    ),
    (
        (
            "org:integrations",
            "Read, write, and admin access to organization integrations.",
        ),
    ),
    (
        ("member:admin", "Read, write, and admin access to organization members."),
        ("member:write", "Read and write access to organization members."),
        ("member:read", "Read access to organization members."),
        ("member:invite", "Member invite access to organization members."),
    ),
    (
        ("team:admin", "Read, write, and admin access to teams."),
        ("team:write", "Read and write access to teams."),
        ("team:read", "Read access to teams."),
    ),
    (
        ("project:admin", "Read, write, and admin access to projects."),
        ("project:write", "Read and write access to projects."),
        ("project:read", "Read access to projects."),
    ),
    (("project:releases", "Read, write, and admin access to project releases."),),
    (
        (
            "release:write",
            "Write access to releases and deploys, such as creating, updating, and deleting releases.",
        ),
        (
            "release:read",
            "Read access to releases, their commits and deploys, and release threshold statuses.",
        ),
    ),
    (
        (
            "project_meta:read",
            "Read access to projects: listing them, their details and settings, and their teams.",
        ),
    ),
    (("project:distribution", "Access to app distribution and preprod artifacts."),),
    (
        ("event:admin", "Read, write, and admin access to events."),
        ("event:write", "Read and write access to events."),
        ("event:read", "Read access to events."),
    ),
    (
        ("alerts:write", "Read and write alerts"),
        ("alerts:read", "Read alerts"),
    ),
    (
        ("attachment:write", "Write access to event attachments, such as deleting them."),
        ("attachment:read", "Read access to event and profile attachments."),
    ),
    (
        ("dashboard:write", "Write access to dashboards."),
        ("dashboard:read", "Read access to dashboards."),
    ),
    (
        ("integration:admin", "Admin access to installed integrations, such as uninstalling them."),
        ("integration:write", "Write access to installed integrations, such as installing them."),
        ("integration:read", "Read access to installed integrations."),
    ),
    (
        (
            "member_directory:read",
            "Read access to the organization's members, their teams, and pending invite requests.",
        ),
    ),
    (
        ("membership:admin", "Admin access to organization and team membership."),
        ("membership:write", "Write access to organization and team membership."),
        ("membership:read", "Read access to organization and team membership."),
        ("membership:invite", "Invite access to organization membership."),
    ),
    (
        ("replay:write", "Write access to session replays, such as deleting them."),
        ("replay:read", "Read access to session replays."),
    ),
    (
        ("saved_query:write", "Write access to saved queries."),
        ("saved_query:read", "Read access to saved queries."),
    ),
    (
        (
            "seer:write",
            "Read and write access to Seer-generated work, such as running Autofix analysis.",
        ),
        ("seer:read", "Read access to Seer-generated work."),
    ),
    (
        ("sentry_app:admin", "Admin access to custom integrations, such as deleting them."),
        ("sentry_app:publish", "Request to publish custom integrations."),
        (
            "sentry_app:write",
            "Write access to custom integrations, such as creating them and managing their tokens.",
        ),
        ("sentry_app:read", "Read access to custom integrations."),
    ),
    (
        ("service_account:write", "Write access to service accounts."),
        ("service_account:read", "Read access to service accounts."),
    ),
    (
        (
            "telemetry:read",
            "Read access to errors, spans, logs, trace metrics, profiles, release health sessions, "
            "and issue occurrences.",
        ),
    ),
    (
        ("inbox:write", "Archive or unarchive inbox items and mark them as read or unread."),
        ("inbox:read", "View items and activity in your personal inbox."),
    ),
    (
        (
            "user_preference:write",
            "Write access to your own stars, recent searches, and dismissed prompts.",
        ),
        (
            "user_preference:read",
            "Read access to your own stars, recent searches, and dismissed prompts.",
        ),
    ),
    (
        (
            "bundle:read_only",
            "Read-only access to the data you need to investigate issues: errors, traces, logs, "
            "replays, releases, alerts, dashboards, and project and organization details. It "
            "can't create, edit, or delete anything. Sentry may add more read-only access to this "
            "bundle over time.",
        ),
    ),
    (("openid", "Confirms authentication status and provides basic information."),),
    (
        (
            "profile",
            "Read personal information like name, avatar, date of joining etc. Requires openid scope.",
        ),
    ),
    (("email", "Read email address and verification status. Requires openid scope."),),
)

SENTRY_API_PAGINATION_ALLOWLIST = SENTRY_API_PAGINATION_ALLOWLIST_DO_NOT_MODIFY

SENTRY_DEFAULT_ROLE = "member"

# Roles are ordered, which represents a sort-of hierarchy, as well as how
# they're presented in the UI. This is primarily important in that a member
# that is earlier in the chain cannot manage the settings of a member later
# in the chain (they still require the appropriate scope).
SENTRY_ROLES: tuple[RoleDict, ...] = (
    {
        "id": "member",
        "name": "Member",
        "desc": "Members can view and act on events, as well as view most other data within the organization. By default, they can invite members to the organization unless the organization has disabled this feature.",
        "scopes": {
            "event:read",
            "event:write",
            "event:admin",
            "project:releases",
            "project:read",
            "org:read",
            "integration:read",
            "sentry_app:read",
            "service_account:read",
            "member:invite",
            "member:read",
            "team:read",
            "alerts:read",
            "alerts:write",
            "dashboard:read",
            "dashboard:write",
            "saved_query:read",
            "saved_query:write",
            "inbox:read",
            "inbox:write",
            "user_preference:read",
            "user_preference:write",
            "attachment:read",
            "replay:read",
            "seer:read",
            "seer:write",
            "telemetry:read",
            "release:read",
            "release:write",
            "member_directory:read",
            "organization_meta:read",
            "project_meta:read",
        },
    },
    {
        "id": "admin",
        "name": "Admin",
        "desc": (
            """
            Admin privileges on any teams of which they're a member. They can
            create new teams and projects, as well as remove teams and projects
            on which they already hold membership (or all teams, if open
            membership is enabled). Additionally, they can manage memberships of
            teams that they are members of. By default, they can invite members
            to the organization unless the organization has disabled this feature.
            """
        ),
        "scopes": {
            "event:read",
            "event:write",
            "event:admin",
            "org:read",
            "service_account:read",
            "member:read",
            "member:invite",
            "project:read",
            "project:write",
            "project:admin",
            "project:releases",
            "team:read",
            "team:write",
            "team:admin",
            "org:integrations",
            "integration:read",
            "sentry_app:read",
            "integration:write",
            "integration:admin",
            "alerts:read",
            "alerts:write",
            "dashboard:read",
            "dashboard:write",
            "saved_query:read",
            "saved_query:write",
            "inbox:read",
            "inbox:write",
            "user_preference:read",
            "user_preference:write",
            "attachment:read",
            "replay:read",
            "replay:write",
            "attachment:write",
            "seer:read",
            "seer:write",
            "telemetry:read",
            "release:read",
            "release:write",
            "member_directory:read",
            "organization_meta:read",
            "project_meta:read",
        },
        "is_retired": True,
    },
    {
        "id": "manager",
        "name": "Manager",
        "desc": "Gains admin access on all teams as well as the ability to add and remove members.",
        "scopes": {
            "event:read",
            "event:write",
            "event:admin",
            "member:invite",
            "member:read",
            "member:write",
            "member:admin",
            "project:read",
            "project:write",
            "project:admin",
            "project:releases",
            "team:read",
            "team:write",
            "team:admin",
            "org:read",
            "org:write",
            "org:integrations",
            "integration:read",
            "sentry_app:read",
            "sentry_app:write",
            "integration:write",
            "integration:admin",
            "alerts:read",
            "alerts:write",
            "dashboard:read",
            "dashboard:write",
            "saved_query:read",
            "saved_query:write",
            "inbox:read",
            "inbox:write",
            "user_preference:read",
            "user_preference:write",
            "attachment:read",
            "replay:read",
            "replay:write",
            "attachment:write",
            "seer:read",
            "seer:write",
            "telemetry:read",
            "release:read",
            "release:write",
            "member_directory:read",
            "organization_meta:read",
            "project_meta:read",
            "service_account:read",
            "service_account:write",
        },
        "is_global": True,
    },
    {
        "id": "owner",
        "name": "Owner",
        "desc": (
            """
            Unrestricted access to the organization, its data, and its settings.
            Can add, modify, and delete projects and members, as well as make
            billing and plan changes.
            """
        ),
        "scopes": {
            "org:read",
            "org:write",
            "org:admin",
            "org:integrations",
            "integration:read",
            "sentry_app:read",
            "sentry_app:write",
            "sentry_app:admin",
            "sentry_app:publish",
            "integration:write",
            "integration:admin",
            "member:invite",
            "member:read",
            "member:write",
            "member:admin",
            "team:read",
            "team:write",
            "team:admin",
            "project:read",
            "project:write",
            "project:admin",
            "project:releases",
            "event:read",
            "event:write",
            "event:admin",
            "alerts:read",
            "alerts:write",
            "dashboard:read",
            "dashboard:write",
            "saved_query:read",
            "saved_query:write",
            "inbox:read",
            "inbox:write",
            "user_preference:read",
            "user_preference:write",
            "attachment:read",
            "replay:read",
            "replay:write",
            "attachment:write",
            "seer:read",
            "seer:write",
            "telemetry:read",
            "release:read",
            "release:write",
            "member_directory:read",
            "organization_meta:read",
            "project_meta:read",
            "service_account:read",
            "service_account:write",
        },
        "is_global": True,
    },
)

SENTRY_TEAM_ROLES: tuple[RoleDict, ...] = (
    {
        "id": "contributor",
        "name": "Contributor",
        "desc": "Contributors can view and act on events, as well as view most other data within the team's projects.",
        "scopes": {
            "event:read",
            "event:write",
            # "event:admin",  # Scope granted/withdrawn by "sentry:events_member_admin" to org-level role
            "project:releases",
            "project:read",
            "org:read",
            "member:read",
            "team:read",
            "alerts:read",
            "replay:read",
            # "alerts:write",  # Scope granted/withdrawn by "sentry:alerts_member_write" to org-level role
        },
    },
    {
        "id": "admin",
        "name": "Team Admin",
        "desc": (
            # TODO: Editing pass
            """
            Admin privileges on the team. They can create and remove projects,
            and can manage the team's memberships.
            """
        ),
        "scopes": {
            "event:read",
            "event:write",
            "event:admin",
            "org:read",
            "member:read",
            "project:read",
            "project:write",
            "project:admin",
            "project:releases",
            "team:read",
            "team:write",
            "team:admin",
            "org:integrations",
            "alerts:read",
            "alerts:write",
            "replay:read",
            "replay:write",
            "attachment:write",
        },
        "is_minimum_role_for": "admin",
    },
)

# Copy of SENTRY_ROLES that also grants granular scopes (e.g. dashboard:*). Used in
# place of SENTRY_ROLES when `organizations:granular-permission-scopes` is enabled.
# Keep the two in sync until the flag is removed; the goal is to eventually delete
# SENTRY_ROLES and rename this to take its place.
SENTRY_GRANULAR_ROLES: tuple[RoleDict, ...] = (
    {
        "id": "member",
        "name": "Member",
        "desc": "Members can view and act on events, as well as view most other data within the organization. By default, they can invite members to the organization unless the organization has disabled this feature.",
        "scopes": {
            "event:read",
            "event:write",
            "event:admin",
            "project:releases",
            "project:read",
            "org:read",
            "integration:read",
            "sentry_app:read",
            "service_account:read",
            "member:invite",
            "member:read",
            "team:read",
            "alerts:read",
            "alerts:write",
            "dashboard:read",
            "dashboard:write",
            "saved_query:read",
            "saved_query:write",
            "inbox:read",
            "inbox:write",
            "user_preference:read",
            "user_preference:write",
            "attachment:read",
            "replay:read",
            "seer:read",
            "seer:write",
            "telemetry:read",
            "release:read",
            "release:write",
            "member_directory:read",
            "organization_meta:read",
            "project_meta:read",
        },
    },
    {
        "id": "admin",
        "name": "Admin",
        "desc": (
            """
            Admin privileges on any teams of which they're a member. They can
            create new teams and projects, as well as remove teams and projects
            on which they already hold membership (or all teams, if open
            membership is enabled). Additionally, they can manage memberships of
            teams that they are members of. By default, they can invite members
            to the organization unless the organization has disabled this feature.
            """
        ),
        "scopes": {
            "event:read",
            "event:write",
            "event:admin",
            "org:read",
            "service_account:read",
            "member:read",
            "member:invite",
            "project:read",
            "project:write",
            "project:admin",
            "project:releases",
            "team:read",
            "team:write",
            "team:admin",
            "org:integrations",
            "integration:read",
            "sentry_app:read",
            "integration:write",
            "integration:admin",
            "alerts:read",
            "alerts:write",
            "dashboard:read",
            "dashboard:write",
            "saved_query:read",
            "saved_query:write",
            "inbox:read",
            "inbox:write",
            "user_preference:read",
            "user_preference:write",
            "attachment:read",
            "replay:read",
            "replay:write",
            "attachment:write",
            "seer:read",
            "seer:write",
            "telemetry:read",
            "release:read",
            "release:write",
            "member_directory:read",
            "organization_meta:read",
            "project_meta:read",
        },
        "is_retired": True,
    },
    {
        "id": "manager",
        "name": "Manager",
        "desc": "Gains admin access on all teams as well as the ability to add and remove members.",
        "scopes": {
            "event:read",
            "event:write",
            "event:admin",
            "member:invite",
            "member:read",
            "member:write",
            "member:admin",
            "project:read",
            "project:write",
            "project:admin",
            "project:releases",
            "team:read",
            "team:write",
            "team:admin",
            "org:read",
            "org:write",
            "org:integrations",
            "integration:read",
            "sentry_app:read",
            "sentry_app:write",
            "integration:write",
            "integration:admin",
            "alerts:read",
            "alerts:write",
            "dashboard:read",
            "dashboard:write",
            "saved_query:read",
            "saved_query:write",
            "inbox:read",
            "inbox:write",
            "user_preference:read",
            "user_preference:write",
            "attachment:read",
            "replay:read",
            "replay:write",
            "attachment:write",
            "seer:read",
            "seer:write",
            "telemetry:read",
            "release:read",
            "release:write",
            "member_directory:read",
            "organization_meta:read",
            "project_meta:read",
            "service_account:read",
            "service_account:write",
        },
        "is_global": True,
    },
    {
        "id": "owner",
        "name": "Owner",
        "desc": (
            """
            Unrestricted access to the organization, its data, and its settings.
            Can add, modify, and delete projects and members, as well as make
            billing and plan changes.
            """
        ),
        "scopes": {
            "org:read",
            "org:write",
            "org:admin",
            "org:integrations",
            "integration:read",
            "sentry_app:read",
            "sentry_app:write",
            "sentry_app:admin",
            "sentry_app:publish",
            "integration:write",
            "integration:admin",
            "member:invite",
            "member:read",
            "member:write",
            "member:admin",
            "team:read",
            "team:write",
            "team:admin",
            "project:read",
            "project:write",
            "project:admin",
            "project:releases",
            "event:read",
            "event:write",
            "event:admin",
            "alerts:read",
            "alerts:write",
            "dashboard:read",
            "dashboard:write",
            "saved_query:read",
            "saved_query:write",
            "inbox:read",
            "inbox:write",
            "user_preference:read",
            "user_preference:write",
            "attachment:read",
            "replay:read",
            "replay:write",
            "attachment:write",
            "seer:read",
            "seer:write",
            "telemetry:read",
            "release:read",
            "release:write",
            "member_directory:read",
            "organization_meta:read",
            "project_meta:read",
            "service_account:read",
            "service_account:write",
        },
        "is_global": True,
    },
)

# See sentry/options/__init__.py for more information
SENTRY_OPTIONS: dict[str, Any] = {}
SENTRY_DEFAULT_OPTIONS: dict[str, Any] = {}
# Raise an error in dev on failed lookups
SENTRY_OPTIONS_COMPLAIN_ON_ERRORS = True

# Delay (in ms) to induce on API responses
#
# Simulates a small amount of lag which helps uncover more obvious race
# conditions in UI interactions. It's also needed to test (or implement) any
# kind of loading scenarios. Without this we will just implicitly lower the
# overall quality of software we ship because we will not experience it in the
# same way we would in production.
#
# See discussion on https://github.com/getsentry/sentry/pull/20187
SENTRY_API_RESPONSE_DELAY = 150 if IS_DEV else None

# Import paths of extra API authentication classes, tried before Sentry's own.
# They must return None for credentials they don't recognize, or Sentry's token
# authentication never sees them. They're imported while `sentry.api.base` is
# loading, so their modules can't import it at the top level, even indirectly.
SENTRY_EXTRA_API_AUTHENTICATION: list[str] = []

# Watchers for various application purposes (such as compiling static media)
# XXX(dcramer): this doesn't work outside of a source distribution as the
# rsbuild.config.ts is not part of Sentry's datafiles
SENTRY_WATCHERS = (
    (
        "webpack",
        [
            os.path.join(NODE_MODULES_ROOT, ".bin", "rsbuild"),
            "dev",
            "--config={}".format(
                os.path.normpath(
                    os.path.join(PROJECT_ROOT, os.pardir, os.pardir, "rsbuild.config.ts")
                )
            ),
        ],
    ),
)

# Controls whether devserver spins up Relay, Kafka, and several ingest worker jobs to direct store traffic
# through the Relay ingestion pipeline. Without, ingestion is completely disabled. Use `bin/load-mocks` to
# generate fake data for local testing. You can also manually enable relay with the `--ingest` flag to `devserver`.
# XXX: This is disabled by default as typical development workflows do not require end-to-end services running
# and disabling optional services reduces resource consumption and complexity
SENTRY_USE_RELAY = False
SENTRY_RELAY_PORT = 7899

# The chunk size for attachments in blob store. Should be a power of two.
SENTRY_ATTACHMENT_BLOB_SIZE = 8 * 1024 * 1024  # 8MB

# The chunk size for files in the chunk upload. This is used for native debug
# files and source maps, and directly translates to the chunk size in blob
# store. MUST be a power of two.
#
# Note: Even if the power of two restriction is lifted in Sentry, Sentry CLI
# versions ≤2.39.1 will error if the chunkSize returned by the server is
# not a power of two. Changing this value to a non-power-of-two is therefore
# a breaking API change.
SENTRY_CHUNK_UPLOAD_BLOB_SIZE = 8 * 1024 * 1024  # 8MB

# This flag tell DEVSERVICES to start the ingest-metrics-consumer in order to work on
# metrics in the development environment. Note: this is "metrics" the product
SENTRY_USE_METRICS_DEV = False

# This flag activates profiling backend in the development environment
SENTRY_USE_PROFILING = False

# This flag activates indexed spans backend in the development environment
SENTRY_USE_SPANS = False

# This flag activates spans consumer in the sentry backend in development environment
SENTRY_USE_SPANS_BUFFER = True

# This flag activates consuming issue platform occurrence data in the development environment
SENTRY_USE_ISSUE_OCCURRENCE = False

# This flag activates consuming GroupAttribute messages in the development environment
SENTRY_USE_GROUP_ATTRIBUTES = True

# This flag activates uptime checks in the developemnt environment
SENTRY_USE_UPTIME = False

# This flag activates the taskbroker in devservices
SENTRY_USE_TASKBROKER = False

# This flag activates the objectstore in devservices
SENTRY_USE_OBJECTSTORE = False

# Max file size for serialized file uploads in API
SENTRY_MAX_SERIALIZED_FILE_SIZE = 5000000

# Max file size for avatar photo uploads
SENTRY_MAX_AVATAR_SIZE = 5000000

# statuspage.io support
STATUS_PAGE_ID: str | None = None
STATUS_PAGE_API_HOST = "statuspage.io"

# For compatibility only. Prefer using SENTRY_MODE.
SENTRY_SELF_HOSTED = SENTRY_MODE == SentryMode.SELF_HOSTED

SENTRY_SELF_HOSTED_ERRORS_ONLY = False

# Return 410 from deprecated endpoints and drop deprecated fields during their brownout windows.
SENTRY_API_DEPRECATION_BROWNOUTS = True

# only referenced in getsentry to provide the stable beacon version
# updated with scripts/bump-version.sh
SELF_HOSTED_STABLE_VERSION = "26.12.1"

# Whether we should look at X-Forwarded-For header or not
# when checking REMOTE_ADDR ip addresses
SENTRY_USE_X_FORWARDED_FOR = True

SENTRY_DEFAULT_INTEGRATIONS: tuple[str, ...] = (
    "sentry.integrations.bitbucket.integration.BitbucketIntegrationProvider",
    "sentry.integrations.bitbucket_server.integration.BitbucketServerIntegrationProvider",
    "sentry.integrations.slack.SlackIntegrationProvider",
    "sentry.integrations.slack.staging.integration.SlackStagingIntegrationProvider",
    "sentry.integrations.github.integration.GitHubIntegrationProvider",
    "sentry.integrations.github_enterprise.integration.GitHubEnterpriseIntegrationProvider",
    "sentry.integrations.gitlab.integration.GitlabIntegrationProvider",
    "sentry.integrations.jira.JiraIntegrationProvider",
    "sentry.integrations.jira_server.JiraServerIntegrationProvider",
    "sentry.integrations.vsts.VstsIntegrationProvider",
    "sentry.integrations.pagerduty.integration.PagerDutyIntegrationProvider",
    "sentry.integrations.msteams.integration.MsTeamsIntegrationProvider",
    "sentry.integrations.aws_lambda.AwsLambdaIntegrationProvider",
    "sentry.integrations.discord.DiscordIntegrationProvider",
    "sentry.integrations.opsgenie.OpsgenieIntegrationProvider",
    "sentry.integrations.cursor.integration.CursorAgentIntegrationProvider",
    "sentry.integrations.claude_code.integration.ClaudeCodeAgentIntegrationProvider",
    "sentry.integrations.datadog.integration.DatadogIntegrationProvider",
    "sentry.integrations.gcp.integration.GcpIntegrationProvider",
    "sentry.integrations.grafana.integration.GrafanaIntegrationProvider",
    "sentry.integrations.aws.integration.AwsIntegrationProvider",
    "sentry.integrations.linear.integration.LinearIntegrationProvider",
    "sentry.integrations.supabase.integration.SupabaseIntegrationProvider",
    "sentry.integrations.planetscale.integration.PlanetScaleIntegrationProvider",
    "sentry.integrations.github_copilot.integration.GithubCopilotIntegrationProvider",
    "sentry.integrations.perforce.integration.PerforceIntegrationProvider",
    "sentry.integrations.cursor_origin.integration.CursorOriginIntegrationProvider",
)


CLAUDE_CODE_CLIENT_CLASS: str | None = None

SENTRY_SDK_CONFIG: ServerSdkConfig = {
    "release": sentry.__semantic_version__,
    "environment": ENVIRONMENT,
    "project_root": "/usr/src",
    "in_app_include": ["sentry"],
    "debug": True,
    "data_collection": {
        "http_headers": {
            "request": {
                "mode": "denylist",
                # "grant" keeps the SCM git endpoint's X-Scm-Git-Grant out of spans and events.
                # It's a credential, but none of the SDK's own terms match it.
                "terms": ["forwarded", "-ip", "remote-", "via", "-user", "grant"],
            }
        },
        "cookies": {"mode": "off"},
        "url_query_params": {
            "mode": "denylist",
            "terms": ["forwarded", "-ip", "remote-", "via", "-user"],
        },
    },
    "auto_enabling_integrations": False,
    "enable_db_query_source": True,
    # Keep alive is enabled to help avoid losing events due to network
    # connectivity issues. We are specifically enabling this to help ensure
    # cron monitor check-ins make it through.
    "keep_alive": True,
    "attach_stacktrace": False,
}

SENTRY_DEV_DSN = os.environ.get("SENTRY_DEV_DSN")
if SENTRY_DEV_DSN:
    # In production, this value is *not* set via an env variable
    # https://github.com/getsentry/getsentry/blob/16a07f72853104b911a368cc8ae2b4b49dbf7408/getsentry/conf/settings/prod.py#L604-L606
    # This is used in case you want to report traces of your development set up to a project of your choice
    SENTRY_SDK_CONFIG["backend_dsn"] = SENTRY_DEV_DSN

# Where each transaction that overflows Postgres's savepoint cache is reported; unset sends nothing.
SENTRY_SAVEPOINT_OVERFLOW_DSN: str | None = os.environ.get("SENTRY_SAVEPOINT_OVERFLOW_DSN", None)

SENTRY_SDK_THREADING_INTEGRATION = os.environ.get("SENTRY_SDK_DISABLE_THREADING") != "1"

# The sample rate to use for profiles. This is conditional on the usage of
# traces_sample_rate. So that means the true sample rate will be approximately
# traces_sample_rate * profiles_sample_rate
# (subject to things like the traces_sampler)
SENTRY_PROFILES_SAMPLE_RATE: float = 1 if DEBUG else 0

# We want to test a few schedulers possible in the profiler. Some are platform
# specific, and each have their own pros/cons. See the sdk for more details.
SENTRY_PROFILER_MODE = "sleep"

# To have finer control over which process will have profiling enabled, this
# environment variable will be required to enable profiling.
#
# This is because profiling requires that we run some stuff globally, and we
# are not ready to run this on the more critical parts of the codebase such as
# the ingest workers yet.
#
# This will allow us to have finer control over where we are running the
# profiler. For example, only on the web server.
SENTRY_PROFILING_ENABLED = os.environ.get("SENTRY_PROFILING_ENABLED", SPOTLIGHT)

# To have finer control over which process will have continuous profiling enabled,
# this environment variable will be required to enable continuous profiling.
#
# This setting takes precedence over `SENTRY_PROFILING_ENABLED` forcing the SDK
# to operate under the continuous profiling model.
SENTRY_CONTINUOUS_PROFILING_ENABLED = os.environ.get("SENTRY_CONTINUOUS_PROFILING_ENABLED", False)

# The sample rate to use for continuous profile sessions. This sample rate is
# evaluated once per process and the decision is used for the remainer of the session.
SENTRY_PROFILE_SESSION_SAMPLE_RATE: float = 1 if DEBUG else 0

# Tells the sentry sdk to run under the trace lifecycle mode which
# ensures the profiler is running whenever there is an active trace.
SENTRY_PROFILE_LIFECYCLE: Literal["manual", "trace"] = "trace"

# Callable to bind additional context for the Sentry SDK
#
# def get_org_context(scope, organization, **kwargs):
#    scope.set_tag('organization.cool', '1')
#
# SENTRY_ORGANIZATION_CONTEXT_HELPER = get_org_context
SENTRY_ORGANIZATION_CONTEXT_HELPER: Callable[..., object] | None = None

# Config options that are explicitly disabled from Django
DEAD: Any = object()

# This will eventually get set from values in SENTRY_OPTIONS during
# sentry.runner.initializer:bootstrap_options
SECRET_KEY = DEAD
SENTRY_LOGGING_FORMAT = "human"
SENTRY_BASE_HOSTNAME: str | None = os.environ.get("SENTRY_SYSTEM_BASE_HOSTNAME")
SENTRY_ORGANIZATION_BASE_HOSTNAME: str | None = os.environ.get("SENTRY_ORGANIZATION_BASE_HOSTNAME")
SENTRY_ORGANIZATION_URL_TEMPLATE: str | None = os.environ.get("SENTRY_ORGANIZATION_URL_TEMPLATE")
SENTRY_REGION_API_URL_TEMPLATE: str | None = os.environ.get("SENTRY_REGION_API_URL_TEMPLATE")
SENTRY_INTERCOM_API_SECRET = ""
SENTRY_RELAY_STATIC_AUTH: dict[str, Any] = {}
SENTRY_OBJECTSTORE_CONFIG: dict[str, Any] = {
    "base_url": "http://127.0.0.1:8888",
    # Test-only token generator with read/write permission. Only active when no real
    # objectstore config is deployed. Exists so mint_token() does not raise in
    # test/dev environments that lack signing keys.
    "token_generator": {
        "kid": "test",
        "secret_key": "-----BEGIN PRIVATE KEY-----\nMC4CAQAwBQYDK2VwBCIEIOrZqzixETRBXsZl85d83N5nwb71ctTZ3/mwu1TX90vG\n-----END PRIVATE KEY-----\n",
        "permissions": ["object.read", "object.write"],
    },
}
SENTRY_ANALYTICS_BACKEND = "noop"
SENTRY_ANALYTICS_OPTIONS: dict[str, Any] = {}
SENTRY_MAIL_LIST_NAMESPACE = "localhost"
SENTRY_FILE_STORAGE_BACKEND = "filesystem"
SENTRY_FILE_STORAGE_CONFIG: dict[str, Any] = {"location": "/tmp/sentry-files"}
SENTRY_RELOCATION_FILE_STORAGE_BACKEND = "filesystem"
SENTRY_RELOCATION_FILE_STORAGE_CONFIG: dict[str, Any] = {"location": "/tmp/sentry-relocation-files"}
SENTRY_PROFILES_FILE_STORAGE_BACKEND = "filesystem"
SENTRY_PROFILES_FILE_STORAGE_CONFIG: dict[str, Any] = {
    "location": "/tmp/sentry-profiles",
    "allow_overwrite": True,
}
SENTRY_CONTROL_FILE_STORAGE_BACKEND = ""
SENTRY_CONTROL_FILE_STORAGE_CONFIG: dict[str, Any] = {}
SENTRY_AUTH_FLY_CLIENT_SECRET = ""
SENTRY_AUTH_GOOGLE_CLIENT_SECRET = ""
SENTRY_AWS_LAMBDA_SECRET_ACCESS_KEY = ""
SENTRY_CODECOV_SIGNING_SECRET = ""
SENTRY_CURSOR_ORIGIN_APP_PRIVATE_KEY = ""
SENTRY_DISCORD_BOT_TOKEN = ""
SENTRY_DISCORD_CLIENT_SECRET = ""
SENTRY_GCP_CLIENT_SECRET = ""
SENTRY_GITHUB_APP_CLIENT_SECRET = ""
SENTRY_GITHUB_APP_PRIVATE_KEY = ""
SENTRY_GITHUB_APP_WEBHOOK_SECRET = ""
SENTRY_MAILGUN_API_KEY = ""
SENTRY_MSTEAMS_CLIENT_SECRET = ""
SENTRY_SLACK_CLIENT_SECRET = ""
SENTRY_SLACK_SIGNING_SECRET = ""
SENTRY_SLACK_STAGING_CLIENT_SECRET = ""
SENTRY_SLACK_STAGING_SIGNING_SECRET = ""
SENTRY_SLACK_VERIFICATION_TOKEN = ""
SENTRY_SMS_TWILIO_TOKEN = ""
SENTRY_VERCEL_CLIENT_SECRET = ""
SENTRY_VSTS_CLIENT_SECRET = ""
SENTRY_VSTS_LIMITED_CLIENT_SECRET = ""
SENTRY_VSTS_NEW_CLIENT_SECRET = ""
SENTRY_AUTH_FLY_CLIENT_ID: str = ""
SENTRY_AUTH_GOOGLE_CLIENT_ID: str = ""
SENTRY_MSTEAMS_APP_ID: str = ""
SENTRY_SMS_BACKEND: str = "twilio"
SENTRY_GITHUB_APP_ID: int = 0
SENTRY_GITHUB_APP_NAME: str = ""
SENTRY_GITHUB_APP_CLIENT_ID: str = ""
SENTRY_GITHUB_CONSOLE_SDK_APP_ID: int = 0
SENTRY_SLACK_CLIENT_ID: str = ""
SENTRY_SLACK_STAGING_CLIENT_ID: str = ""
SENTRY_MSTEAMS_CLIENT_ID: str = ""
# Empty tenant ID uses the multi-tenant botframework.com OAuth authority.
SENTRY_MSTEAMS_TENANT_ID: str = ""
SENTRY_VERCEL_CLIENT_ID: str = ""
SENTRY_DISCORD_APPLICATION_ID: str = ""
SENTRY_DISCORD_PUBLIC_KEY: str = ""
SENTRY_GCP_CLIENT_ID: str = ""
SENTRY_VSTS_CLIENT_ID: str = ""
SENTRY_VSTS_LIMITED_CLIENT_ID: str = ""
SENTRY_VSTS_NEW_CLIENT_ID: str = ""
SENTRY_AWS_LAMBDA_ACCESS_KEY_ID: str = ""
SENTRY_AWS_LAMBDA_ACCOUNT_NUMBER: str = "943013980633"
SENTRY_AWS_LAMBDA_CLOUDFORMATION_URL: str = ""
# Public HTTPS (S3) URL of the published AWS for Seer role template
# (src/sentry/integrations/aws/cloudformation/). Empty disables the Quick Create link.
SENTRY_AWS_SEER_CLOUDFORMATION_URL: str = ""
SENTRY_PAGERDUTY_APP_ID: str = ""
SENTRY_CURSOR_ORIGIN_APP_ID: str = ""
SENTRY_SYSTEM_INTERNAL_URL_PREFIX: str = ""
# Replaces the stored sentry:system-token. Every process in a deployment must
# share one value, because one process mints the token and another verifies it.
SENTRY_SYSTEM_TOKEN: str = ""
SENTRY_SYMBOLICATOR_ENABLED: bool = False
SENTRY_SYMBOLICATOR_OPTIONS: dict[str, Any] = {"url": "http://127.0.0.1:3021"}
SENTRY_SYMBOLSERVER_ENABLED: bool = False
SENTRY_SYMBOLSERVER_OPTIONS: dict[str, Any] = {"url": "http://127.0.0.1:3000"}
SENTRY_REPLAY_STORAGE_BACKEND: str = ""
SENTRY_REPLAY_STORAGE_OPTIONS: dict[str, Any] = {}
SENTRY_CHART_RENDERING_ENABLED: bool = False
SENTRY_CHART_RENDERING_CHARTCUTERIE: dict[str, Any] = {"url": "http://127.0.0.1:7901"}
SENTRY_CHART_RENDERING_STORAGE_BACKEND: str = ""
SENTRY_CHART_RENDERING_STORAGE_OPTIONS: dict[str, Any] = {}
SENTRY_DSYM_CACHE_PATH: str = "/tmp/sentry-dsym-cache"
SENTRY_RELEASEFILE_CACHE_PATH: str = "/tmp/sentry-releasefile-cache"
SENTRY_MAIL_ENABLE_REPLIES: bool = False
SENTRY_MAIL_REPLY_HOSTNAME: str = ""
SENTRY_U2F_FACETS: list[str] = []
SENTRY_SMS_TWILIO_ACCOUNT: str = ""
SENTRY_SMS_TWILIO_NUMBER: str = ""
EMAIL_BACKEND = DEAD
EMAIL_HOST = DEAD
EMAIL_PORT = DEAD
EMAIL_HOST_USER = DEAD
EMAIL_HOST_PASSWORD = DEAD
EMAIL_USE_TLS = DEAD
EMAIL_USE_SSL = DEAD
SERVER_EMAIL = DEAD
EMAIL_SUBJECT_PREFIX = DEAD

# Shared btw Auth Provider and Social Auth Plugin
GITHUB_APP_ID = DEAD
GITHUB_API_SECRET = DEAD
# The GitHub login client ID before single-organization mode replaces
# GITHUB_APP_ID with the integration app's. Bootstrap derives it.
SENTRY_GITHUB_LOGIN_CLIENT_ID: str = ""

# Used by Auth Provider
GITHUB_REQUIRE_VERIFIED_EMAIL = DEAD
GITHUB_API_DOMAIN = DEAD
GITHUB_BASE_DOMAIN = DEAD

# Used by Social Auth Plugin
GITHUB_EXTENDED_PERMISSIONS = DEAD
GITHUB_ORGANIZATION = DEAD


# Endpoint to https://github.com/getsentry/sentry-release-registry, used for
# alerting the user of outdated SDKs.
SENTRY_RELEASE_REGISTRY_BASEURL: str | None = None

# Hardcoded SDK versions for SDKs that do not have an entry in the release
# registry.
SDK_VERSIONS = {
    "raven-js": "3.21.0",
    "raven-node": "2.3.0",
    "raven-python": "6.10.0",
    "raven-ruby": "2.7.1",
    "sentry-cocoa": "3.11.1",
    "sentry-java": "1.6.4",
    "sentry-laravel": "1.0.2",
    "sentry-php": "2.0.1",
}

# Some of the migration links below are not ideal, but that is all migration documentation we currently have and can provide at this point
SDK_URLS = {
    "sentry-java": "https://docs.sentry.io/platforms/java/legacy/migration/",
    "@sentry/browser": "https://github.com/getsentry/sentry-javascript/blob/master/MIGRATION.md#migrating-from-raven-js-to-sentrybrowser",
    "sentry-cocoa": "https://docs.sentry.io/platforms/apple/migration/",
    "sentry-php": "https://docs.sentry.io/platforms/php/",
    "sentry-python": "https://docs.sentry.io/platforms/python/migration/",
    "sentry-ruby": "https://docs.sentry.io/platforms/ruby/migration/",
    "sentry-dotnet": "https://docs.sentry.io/platforms/dotnet/migration/#migrating-from-sharpraven-to-sentry-sdk",
    "sentry-go": "https://docs.sentry.io/platforms/go/migration/",
}

DEPRECATED_SDKS = {
    # sdk name => new sdk name
    "raven-java": "sentry-java",
    "raven-java:android": "sentry-java",
    "raven-java:log4j": "sentry-java",
    "raven-java:log4j2": "sentry-java",
    "raven-java:logback": "sentry-java",
    "raven-js": "@sentry/browser",
    "raven-node": "@sentry/browser",
    "raven-objc": "sentry-cocoa",
    "raven-php": "sentry-php",
    "raven-python": "sentry-python",
    "raven-ruby": "sentry-ruby",
    "raven-swift": "sentry-cocoa",
    "raven-csharp": "sentry-dotnet",
    "raven-go": "sentry-go",
    "sentry-android": "sentry-java",
    "sentry-swift": "sentry-cocoa",
    "SharpRaven": "sentry-dotnet",
    # The Ruby SDK used to go by the name 'sentry-raven'...
    "sentry-raven": "sentry-ruby",
}

TERMS_URL: str | None = None
PRIVACY_URL: str | None = None

# Internal sources for debug information files
#
# There are two special values in there: "microsoft" and "ios".  These are
# added by default to any project created.  The "ios" source is currently
# not enabled in the open source build of sentry because it points to a
# sentry internal repository and it's unclear if these can be
# redistributed under the Apple EULA.  If however someone configures their
# own iOS source and name it 'ios' it will be enabled by default for all
# projects.
SENTRY_BUILTIN_SOURCES = {
    "microsoft": {
        "type": "http",
        "id": "sentry:microsoft",
        "name": "Microsoft",
        "layout": {"type": "symstore"},
        "filters": {"filetypes": ["pe", "pdb", "portablepdb", "elf_code", "elf_debug"]},
        "url": "https://msdl.microsoft.com/download/symbols/",
        "is_public": True,
    },
    "nuget": {
        "type": "http",
        "id": "sentry:nuget",
        "name": "NuGet.org",
        "layout": {"type": "symstore"},
        # We mark this source as "requires checksum" so that downloads of
        # portable PDB fies that don't have a debug checksum won't even be
        # attempted. Such downloads always fail with a 403 error. See
        # https://github.com/getsentry/team-ingest/issues/643.
        "filters": {"filetypes": ["portablepdb"], "requires_checksum": True},
        "url": "https://symbols.nuget.org/download/symbols/",
        "is_public": True,
    },
    "citrix": {
        "type": "http",
        "id": "sentry:citrix",
        "name": "Citrix",
        "layout": {"type": "symstore"},
        "filters": {"filetypes": ["pe", "pdb"]},
        "url": "http://ctxsym.citrix.com/symbols/",
        "is_public": True,
    },
    "amd": {
        "type": "http",
        "id": "sentry:amd",
        "name": "AMD",
        "layout": {"type": "symstore"},
        "filters": {"filetypes": ["pe", "pdb"]},
        "url": "https://download.amd.com/dir/bin/",
        "is_public": True,
    },
    "nvidia": {
        "type": "http",
        "id": "sentry:nvidia",
        "name": "NVIDIA",
        "layout": {"type": "symstore"},
        "filters": {"filetypes": ["pe", "pdb"]},
        "url": "https://driver-symbols.nvidia.com/",
        "is_public": True,
    },
    "intel": {
        "type": "http",
        "id": "sentry:intel",
        "name": "Intel",
        "layout": {"type": "symstore"},
        "filters": {"filetypes": ["pe"]},
        "url": "https://software.intel.com/sites/downloads/symbols/",
        "is_public": True,
    },
    "chromium": {
        "type": "http",
        "id": "sentry:chromium",
        "name": "Chromium",
        "layout": {"type": "symstore"},
        "filters": {"filetypes": ["pe", "pdb"]},
        "url": "https://chromium-browser-symsrv.commondatastorage.googleapis.com/",
        "is_public": True,
    },
    "unity": {
        "type": "http",
        "id": "sentry:unity",
        "name": "Unity",
        "layout": {"type": "symstore"},
        "filters": {"filetypes": ["pe", "pdb"]},
        "url": "http://symbolserver.unity3d.com/",
        "is_public": True,
    },
    "mozilla": {
        "type": "http",
        "id": "sentry:mozilla",
        "name": "Mozilla",
        "layout": {"type": "symstore"},
        "url": "https://symbols.mozilla.org/",
        "is_public": True,
    },
    "autodesk": {
        "type": "http",
        "id": "sentry:autodesk",
        "name": "Autodesk",
        "layout": {"type": "symstore"},
        "url": "http://symbols.autodesk.com/",
        "is_public": True,
    },
    "electron": {
        "type": "http",
        "id": "sentry:electron",
        "name": "Electron",
        "layout": {"type": "native"},
        "url": "https://symbols.electronjs.org/",
        "filters": {
            "filetypes": ["pdb", "breakpad", "sourcebundle"],
            # These file paths were empirically determined by examining
            # logs of successful downloads from the Electron symbol server.
            "path_patterns": [
                "*electron*",
                "*ffmpeg*",
                "*libEGL*",
                "*libGLESv2*",
                "*node*",
                "*slack*",
                "*vk_swiftshader*",
            ],
        },
        "is_public": True,
    },
    # === Various Linux distributions ===
    # The `https://debuginfod.elfutils.org/` symbol server is set up to federate
    # to a bunch of distro-specific servers, and they explicitly state that:
    # > If your distro offers a server, you may prefer to link to that one directly
    # In the future, we could add the following servers as well after validating:
    # - https://debuginfod.opensuse.org/
    # - https://debuginfod.debian.net/
    # - https://debuginfod.fedoraproject.org/
    # - https://debuginfod.archlinux.org/
    # - https://debuginfod.centos.org/
    # A couple more servers for less widespread distros are also listed, and there
    # might be even more that are not listed on that page.
    # NOTE: The `debuginfod` layout in symbolicator requires the `/buildid/` prefix
    # to be part of the `url`.
    "ubuntu": {
        "type": "http",
        "id": "sentry:ubuntu",
        "name": "Ubuntu",
        "layout": {"type": "debuginfod"},
        "url": "https://debuginfod.ubuntu.com/buildid/",
        "filters": {"filetypes": ["elf_code", "elf_debug"]},
        "is_public": True,
    },
    # === Gaming / Proton ===
    # Valve's Proton compatibility layer for running Windows games on Linux.
    # This symbol server provides debug symbols for Wine/Proton components.
    # See: https://github.com/ValveSoftware/Proton/blob/proton_10.0/docs/DEBUGGING-WINDOWS.md
    "proton": {
        "type": "http",
        "id": "sentry:proton",
        "name": "SteamOS / Proton",
        "layout": {"type": "symstore"},
        "filters": {"filetypes": ["pe", "pdb"]},
        "url": "https://proton-archive.steamos.cloud/",
        "is_public": True,
    },
    # Valve's debuginfod server for SteamOS and all public Steam Linux Runtime versions.
    # See: https://gitlab.steamos.cloud/steamrt/steam-runtime-tools/-/blob/main/docs/slr-for-game-developers.md#debuginfod
    "steamos": {
        "type": "http",
        "id": "sentry:steamos",
        "name": "SteamOS / Steam Runtime",
        "layout": {"type": "debuginfod"},
        "url": "https://debuginfod.steamos.cloud/buildid/",
        "filters": {"filetypes": ["elf_code", "elf_debug"]},
        "is_public": True,
    },
}

# Relay
# List of PKs explicitly allowed by Sentry.  All relays here are always
# registered as internal relays.
# DEPRECATED !!! (18.May.2021) This entry has been deprecated in favour of
# ~/.sentry/conf.yml (relay.static_auth)
SENTRY_RELAY_WHITELIST_PK = [
    # NOTE (RaduW) This is the relay key for the relay instance used by devservices.
    # This should NOT be part of any production environment.
    # This key should match the key in /sentry/config/relay/credentials.json
    "SMSesqan65THCV6M4qs4kBzPai60LzuDn-xNsvYpuP8"
]

# When open registration is not permitted then only relays in the
# list of explicitly allowed relays can register.
SENTRY_RELAY_OPEN_REGISTRATION = True

# GeoIP
# Used for looking up IP addresses.
# For example /usr/local/share/GeoIP/GeoIPCity.mmdb
GEOIP_PATH_MMDB: str | None = None

# CDN
# If this is an absolute url like e.g.: https://js.sentry-cdn.com/
# the full url will look like this: https://js.sentry-cdn.com/<public_key>.min.js
# otherwise django reverse url lookup will be used.
JS_SDK_LOADER_CDN_URL = ""
# Version of the SDK - Used in header Surrogate-Key sdk/JS_SDK_LOADER_SDK_VERSION
JS_SDK_LOADER_SDK_VERSION = ""
# This should be the url pointing to the JS SDK. It may contain up to two "%s".
# The first "%s" will be replaced with the SDK version, the second one is used
# to inject a bundle modifier in the JS SDK CDN loader. e.g:
# - 'https://browser.sentry-cdn.com/%s/bundle%s.min.js' will become
# 'https://browser.sentry-cdn.com/7.0.0/bundle.es5.min.js'
# - 'https://browser.sentry-cdn.com/%s/bundle.min.js' will become
# 'https://browser.sentry-cdn.com/7.0.0/bundle.min.js'
# - 'https://browser.sentry-cdn.com/6.19.7/bundle.min.js' will stay the same.
JS_SDK_LOADER_DEFAULT_SDK_URL = ""

# block domains which are generally used by spammers -- keep this configurable
# in case a self-hosted install wants to allow it
INVALID_EMAIL_ADDRESS_PATTERN = re.compile(r"\@qq\.com$", re.I)

# This is customizable for sentry.io, but generally should only be additive
# (currently the values not used anymore so this is more for documentation purposes)
SENTRY_USER_PERMISSIONS: tuple[str, ...] = ("broadcasts.admin", "users.admin", "options.admin")

# WARNING(iker): there are two different formats for KAFKA_CLUSTERS: the one we
# use below, and a legacy one that still might be used by self-hosted instances.
# Reading items from this default configuration directly might break deploys.
# To correctly read items from this dictionary and not worry about the format,
# see `sentry.utils.kafka_config.get_kafka_consumer_cluster_options`.
KAFKA_CLUSTERS: dict[str, dict[str, Any]] = {
    "default": {
        "common": {"bootstrap.servers": "127.0.0.1:9092"},
        "producers": {
            "compression.type": "lz4",
            "message.max.bytes": 50000000,  # 50MB, default is 1MB
        },
        "consumers": {},
    }
}


# Mapping of default Kafka topic name to custom names
KAFKA_TOPIC_OVERRIDES: Mapping[str, str] = {}


# Per-topic Kafka consumer client config, keyed by Topic enum value (region-stable,
# unlike cluster names). Merged onto the consumer config after the cluster config and
# before any explicit override_params, so explicit params still win.
KAFKA_TOPIC_CONSUMER_CONFIG: dict[str, dict[str, Any]] = {}


# Mapping of default Kafka topic name to cluster name
# as per KAFKA_CLUSTERS.
# This must be the default name that matches the topic
# in sentry.conf.types.kafka_definition and sentry-kafka-schemas
# and not any environment-specific override value
KAFKA_TOPIC_TO_CLUSTER: dict[str, str] = {
    "events": "default",
    "ingest-events-dlq": "default",
    "ingest-events-backlog": "default",
    "snuba-commit-log": "default",
    "transactions": "default",
    "snuba-transactions-commit-log": "default",
    "outcomes": "default",
    "outcomes-dlq": "default",
    "outcomes-billing": "default",
    "outcomes-billing-dlq": "default",
    "events-subscription-results": "default",
    "transactions-subscription-results": "default",
    "generic-metrics-subscription-results": "default",
    "metrics-subscription-results": "default",
    "subscription-results-eap-items": "default",
    "ingest-events": "default",
    "ingest-feedback-events": "default",
    "ingest-feedback-events-dlq": "default",
    "ingest-attachments": "default",
    "ingest-attachments-dlq": "default",
    "ingest-transactions": "default",
    "ingest-transactions-dlq": "default",
    "ingest-transactions-backlog": "default",
    "ingest-spans": "default",
    "ingest-spans-dlq": "default",
    "ingest-metrics": "default",
    "ingest-metrics-dlq": "default",
    "snuba-metrics": "default",
    "profiles": "default",
    "profiles-call-tree": "default",
    "snuba-profile-chunks": "default",
    "processed-profiles": "default",
    "ingest-replay-events": "default",
    "ingest-replay-recordings": "default",
    "ingest-occurrences": "default",
    "ingest-monitors": "default",
    "monitors-clock-tick": "default",
    "monitors-clock-tasks": "default",
    "monitors-incident-occurrences": "default",
    "uptime-results": "default",
    "generic-events": "default",
    "snuba-generic-events-commit-log": "default",
    "group-attributes": "default",
    "snuba-items": "default",
    "snuba-llm-proxy-cost": "default",
    "shared-resources-usage": "default",
    "buffered-segments": "default",
    "taskworker": "default",
    "taskworker-control": "default",
}


# If True, sentry.utils.arroyo.run_task_with_multiprocessing will actually be
# single-threaded under the hood for performance
KAFKA_CONSUMER_FORCE_DISABLE_MULTIPROCESSING = False


# For Jira, only approved apps can use the access_email_addresses scope
# This scope allows Sentry to use the email endpoint (https://developer.atlassian.com/cloud/jira/platform/rest/v3/#api-rest-api-3-user-email-get)
# We use the email with Jira 2-way sync in order to match the user
JIRA_USE_EMAIL_SCOPE = False

# Where to write the lockfile to.
MIGRATIONS_LOCKFILE_PATH = os.path.join(PROJECT_ROOT, os.path.pardir, os.path.pardir)

# Log error and abort processing (without dropping event, but marking it as failed to process)
# when `symbolicate_event` is taking more than n seconds to process an event.
SYMBOLICATOR_PROCESS_EVENT_HARD_TIMEOUT = 15 * 60

# Log warning when `symbolicate_event` is taking more than n seconds to process an event.
SYMBOLICATOR_PROCESS_EVENT_WARN_TIMEOUT = 2 * 60

# Block `symbolicate_event` for this many seconds to wait for a response from Symbolicator.
SYMBOLICATOR_POLL_TIMEOUT = 5

# The `url` of the different Symbolicator pools.
# We want to route different workloads to a different set of Symbolicator pools.
# This can be as fine-grained as using a different pool for normal "native"
# symbolication, `js` symbolication, and `jvm` symbolication.
# The keys here should match the `SymbolicatorPools` enum
# defined in `src/sentry/lang/native/symbolicator.py`.
# If a specific setting does not exist, this will fall back to the `default` pool.
# If that is not configured, it will fall back to the `url` configured in
# `SENTRY_SYMBOLICATOR_OPTIONS`.
# The settings here are intentionally empty and will fall back to
# `SENTRY_SYMBOLICATOR_OPTIONS` for deployments with a single pool.
SYMBOLICATOR_POOL_URLS: dict[str, str] = {
    # "default": "...",
    # "js": "...",
    # "jvm": "...",
    # "tool": "...",
}

SENTRY_REQUEST_METRIC_ALLOWED_PATHS: tuple[str, ...] = (
    "sentry.web.api",
    "sentry.web.frontend",
    "sentry.api.endpoints",
    "sentry.data_export.endpoints",
    "sentry.discover.endpoints",
    "sentry.incidents.endpoints",
    "sentry.replays.endpoints",
    "sentry.monitors.endpoints",
    "sentry.uptime.endpoints",
    "sentry.issues.endpoints",
    "sentry.integrations.api.endpoints",
    "sentry.users.api.endpoints",
    "sentry.sentry_apps.api.endpoints",
    "sentry.preprod.api.endpoints",
    "sentry.workflow_engine.endpoints",
    "sentry.feedback.endpoints",
)
SENTRY_MAIL_ADAPTER_BACKEND = "sentry.mail.adapter.MailAdapter"

# Project ID used by synthetic monitoring
# Synthetic monitoring recurringly send events, prepared with specific
# attributes, which can be identified through the whole processing pipeline and
# observed mainly for producing stable metrics.
SENTRY_SYNTHETIC_MONITORING_PROJECT_ID: int | None = None

# Similarity cluster to use
# Similarity-v1: uses hardcoded set of event properties for diffing
SENTRY_SIMILARITY_INDEX_REDIS_CLUSTER = "default"

WINTER_2023_GROUPING_CONFIG = "newstyle:2023-01-11"
FALL_2025_GROUPING_CONFIG = "newstyle:2026-01-20"
# Note: When the default config here is updated, `DEFAULT_ENHANCEMENTS_BASE` in
# `sentry.grouping.enhancer.__init__` *may* also need to be updated.
DEFAULT_GROUPING_CONFIG = FALL_2025_GROUPING_CONFIG
BETA_GROUPING_CONFIG = ""

# How long the migration phase for grouping lasts
SENTRY_GROUPING_CONFIG_TRANSITION_DURATION = 90 * 24 * 3600  # 90 days, until groups age out

SENTRY_USE_GRANIAN = True

# Configure service wrapper for reprocessing2 state
SENTRY_REPROCESSING_STORE = "sentry.services.eventstore.reprocessing.redis.RedisReprocessingStore"
# Which cluster is used to store auxiliary data for reprocessing. Note that
# this cluster is not used to store attachments, which live in the attachment
# cache. This is just for buffering up event IDs and storing a counter for
# synchronization/progress report.
SENTRY_REPROCESSING_STORE_OPTIONS: dict[str, Any] = {"cluster": "default"}

# When copying attachments for to-be-reprocessed events into the attachment cache,
# how large is an individual file chunk? Each chunk is stored as Redis key.
SENTRY_REPROCESSING_ATTACHMENT_CHUNK_SIZE = 2**20

# How long tombstones from reprocessing will live.
SENTRY_REPROCESSING_TOMBSTONES_TTL = 24 * 3600

# How long reprocessing counters are kept in Redis before they expire.
SENTRY_REPROCESSING_SYNC_TTL = 30 * 24 * 3600  # 30 days

# How long the reprocessing page claims are kept in Redis before they expire.
SENTRY_REPROCESSING_PAGE_CLAIM_TTL = 24 * 3600  # 1 day

# How many events to query for at once while paginating through an entire
# issue. Note that this needs to be kept in sync with the time-limits on
# `sentry.tasks.reprocessing2.reprocess_group`. That task is responsible for
# copying attachments from filestore into redis and can easily take a couple of
# seconds per event. Better play it safe!
SENTRY_REPROCESSING_PAGE_SIZE = 10

# How many event IDs to buffer up in Redis before sending them to Snuba. This
# is about "remaining events" exclusively.
SENTRY_REPROCESSING_REMAINING_EVENTS_BUF_SIZE = 500

# Timeout for the project counter statement execution.
# In case of contention on the project counter, prevent workers saturation with
# save_event tasks from single project.
# Value is in milliseconds. Set to `None` to disable.
SENTRY_PROJECT_COUNTER_STATEMENT_TIMEOUT = 1000

# Implemented in getsentry to run additional devserver workers.
SENTRY_EXTRA_WORKERS: MutableSequence[str] = []

SAMPLED_DEFAULT_RATE = 0.00075

# Sample rate for backend traces that continue a sampled trace from sentry-cli. The CLI
# and the bundler plugins that drive it sample every trace, and one upload fans out into
# many chunk-upload and assemble requests and tasks, so inheriting their decision uses
# unnecessary span quota.
SENTRY_CLI_APM_SAMPLING: float = 1 if DEBUG else SAMPLED_DEFAULT_RATE

# A set of extra URLs to sample
ADDITIONAL_SAMPLED_URLS: dict[str, float] = {}

# A set of extra tasks to sample
ADDITIONAL_SAMPLED_TASKS: dict[str, float] = {}

# all demo orgs are owned by the user with this email
DEMO_ORG_OWNER_EMAIL: str | None = None

# adds an extra JS to HTML template
INJECTED_SCRIPT_ASSETS: list[str] = []

PG_VERSION: str = os.getenv("PG_VERSION") or "14"

# Zero Downtime Migrations settings as defined at
# https://github.com/tbicr/django-pg-zero-downtime-migrations#settings
ZERO_DOWNTIME_MIGRATIONS_RAISE_FOR_UNSAFE = True
ZERO_DOWNTIME_MIGRATIONS_LOCK_TIMEOUT: str | None = None
ZERO_DOWNTIME_MIGRATIONS_STATEMENT_TIMEOUT: str | None = None
ZERO_DOWNTIME_MIGRATIONS_IDEMPOTENT_SQL = False

if int(PG_VERSION.split(".", maxsplit=1)[0]) < 12:
    # In v0.6 of django-pg-zero-downtime-migrations this settings is deprecated for PostreSQLv12+
    # https://github.com/tbicr/django-pg-zero-downtime-migrations/blob/7b3f5c045b40e656772859af4206acf3f11c0951/CHANGES.md#06

    # Note: The docs have this backwards. We set this to False here so that we always add check
    # constraints instead of setting the column to not null.
    ZERO_DOWNTIME_MIGRATIONS_USE_NOT_NULL = False

SEER_DEFAULT_URL = "http://127.0.0.1:9091"  # for local development
SEER_DEFAULT_TIMEOUT = 30

SEER_BREAKPOINT_DETECTION_URL = SEER_DEFAULT_URL  # for local development, these share a URL
SEER_BREAKPOINT_DETECTION_TIMEOUT = 5

SEER_AUTOFIX_URL = SEER_DEFAULT_URL  # for local development, these share a URL
SEER_SUMMARIZATION_URL = SEER_DEFAULT_URL  # for local development, these share a URL
SEER_PREVENT_AI_URL = SEER_DEFAULT_URL  # for local development, these share a URL
SEER_FIXABILITY_TIMEOUT = 0.6  # 600 milliseconds

SEER_GROUPING_URL = SEER_DEFAULT_URL  # for local development, these share a URL

SEER_ANOMALY_DETECTION_MODEL_VERSION = "v1"
SEER_ANOMALY_DETECTION_URL = SEER_DEFAULT_URL  # for local development, these share a URL
SEER_ANOMALY_DETECTION_TIMEOUT = 5
SEER_HISTORICAL_ANOMALY_DETECTION_TIMEOUT = 10

SEER_ANOMALY_DETECTION_ENDPOINT_URL = (
    f"/{SEER_ANOMALY_DETECTION_MODEL_VERSION}/anomaly-detection/detect"
)

SEER_ALERT_DELETION_URL = (
    f"/{SEER_ANOMALY_DETECTION_MODEL_VERSION}/anomaly-detection/delete-alert-data"
)

SEER_ANOMALY_DETECTION_ALERT_DATA_URL = (
    f"/{SEER_ANOMALY_DETECTION_MODEL_VERSION}/anomaly-detection/alert-data"
)

SEER_AUTOFIX_GITHUB_APP_USER_ID = 157164994
SENTRY_GITHUB_APP_USER_ID = 39604003

SEER_AUTOFIX_FORCE_USE_REPOS: list[dict[str, object]] = []

# For encrypting the access token for the GHE integration
SEER_GHE_ENCRYPT_KEY: str | None = os.getenv("SEER_GHE_ENCRYPT_KEY")

# AWS for Seer: the IAM role this cell's workload assumes, which customer roles trust.
# Each cell has its own role, so the deployment sets this per cell. Empty means AWS for
# Seer is not configured in this cell.
AWS_SEER_PRINCIPAL_ARN: str = os.getenv("AWS_SEER_PRINCIPAL_ARN", "")

# This is the URL to the profiling service
SENTRY_VROOM = os.getenv("VROOM", "http://127.0.0.1:8085")

SENTRY_TEMPEST_URL = os.getenv("TEMPEST", "http://127.0.0.1:9130")

# URL of the teapot GPU crash dump symbolication service, derived from the
# SENTRY_TEAPOT_HOST host:port (the k8s service in SaaS, localhost in dev).
SENTRY_TEAPOT_URL = f"http://{os.getenv('SENTRY_TEAPOT_HOST', 'localhost:8125')}"

# Shared secret used to sign requests to teapot
SENTRY_TEAPOT_SHARED_SECRET = os.getenv("SENTRY_TEAPOT_SHARED_SECRET", "")

SENTRY_REPLAYS_SERVICE_URL = "http://localhost:8090"

# This is useful for testing SSO expiry flows
SENTRY_SSO_EXPIRY_SECONDS = os.environ.get("SENTRY_SSO_EXPIRY_SECONDS", None)

# Set to an iterable of strings matching services so only logs from those services show up
# eg. DEVSERVER_LOGS_ALLOWLIST = {"server", "webpack", "worker"}
DEVSERVER_LOGS_ALLOWLIST: set[str] | None = None

# Filter for logs of incoming requests, which matches on substrings. For example, to prevent the
# server from logging
#
#   `POST 200 /api/0/relays/projectconfigs/?version=3 HTTP/1.1 1915`,
#
# add "/api/0/relays/projectconfigs/" to the list, or to suppress logging of all requests to
# `relays/xxx` endpoints, add "/api/0/relays/".
DEVSERVER_REQUEST_LOG_EXCLUDES: list[str] = []

LOG_API_ACCESS = not IS_DEV or os.environ.get("SENTRY_LOG_API_ACCESS")

# We should not run access logging middleware on some endpoints as
# it is very noisy, and these views are hit by internal services.
ACCESS_LOGS_EXCLUDE_PATHS = ("/api/0/internal/", "/api/0/relays/", "/_warmup/")

VALIDATE_SUPERUSER_ACCESS_CATEGORY_AND_REASON = True
DISABLE_SU_FORM_U2F_CHECK_FOR_LOCAL = False
SUPERUSER_STAFF_EMAIL_SUFFIX: str | None = None

# determines if we enable analytics or not
ENABLE_ANALYTICS = False

MAX_SLOW_CONDITION_ISSUE_ALERTS = 100
MAX_MORE_SLOW_CONDITION_ISSUE_ALERTS = 400
MAX_FAST_CONDITION_ISSUE_ALERTS = 500
MAX_QUERY_SUBSCRIPTIONS_PER_ORG = 1000
MAX_MORE_FAST_CONDITION_ISSUE_ALERTS = 1000

# Workflow limits; low-risk limit for general use, higher one
# for orgs that need it.
MAX_WORKFLOWS_PER_ORG = 1000
MAX_MORE_WORKFLOWS_PER_ORG = 10000

MAX_REDIS_SNOWFLAKE_RETRY_COUNTER = 5

SNOWFLAKE_VERSION_ID = 1
SENTRY_SNOWFLAKE_EPOCH_START = datetime(2022, 8, 8, 0, 0).timestamp()
SENTRY_USE_SNOWFLAKE = False

SENTRY_DEFAULT_LOCKS_BACKEND_OPTIONS: ServiceOptions = {
    "path": "sentry.utils.locking.backends.redis.RedisClusterLockBackend",
    "options": {"cluster": "default"},
}

SENTRY_POST_PROCESS_LOCKS_BACKEND_OPTIONS: ServiceOptions = {
    "path": "sentry.utils.locking.backends.redis.RedisClusterLockBackend",
    "options": {"cluster": "default"},
}
# maximum number of projects allowed to query snuba with for the organization_vitals_overview endpoint
ORGANIZATION_VITALS_OVERVIEW_PROJECT_LIMIT = 300


# Default string indexer cache options
SENTRY_STRING_INDEXER_CACHE_OPTIONS = {
    "cache_name": "default",
}
SENTRY_POSTGRES_INDEXER_RETRY_COUNT = 2

# Settings related to SiloMode
FAIL_ON_UNAVAILABLE_API_CALL = False

DISALLOWED_CUSTOMER_DOMAINS: list[str] = []

SENTRY_ISSUE_PLATFORM_RATE_LIMITER_OPTIONS: dict[str, str] = {}
SENTRY_ISSUE_PLATFORM_FUTURES_MAX_LIMIT = 10000

SENTRY_GROUP_ATTRIBUTES_FUTURES_MAX_LIMIT = 10000

SENTRY_PROCESSED_PROFILES_FUTURES_MAX_LIMIT = 10000
SENTRY_PROFILE_FUNCTIONS_FUTURES_MAX_LIMIT = 10000
SENTRY_PROFILE_CHUNKS_FUTURES_MAX_LIMIT = 10000
SENTRY_PROFILE_OCCURRENCES_FUTURES_MAX_LIMIT = 10000
SENTRY_PROFILE_EAP_FUTURES_MAX_LIMIT = 10000

# How long we should wait for a gateway proxy request to return before giving up
GATEWAY_PROXY_TIMEOUT: int | None = (
    int(os.environ["SENTRY_APIGW_PROXY_TIMEOUT"])
    if os.environ.get("SENTRY_APIGW_PROXY_TIMEOUT")
    else None
)

# Mapping of (logical topic names, slice id) to physical topic names
# and kafka broker names. The kafka broker names are used to construct
# the broker config from KAFKA_CLUSTERS. This is used for slicing only.
SLICED_KAFKA_TOPICS: dict[tuple[str, int], Mapping[str, Any]] = {}

# Used by silo tests -- activate all silo mode test decorators even if not marked stable
FORCE_SILOED_TESTS = os.environ.get("SENTRY_FORCE_SILOED_TESTS", False)

# Set the URL for signup page that we redirect to for the setup wizard if signup=1 is in the query params
SENTRY_SIGNUP_URL: str | None = None

SENTRY_ORGANIZATION_ONBOARDING_TASK = "sentry.onboarding_tasks.backends.organization_onboarding_task.OrganizationOnboardingTaskBackend"

# Previously replays were ingested using the filestore interface and service. Both the
# interface and the service were dropped in favor of reusing the metadata contained
# within ClickHouse and uploading directly to the cloud storage provider.
#
# Default: true. Disabling this option may make older records unretrievable. No data is
# lost as a result of toggling this setting.
SENTRY_REPLAYS_ATTEMPT_LEGACY_FILESTORE_LOOKUP = True

SENTRY_FEATURE_ADOPTION_CACHE_OPTIONS: ServiceOptions = {
    "path": "sentry.models.featureadoption.FeatureAdoptionRedisBackend",
    "options": {"cluster": "default"},
}

SENTRY_PROCESS_SEGMENTS_TRANSACTIONS_SAMPLE_RATE = (
    0.1  # relative to SENTRY_PROCESS_EVENT_APM_SAMPLING
)

ADDITIONAL_BULK_QUERY_DELETES: list[tuple[str, str, str | None]] = []

# Monitor limits to prevent abuse
MAX_MONITORS_PER_ORG = 1500
MAX_ENVIRONMENTS_PER_MONITOR = 1000

# Raise schema validation errors and make the indexer crash (only useful in
# tests)
SENTRY_METRICS_INDEXER_RAISE_VALIDATION_ERRORS = False

# The Redis cluster to use for monitoring the service / consumer health.
SENTRY_SERVICE_MONITORING_REDIS_CLUSTER = "default"

# This is a view of which abstract processing service is backed by which infrastructure.
# Right now, the infrastructure can be `redis`.
#
# For `redis`, one has to provide the cluster id.
# It has to match a cluster defined in `redis.redis_clusters`.
#
# The definition can also be empty, in which case nothing is checked and
# the service is assumed to be healthy.
# However, the service *must* be defined.
SENTRY_PROCESSING_SERVICES: Mapping[str, Any] = {
    "processing-locks": {"redis": "default"},
    "post-process-locks": {"redis": "default"},
}


# If set to true, model cache will read by default from DB read replica in case of cache misses.
# NB: Set to true only if you have multi db setup and django db routing configured.
#     See sentry.db.models.manager.base_query_set how qs.using_replica() works for more details db
#     router implementation.
SENTRY_MODEL_CACHE_USE_REPLICA = False

# Additional consumer definitions beyond the ones defined in sentry.consumers.
# Necessary for getsentry to define custom consumers.
SENTRY_KAFKA_CONSUMERS: dict[str, ConsumerDefinition] = {}

# sentry devserver should _always_ start the following consumers, identified by
# key in SENTRY_KAFKA_CONSUMERS or sentry.consumers.KAFKA_CONSUMERS
DEVSERVER_START_KAFKA_CONSUMERS: MutableSequence[str] = []

if IS_DEV:
    # Streaming AD2 extraction, dev only. Run with `sentry run consumer <name>
    # --consumer-group=<group>`. The extractors produce to ad2-observations, the
    # aggregator to ad2-series-buckets and detection to ad2-episodes; none of these is
    # registered in sentry-kafka-schemas.
    SENTRY_KAFKA_CONSUMERS.update(
        {
            "ad2-extract-errors": {
                "topic": Topic.EVENTS,
                "strategy_factory": "sentry.anomaly_detection.streaming.consumers.ExtractErrorsStrategyFactory",
                "click_options": [
                    click.Option(
                        ["--progress-interval-seconds", "progress_interval_seconds"],
                        default=2.0,
                        type=float,
                        help="How often to report progress through the input.",
                    ),
                ],
            },
            "ad2-extract-spans": {
                "topic": Topic.SNUBA_ITEMS,
                "strategy_factory": "sentry.anomaly_detection.streaming.consumers.ExtractSpansStrategyFactory",
                "click_options": [
                    click.Option(
                        ["--progress-interval-seconds", "progress_interval_seconds"],
                        default=2.0,
                        type=float,
                        help="How often to report progress through the input.",
                    ),
                ],
            },
            "ad2-log-observations": {
                "topic": "ad2-observations",
                "strategy_factory": "sentry.anomaly_detection.streaming.consumers.LogObservationsStrategyFactory",
            },
            "ad2-aggregate-observations": {
                "topic": "ad2-observations",
                "strategy_factory": "sentry.anomaly_detection.streaming.consumers.AggregateObservationsStrategyFactory",
                "click_options": [
                    click.Option(
                        ["--lateness-seconds", "lateness_seconds"],
                        default=90,
                        type=int,
                        help="How long after a bucket ends to wait before closing it.",
                    ),
                    click.Option(
                        ["--buckets-per-minute", "buckets_per_minute"],
                        default=1,
                        type=int,
                        help="Aggregate into buckets of 1/N of a minute.",
                    ),
                    click.Option(
                        ["--source-topic", "source_topics"],
                        default=("events", "snuba-items"),
                        multiple=True,
                        help="Extraction input topics to wait for. Pass only the ones whose "
                        "extractors are running, or no bucket closes.",
                    ),
                ],
            },
            "ad2-log-series-buckets": {
                "topic": "ad2-series-buckets",
                "strategy_factory": "sentry.anomaly_detection.streaming.consumers.LogSeriesBucketsStrategyFactory",
            },
            "ad2-detect-episodes": {
                "topic": "ad2-series-buckets",
                "strategy_factory": "sentry.anomaly_detection.streaming.consumers.DetectEpisodesStrategyFactory",
                "click_options": [
                    click.Option(
                        ["--min-requests", "min_requests"],
                        default=200.0,
                        type=float,
                        help="Median requests per minute a service needs to be checked for rate shifts.",
                    ),
                ],
            },
            "ad2-log-episodes": {
                "topic": "ad2-episodes",
                "strategy_factory": "sentry.anomaly_detection.streaming.consumers.LogEpisodesStrategyFactory",
            },
        }
    )


# Feature flag to turn off role-swapping to help bridge getsentry transition.
USE_ROLE_SWAPPING_IN_TESTS = True

# Threshold for the number of timeouts needed in a day to disable an integration
BROKEN_TIMEOUT_THRESHOLD = 1000

# Controls whether the SDK will send the metrics upstream to the S4S transport.
SENTRY_SDK_UPSTREAM_METRICS_ENABLED = False

# Backwards compatibility for URLs that don't
# have enough context to route via organization.
# New usage of these endpoints should use the region domains,
# but existing customers have been using these routes
# on the main domain for a long time.
REGION_PINNED_URL_NAMES = {
    # Unprefixed issue URLs
    "sentry-api-0-group-details",
    "sentry-api-0-group-activities",
    "sentry-api-0-group-events",
    "sentry-api-0-group-event-details",
    "sentry-api-0-group-notes",
    "sentry-api-0-group-note-details",
    "sentry-api-0-group-hashes",
    "sentry-api-0-group-reprocessing",
    "sentry-api-0-group-stats",
    "sentry-api-0-group-tags",
    "sentry-api-0-group-tag-key-details",
    "sentry-api-0-group-tag-key-values",
    "sentry-api-0-group-user-reports",
    "sentry-api-0-group-attachments",
    "sentry-api-0-group-similar",
    "sentry-api-0-group-external-issues",
    "sentry-api-0-group-external-issues-details",
    "sentry-api-0-group-integrations",
    "sentry-api-0-group-integration-details",
    "sentry-api-0-group-current-release",
    # These paths are used by relay which is implicitly region scoped
    "sentry-api-0-relay-register-challenge",
    "sentry-api-0-relay-register-response",
    "sentry-api-0-relay-projectconfigs",
    "sentry-api-0-relay-publickeys",
    "sentry-api-0-relays-healthcheck",
    "sentry-api-0-relays-details",
    # Backwards compatibility for US customers.
    # New usage of these is region scoped.
    "sentry-js-sdk-loader",
    "sentry-release-hook",
    "sentry-api-0-projects",
    "sentry-api-0-accept-project-transfer",
}
# Used in tests to skip forwarding relay paths to a region silo that does not exist.
APIGATEWAY_PROXY_SKIP_RELAY = False
APIGATEWAY_PROXY_MAX_CONCURRENCY = int(os.environ.get("SENTRY_APIGW_PROXY_MAX_CONCURRENCY", 100))
APIGATEWAY_PROXY_MAX_FAILURES = int(os.environ.get("SENTRY_APIGW_PROXY_MAX_FAILURES", 100))
APIGATEWAY_PROXY_FAILURE_WINDOW = int(os.environ.get("SENTRY_APIGW_PROXY_FAILURE_WINDOW", 60))

# Shared resource ids for accounting
COGS_EVENT_STORE_LABEL = "bigtable_nodestore"

SEER_SIMILARITY_MODEL_VERSION = "v0"
SEER_SIMILAR_ISSUES_URL = f"/{SEER_SIMILARITY_MODEL_VERSION}/issues/similar-issues"
SEER_MAX_GROUPING_DISTANCE = 0.01
SEER_HASH_GROUPING_RECORDS_DELETE_URL = (
    f"/{SEER_SIMILARITY_MODEL_VERSION}/issues/similar-issues/grouping-record/delete-by-hash"
)
SEER_SIMILARITY_CIRCUIT_BREAKER_KEY = "seer.similarity"

SEER_ANOMALY_DETECTION_VERSION = "v1"
SEER_ANOMALY_DETECTION_STORE_DATA_URL = f"/{SEER_ANOMALY_DETECTION_VERSION}/anomaly-detection/store"

UPTIME_REGIONS = [
    UptimeRegionConfig(
        slug="default",
        name="Default Region",
        config_redis_cluster=SENTRY_UPTIME_DETECTOR_CLUSTER,
    ),
]
UPTIME_CONFIG_PARTITIONS = 128

MARKETO_BASE_URL = os.getenv("MARKETO_BASE_URL")
MARKETO_CLIENT_ID = os.getenv("MARKETO_CLIENT_ID")
MARKETO_CLIENT_SECRET = os.getenv("MARKETO_CLIENT_SECRET")
MARKETO_FORM_ID = os.getenv("MARKETO_FORM_ID")

# Devserver configuration overrides.
# Prod flag values written by bin/sync-prod-flags, run by devenv sync.
if IS_DEV:
    _prod_flags = os.path.join(
        os.path.expanduser(os.environ.get("SENTRY_CONF", "~/.sentry")), "prod-flags.json"
    )
    if os.path.exists(_prod_flags):
        with open(_prod_flags, "rb") as f:
            SENTRY_FEATURES.update(orjson.loads(f.read()))

ngrok_host = os.environ.get("SENTRY_DEVSERVER_NGROK")
if ngrok_host:
    SENTRY_OPTIONS["system.url-prefix"] = f"https://{ngrok_host}"
    SENTRY_BASE_HOSTNAME = ngrok_host
    SENTRY_REGION_API_URL_TEMPLATE = ""

    # No multi-region in non-siloed ngrok dev.
    SENTRY_FEATURES["system:multi-region"] = False

    CSRF_TRUSTED_ORIGINS = [f"https://*.{ngrok_host}", f"https://{ngrok_host}"]
    ALLOWED_HOSTS = [f".{ngrok_host}", "localhost", "127.0.0.1", ".docker.internal"]

    SESSION_COOKIE_DOMAIN: str | None = f".{ngrok_host}"
    CSRF_COOKIE_DOMAIN = SESSION_COOKIE_DOMAIN
    SUDO_COOKIE_DOMAIN = SESSION_COOKIE_DOMAIN

if SILO_DEVSERVER or IS_DEV:
    LAUNCHPAD_RPC_SHARED_SECRET = ["launchpad-also-very-long-value-haha"]
    # Dev only: verifies the grants a local Seer signs. Its private half is committed to Seer's
    # .envrc, in a public repository, so anyone can sign grants this key accepts.
    SCM_GIT_GRANT_PUBLIC_KEYS = [
        "-----BEGIN PUBLIC KEY-----\n"
        "MCowBQYDK2VwAyEAq8SFj6uFiEB74zliRdruAG69shgf1FNJbj/UCnK0jFM=\n"
        "-----END PUBLIC KEY-----\n"
    ]

if SILO_DEVSERVER:
    # Add connections for the region & control silo databases.
    DATABASES["control"] = DATABASES["default"].copy()
    DATABASES["control"]["NAME"] = "control"

    # Use the region database in the default connection as region
    # silo database is the 'default' elsewhere in application logic.
    DATABASES["default"]["NAME"] = "region"

    DATABASE_ROUTERS = ("sentry.db.router.SiloRouter",)

    # Addresses are hardcoded based on the defaults
    # we use in commands/devserver.
    region_port = os.environ.get("SENTRY_REGION_SILO_PORT", "8010")
    SENTRY_CELLS = [
        {
            "name": "us",
            "snowflake_id": 1,
            "address": f"http://127.0.0.1:{region_port}",
        }
    ]
    SENTRY_LOCALITIES = [
        {
            "name": "us",
            "cells": ["us"],
            "new_org_cell": "us",
        }
    ]

    SENTRY_FALLBACK_CELL = SENTRY_CELLS[0]["name"]

    # Cross region RPC authentication
    RPC_SHARED_SECRET = [
        "a-long-value-that-is-shared-but-also-secret",
    ]
    RPC_TIMEOUT = 15.0
    SEER_RPC_SHARED_SECRET = ["seers-also-very-long-value-haha"]

    # Key for signing integration proxy requests.
    SENTRY_SUBNET_SECRET = "secret-subnet-signature"

    control_port = os.environ.get("SENTRY_CONTROL_SILO_PORT", "8000")
    SENTRY_CONTROL_ADDRESS = f"http://127.0.0.1:{control_port}"

    # Webserver config
    bind_address = os.environ.get("SENTRY_DEVSERVER_BIND")
    if bind_address:
        bind = str(bind_address).split(":")
        SENTRY_WEB_HOST = bind[0]
        SENTRY_WEB_PORT = int(bind[1])

if ngrok_host and SILO_DEVSERVER:
    # In siloed mode + ngrok we enable multi-region so that
    # the region API URL template is set to the ngrok host.
    SENTRY_REGION_API_URL_TEMPLATE = f"https://{{region}}.{ngrok_host}"
    SENTRY_FEATURES["system:multi-region"] = True

CONDUIT_GATEWAY_PRIVATE_KEY: str | None = os.getenv("CONDUIT_GATEWAY_PRIVATE_KEY")
CONDUIT_GATEWAY_URL: str = os.getenv("CONDUIT_GATEWAY_URL", "http://127.0.0.1:9096")
CONDUIT_GATEWAY_JWT_ISSUER: str = os.getenv("CONDUIT_GATEWAY_JWT_ISSUER", "sentry.io")
CONDUIT_GATEWAY_JWT_AUDIENCE: str = os.getenv("CONDUIT_GATEWAY_JWT_AUDIENCE", "conduit")

CONDUIT_PUBLISH_SECRET: str | None = os.getenv("CONDUIT_PUBLISH_SECRET")
CONDUIT_PUBLISH_URL: str = os.getenv("CONDUIT_PUBLISH_URL", "http://127.0.0.1:9097")
CONDUIT_PUBLISH_JWT_ISSUER: str = os.getenv("CONDUIT_PUBLISH_JWT_ISSUER", "sentry.io")
CONDUIT_PUBLISH_JWT_AUDIENCE: str = os.getenv("CONDUIT_PUBLISH_JWT_AUDIENCE", "conduit")

if IS_DEV:
    # Pair with `devservices up --mode conduit`. These credentials match the
    # development defaults in the conduit repo (.env.default / devservices
    # config). They are dev-only and must never be used in production.
    CONDUIT_GATEWAY_PRIVATE_KEY = (
        os.getenv("CONDUIT_GATEWAY_PRIVATE_KEY")
        or "LS0tLS1CRUdJTiBQUklWQVRFIEtFWS0tLS0tCk1JSUV2UUlCQURBTkJna3Foa2lHOXcwQkFRRUZBQVNDQktjd2dnU2pBZ0VBQW9JQkFRQ2tranZiTU1MRENCckcKNDhhQytCUGd2ZU5IQzJYc3RWYWZxaEJKYkw0cmtOZjVTTHczcWpJZHl2L240dU4rNitzbTc3dUFYZU42elFwVgo4RkZGZmoveFBVbmVmd3pEa1VJYVJvRmVsRld0NHhEOTFkOS9KeW5LMkYxZ2syTzlyaXVUaklXMFVBRTdORnRyCm1hdE5JOU5zTklWdFZMOWY5eEJOanBKV1ZzaVdNU09mNzlvQyt6N3p6YWZzV3lNQUNmaVZ1ejhEOG4wM0JsblAKN2taakdMcWVqZEpPUHFzUVF0VWJOemRiZnBsbXlVMHUxYk1UZFo5RlFrekk1Rm5tL0lhS0NOWHB0RHI1MnJFNAovRE9vT3gvNG1XSUhZQXc1RGJxVWNjMGlTQU5rVXRJNTZPckFjeHNwc0tQU0pLL1V5dGZqRnhPV0REektpS3hmCnZnRVRaV3pCQWdNQkFBRUNnZ0VBSGV1RVBGNktHa0UvOVFiMlVWdGU2YzQ4SXU5OGtXT0tveTZkRld4U3lzTGoKc1N1N0pIZXA4dWEwVGVsZktQVWxaSWZUVkF3OXpsYTIyVmIrdjU2cmEyV1VKNEo3eEphRktSZkdiM2FTZVRHKwpKaGdiTVJmaXJrRldBTGZyTzFJT0ZCNUpOTFlTOHp1YW4xNXAyWFY0KzhRMHVlTGRoRW43eWMzdzV3ZVNJbFB6Cnc3N3VxandodHp5a3JxdUU5R0lJTUt5YnllR2pNbXRUclUzU3hJTXpuVE0wMnN3RlQxRFhMNmIvTStaTzJpaWEKY2ZFTmJwalZ2akxadEpiOHFYT0FJTE1zWUVVRWdIeVMwZytDNlJmc3A4OFQrSFZoOXAzaVlEdzZ5cGkwUGlmbApsZS9TczdPQXdCbW1iK0Z6QWxWRDRQRmxYMi91ZVpOa0wrZDlINTl2RVFLQmdRRGlSdi96WjdtVjJEYmtJVExxCnNLVzczUTl4cmNic3RmaTZwdklRb3Awd1JOSkhjQytiU1hTbUgrK2Q5c2FaTFRvcnI0SDJReUdpdi93OTh3RWQKdWxicVJYVWpINUkvMUpiRmFVR2dmRS9LSmJkQVRQRDR1cVM3NWc4QkhQQkVnU3pEZkQxSTFkZnlxdFhiOW80QwoxVzRDcjhMalhxK2RIR0d2WVRtc3NudkY3UUtCZ1FDNk1FQUM4VGwwUkZiWTNUamJtaWxWUTU5UEhyLzJtaU1WCmJLSGlIMzRDTUNsMkVjRjBJTk9XUzNzd1pWb3pUckRxSTVLL0hzbVhRalJnbnhXdGVzbEpFbFpiQ0g4ckxTWWQKTnVxby9PUVptd2JWY1hDaXNkOEpWZC9CbFNmOG5rTlpFQm9DNll5RVQ4cnZMN1R6aElZbEdjYlVEQVRiZHEzMwogSk0raXdWN25wUUtCZ0FEckhOcldEdkRHd2VKSEtEZS9vOHlSWnlDay9ldTBDV0Jva1E3ME9nTWFKR2haMGplbApJcTRSN3gwTEJWOVZ5YWludTdWT0xITEdxTFZ2cVE5LzFCNTdUYkJvem1VbjdieTdZcUxPSGx6SnJtYTZhVGY1Ck9mWHhSeHBRRGNHWmJKOFdnQUV0clFTMUlNMFZ3Um5OMS9aMjFDbXNGclppaVJyM0lBN05ZcWM1QW9HQVBpczgKUkg4OWV2Z1NzNmp5Z2trd2dmcnBaK2JSbkVzTmFlcnpCdWtURHpIN3RpUHBuNWdTYm4zWHJXbzZPeVdNWnpIbgpudzl0cXFiOWpFR3lZRkcrZ2pxd1FRZE9SeUYxTjQ0TnZzMXFjSzVXRXRFbEZmNGtoaDU1YjA4Wm9mMUthYU81CnU3MDJJVHZ2ZS94SEJJVDhzY2l3bmo5QkkvSzExZThoc2F1MXY4MENnWUVBaWV1RzB4aFdvZCtsNGpwT1dHOFIKQ0pDZ2h6UGRUdGVWUldmUzlVdkJBVEEzcEh2NWFUNDZGZnZMQ1FJVHBDYWFOZk9DVUU4VDNnU1oyQ3N0SmpTYQp0SnBpWXpDbGVjb2lVRVVTVWZqQkQ2cFAxbDJNQ2dWRzlEWkxJOS9rOUtSN3k3VkJpaVdBNUNTY3p0RVhyKy82CkVjTlAvNzV3SkU5WkFDSFI5UGowYnJnPQotLS0tLUVORCBQUklWQVRFIEtFWS0tLS0t"
    )
    CONDUIT_GATEWAY_JWT_ISSUER = os.getenv("CONDUIT_GATEWAY_JWT_ISSUER", "dev.getsentry.net")
    CONDUIT_PUBLISH_SECRET = os.getenv("CONDUIT_PUBLISH_SECRET") or "conduit-dev-secret"
    CONDUIT_PUBLISH_JWT_ISSUER = os.getenv("CONDUIT_PUBLISH_JWT_ISSUER", "dev.getsentry.net")
