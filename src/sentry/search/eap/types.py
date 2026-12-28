from dataclasses import dataclass, field
from enum import Enum
from typing import TYPE_CHECKING, Annotated, Literal, NotRequired, TypedDict

from sentry_protos.snuba.v1.request_common_pb2 import PageToken
from sentry_protos.snuba.v1.trace_item_attribute_pb2 import ExtrapolationMode, Reliability
from sentry_protos.snuba.v1.trace_item_filter_pb2 import TraceItemFilter

from sentry.apidocs.descriptions import ApiDescription
from sentry.search.events.types import EventsResponse

if TYPE_CHECKING:
    from sentry.explore.models import ExploreSavedFormula
    from sentry.search.eap.resolver import SearchResolver


@dataclass(frozen=True)
class FieldsACL:
    functions: set[str] = field(default_factory=set)
    attributes: set[str] = field(default_factory=set)


@dataclass(frozen=True, kw_only=True)
class SearchResolverConfig:
    # Automatically add id, etc. if there are no aggregates
    auto_fields: bool = False
    # Ignore aggregate conditions, if false the query will run but not use any aggregate conditions
    use_aggregate_conditions: bool = True
    # TODO: do we need parser_config_overrides? it looks like its just for alerts
    # Whether to process the results from snuba
    process_results: bool = True
    # If a field is private, it will only be available if it is in the `fields_acl`
    fields_acl: FieldsACL = field(default_factory=lambda: FieldsACL())
    # If set to True, do not extrapolate any values regardless of individual aggregate settings
    disable_aggregate_extrapolation: bool = False
    extrapolation_mode: ExtrapolationMode.ValueType | None = None
    # Whether to set the timestamp granularities to stable buckets
    stable_timestamp_quantization: bool = True
    # Whether to 0 when timeseries results have missing data
    zerofill_timeseries: bool = True
    # When True, ResolvedAttributes whose internal_type is ARRAY are silently dropped based on
    # feature flag organizations:trace-item-details-array-fields
    disable_array_attributes: bool = True
    # API-only visibility enforcement. Non-API callers should leave this as None
    # so backend resolution semantics remain unchanged.
    api_attribute_visibility_item_type: str | None = None
    api_attribute_visibility_include_internal: bool = False
    # The queryset of formulas
    saved_formulas: dict[str, "ExploreSavedFormula"] | None = None
    # Temporary to rollout deprecation
    disable_deprecated_functions: bool = False
    api_attribute_visibility_include_internal_convention_attributes: bool = False
    # Temporary to rollout OTLP histograms, only used by trace metrics
    otlp_histograms: bool = False

    def extra_conditions(
        self,
        search_resolver: "SearchResolver",
        selected_columns: list[str] | None,
        equations: list[str] | None,
    ) -> TraceItemFilter | None:
        return None


CONFIDENCES: dict[Reliability.ValueType, Literal["low", "high"]] = {
    Reliability.RELIABILITY_LOW: "low",
    Reliability.RELIABILITY_HIGH: "high",
}
Confidence = Literal["low", "high"] | None
ConfidenceData = list[dict[str, Confidence]]


# These are the strings that are used in the API for convienence
class SupportedTraceItemType(str, Enum):
    LOGS = "logs"
    SPANS = "spans"
    UPTIME_RESULTS = "uptime_results"
    TRACEMETRICS = "tracemetrics"
    PROFILE_FUNCTIONS = "profile_functions"
    PREPROD = "preprod"
    ATTACHMENTS = "attachments"
    PROCESSING_ERRORS = "processing_errors"
    OCCURRENCES = "occurrences"
    REPLAYS = "replays"
    ENRICHMENT_ATTRIBUTES = "enrichment_attributes"
    SESSIONS = "sessions"


class AttributeSourceType(str, Enum):
    SENTRY = "sentry"
    USER = "user"


class AttributeSource(TypedDict):
    source_type: AttributeSourceType
    is_transformed_alias: NotRequired[bool]


ScalarType = Literal["str", "int", "float", "bool"]
ColumnType = Literal["string", "number", "boolean", "array"]
ScalarValueType = float | bool | str


class TraceItemAttribute(TypedDict):
    name: Annotated[
        str,
        ApiDescription(
            "The public name of the attribute, such as `severity`. A custom number or "
            "boolean attribute is named `tags[<name>,number]` or `tags[<name>,boolean]`"
        ),
    ]
    rawName: NotRequired[Annotated[str, ApiDescription("The name the attribute is stored under")]]
    type: Annotated[
        ScalarType | Literal["array"],
        ApiDescription("The type of the attribute value: `str`, `int`, `float`, `bool` or `array`"),
    ]
    value: Annotated[
        ScalarValueType | list[ScalarValueType],
        ApiDescription(
            "The attribute value. An `int` value is a string, so 64-bit integers keep "
            "their precision. An `array` value is a list of values of one type"
        ),
    ]


class EAPResponse(EventsResponse):
    confidence: ConfidenceData
    page_token: NotRequired[PageToken]


@dataclass()
class AdditionalQueries:
    span: list[str] | None = None
    log: list[str] | None = None
    metric: list[str] | None = None
    occurrences: list[str] | None = None
    enrichment: list[str] | None = None
