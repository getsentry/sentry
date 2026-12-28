from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from typing import Annotated, Any, NotRequired, TypedDict, cast

import sentry_sdk
import sqlparse
from django.contrib.auth.models import AnonymousUser
from sentry_relay.processing import meta_with_chunks
from sentry_sdk import traces

from sentry import options
from sentry.api.serializers import Serializer, register, serialize
from sentry.api.serializers.models.event_metadata import (
    EventMetadataResponse,
    serialize_event_metadata,
)
from sentry.api.serializers.models.eventattachment import EventAttachmentSerializerResponse
from sentry.api.serializers.models.release import GroupEventReleaseSerializer
from sentry.api.serializers.models.userreport import UserReportSerializerResponse
from sentry.api.serializers.types import GroupEventReleaseSerializerResponse
from sentry.apidocs.descriptions import ApiDescription, ApiSchema
from sentry.apidocs.formats import HexId, NumericId, hex_id, numeric_id
from sentry.eventtypes import EventTypeStr
from sentry.grouping.api import GroupingConfig
from sentry.incidents.typings.metric_issue_evidence import MetricIssueOccurrenceResponse
from sentry.interfaces.contexts import contexts_response_schema
from sentry.interfaces.sdk import EventSdkApiContext
from sentry.interfaces.user import EventUserApiContext
from sentry.issues.issue_occurrence import IssueOccurrenceResponse
from sentry.models.eventattachment import EventAttachment
from sentry.models.eventerror import EventError, EventErrorApiContext
from sentry.models.release import Release
from sentry.models.userreport import UserReport
from sentry.sdk_updates import SdkSetupState, SdkUpdateSuggestionResponse, get_suggested_updates
from sentry.search.utils import convert_user_tag_to_query, map_device_class_level
from sentry.services import eventstore
from sentry.services.eventstore.models import Event, GroupEvent
from sentry.stacktraces.processing import find_stacktraces_in_data
from sentry.users.models.user import User
from sentry.users.services.user.model import RpcUser
from sentry.utils.json import prune_empty_keys
from sentry.utils.safe import get_path

CRASH_FILE_TYPES = {"event.minidump"}
RESERVED_KEYS = frozenset(["user", "sdk", "device", "contexts"])

FORMATTED_BREADCRUMB_CATEGORIES = frozenset(["query", "sql.query"])
FORMATTED_SPAN_OPS = frozenset(["db", "db.query", "db.sql.query"])
SQL_DOUBLEQUOTES_REGEX = re.compile(r"\"([a-zA-Z0-9_]+?)\"")
MAX_SQL_FORMAT_OPS = 20
MAX_SQL_FORMAT_LENGTH = 1500

# Page-size ceiling for endpoints that serialize a full event body per row (full=true).
FULL_PAYLOAD_MAX_PER_PAGE = 10


class EventTagOptional(TypedDict, total=False):
    query: Annotated[
        str,
        ApiDescription(
            'Search query that matches this tag\'s user, such as user.email:"user@example.com". Only set for user tags'
        ),
    ]


class EventTag(EventTagOptional):
    key: Annotated[str, ApiDescription("Tag key")]
    value: Annotated[
        str | None,
        ApiDescription("Tag value, or null when ingestion rejected it (`_meta.tags` holds why)"),
    ]


class MeasurementValue(TypedDict):
    value: Annotated[float, ApiDescription("Measurement value")]
    unit: NotRequired[
        Annotated[str | None, ApiDescription("Unit of the measurement, such as millisecond")]
    ]


def get_crash_files(events: Sequence[Event | GroupEvent]) -> list[EventAttachment]:
    event_ids = [x.event_id for x in events if x.platform == "native"]
    if event_ids:
        return [
            ea
            for ea in EventAttachment.objects.filter(event_id__in=event_ids)
            if ea.type in CRASH_FILE_TYPES
        ]
    return []


def get_tags_with_meta(
    event: Event | GroupEvent,
) -> tuple[list[EventTag], dict[str, object] | None]:
    meta = get_path(event.data, "_meta", "tags") or {}

    # If we have meta, we need to get the tags in their original order
    # from the raw event body as the indexes need to line up with the
    # metadata indexes. In other cases we can use event.tags
    if meta:
        raw_tags = event.data.get("tags") or []
    else:
        raw_tags = event.tags

    tags_and_meta: list[tuple[EventTag, dict[str, str] | None]] = sorted(
        (
            (
                {
                    "key": kv[0] and kv[0].split("sentry:", 1)[-1],
                    "value": kv[1],
                },
                prune_empty_keys(
                    {
                        "key": get_path(meta, str(i), "0"),
                        "value": get_path(meta, str(i), "1"),
                    }
                )
                or None,
            )
            for i, kv in enumerate(raw_tags)
            if kv is not None
        ),
        key=lambda x: x[0]["key"] if x[0]["key"] is not None else "",
    )

    # Add 'query' for each tag to tell the UI what to use as query
    # params for this tag.
    tags = [tag for tag, _ in tags_and_meta]
    for tag in tags:
        query = convert_user_tag_to_query(tag["key"], tag["value"])
        if query:
            tag["query"] = query
    map_device_class_tags(tags)

    tags_meta = prune_empty_keys({str(i): meta for i, (_, meta) in enumerate(tags_and_meta)})

    return tags, meta_with_chunks(tags, tags_meta)


def get_entries(
    event: Event | GroupEvent,
    user: User | RpcUser | AnonymousUser,
    is_public: bool = False,
) -> tuple[list[dict[str, object]], dict[int, dict[str, object]]]:
    # XXX(dcramer): These are called entries for future-proofing
    platform = event.platform
    meta = event.data.get("_meta") or {}
    interface_list = []

    for key, interface in event.interfaces.items():
        # we treat user as a special contextual item
        if key in RESERVED_KEYS:
            continue

        data = interface.get_api_context(is_public=is_public, platform=platform)
        # data might not be returned for e.g. a public HTTP repr
        # However, spans can be an empty list and should still be included.
        if not data and interface.path != "spans":
            continue

        entry: dict[str, object] = {"data": data, "type": interface.external_type}

        api_meta = None
        if meta.get(key):
            api_meta = interface.get_api_meta(meta[key], is_public=is_public, platform=platform)
            api_meta = meta_with_chunks(data, api_meta)

        interface_list.append((interface, entry, api_meta))

    interface_list.sort(key=lambda x: x[0].get_display_score(), reverse=True)

    return (
        [i[1] for i in interface_list],
        {k: {"data": i[2]} for k, i in enumerate(interface_list) if i[2]},
    )


class BaseEventSerializerResponse(TypedDict):
    id: Annotated[HexId, ApiDescription("ID of the event")]
    groupID: Annotated[NumericId | None, ApiDescription("ID of the issue the event belongs to")]
    eventID: Annotated[HexId, ApiDescription("ID of the event")]
    projectID: Annotated[NumericId, ApiDescription("ID of the project the event belongs to")]
    message: Annotated[str | None, ApiDescription("Event message")]
    title: Annotated[str, ApiDescription("Event title")]
    location: Annotated[
        str | None, ApiDescription("Source location of the event, such as a file and line")
    ]
    platform: Annotated[
        str | None, ApiDescription("Platform of the event, such as python or javascript")
    ]
    dateReceived: Annotated[
        datetime | None, ApiDescription("When Sentry received the event (ISO 8601)")
    ]
    size: Annotated[int | None, ApiDescription("Size of the event payload in bytes")]
    entries: Annotated[
        list[Any],
        ApiDescription(
            "Event interfaces, such as exception, breadcrumbs and request, each with a type and data"
        ),
    ]
    dist: Annotated[
        str | None, ApiDescription("Distribution of the release the event was sent with")
    ]
    packages: Annotated[
        dict[str, str | None],
        ApiDescription(
            "Modules loaded when the event occurred, keyed by module name with their versions"
        ),
    ]
    type: Annotated[
        EventTypeStr, ApiDescription("Event type, such as error, default or transaction")
    ]
    metadata: Annotated[EventMetadataResponse, ApiDescription("Event metadata")]
    # Typed variants come first: generated clients try `anyOf` members in order, and the
    # catch-all `IssueOccurrenceResponse` also matches every typed occurrence.
    occurrence: Annotated[
        MetricIssueOccurrenceResponse | IssueOccurrenceResponse | None,
        ApiDescription(
            "Issue occurrence data for events in non-error issues, such as performance issues. Null otherwise"
        ),
    ]
    _meta: Annotated[
        dict[str, object],
        ApiDescription(
            "Metadata about changes Sentry made to the event's fields, such as data scrubbing or trimming"
        ),
    ]


class EventDetailFields(TypedDict):
    """Fields that shared issues leave out of their latest event."""

    user: Annotated[EventUserApiContext | None, ApiDescription("User context of the event")]
    tags: Annotated[list[EventTag], ApiDescription("Tags attached to the event")]
    contexts: Annotated[
        dict[str, dict[str, Any]] | None,
        ApiDescription(
            "Contexts of the event, such as device, os, browser and runtime, keyed by alias"
        ),
        ApiSchema(contexts_response_schema),
    ]
    sdk: Annotated[EventSdkApiContext | None, ApiDescription("SDK that sent the event")]
    context: Annotated[
        dict[str, object] | None,
        ApiDescription("Additional data sent with the event in its extra field"),
    ]
    errors: Annotated[
        list[EventErrorApiContext], ApiDescription("Errors Sentry found while processing the event")
    ]


class ErrorEventFields(TypedDict, total=False):
    crashFile: Annotated[
        EventAttachmentSerializerResponse | None,
        ApiDescription("Crash report attachment of the event, if any"),
    ]
    culprit: Annotated[str | None, ApiDescription("Function or module that caused the event")]
    dateCreated: Annotated[datetime, ApiDescription("When the event occurred (ISO 8601)")]
    fingerprints: Annotated[list[str], ApiDescription("Grouping hashes calculated for the event")]
    groupingConfig: Annotated[
        GroupingConfig, ApiDescription("Grouping configuration used to group the event")
    ]


class TransactionEventFields(TypedDict, total=False):
    startTimestamp: Annotated[
        float | None, ApiDescription("When the transaction started, as a Unix timestamp in seconds")
    ]
    endTimestamp: Annotated[
        float | None, ApiDescription("When the transaction ended, as a Unix timestamp in seconds")
    ]
    measurements: Annotated[
        dict[str, MeasurementValue] | None,
        ApiDescription(
            "Measurements recorded for the transaction, such as web vitals, keyed by name"
        ),
    ]
    breakdowns: Annotated[
        dict[str, dict[str, MeasurementValue]] | None,
        ApiDescription("Span operation breakdowns for the transaction, keyed by breakdown name"),
    ]


class EventSerializerResponse(
    BaseEventSerializerResponse, EventDetailFields, ErrorEventFields, TransactionEventFields
):
    pass


class SharedEventSerializerResponse(
    BaseEventSerializerResponse, ErrorEventFields, TransactionEventFields
):
    pass


class SqlFormatEventSerializerResponse(EventSerializerResponse):
    release: Annotated[
        GroupEventReleaseSerializerResponse | None,
        ApiDescription("Release the event was sent with. Null when the event has no release"),
    ]


class IssueEventSerializerResponse(SqlFormatEventSerializerResponse):
    userReport: Annotated[
        UserReportSerializerResponse | None,
        ApiDescription("User feedback submitted for the event. Null when there's none"),
    ]
    sdkUpdates: Annotated[
        list[SdkUpdateSuggestionResponse],
        ApiDescription("Suggested updates for the SDK that sent the event"),
    ]
    resolvedWith: Annotated[
        list[str],
        ApiDescription(
            "How the event's stack frames were resolved during processing, such as which source map lookup method was used"
        ),
    ]


class GroupEventDetailsResponse(IssueEventSerializerResponse):
    nextEventID: Annotated[
        str | None,
        ApiDescription(
            "ID of the next event in the issue. Null for the latest event or when adjacentEvents is collapsed"
        ),
    ]
    previousEventID: Annotated[
        str | None,
        ApiDescription(
            "ID of the previous event in the issue. Null for the first event or when adjacentEvents is collapsed"
        ),
    ]


@register(GroupEvent)
@register(Event)
class EventSerializer(Serializer):
    def _get_interface_with_meta(
        self, event: Event | GroupEvent, name: str, is_public: bool = False
    ) -> tuple[Any, Any]:
        interface = event.get_interface(name)
        if not interface:
            return (None, None)

        platform = event.platform
        data = interface.get_api_context(is_public=is_public, platform=platform)
        event_meta = event.data.get("_meta") or {}
        if not data or not event_meta.get(name):
            return (data, None)

        api_meta = interface.get_api_meta(event_meta[name], is_public=is_public, platform=platform)
        # data might not be returned for e.g. a public HTTP repr
        if not api_meta:
            return (data, None)

        return (data, meta_with_chunks(data, api_meta))

    def _get_attr_with_meta(
        self, event: Event | GroupEvent, attr: str, default: Any = None
    ) -> tuple[Any, Any]:
        value = event.data.get(attr, default)
        meta = get_path(event.data, "_meta", attr)
        return (value, meta_with_chunks(value, meta))

    def _get_legacy_message_with_meta(self, event: Event | GroupEvent) -> tuple[str | None, Any]:
        meta = event.data.get("_meta")

        message: str | None = get_path(event.data, "logentry", "formatted")
        msg_meta = get_path(meta, "logentry", "formatted")

        if not message:
            message = get_path(event.data, "logentry", "message")
            msg_meta = get_path(meta, "logentry", "message")

        if not message:
            message = event.message
            msg_meta = None

        return (message, meta_with_chunks(message, msg_meta))

    def _get_user_report(
        self, user: User | RpcUser | AnonymousUser, event: Event | GroupEvent
    ) -> UserReportSerializerResponse | None:
        try:
            user_report = UserReport.objects.get(
                event_id=event.event_id, project_id=event.project_id
            )
        except UserReport.DoesNotExist:
            user_report = None
        return serialize(user_report, user)

    def get_attrs(
        self,
        item_list: Sequence[Event | GroupEvent],
        user: User | RpcUser | AnonymousUser,
        **kwargs: object,
    ) -> dict[Event | GroupEvent, dict[str, object]]:
        is_public = cast(bool, kwargs.pop("is_public", False))
        crash_files = get_crash_files(item_list)
        serialized_files = {
            file.event_id: serialized
            for file, serialized in zip(crash_files, serialize(crash_files, user=user))
        }
        results: dict[Event | GroupEvent, dict[str, Any]] = defaultdict(dict)
        for item in item_list:
            # TODO(dcramer): convert to get_api_context
            (user_data, user_meta) = self._get_interface_with_meta(item, "user", is_public)
            (contexts_data, contexts_meta) = self._get_interface_with_meta(
                item, "contexts", is_public
            )
            (sdk_data, sdk_meta) = self._get_interface_with_meta(item, "sdk", is_public)

            (entries, entries_meta) = get_entries(item, user, is_public=is_public)

            results[item] = {
                "entries": entries,
                "user": user_data,
                "contexts": contexts_data or {},
                "sdk": sdk_data,
                "crash_file": serialized_files.get(item.event_id),
                "_meta": {
                    "entries": entries_meta,
                    "user": user_meta,
                    "contexts": contexts_meta,
                    "sdk": sdk_meta,
                },
            }
        return results

    def should_display_error(self, error: Mapping[str, object]) -> bool:
        name = error.get("name")
        if not isinstance(name, str):
            return True

        return (
            not name.startswith("breadcrumbs.")
            and not name.startswith("extra.")
            and not name.startswith("tags.")
            and ".frames." not in name
        )

    def serialize(
        self,
        obj: Event | GroupEvent,
        attrs: Mapping[str, Any],
        user: User | RpcUser | AnonymousUser,
        **kwargs: object,
    ) -> EventSerializerResponse:
        from sentry.api.serializers.rest_framework import convert_dict_key_case, snake_to_camel_case

        errors = [
            EventError(error).get_api_context()
            for error in get_path(obj.data, "errors", filter=True, default=())
            # TODO(ja): Temporary workaround to hide certain normalization errors.
            # Remove this and the test in tests/sentry/api/serializers/test_event.py
            if self.should_display_error(error)
        ]

        (message, message_meta) = self._get_legacy_message_with_meta(obj)
        (tags, tags_meta) = get_tags_with_meta(obj)
        (context, context_meta) = self._get_attr_with_meta(obj, "extra", {})
        (packages, packages_meta) = self._get_attr_with_meta(obj, "modules", {})

        received_data = obj.data.get("received")
        received: datetime | None = None
        if received_data:
            # Sentry at one point attempted to record invalid types here.
            # Remove after June 2 2016
            try:
                received = datetime.fromtimestamp(received_data, timezone.utc)
            except TypeError:
                received = None

        occurrence = getattr(obj, "occurrence", None)

        event_data: EventSerializerResponse = {
            "id": hex_id(obj.event_id),
            "groupID": numeric_id(obj.group_id) if obj.group_id else None,
            "eventID": hex_id(obj.event_id),
            "projectID": numeric_id(obj.project_id),
            "size": obj.size,
            "entries": attrs["entries"],
            "dist": obj.dist,
            # See GH-3248
            "message": message,
            "title": obj.title,
            "location": obj.location,
            "user": attrs["user"],
            "contexts": attrs["contexts"],
            "sdk": attrs["sdk"],
            # TODO(dcramer): move into contexts['extra']
            "context": context,
            "packages": packages,
            "type": obj.get_event_type(),
            "metadata": serialize_event_metadata(obj.get_event_metadata()),
            "tags": tags,
            "platform": obj.platform,
            "dateReceived": received,
            "errors": errors,
            "occurrence": (
                convert_dict_key_case(occurrence.to_dict(), snake_to_camel_case)
                if occurrence
                else None
            ),
            "_meta": {
                "entries": attrs["_meta"]["entries"],
                "message": message_meta,
                "user": attrs["_meta"]["user"],
                "contexts": attrs["_meta"]["contexts"],
                "sdk": attrs["_meta"]["sdk"],
                "context": context_meta,
                "packages": packages_meta,
                "tags": tags_meta,
            },
        }
        # Serialize attributes that are specific to different types of events.
        if obj.get_event_type() == "transaction":
            return {
                **event_data,
                **self.__serialize_transaction_attrs(attrs, obj),
            }
        else:
            return {
                **event_data,
                **self.__serialize_error_attrs(attrs, obj),
            }

    def __serialize_transaction_attrs(
        self, attrs: Mapping[str, Any], obj: Event | GroupEvent
    ) -> TransactionEventFields:
        """
        Add attributes that are only present on transaction events.
        """
        transaction_attrs: TransactionEventFields = {
            "startTimestamp": cast("float", obj.data.get("start_timestamp")),
            "endTimestamp": cast("float", obj.data.get("timestamp")),
            "measurements": obj.data.get("measurements"),
            "breakdowns": obj.data.get("breakdowns"),
        }

        return transaction_attrs

    def __serialize_error_attrs(
        self, attrs: Mapping[str, Any], obj: Event | GroupEvent
    ) -> ErrorEventFields:
        """
        Add attributes that are present on error and default event types
        """
        return {
            "crashFile": attrs["crash_file"],
            "culprit": obj.culprit,
            "dateCreated": obj.datetime,
            "fingerprints": obj.get_hashes(),
            "groupingConfig": obj.get_grouping_config(),
        }


class SqlFormatEventSerializer(EventSerializer):
    """
    Applies formatting to SQL queries in the serialized event.
    """

    def __init__(self) -> None:
        super().__init__()
        self.formatted_sql_cache: dict[str, str] = {}

    def get_attrs(
        self,
        item_list: Sequence[Event | GroupEvent],
        user: User | RpcUser | AnonymousUser,
        **kwargs: object,
    ) -> dict[Event | GroupEvent, dict[str, object]]:
        is_public = kwargs.pop("is_public", False)
        return super().get_attrs(item_list, user, is_public=is_public)

    # Various checks to ensure that we don't spend too much time formatting
    def _should_skip_formatting(self, query: str) -> bool:
        if (
            (not query)
            | (len(self.formatted_sql_cache) >= MAX_SQL_FORMAT_OPS)
            | (len(query) > MAX_SQL_FORMAT_LENGTH)
        ):
            return True

        return False

    def _remove_doublequotes(self, message: str) -> str:
        return SQL_DOUBLEQUOTES_REGEX.sub(r"\1", message)

    def _format_sql_query(self, message: str) -> str | None:
        formatted = self.formatted_sql_cache.get(message, None)
        if formatted is not None:
            return formatted
        if self._should_skip_formatting(message):
            return message

        formatted = sqlparse.format(message, reindent=True, wrap_after=80)
        if formatted != message:
            formatted = self._remove_doublequotes(formatted)
        self.formatted_sql_cache[message] = formatted

        return formatted

    def _format_breadcrumb_messages(
        self,
        event_data: EventSerializerResponse,
        event: Event | GroupEvent,
        user: User | RpcUser | AnonymousUser,
    ) -> EventSerializerResponse:
        try:
            breadcrumbs = next(
                filter(lambda entry: entry["type"] == "breadcrumbs", event_data.get("entries", ())),
                None,
            )

            if not breadcrumbs:
                return event_data

            for breadcrumb_item in breadcrumbs.get("data", {}).get("values", ()):
                breadcrumb_message = breadcrumb_item.get("message")
                breadcrumb_category = breadcrumb_item.get("category")
                if breadcrumb_category in FORMATTED_BREADCRUMB_CATEGORIES and breadcrumb_message:
                    breadcrumb_item["messageFormat"] = "sql"
                    breadcrumb_item["messageRaw"] = breadcrumb_message
                    breadcrumb_item["message"] = self._format_sql_query(breadcrumb_message)

            return event_data
        except Exception as exc:
            sentry_sdk.capture_exception(exc)
            return event_data

    def _get_release_info(
        self,
        user: User | RpcUser | AnonymousUser,
        event: Event | GroupEvent,
        include_full_release_data: bool,
    ) -> GroupEventReleaseSerializerResponse | None:
        version = event.get_tag("sentry:release")
        if not version:
            return None
        try:
            release = Release.objects.get(
                projects=event.project,
                organization_id=event.project.organization_id,
                version=version,
            )
        except Release.DoesNotExist:
            return {"version": version}
        if include_full_release_data:
            return serialize(release, user)
        else:
            return serialize(release, user, GroupEventReleaseSerializer())

    def _format_db_spans(
        self,
        event_data: EventSerializerResponse,
        event: Event | GroupEvent,
        user: User | RpcUser | AnonymousUser,
    ) -> EventSerializerResponse:
        try:
            spans = next(
                filter(lambda entry: entry["type"] == "spans", event_data.get("entries", ())),
                None,
            )

            if not spans:
                return event_data

            for span in spans.get("data", ()):
                span_description = span.get("description")
                if span.get("op") in FORMATTED_SPAN_OPS and span_description:
                    span["description"] = self._format_sql_query(span_description)

            return event_data
        except Exception as exc:
            sentry_sdk.capture_exception(exc)
            return event_data

    def serialize(
        self,
        obj: Event | GroupEvent,
        attrs: Mapping[str, Any],
        user: User | RpcUser | AnonymousUser,
        **kwargs: Any,
    ) -> SqlFormatEventSerializerResponse:
        include_full_release_data = kwargs.pop("include_full_release_data", False)
        result = super().serialize(obj, attrs, user, **kwargs)

        with traces.start_span(name="Format SQL", attributes={"sentry.op": "serialize"}):
            result = self._format_breadcrumb_messages(result, obj, user)
            result = self._format_db_spans(result, obj, user)
            release_info = self._get_release_info(user, obj, include_full_release_data)

        return {**result, "release": release_info}


class IssueEventSerializer(SqlFormatEventSerializer):
    """
    Adds release, user report, sdk updates, and perf issue info to the event.
    """

    def get_attrs(
        self,
        item_list: Sequence[Event | GroupEvent],
        user: User | RpcUser | AnonymousUser,
        **kwargs: object,
    ) -> dict[Event | GroupEvent, dict[str, object]]:
        is_public = kwargs.pop("is_public", False)
        return super().get_attrs(item_list, user, is_public=is_public, **kwargs)

    def _get_sdk_updates(self, obj: Event | GroupEvent) -> list[SdkUpdateSuggestionResponse]:
        return list(get_suggested_updates(SdkSetupState.from_event_json(obj.data)))

    def _get_resolved_with(self, obj: Event | GroupEvent) -> list[str]:
        stacktraces = find_stacktraces_in_data(obj.data)

        frame_lists = [stacktrace.get_frames() for stacktrace in stacktraces]
        frame_data = [frame.get("data") for frame_list in frame_lists for frame in frame_list]

        unique_resolution_methods = {
            resolved_with
            for frame in frame_data
            if frame is not None
            if (resolved_with := frame.get("resolved_with")) is not None
        }

        return list(unique_resolution_methods)

    def serialize(
        self,
        obj: Event | GroupEvent,
        attrs: Mapping[str, Any],
        user: User | RpcUser | AnonymousUser,
        **kwargs: object,
    ) -> IssueEventSerializerResponse:
        result = super().serialize(obj, attrs, user, **kwargs)

        return {
            **result,
            "userReport": self._get_user_report(user, obj),
            "sdkUpdates": self._get_sdk_updates(obj),
            "resolvedWith": self._get_resolved_with(obj),
        }


class SharedEventSerializer(EventSerializer):
    def get_attrs(
        self,
        item_list: Sequence[Event | GroupEvent],
        user: User | RpcUser | AnonymousUser,
        **kwargs: object,
    ) -> dict[Event | GroupEvent, dict[str, object]]:
        return super().get_attrs(item_list, user, is_public=True, **kwargs)

    def serialize(  # type: ignore[override]  # return value is a subset
        self,
        obj: Event | GroupEvent,
        attrs: Mapping[str, Any],
        user: User | RpcUser | AnonymousUser,
        **kwargs: Any,
    ) -> SharedEventSerializerResponse:
        base = super().serialize(obj, attrs, user)
        result: dict[str, Any] = {
            k: v for k, v in base.items() if k not in EventDetailFields.__annotations__
        }
        result["entries"] = [e for e in result["entries"] if e["type"] != "breadcrumbs"]
        return cast("SharedEventSerializerResponse", result)


SimpleEventSerializerResponse = TypedDict(
    "SimpleEventSerializerResponse",
    {
        "id": Annotated[HexId, ApiDescription("ID of the event")],
        "event.type": Annotated[
            str, ApiDescription("Event type, such as error, default or transaction")
        ],
        "groupID": Annotated[
            NumericId | None, ApiDescription("ID of the issue the event belongs to")
        ],
        "eventID": Annotated[HexId, ApiDescription("ID of the event")],
        "projectID": Annotated[NumericId, ApiDescription("ID of the project the event belongs to")],
        "message": Annotated[str, ApiDescription("Event message")],
        "title": Annotated[str, ApiDescription("Event title")],
        "location": Annotated[
            str | None, ApiDescription("Source location of the event, such as a file and line")
        ],
        "culprit": Annotated[
            str | None, ApiDescription("Function or module that caused the event")
        ],
        "user": Annotated[EventUserApiContext | None, ApiDescription("User context of the event")],
        "tags": Annotated[list[EventTag], ApiDescription("Tags attached to the event")],
        "platform": Annotated[
            str | None, ApiDescription("Platform of the event, such as python or javascript")
        ],
        "dateCreated": Annotated[datetime, ApiDescription("When the event occurred (ISO 8601)")],
        "crashFile": Annotated[
            EventAttachmentSerializerResponse | None,
            ApiDescription("Crash report attachment of the event, if any"),
        ],
        "metadata": Annotated[EventMetadataResponse, ApiDescription("Event metadata")],
    },
)


class SimpleEventSerializer(EventSerializer):
    """
    Simple event serializer that renders a basic outline of an event without
    most interfaces/breadcrumbs. This can be used for basic event list queries
    where we don't need the full detail. The side effect is that, if the
    serialized events are actually SnubaEvents, we can render them without
    needing to fetch the event bodies from nodestore.

    NB it would be super easy to inadvertently add a property accessor here
    that would require a nodestore lookup for a SnubaEvent serialized using
    this serializer. You will only really notice you've done this when the
    organization event search API gets real slow.
    """

    def get_attrs(
        self,
        item_list: Sequence[Event | GroupEvent],
        user: User | RpcUser | AnonymousUser,
        **kwargs: Any,
    ) -> dict[Event | GroupEvent, dict[str, Any]]:
        # Batch-fetch event bodies from nodestore in a single multi-get RPC.
        # serialize() accesses properties (tags, message, title,
        # get_event_metadata, etc.) that fall through to nodestore when the
        # corresponding Snuba columns are missing from _snuba_data. Without
        # this pre-fetch, each event triggers a separate Bigtable get — an
        # N+1 pattern (~100 sequential RPCs, each ~90ms).
        # Skip events whose node data is already loaded (e.g. when the caller
        # used eventstore.get_events which calls bind_nodes internally).
        if options.get("issues.group_events.batch_nodestore_enabled"):
            unbound = [e for e in item_list if e.data._node_data is None]
            if unbound:
                eventstore.backend.bind_nodes(cast("list[Event]", unbound))

        crash_files = get_crash_files(item_list)
        serialized_files = {
            file.event_id: serialized
            for file, serialized in zip(
                crash_files,
                cast(
                    list[EventAttachmentSerializerResponse],
                    serialize(crash_files, user=user),
                ),
            )
        }
        return {event: {"crash_file": serialized_files.get(event.event_id)} for event in item_list}

    def serialize(  # type: ignore[override]  # intentionally different shape
        self,
        obj: Event | GroupEvent,
        attrs: Mapping[str, Any],
        user: User | RpcUser | AnonymousUser,
        **kwargs: object,
    ) -> SimpleEventSerializerResponse:
        tags: list[EventTag] = [
            {"key": key.split("sentry:", 1)[-1], "value": value} for key, value in obj.tags
        ]
        for tag in tags:
            query = convert_user_tag_to_query(tag["key"], tag["value"])
            if query:
                tag["query"] = query
        map_device_class_tags(tags)

        event_user = obj.get_minimal_user()

        return {
            "id": hex_id(obj.event_id),
            "event.type": str(obj.get_event_type()),
            "groupID": numeric_id(obj.group_id) if obj.group_id else None,
            "eventID": hex_id(obj.event_id),
            "projectID": numeric_id(obj.project_id),
            # XXX for 'message' this doesn't do the proper resolution of logentry
            # etc. that _get_legacy_message_with_meta does.
            "message": obj.message,
            "title": obj.title,
            "location": obj.location,
            "culprit": obj.culprit,
            "user": event_user.get_api_context() if event_user is not None else None,
            "tags": tags,
            "platform": obj.platform,
            "dateCreated": obj.datetime,
            # Needed to generate minidump links in UI
            "crashFile": attrs["crash_file"],
            "metadata": serialize_event_metadata(obj.get_event_metadata()),
        }


class ExternalEventSerializerResponse(TypedDict):
    groupID: str | None
    eventID: str
    project: str
    message: str
    title: str
    location: str | None
    culprit: str | None
    user: EventUserApiContext | None
    tags: list[EventTag]
    platform: str | None
    datetime: str


class ExternalEventSerializer(EventSerializer):
    """
    Event serializer for the minimum event data needed to send to an external service. This
    should be used for Integrations that need to include event data.
    """

    def serialize(  # type: ignore[override]
        self,
        obj: Event | GroupEvent,
        attrs: Mapping[str, Any],
        user: User | RpcUser | AnonymousUser,
        **kwargs: Any,
    ) -> ExternalEventSerializerResponse:
        from sentry.notifications.utils import get_notification_group_title

        tags: list[EventTag] = [
            {"key": key.split("sentry:", 1)[-1], "value": value} for key, value in obj.tags
        ]
        for tag in tags:
            query = convert_user_tag_to_query(tag["key"], tag["value"])
            if query:
                tag["query"] = query
        map_device_class_tags(tags)

        minimal_user = obj.get_minimal_user()

        return {
            "groupID": str(obj.group_id) if obj.group_id else None,
            "eventID": str(obj.event_id),
            "project": str(obj.project_id),
            # XXX for 'message' this doesn't do the proper resolution of logentry
            # etc. that _get_legacy_message_with_meta does.
            "message": obj.message,
            "title": get_notification_group_title(obj.group, obj, 1024),
            "location": obj.location,
            "culprit": obj.culprit,
            "user": minimal_user.get_api_context() if minimal_user is not None else None,
            "tags": tags,
            "platform": obj.platform,
            "datetime": obj.datetime.strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
        }


def map_device_class_tags(tags: list[EventTag]) -> list[EventTag]:
    """
    If device.class tag exists, set the value to high, medium, low
    """
    for tag in tags:
        if tag["key"] == "device.class" and tag["value"] is not None:
            if device_class := map_device_class_level(tag["value"]):
                tag["value"] = device_class
    return tags
