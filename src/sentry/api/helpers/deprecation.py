from __future__ import annotations

import functools
import logging
from collections.abc import Callable, Mapping
from datetime import UTC, datetime, time, timedelta
from enum import StrEnum
from typing import Any, Concatenate, ParamSpec, TypeVar, cast

import sentry_sdk
from cronsim import CronSim, CronSimError
from django.conf import settings
from django.http.response import HttpResponseBase
from django.utils import timezone
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.status import HTTP_410_GONE as GONE
from sentry_conventions.attributes import ATTRIBUTE

from sentry import features, options
from sentry.apidocs.deprecated_responses import deprecated_response_fields
from sentry.auth.principal import acting_user_id, get_request_auth_kind
from sentry.models.organization import Organization
from sentry.options import UnknownOption
from sentry.organizations.services.organization import RpcOrganization
from sentry.utils import metrics
from sentry.utils.settings import is_self_hosted

GONE_MESSAGE = {"message": "This API no longer exists."}


class DeprecationAction(StrEnum):
    """What a deprecation did to a request, recorded as api.deprecated.action"""

    HEADER = "header"  # only the deprecation headers were added
    GONE = "gone"  # a brownout answered a deprecated endpoint with 410
    STRIPPED = "stripped"  # a brownout left a deprecated field out of the response


DEPRECATION_HEADER = "X-Sentry-Deprecation-Date"
# the option prefix for the brownout schedule when no key is given
DEFAULT_BROWNOUT_KEY = "api.deprecation.brownout"
SUGGESTED_API_HEADER = "X-Sentry-Replacement-Endpoint"
# orgs whose callers stop getting dated deprecated fields during a brownout
DEPRECATED_FIELDS_BROWNOUT_FEATURE = "organizations:deprecated-response-fields-brownout"
# its own header, since an endpoint deprecated with @deprecated already sends DEPRECATION_HEADER
DEPRECATED_FIELDS_HEADER = "X-Sentry-Deprecated-Fields"


logger = logging.getLogger(__name__)


def _serialize_key(key: str) -> tuple[str, str]:
    """Converts the key into an option manager key used for the schedule crontab and blackout duration"""
    return f"{key}-cron", f"{key}-duration"


def _should_be_blocked(deprecation_date: datetime, now: datetime, key: str) -> bool:
    """
    Determines if a request should be blocked given the current date time and a schedule

    For example if the schedule blocks requests at noon for 1 minute, then a request coming in at
    11:59:59 would be allowed while one at 12:00:01 would not

    You can provide a `key` to control the option names that are used.
    By default `api.deprecation.brownout-cron` and `api.deprecation.brownout-duration`
    are used.

    The `-cron` key should contain a crontab compatible expression.
    When the cron expression matches the current time, the endpoint will
    return a `GONE` response.

    The `-duration` option defines how long brownouts will last in seconds.
    """
    if not settings.SENTRY_API_DEPRECATION_BROWNOUTS or now < deprecation_date:
        return False

    # Will need to check redis if the hour fits into the brownout period
    key = DEFAULT_BROWNOUT_KEY if not key else key

    # Retrieve any custom schedule saved
    # Fall back on the default schedule if there's any issue getting a custom one
    cron_key, duration_key = _serialize_key(key)
    try:
        brownout_cron = options.get(cron_key)
    except UnknownOption:
        logger.exception("Unrecognized deprecation key %s", key)
        brownout_cron = options.get("api.deprecation.brownout-cron")

    try:
        brownout_duration = options.get(duration_key)
    except UnknownOption:
        logger.exception("Unrecognized deprecation duration %s", key)
        brownout_duration = options.get("api.deprecation.brownout-duration")

    # Validate the formats, allow requests to pass through if validation failed
    try:
        brownout_duration = timedelta(seconds=brownout_duration)
    except TypeError:
        logger.exception("Invalid brownout duration")
        return False

    try:
        # Move back one minute so we can iterate once and determine if now
        # matches the cron schedule.
        iter = CronSim(brownout_cron, now - timedelta(minutes=1))
    except CronSimError:
        logger.exception("Invalid crontab for blackout schedule")
        return False

    if next(iter) == now.replace(second=0, microsecond=0):
        return True

    # If not, check if now is within `brownout_duration` of the last brownout time
    brownout_start = next(CronSim(brownout_cron, now, reverse=True))
    return brownout_start <= now < brownout_start + brownout_duration


def _add_deprecation_headers(
    response: HttpResponseBase, deprecation_date: datetime, suggested_api: str | None = None
) -> None:
    response[DEPRECATION_HEADER] = deprecation_date.isoformat()
    if suggested_api is not None:
        response[SUGGESTED_API_HEADER] = suggested_api


def has_api_deprecations() -> bool:
    # self hosted gets no deprecation headers or brownouts, except while testing them in development
    return not is_self_hosted() or settings.ENVIRONMENT == "development"


def add_deprecated_fields_header(
    view_cls: type, request: Request, response: HttpResponseBase
) -> None:
    """Lists the deprecated fields of a successful response in DEPRECATED_FIELDS_HEADER
    `view_cls` the endpoint class that handled the request
    `request` the request
    `response` the response, which gets the header
    The header looks like 'role;date="2027-03-01", teams', without the date when no brownout is
    scheduled
    """
    if not has_api_deprecations() or not 200 <= response.status_code < 300:
        return
    fields = deprecated_response_fields(view_cls, request.method)
    if not fields:
        return
    entries = []
    for name in sorted(fields):
        date = fields[name].date
        # quoted, since a structured header (RFC 8941) value can't start with a digit
        entries.append(name if date is None else f'{name};date="{date.isoformat()}"')
    response[DEPRECATED_FIELDS_HEADER] = ", ".join(entries)


def _organization_of(request: Request) -> Organization | RpcOrganization | None:
    """The organization a request is for, from what convert_args resolved
    `request` the request, which every endpoint base gives the organization in convert_args,
    i.e organization, project, team, group and monitor ones
    Returns the organization, or None for endpoints that don't resolve one, i.e user ones
    """
    # read off the request rather than the kwargs, since a group or team endpoint's kwargs only
    # hold the group or team. it's unset before convert_args runs, i.e on an invalid origin
    organization = getattr(request, "organization", None)
    if isinstance(organization, (Organization, RpcOrganization)):
        return organization
    return None


def _without(item: Any, names: set[str]) -> tuple[Any, set[str]]:
    """A copy of a response item without some top-level fields
    `item` one response body, or one item of a list body
    `names` the fields to leave out
    Returns the copy and the fields it actually had. Anything that isn't a dict comes back as is
    """
    if not isinstance(item, dict):
        return item, set()
    # a copy, since the body may be a cached or shared object another request reads too
    stripped: dict[Any, Any] = {}
    removed: set[str] = set()
    for key, value in item.items():
        if key in names:
            removed.add(key)
        else:
            stripped[key] = value
    return stripped, removed


def brown_out_deprecated_fields(
    view_cls: type, request: Request, response: HttpResponseBase, endpoint_kwargs: Mapping[str, Any]
) -> None:
    """Leaves dated deprecated fields out of a successful response while a brownout is on
    `view_cls` the endpoint class that handled the request
    `request` the request
    `response` the response, whose data is replaced with a copy without those fields
    `endpoint_kwargs` the endpoint method's keyword arguments, for the caller attributes
    Applies to every caller, the Sentry UI included, in organizations with
    DEPRECATED_FIELDS_BROWNOUT_FEATURE. Only top-level fields are left out, of a dict body or of
    each dict in a list body
    """
    if not has_api_deprecations() or not isinstance(response, Response):
        return
    if not 200 <= response.status_code < 300:
        return
    now = timezone.now()
    due: dict[str, datetime] = {}
    for name, field in deprecated_response_fields(view_cls, request.method).items():
        if field.date is None:
            continue
        starts = datetime.combine(field.date, time(), UTC)
        if _should_be_blocked(starts, now, ""):
            due[name] = starts
    # the flag check only runs during a brownout window, which is a minute a day by default
    if not due:
        return
    organization = _organization_of(request)
    if organization is None:
        return
    if not features.has(DEPRECATED_FIELDS_BROWNOUT_FEATURE, organization, actor=request.user):
        return

    names = set(due)
    removed: set[str] = set()
    if isinstance(response.data, list):
        items = []
        for item in response.data:
            stripped, item_removed = _without(item, names)
            items.append(stripped)
            removed |= item_removed
        data: Any = items
    else:
        data, removed = _without(response.data, names)
    if not removed:
        return
    response.data = data

    url_name = request.resolver_match.url_name if request.resolver_match else "unknown"
    for name in sorted(removed):
        _record_caller_in_sentry(
            request,
            {**endpoint_kwargs, "organization": organization},
            {
                "api.deprecated.url_name": url_name or "unknown",
                "api.deprecated.action": DeprecationAction.STRIPPED,
                "api.deprecated.field": name,
                "api.deprecated.deprecation_date": due[name].isoformat(),
                "api.deprecated.brownout_key": DEFAULT_BROWNOUT_KEY,
            },
        )
        metrics.incr(
            "api.deprecated.request",
            tags={"url_name": url_name, "action": DeprecationAction.STRIPPED},
        )


def _resolve_route_name(route_name: str, request: Request) -> str | None:
    """Resolve a Django route name into a URL path for the deprecation header.

    Uses the URL resolver's reverse_dict to get the URL template and substitutes
    parameters from the current request where available. Missing parameters are
    replaced with :param_name placeholders.
    """
    from django.urls import get_resolver

    try:
        resolver = get_resolver()
        entries = resolver.reverse_dict.getlist(route_name)
        if not entries:
            logger.warning("deprecation.unknown_route_name", extra={"route_name": route_name})
            return None

        bits, _pattern, _defaults, _converters = entries[0]
        template, params = bits[0]

        if not template:
            logger.warning("deprecation.empty_route_template", extra={"route_name": route_name})
            return None

        request_kwargs: dict[str, str] = {}
        if request.resolver_match is not None:
            request_kwargs = request.resolver_match.kwargs

        subs = {}
        for param in params:
            if param in request_kwargs:
                subs[param] = str(request_kwargs[param])
            else:
                subs[param] = f":{param}"

        resolved = "/" + (template % subs)
        return resolved
    except Exception:
        logger.exception("deprecation.route_resolution_failed", extra={"route_name": route_name})
        return None


def _resolve_suggested_api(suggested_api: str | None, request: Request) -> str | None:
    if suggested_api is None:
        return None
    return _resolve_route_name(suggested_api, request)


MetricAttributes = Mapping[str, str | int]


def _record_caller_in_sentry(
    request: Request,
    endpoint_kwargs: Mapping[str, Any],
    attributes: MetricAttributes,
) -> None:
    """
    Count the request in Sentry with enough attributes to identify who is still calling a
    deprecated API.
    """
    auth = request.auth
    organization = endpoint_kwargs.get("organization")
    optional: dict[str, str | int | None] = {
        "referrer": request.GET.get("referrer"),
        ATTRIBUTE.USER_AGENT_ORIGINAL: request.META.get("HTTP_USER_AGENT"),
        ATTRIBUTE.USER_ID: acting_user_id(request.user),
        "api.deprecated.auth_kind": get_request_auth_kind(request),
        "api.deprecated.token_id": getattr(auth, "entity_id", None) or getattr(auth, "id", None),
        "api.deprecated.application_id": getattr(auth, "application_id", None),
        "api.deprecated.organization_id": getattr(organization, "id", None),
    }
    sentry_sdk.metrics.count(
        "api.deprecated.request",
        1,
        attributes={
            **{name: value for name, value in optional.items() if value is not None},
            **attributes,
            ATTRIBUTE.HTTP_REQUEST_METHOD: request.method,
        },
    )


SelfT = TypeVar("SelfT")
P = ParamSpec("P")
EndpointT = Callable[Concatenate[SelfT, Request, P], HttpResponseBase]


def deprecated(
    deprecation_date: datetime,
    suggested_api: str | None = None,
    key: str = "",
    url_names: list[str] | None = None,
    applies_to: Callable[..., bool] | None = None,
    gone_message: str | None = None,
    metric_attributes: Callable[..., MetricAttributes] | None = None,
    skip_session_brownouts: bool = False,
    skip_brownouts: bool = False,
) -> Callable[[EndpointT[SelfT, P]], EndpointT[SelfT, P]]:
    """
    Deprecation decorator that handles all the overhead related to deprecated endpoints

    Usage example:
    @deprecated(datetime.fromisoformat("2022-01-02T00:00:00Z")
    def get(self, request):

    This decorator does 3 things:
    1) Add additional metrics to be tracked for deprecated endpoints;
    2) Add headers indicating deprecation date to requests on deprecated endpoints;
    3) Start brownouts after the deprectation date, which reject requests if they
       fall within a brownout's blackout window defined by a cron schedule and duration.

    This decorator will do nothing if the environment is self-hosted and not set to 'development'.

    :param deprecation_date: The date at which the endpoint is starts brownouts;
    :param suggested_api: A Django route name for the replacement endpoint
                          (e.g. "sentry-api-0-organization-projects"). Resolved at request time,
                          interpolating URL parameters from the current request and using
                          :param_name placeholders for the rest.
    :param key: The key prefix for an option use for the brownout schedule and duration
                If not set 'api.deprecation.brownout' will be used, which currently
                is using schedule of a 1 minute blackout at noon UTC.
    :param url_names: A list of URL names that are deprecated if an endpoint has multiple URLs
                      and you need to deprecate one of the URLs.
    :param applies_to: A predicate that limits the deprecation to matching requests, such as
                       requests that pass a deprecated parameter value. It is called with the
                       same arguments as the endpoint method. Other requests get no headers
                       and no brownouts.
    :param gone_message: The message returned during a brownout. Overrides the default
                         `GONE_MESSAGE`.
    :param metric_attributes: Returns extra attributes for the Sentry metric that records each
                              caller, such as the deprecated parameter value. It is called with
                              the same arguments as the endpoint method.
    :param skip_session_brownouts: Skips the brownout 410 for session-authenticated requests,
                                   i.e. the Sentry UI. They still get the deprecation headers
                                   and count in the metric; other callers still get brownouts.
                                   Use it while the UI still calls the endpoint, so the UI keeps
                                   working and can read the deprecation date.
    :param skip_brownouts: Skips the brownout 410 for every request. Requests still get the
                           deprecation headers and count in the metric. Use it for an endpoint
                           that stays deprecated but must keep answering, e.g. because old
                           clients fail without it.
    """

    def decorator(func: EndpointT[SelfT, P]) -> EndpointT[SelfT, P]:
        @functools.wraps(func)
        def endpoint_method(
            self: SelfT, request: Request, *args: P.args, **kwargs: P.kwargs
        ) -> HttpResponseBase:
            if not has_api_deprecations():
                return func(self, request, *args, **kwargs)

            url_name = request.resolver_match.url_name if request.resolver_match else "unknown"
            matches = (not url_names or url_name in url_names) and (
                applies_to is None or applies_to(request, *args, **kwargs)
            )
            if not matches:
                return func(self, request, *args, **kwargs)

            now = timezone.now()

            blocked = (
                now > deprecation_date
                and not skip_brownouts
                and not (skip_session_brownouts and get_request_auth_kind(request) == "session")
                and _should_be_blocked(deprecation_date, now, key)
            )
            metric_action = DeprecationAction.GONE if blocked else DeprecationAction.HEADER
            _record_caller_in_sentry(
                request,
                kwargs,
                {
                    **(metric_attributes(request, *args, **kwargs) if metric_attributes else {}),
                    "api.deprecated.url_name": url_name or "unknown",
                    "api.deprecated.action": metric_action,
                    "api.deprecated.deprecation_date": deprecation_date.isoformat(),
                    "api.deprecated.brownout_key": key or DEFAULT_BROWNOUT_KEY,
                },
            )
            if blocked:
                body = {"message": gone_message} if gone_message else GONE_MESSAGE
                response: HttpResponseBase = Response(body, status=GONE)
            else:
                response = func(self, request, *args, **kwargs)

            metrics.incr(
                "api.deprecated.request",
                tags={
                    "url_name": url_name,
                    "action": metric_action,
                },
            )
            resolved_api = _resolve_suggested_api(suggested_api, request)
            _add_deprecation_headers(response, deprecation_date, resolved_api)

            return response

        return cast("EndpointT[SelfT, P]", endpoint_method)

    return decorator
