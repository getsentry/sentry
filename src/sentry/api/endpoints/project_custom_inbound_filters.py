from __future__ import annotations

import ipaddress
from collections.abc import Mapping, Sequence
from typing import Annotated, Any, Literal, NotRequired, TypedDict

import orjson
from django.db.models import Q, QuerySet
from drf_spectacular.utils import extend_schema, extend_schema_field
from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response
from sentry_relay.exceptions import InvalidReleaseError
from sentry_relay.processing import parse_release

from sentry import audit_log, features
from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases.project import ProjectEndpoint, ProjectSettingPermission
from sentry.api.exceptions import ResourceDoesNotExist
from sentry.api.paginator import OffsetPaginator
from sentry.apidocs.constants import RESPONSE_BAD_REQUEST, RESPONSE_FORBIDDEN, RESPONSE_NOT_FOUND
from sentry.apidocs.descriptions import ApiDescription
from sentry.apidocs.examples.project_examples import ProjectExamples
from sentry.apidocs.formats import NumericId
from sentry.apidocs.parameters import GlobalParams, ProjectParams
from sentry.apidocs.response_types import (
    DetailResponse,
    ValidationErrorResponse,
    as_validation_errors,
)
from sentry.apidocs.utils import inline_sentry_response_serializer
from sentry.auth.principal import resolve_actor
from sentry.constants import SEMVER_FAKE_PACKAGE
from sentry.ingest import legacy_filter_lists
from sentry.ingest.inbound_filters import (
    get_supported_condition_types,
    get_supported_operators,
)
from sentry.models.custominboundfilter import (
    COMPARISON_OPERATORS,
    MAX_FILTERS_PER_PROJECT,
    ConditionOperator,
    ConditionType,
    CustomInboundFilter,
    DataType,
    editor_columns,
)
from sentry.models.project import Project
from sentry.service_accounts.models import ServiceAccountReplica
from sentry.tasks.relay import schedule_invalidate_project_config
from sentry.timeseries_annotations.producers.inbound_filter_change import (
    record_custom_filter_change_as_annotation,
)
from sentry.users.api.serializers.user import SerializedAvatarFields
from sentry.users.services.user.service import user_service
from sentry.viewer_context import ActorId, ActorType

MAX_CONDITIONS_PER_FILTER = 10
# Relay matches every condition value as a glob against each item, so the size of a
# filter bounds how much matching work a single filter can cause. A filter stored
# before this cap keeps its size but cannot grow.
MAX_CONDITION_VALUE_CHARS_PER_FILTER = 4000


# Ingestion feature an organization needs before a filter can target a data type.
_REQUIRED_FEATURE_BY_DATA_TYPE: Mapping[DataType, str] = {
    DataType.LOG: "organizations:ourlogs-ingestion",
    DataType.METRIC: "organizations:tracemetrics-ingestion",
}

# Feature an organization needs before a filter can use a condition type, and the name the
# error message gives the condition.
_REQUIRED_FEATURE_BY_CONDITION_TYPE: Mapping[ConditionType, tuple[str, str]] = {
    ConditionType.ENVIRONMENT: (
        "organizations:inbound-filters-environment-condition",
        "environment",
    ),
    ConditionType.BROWSER_NAME: ("organizations:inbound-filters-browser-condition", "browser"),
    ConditionType.BROWSER_VERSION: ("organizations:inbound-filters-browser-condition", "browser"),
}


class CustomInboundFilterCondition(TypedDict):
    type: str
    operator: str
    value: list[str]


class CustomInboundFilterUserEditor(TypedDict):
    """A user who last saved a custom inbound filter."""

    type: Annotated[Literal["user"], ApiDescription("The kind of editor: a user")]
    id: Annotated[NumericId, ApiDescription("The ID of the user")]
    name: Annotated[
        str,
        ApiDescription(
            "Display name: the user's name, or their email or username if no name is set"
        ),
    ]
    username: Annotated[str, ApiDescription("The username of the user")]
    email: Annotated[str, ApiDescription("The primary email address of the user")]
    avatarUrl: Annotated[str, ApiDescription("Gravatar URL for the primary email address")]
    avatar: Annotated[SerializedAvatarFields, ApiDescription("The avatar of the user")]


class CustomInboundFilterServiceAccountEditor(TypedDict):
    """A service account that last saved a custom inbound filter."""

    type: Annotated[
        Literal["service_account"], ApiDescription("The kind of editor: a service account")
    ]
    id: Annotated[str, ApiDescription("The ID of the service account")]
    name: Annotated[str, ApiDescription("The name of the service account")]
    isActive: Annotated[
        bool, ApiDescription("Whether the service account still exists. False once it's deleted")
    ]


CustomInboundFilterEditor = CustomInboundFilterUserEditor | CustomInboundFilterServiceAccountEditor


class CustomInboundFilterResponse(TypedDict):
    id: str
    name: str | None
    active: bool
    dataType: str
    conditions: list[CustomInboundFilterCondition]
    dateCreated: str
    dateUpdated: str
    legacyFilter: str | None
    updatedBy: NotRequired[CustomInboundFilterEditor | None]


def _condition_value_chars(conditions: list[CustomInboundFilterCondition]) -> int:
    return sum(len(value) for condition in conditions for value in condition["value"])


def _validate_size(
    conditions: list[CustomInboundFilterCondition], stored: CustomInboundFilter | None
) -> None:
    size = _condition_value_chars(conditions)
    if size <= MAX_CONDITION_VALUE_CHARS_PER_FILTER:
        return

    stored_size = _condition_value_chars(stored.conditions) if stored else 0
    if size <= stored_size:
        return

    if stored_size > MAX_CONDITION_VALUE_CHARS_PER_FILTER:
        message = (
            f"This filter already exceeds the {MAX_CONDITION_VALUE_CHARS_PER_FILTER} "
            "character limit for condition values. It can shrink but not grow."
        )
    else:
        message = (
            f"A filter's condition values can have at most "
            f"{MAX_CONDITION_VALUE_CHARS_PER_FILTER} characters in total."
        )
    raise serializers.ValidationError({"conditions": message})


def _is_ip_address_or_range(value: str) -> bool:
    try:
        ipaddress.ip_network(value, strict=False)
    except ValueError:
        return False
    return True


def _is_release_version(release: str) -> bool:
    """
    Whether Relay reads a version out of the release, so that it can compare it. A
    release such as `1.2`, `1.2.3.4-rc.1` or `myapp@1.2.0` has one. A commit hash or a
    glob pattern has none.
    """
    if "@" not in release:
        release = f"{SEMVER_FAKE_PACKAGE}@{release}"
    try:
        parsed = parse_release(release, json_loads=orjson.loads)
    except InvalidReleaseError:
        return False
    return parsed.get("version_parsed") is not None


_OPERATOR_HELP_TEXT = (
    "How the field compares to `value`. `glob` matches the field against each value "
    "as a glob pattern. `equals`, `starts_with`, `contains` and `ends_with` match the "
    "field against each value case-insensitively, with every character read "
    "literally; `does_not_start_with`, `does_not_contain` and `does_not_end_with` "
    "match when the field is set and no value does. `cidr` matches `ip_address` against each value as an "
    "address or a CIDR range, and `not_cidr` matches when no value does. `gt`, `gte`, "
    "`lt` and `lte` compare one value as a version and only apply to `release` and "
    "`browser_version`."
)
_NAME_HELP_TEXT = "A human-readable label for the filter."
_ACTIVE_HELP_TEXT = (
    "Whether the filter drops matching data. An inactive filter is kept but ignored."
)
_CONDITIONS_HELP_TEXT = (
    "Conditions are combined with AND: an event must match every condition to be "
    "filtered out. There is no OR between conditions, so e.g. two release conditions "
    "can express a range (`gte 2.0` and `lt 4.0`). To broaden matching, widen a "
    "condition's values or add separate filters."
)


def _is_browser_version(version: str) -> bool:
    """
    Whether Relay can compare the browser version, such as `120` or `120.0.6099.130`.
    A browser version never names a package, so a value with one would match nothing.
    """
    return "@" not in version and _is_release_version(version)


class CustomInboundFilterConditionSerializer(serializers.Serializer[CustomInboundFilterCondition]):
    type = serializers.ChoiceField(
        choices=[condition_type.value for condition_type in ConditionType],
        help_text=(
            "The field the condition matches against. Every `dataType` accepts `release`, "
            "`environment`, `ip_address`, `browser_name` and `browser_version`. In addition, `error` accepts `error_type`, `error_message` and "
            "`geo_country_code`, `log` accepts `log_message`, and `metric` accepts "
            "`metric_name`. `span` and `all` accept no other types."
        ),
    )
    # A row stored before operators existed carries none, and DRF cannot read a required
    # field that is missing. `validate` requires it on input instead, also on a partial
    # update, where DRF skips the check.
    operator = serializers.ChoiceField(
        choices=[operator.value for operator in ConditionOperator],
        required=False,
        help_text=_OPERATOR_HELP_TEXT,
    )
    value = serializers.ListField(
        child=serializers.CharField(allow_blank=False, trim_whitespace=True),
        allow_empty=False,
        min_length=1,
        help_text=(
            "The values the field is compared to. The condition matches when any value "
            "matches, so multiple values act as OR; a negated operator matches when none "
            "does. A version comparison takes one release "
            "with a version such as `1.2.0` or `myapp@1.2.0`. A comparison with a package "
            "only applies to releases of that package. A `browser_version` comparison "
            "takes a version without a package, such as `120` or `120.0.6099`."
        ),
    )

    def validate(self, attrs: CustomInboundFilterCondition) -> CustomInboundFilterCondition:
        if "operator" not in attrs:
            raise serializers.ValidationError({"operator": "This field is required."})
        condition_type = ConditionType(attrs["type"])
        operator = ConditionOperator(attrs["operator"])

        supported = get_supported_operators(condition_type)
        if operator not in supported:
            raise serializers.ValidationError(
                {
                    "operator": (
                        f"The {condition_type} condition does not take the {operator} "
                        f"operator. It accepts {', '.join(supported)}."
                    )
                }
            )
        if operator in COMPARISON_OPERATORS:
            self._validate_comparison(attrs)
        # Relay never matches an entry it cannot parse as an address or range, so a typo
        # would silently disable part of the filter.
        if condition_type is ConditionType.IP_ADDRESS:
            invalid = [value for value in attrs["value"] if not _is_ip_address_or_range(value)]
            if invalid:
                raise serializers.ValidationError(
                    {"value": f"{', '.join(invalid)} is not an IP address or CIDR range."}
                )
        return attrs

    def _validate_comparison(self, attrs: CustomInboundFilterCondition) -> None:
        if len(attrs["value"]) != 1:
            raise serializers.ValidationError(
                {"value": f"The {attrs['operator']} operator takes exactly one value."}
            )
        condition_type = ConditionType(attrs["type"])
        if condition_type is ConditionType.BROWSER_VERSION:
            if not _is_browser_version(attrs["value"][0]):
                raise serializers.ValidationError(
                    {"value": f"{attrs['value'][0]} is not a version such as 120 or 120.0.6099."}
                )
        # Relay never matches a comparison against a release without a version, so the
        # condition would silently match nothing.
        elif condition_type is ConditionType.RELEASE and not _is_release_version(attrs["value"][0]):
            raise serializers.ValidationError(
                {
                    "value": (
                        f"{attrs['value'][0]} is not a release with a version such as 1.2.0 "
                        "or myapp@1.2.0."
                    )
                }
            )


class CustomInboundFilterConditionRequestSerializer(CustomInboundFilterConditionSerializer):
    """A condition as a request sends it, where the operator is required."""

    operator = serializers.ChoiceField(
        choices=[operator.value for operator in ConditionOperator],
        help_text=_OPERATOR_HELP_TEXT,
    )


class CustomInboundFilterSerializer(serializers.ModelSerializer[CustomInboundFilter]):
    """
    A filter as the API returns it. Requests go through
    `CustomInboundFilterRequestSerializer`, which takes only the fields a caller can set.
    """

    id = serializers.CharField(read_only=True, help_text="The ID of the filter.")
    name = serializers.CharField(max_length=256, allow_null=True, help_text=_NAME_HELP_TEXT)
    active = serializers.BooleanField(help_text=_ACTIVE_HELP_TEXT)
    dataType = serializers.ChoiceField(
        source="data_type",
        choices=[data_type.value for data_type in DataType],
        help_text=(
            "The data the filter matches against. `all` is the catch-all: it filters every "
            "data type Sentry ingests, including ones added later, and accepts only the "
            "conditions that every data type carries a field for."
        ),
    )
    conditions = CustomInboundFilterConditionSerializer(
        many=True,
        allow_empty=False,
        max_length=MAX_CONDITIONS_PER_FILTER,  # type: ignore[call-arg]  # many=True -> ListSerializer
        help_text=_CONDITIONS_HELP_TEXT,
    )
    dateCreated = serializers.DateTimeField(
        source="date_added", read_only=True, help_text="When the filter was created."
    )
    dateUpdated = serializers.DateTimeField(
        source="date_updated", read_only=True, help_text="When the filter was last changed."
    )
    legacyFilter = serializers.CharField(
        source="legacy_filter",
        read_only=True,
        allow_null=True,
        help_text=(
            "Set on a filter that holds one of the filter lists of the project settings, to "
            "the id its outcomes are reported under. Such a filter keeps its data type and "
            "its one condition: only the name, the active flag and the condition values "
            "can change, and deleting it empties the list."
        ),
    )
    updatedBy = serializers.SerializerMethodField(
        help_text=(
            "Who last created or modified the filter: a user or a service account. Null when "
            "nobody is recorded, as on a filter not saved since Sentry started recording "
            "editors, or once the editor's user account is deleted."
        ),
    )

    class Meta:
        model = CustomInboundFilter
        fields = [
            "id",
            "name",
            "active",
            "dataType",
            "conditions",
            "dateCreated",
            "dateUpdated",
            "legacyFilter",
            "updatedBy",
        ]

    @extend_schema_field(
        inline_sentry_response_serializer(
            "CustomInboundFilterEditor", CustomInboundFilterEditor | None
        )
    )
    def get_updatedBy(self, custom_filter: CustomInboundFilter) -> CustomInboundFilterEditor | None:
        # The editor is resolved by `serialize_custom_inbound_filters` and passed in through the context.
        return self.context.get("updated_by")

    def create(self, validated_data: dict[str, Any]) -> CustomInboundFilter:
        return CustomInboundFilter.objects.create(**validated_data)

    def validate_dataType(self, data_type: str) -> str:
        organization = self.context["project"].organization
        request = self.context["request"]

        required_feature = _REQUIRED_FEATURE_BY_DATA_TYPE.get(DataType(data_type))
        if required_feature and not features.has(
            required_feature, organization, actor=request.user
        ):
            raise serializers.ValidationError(
                f"{data_type.capitalize()} filters are not enabled for this organization."
            )

        return data_type

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        # A partial update may change the data type or the conditions alone, so the
        # other side comes from the stored filter.
        stored = self.instance
        if stored is None:
            conditions = attrs["conditions"]
            data_type = DataType(attrs["data_type"])
        else:
            conditions = attrs.get("conditions", stored.conditions)
            data_type = DataType(attrs.get("data_type", stored.data_type))

        if "conditions" in attrs:
            _validate_size(conditions, stored)

        if stored is not None and stored.legacy_filter:
            _validate_legacy_row_change(stored, data_type, conditions)

        if "conditions" in attrs:
            _validate_feature_conditions_of_organization_for_inbound_filter(
                conditions=conditions,
                organization=self.context["project"].organization,
                request=self.context["request"],
            )

        supported = get_supported_condition_types(data_type)
        unsupported = sorted({condition["type"] for condition in conditions} - set(supported))
        if unsupported:
            raise serializers.ValidationError(
                {
                    "conditions": (
                        f"A filter on {data_type.value} data cannot use the "
                        f"{', '.join(unsupported)} condition. It accepts "
                        f"{', '.join(supported)}."
                    )
                }
            )

        return attrs


class CustomInboundFilterRequestSerializer(CustomInboundFilterSerializer):
    """
    The body of a create or update request: the fields a caller can set. The server sets
    the id, the dates and the legacy filter, so they are not part of it.
    """

    name = serializers.CharField(
        max_length=256,
        allow_blank=True,
        allow_null=True,
        required=False,
        trim_whitespace=True,
        help_text=_NAME_HELP_TEXT,
    )
    active = serializers.BooleanField(required=False, help_text=_ACTIVE_HELP_TEXT)
    conditions = CustomInboundFilterConditionRequestSerializer(
        many=True,
        allow_empty=False,
        max_length=MAX_CONDITIONS_PER_FILTER,  # type: ignore[call-arg]  # many=True -> ListSerializer
        help_text=_CONDITIONS_HELP_TEXT,
    )

    class Meta(CustomInboundFilterSerializer.Meta):
        fields = ["name", "active", "dataType", "conditions"]


class CustomInboundFilterUpdateRequestSerializer(CustomInboundFilterRequestSerializer):
    """The body of an update request. An update changes only the fields it sends."""

    def get_fields(self) -> dict[str, serializers.Field[Any, Any, Any, Any]]:
        fields = super().get_fields()
        for field in fields.values():
            field.required = False
        return fields


def _validate_legacy_row_change(
    stored: CustomInboundFilter,
    data_type: DataType,
    conditions: list[CustomInboundFilterCondition],
) -> None:
    """
    The project details API maps a legacy list onto the one condition of its row, so only
    the condition values may change.
    """
    assert stored.legacy_filter is not None
    list_name = legacy_filter_lists.list_name(stored.legacy_filter)
    if data_type.value != stored.data_type:
        raise serializers.ValidationError(
            {"dataType": f"The data type cannot be changed on the {list_name} filter."}
        )
    condition = stored.conditions[0]
    # A stored condition without an operator is a glob condition.
    stored_operator = condition.get("operator", ConditionOperator.GLOB.value)
    if (
        len(conditions) != 1
        or conditions[0]["type"] != condition["type"]
        or conditions[0].get("operator", ConditionOperator.GLOB.value) != stored_operator
    ):
        raise serializers.ValidationError(
            {
                "conditions": (
                    f"The condition cannot be changed on the {list_name} filter. "
                    f"Only its values can."
                )
            }
        )


def _validate_feature_conditions_of_organization_for_inbound_filter(
    conditions: list[CustomInboundFilterCondition], organization: Any, request: Request
) -> None:
    for condition_type in sorted({ConditionType(c["type"]) for c in conditions}):
        required = _REQUIRED_FEATURE_BY_CONDITION_TYPE.get(condition_type)
        if required is None:
            continue
        feature, name = required
        if not features.has(
            feature,
            organization,
            actor=request.user,
        ):
            raise serializers.ValidationError(
                {"conditions": f"The {name} condition is not enabled for this organization."}
            )


def _editors_by_filter(
    filters: Sequence[CustomInboundFilter],
) -> dict[int, CustomInboundFilterEditor]:
    """
    Who last saved each filter, keyed by filter id. A filter is missing when nobody is recorded or its
    user was deleted. A deleted service account stays, inactive.
    """
    user_ids = {f.updated_by_id for f in filters if f.updated_by_id is not None}
    service_account_ids = {
        f.updated_by_service_account_id
        for f in filters
        if f.updated_by_service_account_id is not None
    }

    users: dict[int, CustomInboundFilterUserEditor] = {}
    if user_ids:
        for user in user_service.serialize_many(filter={"user_ids": list(user_ids)}):
            users[int(user["id"])] = {
                "type": "user",
                "id": user["id"],
                "name": user["name"],
                "username": user["username"],
                "email": user["email"],
                "avatarUrl": user["avatarUrl"],
                "avatar": user["avatar"],
            }

    service_accounts: dict[int, CustomInboundFilterServiceAccountEditor] = {}
    if service_account_ids:
        for replica in ServiceAccountReplica.objects.filter(
            service_account_id__in=service_account_ids
        ):
            service_accounts[replica.service_account_id] = {
                "type": "service_account",
                "id": str(replica.service_account_id),
                "name": replica.name,
                "isActive": replica.is_active,
            }

    editors: dict[int, CustomInboundFilterEditor] = {}
    for f in filters:
        found: CustomInboundFilterEditor | None = None
        if f.updated_by_id is not None:
            found = users.get(f.updated_by_id)
        elif f.updated_by_service_account_id is not None:
            found = service_accounts.get(f.updated_by_service_account_id)
        if found is not None:
            editors[f.id] = found
    return editors


def serialize_custom_inbound_filters(
    filters: Sequence[CustomInboundFilter], *, include_updated_by: bool
) -> list[CustomInboundFilterResponse]:
    """`updatedBy` is left out of each result unless `include_updated_by` is set."""
    editors = _editors_by_filter(filters) if include_updated_by else {}
    results: list[CustomInboundFilterResponse] = []
    for custom_filter in filters:
        data = CustomInboundFilterSerializer(
            custom_filter, context={"updated_by": editors.get(custom_filter.id)}
        ).data
        result: CustomInboundFilterResponse = {
            "id": data["id"],
            "name": data["name"],
            "active": data["active"],
            "dataType": data["dataType"],
            "conditions": data["conditions"],
            "dateCreated": data["dateCreated"],
            "dateUpdated": data["dateUpdated"],
            "legacyFilter": data["legacyFilter"],
        }
        if include_updated_by:
            result["updatedBy"] = data["updatedBy"]
        results.append(result)
    return results


def serialize_custom_inbound_filter(
    custom_filter: CustomInboundFilter, *, include_updated_by: bool
) -> CustomInboundFilterResponse:
    return serialize_custom_inbound_filters([custom_filter], include_updated_by=include_updated_by)[
        0
    ]


def editing_actor(request: Request) -> ActorId | None:
    """The user or service account editing a filter."""
    actor = resolve_actor(request.user, request.auth)
    if actor is None:
        return None
    if actor.type in (ActorType.USER, ActorType.AGENT):
        return ActorId(ActorType.USER, actor.user_id)
    if actor.type == ActorType.SERVICE_ACCOUNT:
        return ActorId(ActorType.SERVICE_ACCOUNT, actor.actor_id)
    return None


def _user_filters(project: Project) -> QuerySet[CustomInboundFilter]:
    """
    The filters a user made here, which the per-project cap counts. A row with
    legacy_filter set holds a filter list of the project settings instead. The serializer
    has no writable legacy_filter field, so a request cannot make one.
    """
    return CustomInboundFilter.objects.filter(project_id=project.id, legacy_filter__isnull=True)


def _visible_filters(project: Project) -> QuerySet[CustomInboundFilter]:
    return CustomInboundFilter.objects.filter(
        Q(legacy_filter__isnull=True)
        | Q(legacy_filter__in=legacy_filter_lists.served_legacy_filters(project.organization)),
        project_id=project.id,
    )


class ProjectCustomInboundFilterEndpoint(ProjectEndpoint):
    owner = ApiOwner.TELEMETRY_EXPERIENCE
    permission_classes = (ProjectSettingPermission,)

    def require_inbound_filters_v2(self, request: Request, project: Project) -> None:
        if not features.has(
            "organizations:inbound-filters-v2", project.organization, actor=request.user
        ):
            raise ResourceDoesNotExist

    def includes_updated_by(self, request: Request, project: Project) -> bool:
        return features.has(
            "organizations:inbound-filters-updated-by", project.organization, actor=request.user
        )

    def has_feature(self, request: Request, project: Project) -> bool:
        """
        Whether the project may change its filters. Reads do not need the plan feature:
        Relay stops applying the filters without it, but an organization that left the
        plan still sees what it has, and gets it back on upgrade.
        """
        self.require_inbound_filters_v2(request, project)
        return features.has("projects:custom-inbound-filters", project, actor=request.user)

    def get_custom_inbound_filter(self, project: Project, filter_id: str) -> CustomInboundFilter:
        try:
            return _visible_filters(project).get(id=filter_id)
        except (CustomInboundFilter.DoesNotExist, ValueError):
            raise ResourceDoesNotExist

    @staticmethod
    def get_audit_log_data(
        project: Project,
        custom_filter: CustomInboundFilter,
        operation: str,
        changes: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        data: dict[str, Any] = {
            "project_slug": project.slug,
            "filter_id": str(custom_filter.id),
            "filter_name": custom_filter.name,
            "active": custom_filter.active,
            "data_type": custom_filter.data_type,
            "conditions": custom_filter.conditions,
            "operation": operation,
        }

        if changes:
            data["changes"] = changes

        return data


@cell_silo_endpoint
@extend_schema(tags=["Projects"])
class CustomInboundFiltersEndpoint(ProjectCustomInboundFilterEndpoint):
    publish_status = {
        "GET": ApiPublishStatus.PUBLIC_EXPERIMENTAL,
        "POST": ApiPublishStatus.PUBLIC_EXPERIMENTAL,
    }
    idempotent_methods = frozenset()

    @extend_schema(
        operation_id="listProjectCustomInboundFilters",
        summary="List a Project's Custom Inbound Filters",
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
            GlobalParams.PROJECT_ID_OR_SLUG,
        ],
        responses={
            200: CustomInboundFilterSerializer(many=True),
            400: RESPONSE_BAD_REQUEST,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
        examples=ProjectExamples.LIST_CUSTOM_INBOUND_FILTERS,
    )
    def get(
        self, request: Request, project: Project
    ) -> Response[list[CustomInboundFilterResponse]] | Response[DetailResponse]:
        """
        List the custom inbound filters configured for a project.
        """
        self.require_inbound_filters_v2(request, project)

        filters = _visible_filters(project)
        return self.paginate(
            request=request,
            queryset=filters,
            order_by="id",
            paginator_cls=OffsetPaginator,
            on_results=lambda filters: serialize_custom_inbound_filters(
                filters, include_updated_by=self.includes_updated_by(request, project)
            ),
        )

    @extend_schema(
        operation_id="createProjectCustomInboundFilter",
        summary="Create a Custom Inbound Filter",
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
            GlobalParams.PROJECT_ID_OR_SLUG,
        ],
        request=CustomInboundFilterRequestSerializer,
        responses={
            201: CustomInboundFilterSerializer,
            400: RESPONSE_BAD_REQUEST,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
        examples=ProjectExamples.CUSTOM_INBOUND_FILTER,
    )
    def post(
        self, request: Request, project: Project
    ) -> (
        Response[CustomInboundFilterResponse]
        | Response[DetailResponse]
        | Response[ValidationErrorResponse]
    ):
        """
        Create a custom inbound filter for a project.
        """
        if not self.has_feature(request, project):
            return Response({"detail": "You do not have that feature enabled"}, status=400)

        if _user_filters(project).count() >= MAX_FILTERS_PER_PROJECT:
            return Response(
                {
                    "detail": (
                        f"A project can have at most {MAX_FILTERS_PER_PROJECT} custom inbound "
                        "filters."
                    )
                },
                status=400,
            )

        serializer = CustomInboundFilterRequestSerializer(
            data=request.data,
            context={"project": project, "request": request},
        )
        if not serializer.is_valid():
            return Response(as_validation_errors(serializer), status=400)

        custom_filter = serializer.save(project=project, **editor_columns(editing_actor(request)))

        if custom_filter.active:
            record_custom_filter_change_as_annotation(
                project,
                custom_filter.id,
                DataType(custom_filter.data_type),
                "created",
                request.user,
            )

        self.create_audit_entry(
            request=request,
            organization=project.organization,
            target_object=custom_filter.id,
            event=audit_log.get_event_id("CUSTOM_INBOUND_FILTER"),
            data=self.get_audit_log_data(project, custom_filter, "add"),
        )
        schedule_invalidate_project_config(project_id=project.id, trigger="custom_inbound_filters")

        return Response(
            serialize_custom_inbound_filter(
                custom_filter, include_updated_by=self.includes_updated_by(request, project)
            ),
            status=201,
        )


@cell_silo_endpoint
@extend_schema(tags=["Projects"])
class CustomInboundFilterDetailsEndpoint(ProjectCustomInboundFilterEndpoint):
    publish_status = {
        "GET": ApiPublishStatus.PUBLIC_EXPERIMENTAL,
        "PUT": ApiPublishStatus.PUBLIC_EXPERIMENTAL,
        "DELETE": ApiPublishStatus.PUBLIC_EXPERIMENTAL,
    }
    idempotent_methods = frozenset({"PUT"})

    @extend_schema(
        operation_id="getProjectCustomInboundFilter",
        summary="Retrieve a Custom Inbound Filter",
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
            GlobalParams.PROJECT_ID_OR_SLUG,
            ProjectParams.CUSTOM_INBOUND_FILTER_ID,
        ],
        responses={
            200: CustomInboundFilterSerializer,
            400: RESPONSE_BAD_REQUEST,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
        examples=ProjectExamples.CUSTOM_INBOUND_FILTER,
    )
    def get(
        self, request: Request, project: Project, filter_id: str
    ) -> Response[CustomInboundFilterResponse] | Response[DetailResponse]:
        """
        Retrieve a single custom inbound filter.
        """
        self.require_inbound_filters_v2(request, project)

        custom_filter = self.get_custom_inbound_filter(project, filter_id)
        return Response(
            serialize_custom_inbound_filter(
                custom_filter, include_updated_by=self.includes_updated_by(request, project)
            )
        )

    @extend_schema(
        operation_id="updateProjectCustomInboundFilter",
        summary="Update a Custom Inbound Filter",
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
            GlobalParams.PROJECT_ID_OR_SLUG,
            ProjectParams.CUSTOM_INBOUND_FILTER_ID,
        ],
        request=CustomInboundFilterUpdateRequestSerializer,
        responses={
            200: CustomInboundFilterSerializer,
            400: RESPONSE_BAD_REQUEST,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
        examples=ProjectExamples.CUSTOM_INBOUND_FILTER,
    )
    def put(
        self, request: Request, project: Project, filter_id: str
    ) -> (
        Response[CustomInboundFilterResponse]
        | Response[DetailResponse]
        | Response[ValidationErrorResponse]
    ):
        """
        Update a custom inbound filter's name, active state, or conditions.
        """
        if not self.has_feature(request, project):
            return Response({"detail": "You do not have that feature enabled"}, status=400)

        custom_filter = self.get_custom_inbound_filter(project, filter_id)
        serializer = CustomInboundFilterUpdateRequestSerializer(
            custom_filter,
            data=request.data,
            partial=True,
            context={"project": project, "request": request},
        )
        if not serializer.is_valid():
            return Response(as_validation_errors(serializer), status=400)

        legacy_list = (
            legacy_filter_lists.filter_type_of(custom_filter.legacy_filter)
            if custom_filter.legacy_filter
            else None
        )

        changes: dict[str, Any] = {}
        for field in ("name", "active", "data_type", "conditions"):
            if field not in serializer.validated_data:
                continue

            previous_value = getattr(custom_filter, field)
            new_value = serializer.validated_data[field]
            if field == "conditions" and legacy_list:
                # The values are the lines of the list, stored the way the project
                # details API stores them.
                condition = new_value[0]
                new_value = [
                    {
                        **condition,
                        "value": legacy_filter_lists.clean_lines(legacy_list, condition["value"]),
                    }
                ]
            if previous_value != new_value:
                changes[field] = {"old": previous_value, "new": new_value}
                setattr(custom_filter, field, new_value)

        if changes:
            actor = editing_actor(request)
            editor = editor_columns(actor)
            for column, value in editor.items():
                setattr(custom_filter, column, value)
            update_fields = [*changes.keys(), "date_updated", *editor.keys()]
            if legacy_list and "conditions" in changes:
                # The lines of a legacy list change in the row and in its option together.
                legacy_filter_lists.set_list(
                    project, legacy_list, custom_filter.conditions[0]["value"], actor=actor
                )
                update_fields.remove("conditions")
            custom_filter.save(update_fields=update_fields)
            self.create_audit_entry(
                request=request,
                organization=project.organization,
                target_object=custom_filter.id,
                event=audit_log.get_event_id("CUSTOM_INBOUND_FILTER"),
                data=self.get_audit_log_data(project, custom_filter, "edit", changes),
            )
            if changes.keys() & {"active", "data_type", "conditions"}:
                schedule_invalidate_project_config(
                    project_id=project.id, trigger="custom_inbound_filters"
                )
                record_custom_filter_change_as_annotation(
                    project,
                    custom_filter.id,
                    DataType(custom_filter.data_type),
                    "updated",
                    request.user,
                )

        return Response(
            serialize_custom_inbound_filter(
                custom_filter, include_updated_by=self.includes_updated_by(request, project)
            )
        )

    @extend_schema(
        operation_id="deleteProjectCustomInboundFilter",
        summary="Delete a Custom Inbound Filter",
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
            GlobalParams.PROJECT_ID_OR_SLUG,
            ProjectParams.CUSTOM_INBOUND_FILTER_ID,
        ],
        responses={
            204: None,
            400: RESPONSE_BAD_REQUEST,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
    )
    def delete(
        self, request: Request, project: Project, filter_id: str
    ) -> Response[None] | Response[DetailResponse]:
        """
        Delete a custom inbound filter.
        """
        if not self.has_feature(request, project):
            return Response({"detail": "You do not have that feature enabled"}, status=400)

        custom_filter = self.get_custom_inbound_filter(project, filter_id)
        audit_log_data = self.get_audit_log_data(project, custom_filter, "remove")
        target_object = custom_filter.id

        if custom_filter.active:
            record_custom_filter_change_as_annotation(
                project,
                custom_filter.id,
                DataType(custom_filter.data_type),
                "deleted",
                request.user,
            )

        if custom_filter.legacy_filter:
            # The row holds a filter list of the project settings: deleting it empties the
            # list, in its option too.
            legacy_filter_lists.set_list(
                project,
                legacy_filter_lists.filter_type_of(custom_filter.legacy_filter),
                [],
                actor=editing_actor(request),
            )
        else:
            custom_filter.delete()

        self.create_audit_entry(
            request=request,
            organization=project.organization,
            target_object=target_object,
            event=audit_log.get_event_id("CUSTOM_INBOUND_FILTER"),
            data=audit_log_data,
        )
        schedule_invalidate_project_config(project_id=project.id, trigger="custom_inbound_filters")

        return Response(status=204)
