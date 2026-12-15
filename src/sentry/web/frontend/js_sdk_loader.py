from __future__ import annotations

import logging
import re
import time
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Callable, NotRequired, TypedDict
from urllib.parse import urlparse

from django.conf import settings
from django.http import HttpResponse, HttpResponseBase
from django.views.generic import View
from packaging.version import Version
from rest_framework.request import Request

from sentry import analytics
from sentry.hybridcloud.apigateway.cell_request_resolvers import (
    CellRequestResolver,
)
from sentry.loader.browsersdkversion import get_available_bundles, get_browser_sdk_version
from sentry.loader.dynamic_sdk_options import DynamicSdkLoaderOption, get_dynamic_sdk_loader_option
from sentry.models.project import Project
from sentry.models.projectkey import ProjectKey
from sentry.models.projectkeymapping import ProjectKeyMapping
from sentry.types.cell import Cell, get_cell_by_name
from sentry.utils import metrics
from sentry.web.frontend.analytics import JsSdkLoaderRendered
from sentry.web.frontend.base import cell_silo_view
from sentry.web.helpers import render_to_response

logger = logging.getLogger(__name__)

CACHE_CONTROL = (
    "public, max-age=3600, s-maxage=60, stale-while-revalidate=315360000, stale-if-error=315360000"
)

# The SDK APIs that the loader exposes as stubs, so that calls made before the actual
# SDK bundle is loaded can be queued up and replayed afterwards. Since these stubs have
# to match the API surface of the SDK version we serve, APIs that only exist in some
# versions are added conditionally in `_get_queueable_apis`.
QUEUEABLE_SDK_APIS = (
    "init",
    "addBreadcrumb",
    "captureMessage",
    "captureException",
    "captureEvent",
    "withScope",
    "showReportDialog",
)


class BundleFeature(StrEnum):
    # In the order in which they appear in bundle names
    TRACING = "tracing"
    REPLAY = "replay"
    FEEDBACK = "feedback"
    LOGS_AND_METRICS = "logs.metrics"


# The loader option that turns each feature on, and the oldest SDK version we serve it for.
_BUNDLE_FEATURE_OPTIONS: dict[BundleFeature, tuple[DynamicSdkLoaderOption, Version]] = {
    BundleFeature.TRACING: (DynamicSdkLoaderOption.HAS_PERFORMANCE, Version("7.0.0")),
    BundleFeature.REPLAY: (DynamicSdkLoaderOption.HAS_REPLAY, Version("7.0.0")),
    BundleFeature.FEEDBACK: (DynamicSdkLoaderOption.HAS_FEEDBACK, Version("7.0.0")),
    BundleFeature.LOGS_AND_METRICS: (
        DynamicSdkLoaderOption.HAS_LOGS_AND_METRICS,
        Version("10.0.0"),
    ),
}

_SENTRY_CDN_HOST = "browser.sentry-cdn.com"

# Bundle names put features first, then variants, in a fixed order. Bundles with any other
# part, such as the `.es6` builds of old majors, are never served.
_BUNDLE_NAME_RE = re.compile(
    r"^bundle(?P<tracing>\.tracing)?(?P<replay>\.replay)?(?P<feedback>\.feedback)?"
    r"(?P<logs_and_metrics>\.logs\.metrics)?(?P<es5>\.es5)?(?P<debug>\.debug)?\.min\.js$"
)


def _features_modifier(features: frozenset[BundleFeature]) -> str:
    return "".join(f".{feature}" for feature in BundleFeature if feature in features)


@dataclass(frozen=True)
class _Bundle:
    features: frozenset[BundleFeature]
    is_es5: bool
    is_debug: bool
    # Base64 sha384 of the file, known only for bundles from the manifest
    sha384: str | None = None

    @property
    def modifier(self) -> str:
        """The part of the file name between `bundle` and `.min.js`"""
        return (
            _features_modifier(self.features)
            + (".es5" if self.is_es5 else "")
            + (".debug" if self.is_debug else "")
        )


def _parse_bundle(name: str, sha384: str) -> _Bundle | None:
    match = _BUNDLE_NAME_RE.match(name)
    if match is None:
        return None
    return _Bundle(
        features=frozenset(feature for feature in BundleFeature if match[feature.name.lower()]),
        is_es5=match["es5"] is not None,
        is_debug=match["debug"] is not None,
        sha384=sha384,
    )


def _select_bundle(
    available: Mapping[str, str],
    requested: frozenset[BundleFeature],
    debug: bool,
) -> _Bundle | None:
    """Picks the smallest published bundle with every requested feature, or else the one
    with the most of them"""
    bundles = {
        bundle
        for name, sha384 in available.items()
        if (bundle := _parse_bundle(name, sha384)) is not None
    }
    if not bundles:
        return None

    features = min(
        {bundle.features for bundle in bundles},
        key=lambda f: (len(requested - f), len(f), _features_modifier(f)),
    )
    # Among the builds with those features, match the requested debug setting first, then
    # prefer an ES5 build when one is published.
    return min(
        (bundle for bundle in bundles if bundle.features == features),
        key=lambda b: (b.is_debug != debug, not b.is_es5),
    )


def _guess_bundle(
    requested: frozenset[BundleFeature], debug: bool, sdk_version: Version
) -> _Bundle:
    """Builds the bundle name from rules, for SDK versions missing from the bundle manifest"""
    # https://docs.sentry.io/platforms/javascript/install/cdn/
    features = set(requested)
    # There is no tracing+feedback bundle without replay.
    if {BundleFeature.TRACING, BundleFeature.FEEDBACK} <= features:
        features.add(BundleFeature.REPLAY)
    # The only logs+metrics bundle with feedback is the full one.
    if {BundleFeature.LOGS_AND_METRICS, BundleFeature.FEEDBACK} <= features:
        features |= {BundleFeature.TRACING, BundleFeature.REPLAY}

    return _Bundle(
        features=frozenset(features),
        # v7 publishes no ES5 build of the replay and feedback bundles.
        is_es5=sdk_version.major == 7
        and not features & {BundleFeature.REPLAY, BundleFeature.FEEDBACK},
        is_debug=debug,
    )


def _log_bundle_fallback(
    reason: str, sdk_version: Version, requested: frozenset[BundleFeature]
) -> None:
    # Every release in the registry has a bundle for each feature combination we serve, so
    # this means the registry or the bundle naming changed.
    logger.error(
        "js-sdk-loader.bundle-fallback",
        extra={
            "reason": reason,
            "sdk_version": str(sdk_version),
            "requested": sorted(requested),
        },
    )


class SdkConfig(TypedDict):
    dsn: str
    tracesSampleRate: NotRequired[float]
    replaysSessionSampleRate: NotRequired[float]
    replaysOnErrorSampleRate: NotRequired[float]
    debug: NotRequired[bool]
    autoInjectFeedback: NotRequired[bool]


class LoaderInternalConfig(TypedDict):
    bundleKindModifier: str
    bundleIntegrity: str | None
    isLazy: bool
    hasPerformance: bool
    hasReplay: bool
    hasDebug: bool
    hasFeedback: bool
    hasLogsAndMetrics: bool
    userEnabledPerformance: bool
    userEnabledReplay: bool
    userEnabledFeedback: bool


class LoaderContext(TypedDict):
    isLazy: bool
    config: NotRequired[SdkConfig]
    jsSdkUrl: NotRequired[str]
    sdkIntegrity: NotRequired[str]
    publicKey: NotRequired[str | None]
    queueableApis: NotRequired[list[str]]


class SdkPublicKeyResolver(CellRequestResolver):
    def resolve(
        self,
        request: Request,
        view_func: Callable[..., HttpResponseBase],
        view_kwargs: dict[str, Any],
    ) -> Cell | None:
        public_key = view_kwargs.get("public_key")
        if not public_key:
            return None

        try:
            project_mapping = ProjectKeyMapping.objects.get(public_key=public_key)
        except ProjectKeyMapping.DoesNotExist:
            return None

        return get_cell_by_name(project_mapping.cell_name)


@cell_silo_view(cell_resolver=SdkPublicKeyResolver())
class JavaScriptSdkLoader(View):
    def _get_loader_config(
        self, key: ProjectKey | None, sdk_version: Version | None
    ) -> LoaderInternalConfig:
        """Picks the SDK bundle to serve and the features to configure in `init`"""

        if not key or not sdk_version:
            return {
                "bundleKindModifier": "",
                "bundleIntegrity": None,
                "isLazy": True,
                "hasPerformance": False,
                "hasReplay": False,
                "hasDebug": False,
                "hasFeedback": False,
                "hasLogsAndMetrics": False,
                "userEnabledPerformance": False,
                "userEnabledReplay": False,
                "userEnabledFeedback": False,
            }

        # v4 and v5 never published debug bundles, so leave debug off rather than set
        # `debug: true` on a bundle that has no debug logging.
        has_debug = sdk_version >= Version("6.0.0") and get_dynamic_sdk_loader_option(
            key, DynamicSdkLoaderOption.HAS_DEBUG
        )
        requested = frozenset(
            feature
            for feature, (option, min_version) in _BUNDLE_FEATURE_OPTIONS.items()
            if sdk_version >= min_version and get_dynamic_sdk_loader_option(key, option)
        )

        available_bundles = get_available_bundles(sdk_version)
        bundle = (
            _select_bundle(available_bundles, requested, has_debug) if available_bundles else None
        )
        if bundle is None:
            # Releases without bundles in the manifest, such as 4.6.6 or a pinned
            # JS_SDK_LOADER_SDK_VERSION, are expected to fall back.
            if available_bundles:
                _log_bundle_fallback("no_match", sdk_version, requested)
            bundle = _guess_bundle(requested, has_debug, sdk_version)
        elif not requested <= bundle.features:
            _log_bundle_fallback("missing_features", sdk_version, requested)

        # The served bundle may ship features the user didn't turn on, because there's no
        # smaller bundle with everything they did turn on. Only features that were both
        # turned on and are in the bundle get configured.
        enabled = requested & bundle.features
        return {
            "bundleKindModifier": bundle.modifier,
            "bundleIntegrity": f"sha384-{bundle.sha384}" if bundle.sha384 else None,
            "isLazy": not bundle.features,
            "hasPerformance": BundleFeature.TRACING in bundle.features,
            "hasReplay": BundleFeature.REPLAY in bundle.features,
            "hasDebug": has_debug,
            "hasFeedback": BundleFeature.FEEDBACK in bundle.features,
            "hasLogsAndMetrics": BundleFeature.LOGS_AND_METRICS in bundle.features,
            "userEnabledPerformance": BundleFeature.TRACING in enabled,
            "userEnabledReplay": BundleFeature.REPLAY in enabled,
            "userEnabledFeedback": BundleFeature.FEEDBACK in enabled,
        }

    def _get_queueable_apis(self, sdk_version: Version) -> list[str]:
        """Returns the names of the APIs the loader should stub out for this SDK version"""
        apis = list(QUEUEABLE_SDK_APIS)

        # `configureScope` was removed in v8 in favour of `getCurrentScope()`
        if sdk_version < Version("8.0.0"):
            apis.append("configureScope")

        return apis

    def _get_context(
        self,
        key: ProjectKey | None,
        sdk_version: Version | None,
        loader_config: LoaderInternalConfig,
    ) -> tuple[LoaderContext, str | None]:
        """Sets context information needed to render the loader"""
        if not key or not sdk_version:
            return (
                {
                    "isLazy": True,
                },
                None,
            )

        js_sdk_loader_default_sdk_url_template_slot_count = (
            settings.JS_SDK_LOADER_DEFAULT_SDK_URL.count("%s")
        )

        try:
            if js_sdk_loader_default_sdk_url_template_slot_count == 2:
                sdk_url = settings.JS_SDK_LOADER_DEFAULT_SDK_URL % (
                    sdk_version,
                    loader_config["bundleKindModifier"],
                )
            elif js_sdk_loader_default_sdk_url_template_slot_count == 1:
                sdk_url = settings.JS_SDK_LOADER_DEFAULT_SDK_URL % (sdk_version,)
            else:
                sdk_url = settings.JS_SDK_LOADER_DEFAULT_SDK_URL
        except TypeError:
            sdk_url = ""  # It fails if it cannot inject the version in the string

        # Only the hashes of our own CDN files are known, and only a URL with both slots
        # loads the bundle that was picked. Self-hosted mirrors may serve their own builds.
        sdk_integrity = ""
        if (
            (bundle_integrity := loader_config["bundleIntegrity"])
            and js_sdk_loader_default_sdk_url_template_slot_count == 2
            and urlparse(settings.JS_SDK_LOADER_DEFAULT_SDK_URL).hostname == _SENTRY_CDN_HOST
        ):
            sdk_integrity = bundle_integrity

        config: SdkConfig = {"dsn": key.dsn_public}

        if loader_config["hasDebug"]:
            config["debug"] = True

        # Only enable feature configs if the user explicitly enabled them, not just because
        # we're loading a bundle that includes those features for compatibility reasons.
        if loader_config["userEnabledPerformance"]:
            config["tracesSampleRate"] = 1

        if loader_config["userEnabledReplay"]:
            config["replaysSessionSampleRate"] = 0.1
            config["replaysOnErrorSampleRate"] = 1

        if loader_config["userEnabledFeedback"]:
            config["autoInjectFeedback"] = True

        return (
            {
                "config": config,
                "jsSdkUrl": sdk_url,
                "sdkIntegrity": sdk_integrity,
                "publicKey": key.public_key,
                "isLazy": loader_config["isLazy"],
                "queueableApis": self._get_queueable_apis(sdk_version),
            },
            sdk_url,
        )

    def get(
        self, request: Request, public_key: str | None, minified: str | None = None
    ) -> HttpResponse:
        """Returns a js file that can be integrated into a website"""
        start_time = time.time()
        key = None

        try:
            key = ProjectKey.objects.get_from_cache(public_key=public_key)
        except ProjectKey.DoesNotExist:
            pass
        else:
            key.project = Project.objects.get_from_cache(id=key.project_id)

        sdk_version = get_browser_sdk_version(key) if key else None
        loader_config = self._get_loader_config(key, sdk_version)
        context, sdk_url = self._get_context(key, sdk_version, loader_config)

        instance = "default"
        if not sdk_url:
            instance = "noop"
            tmpl = "sentry/js-sdk-loader-noop.js.tmpl"
        elif minified is not None:
            instance = "minified"
            tmpl = "sentry/js-sdk-loader.min.js.tmpl"
        else:
            tmpl = "sentry/js-sdk-loader.js.tmpl"

        metrics.incr("js-sdk-loader.rendered", instance=instance, skip_internal=False)

        (
            analytics.record(
                JsSdkLoaderRendered(
                    organization_id=key.project.organization_id,
                    project_id=key.project_id,
                    is_lazy=loader_config["isLazy"],
                    has_performance=loader_config["hasPerformance"],
                    has_replay=loader_config["hasReplay"],
                    has_debug=loader_config["hasDebug"],
                    has_feedback=loader_config["hasFeedback"],
                    has_logs_and_metrics=loader_config["hasLogsAndMetrics"],
                    sdk_version=str(sdk_version) if sdk_version else None,
                    tmpl=tmpl,
                )
            )
            if key
            else None
        )

        response = render_to_response(tmpl, context, content_type="text/javascript")

        response["Access-Control-Allow-Origin"] = "*"
        response["Cache-Control"] = CACHE_CONTROL
        if sdk_version and key:
            response["Surrogate-Key"] = f"project/{key.project_id} sdk/{sdk_version} sdk-loader"

        ms = int((time.time() - start_time) * 1000)
        metrics.distribution("js-sdk-loader.duration", ms, instance=instance, unit="millisecond")

        return response
