from __future__ import annotations

import itertools
import time
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Callable, NotRequired, TypedDict

from django.conf import settings
from django.http import HttpResponse, HttpResponseBase
from django.views.generic import View
from packaging.version import Version
from rest_framework.request import Request

from sentry import analytics
from sentry.hybridcloud.apigateway.cell_request_resolvers import (
    CellRequestResolver,
)
from sentry.loader.browsersdkversion import get_browser_sdk_release
from sentry.loader.dynamic_sdk_options import DynamicSdkLoaderOption, get_dynamic_sdk_loader_option
from sentry.models.project import Project
from sentry.models.projectkey import ProjectKey
from sentry.models.projectkeymapping import ProjectKeyMapping
from sentry.types.cell import Cell, get_cell_by_name
from sentry.utils import metrics
from sentry.web.frontend.analytics import JsSdkLoaderRendered
from sentry.web.frontend.base import cell_silo_view
from sentry.web.helpers import render_to_response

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


class Feature(StrEnum):
    """A part of the SDK that only some CDN bundles include, in the order of bundle names"""

    TRACING = "tracing"
    REPLAY = "replay"
    FEEDBACK = "feedback"
    LOGS_AND_METRICS = "logs.metrics"


# The loader option that turns each feature on, and the first SDK major we serve it for.
_FEATURE_OPTIONS = {
    Feature.TRACING: (DynamicSdkLoaderOption.HAS_PERFORMANCE, 7),
    Feature.REPLAY: (DynamicSdkLoaderOption.HAS_REPLAY, 7),
    Feature.FEEDBACK: (DynamicSdkLoaderOption.HAS_FEEDBACK, 7),
    Feature.LOGS_AND_METRICS: (DynamicSdkLoaderOption.HAS_LOGS_AND_METRICS, 10),
}


@dataclass(frozen=True)
class _Bundle:
    # The part of the file name between `bundle` and `.min.js`
    modifier: str = ""
    features: frozenset[Feature] = frozenset()


def _pick_bundle(published: frozenset[str], wanted: frozenset[Feature], debug: bool) -> _Bundle:
    """Picks the smallest published bundle that has every wanted feature.

    The CDN has no bundle for some feature combinations, so the bundle can have more
    features than wanted. Without a match, or when `published` is empty because the
    files of the release are unknown, this is the base bundle, which every release has.
    """
    # v7 has ES5 builds, which the loader prefers. Old releases have no debug builds.
    builds = [".es5.debug", ".debug", ".es5", ""] if debug else [".es5", ""]
    unwanted = [feature for feature in Feature if feature not in wanted]

    for extra_count in range(len(unwanted) + 1):
        for extra in itertools.combinations(unwanted, extra_count):
            features = wanted.union(extra)
            name = "".join(f".{feature}" for feature in Feature if feature in features)
            for build in builds:
                if f"bundle{name}{build}.min.js" in published:
                    return _Bundle(name + build, features)
    return _Bundle()


def _get_sdk_url(sdk_version: Version, bundle: _Bundle) -> str:
    template = settings.JS_SDK_LOADER_DEFAULT_SDK_URL
    # The template can have a slot for the version, and a second one for the modifier.
    args = (str(sdk_version), bundle.modifier)[: template.count("%s")]
    try:
        return template % args if args else template
    except TypeError:
        return ""  # The template has more slots than we can fill


class SdkConfig(TypedDict):
    dsn: str
    tracesSampleRate: NotRequired[float]
    replaysSessionSampleRate: NotRequired[float]
    replaysOnErrorSampleRate: NotRequired[float]
    debug: NotRequired[bool]
    autoInjectFeedback: NotRequired[bool]


def _get_sdk_config(key: ProjectKey, enabled: frozenset[Feature], debug: bool) -> SdkConfig:
    config: SdkConfig = {"dsn": key.dsn_public}
    if debug:
        config["debug"] = True
    if Feature.TRACING in enabled:
        config["tracesSampleRate"] = 1
    if Feature.REPLAY in enabled:
        config["replaysSessionSampleRate"] = 0.1
        config["replaysOnErrorSampleRate"] = 1
    if Feature.FEEDBACK in enabled:
        config["autoInjectFeedback"] = True
    return config


def _get_queueable_apis(sdk_version: Version) -> list[str]:
    """Returns the names of the APIs the loader should stub out for this SDK version"""
    apis = list(QUEUEABLE_SDK_APIS)
    # `configureScope` was removed in v8 in favour of `getCurrentScope()`
    if sdk_version.major < 8:
        apis.append("configureScope")
    return apis


class LoaderContext(TypedDict):
    isLazy: bool
    config: NotRequired[SdkConfig]
    jsSdkUrl: NotRequired[str]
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

        release = get_browser_sdk_release(key) if key else None

        context: LoaderContext = {"isLazy": True}
        bundle = _Bundle()
        debug = False
        sdk_url = ""
        if key and release:
            debug = get_dynamic_sdk_loader_option(key, DynamicSdkLoaderOption.HAS_DEBUG)
            wanted = frozenset(
                feature
                for feature, (option, first_major) in _FEATURE_OPTIONS.items()
                if release.version.major >= first_major
                and get_dynamic_sdk_loader_option(key, option)
            )
            bundle = _pick_bundle(release.bundles, wanted, debug)
            sdk_url = _get_sdk_url(release.version, bundle)
            context = {
                # A bundle can have features that nobody wanted. Those stay off.
                "config": _get_sdk_config(key, wanted & bundle.features, debug),
                "jsSdkUrl": sdk_url,
                "publicKey": key.public_key,
                "isLazy": not bundle.features,
                "queueableApis": _get_queueable_apis(release.version),
            }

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

        if key:
            analytics.record(
                JsSdkLoaderRendered(
                    organization_id=key.project.organization_id,
                    project_id=key.project_id,
                    is_lazy=context["isLazy"],
                    has_performance=Feature.TRACING in bundle.features,
                    has_replay=Feature.REPLAY in bundle.features,
                    has_debug=debug,
                    has_feedback=Feature.FEEDBACK in bundle.features,
                    has_logs_and_metrics=Feature.LOGS_AND_METRICS in bundle.features,
                    sdk_version=str(release.version) if release else None,
                    tmpl=tmpl,
                )
            )

        response = render_to_response(tmpl, context, content_type="text/javascript")

        response["Access-Control-Allow-Origin"] = "*"
        response["Cache-Control"] = CACHE_CONTROL
        if key and release:
            response["Surrogate-Key"] = f"project/{key.project_id} sdk/{release.version} sdk-loader"

        ms = int((time.time() - start_time) * 1000)
        metrics.distribution("js-sdk-loader.duration", ms, instance=instance, unit="millisecond")

        return response
