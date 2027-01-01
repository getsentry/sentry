from __future__ import annotations

from inspect import getdoc
from typing import Annotated, Literal

import msgspec
from drf_spectacular.utils import extend_schema_serializer

from sentry.api.inputs import InputValidationError
from sentry.apidocs.omissions import sentry_schema_serializer
from sentry.loader.browsersdkversion import get_all_browser_sdk_version_choices
from sentry.loader.dynamic_sdk_options import DynamicSdkLoaderOption
from sentry.models.projectkey import UseCase

_RATE_LIMIT_MAX_WINDOW = 60 * 60 * 24
_BROWSER_SDK_VERSIONS = frozenset(value for value, _ in get_all_browser_sdk_version_choices())


def _empty_integer(value: int | Literal[""] | None | msgspec.UnsetType) -> int | None:
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    return None


@extend_schema_serializer(component_name="RateLimit")
class RateLimitInput(msgspec.Struct):
    """
    Applies a rate limit to cap the number of errors accepted during a given time window. To
    disable entirely set `rateLimit` to null.
    ```json
    {
        "rateLimit": {
            "window": 7200, // time in seconds
            "count": 1000 // error cap
        }
    }
    ```
    """

    count: Annotated[int, msgspec.Meta(ge=0)] | Literal[""] | None | msgspec.UnsetType = (
        msgspec.UNSET
    )
    window: (
        Annotated[int, msgspec.Meta(ge=0, le=_RATE_LIMIT_MAX_WINDOW)]
        | Literal[""]
        | None
        | msgspec.UnsetType
    ) = msgspec.UNSET

    def normalized(self) -> tuple[int | None, int | None] | None:
        if isinstance(self.count, msgspec.UnsetType) and isinstance(self.window, msgspec.UnsetType):
            return None
        return _empty_integer(self.count), _empty_integer(self.window)


@extend_schema_serializer(component_name="DynamicSdkLoaderOption")
class DynamicSdkLoaderOptionsInput(msgspec.Struct, rename="camel"):
    """
    Configures multiple options for the Javascript Loader Script.
    - `Performance Monitoring`
    - `Debug Bundles & Logging`
    - `Session Replay` - Note that the loader will load the ES6 bundle instead of the ES5 bundle.
    - `User Feedback` - Note that the loader will load the ES6 bundle instead of the ES5 bundle.
    - `Logs and Metrics` - Note that the loader will load the ES6 bundle instead of the ES5 bundle. Requires SDK >= 10.0.0.
    ```json
    {
        "dynamicSdkLoaderOptions": {
            "hasReplay": true,
            "hasPerformance": true,
            "hasDebug": true,
            "hasFeedback": true,
            "hasLogsAndMetrics": true
        }
    }
    ```
    """

    has_replay: bool | msgspec.UnsetType = msgspec.UNSET
    has_performance: bool | msgspec.UnsetType = msgspec.UNSET
    has_debug: bool | msgspec.UnsetType = msgspec.UNSET
    has_feedback: bool | msgspec.UnsetType = msgspec.UNSET
    has_logs_and_metrics: bool | msgspec.UnsetType = msgspec.UNSET

    def to_options(self) -> dict[str, bool]:
        options: dict[str, bool] = {}
        if not isinstance(self.has_replay, msgspec.UnsetType):
            options[DynamicSdkLoaderOption.HAS_REPLAY.value] = self.has_replay
        if not isinstance(self.has_performance, msgspec.UnsetType):
            options[DynamicSdkLoaderOption.HAS_PERFORMANCE.value] = self.has_performance
        if not isinstance(self.has_debug, msgspec.UnsetType):
            options[DynamicSdkLoaderOption.HAS_DEBUG.value] = self.has_debug
        if not isinstance(self.has_feedback, msgspec.UnsetType):
            options[DynamicSdkLoaderOption.HAS_FEEDBACK.value] = self.has_feedback
        if not isinstance(self.has_logs_and_metrics, msgspec.UnsetType):
            options[DynamicSdkLoaderOption.HAS_LOGS_AND_METRICS.value] = self.has_logs_and_metrics
        return options


@extend_schema_serializer(component_name="ProjectKeyPost")
@sentry_schema_serializer(
    omit_from_public_schema={
        "public": "Lets a caller supply existing DSN key material; used by relocation and import, not by general clients.",
        "secret": "Lets a caller supply existing DSN key material; used by relocation and import, not by general clients.",
    }
)
class ProjectKeyCreateInput(msgspec.Struct, rename="camel"):
    name: Annotated[
        str | None,
        msgspec.Meta(
            description="The optional name of the key. If not provided it will be automatically generated."
        ),
    ] = None
    rate_limit: RateLimitInput | msgspec.UnsetType = msgspec.UNSET
    public: Annotated[str, msgspec.Meta(pattern=r"^[a-f0-9]{32}$")] | None = None
    secret: Annotated[str, msgspec.Meta(pattern=r"^[a-f0-9]{32}$")] | None = None
    use_case: UseCase | msgspec.UnsetType = msgspec.UNSET


@extend_schema_serializer(component_name="UpdateClientKey")
class ProjectKeyUpdateInput(msgspec.Struct, rename="camel"):
    name: Annotated[str | None, msgspec.Meta(description="The name for the client key.")] = None
    is_active: Annotated[
        bool | msgspec.UnsetType,
        msgspec.Meta(description="Activate or deactivate the client key."),
    ] = msgspec.UNSET
    rate_limit: Annotated[
        RateLimitInput | None | msgspec.UnsetType,
        msgspec.Meta(description=getdoc(RateLimitInput)),
    ] = msgspec.UNSET
    browser_sdk_version: Annotated[
        str | msgspec.UnsetType,
        msgspec.Meta(
            description="The Sentry Javascript SDK version to use. The currently supported options are:\n\n* `latest` - Most recent version\n* `7.x` - Version 7 releases",
            extra_json_schema={"enum": ["latest", "7.x"]},
        ),
    ] = msgspec.UNSET
    dynamic_sdk_loader_options: Annotated[
        DynamicSdkLoaderOptionsInput | None | msgspec.UnsetType,
        msgspec.Meta(description=getdoc(DynamicSdkLoaderOptionsInput)),
    ] = msgspec.UNSET


def _validate_name(name: str | None, errors: dict[str, list[str]]) -> str | None:
    if name is None:
        return None
    stripped = name.strip()
    if len(stripped) > 64:
        errors["name"] = ["Ensure this field has no more than 64 characters."]
    return stripped


def normalize_project_key_create_input(
    payload: ProjectKeyCreateInput,
) -> ProjectKeyCreateInput:
    errors: dict[str, list[str]] = {}
    payload.name = _validate_name(payload.name, errors)
    if errors:
        raise InputValidationError(errors)
    return payload


def normalize_project_key_update_input(
    payload: ProjectKeyUpdateInput,
) -> ProjectKeyUpdateInput:
    errors: dict[str, list[str]] = {}
    payload.name = _validate_name(payload.name, errors)
    if (
        not isinstance(payload.browser_sdk_version, msgspec.UnsetType)
        and payload.browser_sdk_version not in _BROWSER_SDK_VERSIONS
    ):
        errors["browserSdkVersion"] = ["Invalid value."]
    if errors:
        raise InputValidationError(errors)
    return payload
