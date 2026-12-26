from collections.abc import Generator, Mapping
from dataclasses import dataclass
from typing import Any, TypedDict

import rapidjson
import sentry_sdk
from rest_framework import serializers
from sentry_sdk import traces

from sentry import features
from sentry.attachments import (
    CachedAttachment,
    MissingAttachmentChunks,
    get_attachments_for_event,
    store_attachments_for_event,
)
from sentry.grouping.api import get_grouping_config_dict_for_project, load_grouping_config
from sentry.ingest.consumer import CACHE_TIMEOUT
from sentry.models.project import Project
from sentry.utils import metrics
from sentry.utils.safe import get_path

# See: https://develop.sentry.dev/sdk/telemetry/attachments/#flame-graph-validation-and-limits
MAX_FLAMEGRAPH_SIZE = 10 * 1024 * 1024
MAX_SYMBOLICATION_FRAMES = 2500
MAX_SAMPLE_COUNT = 9007199254740991
# Bound node allocations independently of the serialized attachment size.
MAX_EXPANDED_NODES = 100_000
# Bounds the frames the stack trace rules see, summed over all paths, so deep trees stay linear.
MAX_STACK_TRACE_RULE_FRAMES = 100_000


class Stacktrace(TypedDict):
    frames: list[dict[str, object]]


@dataclass
class FlamegraphSymbolicationInput:
    modules: list[dict[str, object]]
    frame_ids: list[int]
    stacktraces: list[Stacktrace]


class FlamegraphExpansionLimitExceeded(Exception):
    pass


class _StringField(serializers.Field[str, object, str, object]):
    default_error_messages = {"invalid": "Not a valid string."}

    def to_internal_value(self, data: Any) -> str:
        # Attachment validation must not coerce JSON numbers to strings.
        if not isinstance(data, str):
            self.fail("invalid")
        return data


class _IntegerField(serializers.IntegerField):
    def to_internal_value(self, data: Any) -> int:
        # Reject booleans, floats, and numeric strings rather than normalizing them.
        if type(data) is not int:
            self.fail("invalid")
        return data


class _FrameSerializer(serializers.Serializer):
    filename = serializers.JSONField(required=False, allow_null=True)
    function = serializers.JSONField(required=False, allow_null=True)
    instruction_addr = _StringField(required=False)
    addr_mode = _StringField(required=False)
    platform = _StringField(required=False)
    data = serializers.DictField(required=False)  # type: ignore[assignment]

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        if not any(
            isinstance(attrs.get(field), str) and attrs[field]
            for field in ("filename", "function", "instruction_addr")
        ):
            raise serializers.ValidationError("A frame must have a filename, function, or address.")
        return attrs


class _ImageSerializer(serializers.Serializer):
    debug_id = _StringField(required=False, allow_null=True)
    id = _StringField(required=False, allow_null=True)
    uuid = _StringField(required=False, allow_null=True)


class _DebugMetaSerializer(serializers.Serializer):
    images = _ImageSerializer(many=True, required=False)


class _NodeSerializer(serializers.Serializer):
    frame_id = _IntegerField(min_value=0)
    sample_count = _IntegerField(min_value=1, max_value=MAX_SAMPLE_COUNT)
    children = serializers.ListField(child=_IntegerField(min_value=0), required=False)


class _TreeSerializer(serializers.Serializer):
    roots = serializers.ListField(child=_IntegerField(min_value=0), allow_empty=False)


class _FlamegraphSerializer(serializers.Serializer):
    version = _StringField()
    platform = _StringField()
    frames = _FrameSerializer(many=True, allow_empty=False)
    debug_meta = _DebugMetaSerializer(required=False)
    nodes = _NodeSerializer(many=True, allow_empty=False)
    trees = _TreeSerializer(many=True, allow_empty=False)

    def validate_version(self, value: str) -> str:
        if value != "1":
            raise serializers.ValidationError("Unsupported flamegraph version.")
        return value

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        frames, nodes = attrs["frames"], attrs["nodes"]
        # Check the indexed table directly, rather than walking potentially cyclic or shared paths.
        for node in nodes:
            if node["frame_id"] >= len(frames):
                raise serializers.ValidationError("Frame index is out of bounds.")
            children = node.get("children", [])
            if any(child >= len(nodes) for child in children):
                raise serializers.ValidationError("Child index is out of bounds.")
            if sum(nodes[child]["sample_count"] for child in children) > node["sample_count"]:
                raise serializers.ValidationError("Child sample counts exceed the parent count.")
        for tree in attrs["trees"]:
            if any(root >= len(nodes) for root in tree["roots"]):
                raise serializers.ValidationError("Root index is out of bounds.")
        return attrs


def _is_valid_flamegraph(payload: Any) -> bool:
    # Validate without replacing the payload, preserving unknown fields and captured values.
    return _FlamegraphSerializer(data=payload).is_valid()


def _paths_heaviest_first(payload: dict[str, Any]) -> Generator[list[int]]:
    """
    Yields the frame ids of every root-to-leaf path, caller first, heaviest path first.

    Paths are built one at a time: together they can hold about N²/2 frames for N nodes (a
    chain with a leaf at every level), so callers stop when they have seen enough.
    """
    nodes = payload["nodes"]
    parents: dict[int, int | None] = {}
    leaves = []
    pending: list[tuple[int, int | None]] = [
        (root, None) for tree in payload["trees"] for root in tree["roots"]
    ]
    while pending:
        index, parent = pending.pop()
        # Nodes may be shared or cyclic: walk each once, under the first parent found.
        if index in parents:
            continue
        parents[index] = parent
        children = nodes[index].get("children", [])
        if not children:
            leaves.append(index)
        pending.extend((child, index) for child in children)

    for leaf in sorted(leaves, key=lambda index: nodes[index]["sample_count"], reverse=True):
        path = []
        node: int | None = leaf
        while node is not None:
            path.append(nodes[node]["frame_id"])
            node = parents[node]
        yield path[::-1]


def _copy_frame(frame: dict[str, Any]) -> dict[str, Any]:
    # The rules write `data.category` and `data.orig_in_app`; keep the table's frames unchanged.
    copy = dict(frame)
    if isinstance(copy.get("data"), dict):
        copy["data"] = dict(copy["data"])
    return copy


def apply_stack_trace_rules(
    project: Project, data: Mapping[str, Any], payload: dict[str, Any]
) -> None:
    """
    Updates `in_app` of the symbolicated flamegraph frames with the project's grouping
    enhancements: the built-in rules and the project's stack trace rules.

    Event stack traces get these when the event is saved (`normalize_stacktraces_for_grouping`),
    but flamegraph frames are only symbolicated, so without this the flame graph only shows the
    SDK's `in_app`. Runs after symbolication: some rules match on the resolved source path.

    `frames` is a table of unique frames, not a stack, and some rules also change the frames a
    matched frame calls (e.g. everything under `__cxa_throw`). So the rules run on each
    root-to-leaf path as its own stack trace, and a frame on several paths keeps the result of
    the heaviest one. Frames past `MAX_STACK_TRACE_RULE_FRAMES` keep the SDK's `in_app`.

    Only `in_app` is written back. The rules also set a category and `orig_in_app`, which only
    grouping uses; storing them would grow the attachment, which is not saved at all past
    `MAX_FLAMEGRAPH_SIZE`.
    """
    enhancements = load_grouping_config(get_grouping_config_dict_for_project(project)).enhancements
    # As for the event's exception stack trace: some rules match on the exception's type.
    exception = get_path(data, "exception", "values", -1) or {}
    frames = payload["frames"]
    results: dict[int, bool | None] = {}
    budget = MAX_STACK_TRACE_RULE_FRAMES
    for path in _paths_heaviest_first(payload):
        budget -= len(path)
        if budget < 0:
            break
        stack = [_copy_frame(frames[frame_id]) for frame_id in path]
        enhancements.apply_category_and_updated_in_app_to_frames(
            stack, payload["platform"], exception
        )
        for frame_id, frame in zip(path, stack):
            results.setdefault(frame_id, frame.get("in_app"))
    for frame_id, in_app in results.items():
        if in_app is not None:
            # A new dict: unsymbolicated frames are still shared with the captured payload.
            frames[frame_id] = {**frames[frame_id], "in_app": in_app}


def expand_inline_frames(
    nodes: list[dict[str, Any]], chains: dict[int, list[int]]
) -> list[dict[str, Any]]:
    if len(nodes) > MAX_EXPANDED_NODES:
        raise FlamegraphExpansionLimitExceeded
    # Keep captured indices stable so roots and shared child references remain valid.
    output = [dict(node) for node in nodes]
    for index, original in enumerate(nodes):
        current = output[index]
        for frame_id in chains.get(original["frame_id"], [])[1:]:
            if len(output) >= MAX_EXPANDED_NODES:
                raise FlamegraphExpansionLimitExceeded
            child = {"frame_id": frame_id, "sample_count": original["sample_count"]}
            current["children"] = [len(output)]
            output.append(child)
            current = child
        if "children" in original:
            current["children"] = list(original["children"])
    return output


class Flamegraphs:
    def __init__(self, project: Project, data: Any):
        self._project = project
        self._event = data
        self._attachments = list(get_attachments_for_event(data))

    def get_flamegraphs(self) -> Generator[tuple[int, dict[str, Any]]]:
        if not any(attachment.type == "event.flamegraph" for attachment in self._attachments):
            return
        if not features.has("organizations:flamegraph-attachments", self._project.organization):
            return
        for index, attachment in enumerate(self._attachments):
            if attachment.type != "event.flamegraph":
                continue
            # Lets dashboards compare received against processed plus skipped to spot dropped attachments.
            metrics.incr("process.native.flamegraph.received")
            reason = "load_error"
            try:
                try:
                    raw = attachment.load_data(self._project)
                except (MissingAttachmentChunks, FileNotFoundError):
                    metrics.incr("process.native.flamegraph.skipped", tags={"reason": "load_error"})
                    continue
                if len(raw) > MAX_FLAMEGRAPH_SIZE:
                    metrics.incr("process.native.flamegraph.skipped", tags={"reason": "raw_size"})
                    continue
                reason = "invalid_json"
                try:
                    payload = rapidjson.loads(raw, allow_nan=False)
                except (rapidjson.JSONDecodeError, UnicodeDecodeError):
                    metrics.incr(
                        "process.native.flamegraph.skipped", tags={"reason": "invalid_json"}
                    )
                    continue
                if not isinstance(payload, dict):
                    metrics.incr(
                        "process.native.flamegraph.skipped", tags={"reason": "invalid_schema"}
                    )
                    continue
                state = payload.get("_symbolication")
                if isinstance(state, dict) and state.get("status") == "completed":
                    metrics.incr(
                        "process.native.flamegraph.skipped", tags={"reason": "already_completed"}
                    )
                    continue
                nodes = payload.get("nodes")
                if isinstance(nodes, list) and len(nodes) > MAX_EXPANDED_NODES:
                    metrics.incr("process.native.flamegraph.skipped", tags={"reason": "node_limit"})
                    continue
                reason = "invalid_schema"
                if not _is_valid_flamegraph(payload):
                    metrics.incr(
                        "process.native.flamegraph.skipped", tags={"reason": "invalid_schema"}
                    )
                    continue
            except Exception as error:
                sentry_sdk.capture_exception(error)
                metrics.incr("process.native.flamegraph.skipped", tags={"reason": reason})
                continue
            # Span attributes instead of Datadog distributions, which veneur fans out into seven
            # per-host series each and would add thousands of billed custom metrics.
            span = traces.get_current_span()
            if span:
                span.set_attributes(
                    {
                        "flamegraph.size": len(raw),
                        "flamegraph.frames": len(payload["frames"]),
                        "flamegraph.nodes": len(payload["nodes"]),
                    }
                )
            yield index, payload

    def save(self, attachment_index: int, payload: dict[str, Any]) -> bool:
        serialized = rapidjson.dumps(payload, ensure_ascii=False, allow_nan=False).encode()
        if len(serialized) > MAX_FLAMEGRAPH_SIZE:
            metrics.incr("process.native.flamegraph.skipped", tags={"reason": "rewrite_size"})
            return False
        attachment = self._attachments[attachment_index]
        metadata = attachment.meta()
        metadata["data"] = serialized
        metadata["chunks"] = None
        metadata["size"] = len(serialized)
        # Checkpoint only this attachment, without reading or rewriting unrelated payloads.
        checkpoint = dict(self._event)
        store_attachments_for_event(
            self._project, checkpoint, [CachedAttachment(**metadata)], timeout=CACHE_TIMEOUT
        )
        self._event["_attachments"][attachment_index] = checkpoint["_attachments"][0]
        return True
