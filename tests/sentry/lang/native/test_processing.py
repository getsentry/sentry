"""
This file is intended for unit tests that don't require fixtures or a live
service. Most tests live in tests/symbolicator/
"""

from __future__ import annotations

import re
import zipfile
from collections.abc import Callable
from contextlib import AbstractContextManager
from copy import deepcopy
from hashlib import sha1
from io import BytesIO
from typing import Any
from unittest import mock
from uuid import uuid4

import meteorjson as orjson
import pytest
import rapidjson
from django.conf import settings
from django.core.files.base import ContentFile
from django.test import override_settings
from pytest_django.live_server_helper import LiveServer
from requests.exceptions import ConnectionError, Timeout

from sentry.attachments import (
    CachedAttachment,
    MissingAttachmentChunks,
    get_attachments_for_event,
    store_attachments_for_event,
)
from sentry.lang.javascript.processing import (
    get_flamegraph_stacktraces as get_js_flamegraph_stacktraces,
)
from sentry.lang.javascript.processing import (
    merge_flamegraph_frames as merge_js_flamegraph_frames,
)
from sentry.lang.native.flamegraphs import (
    FlamegraphExpansionLimitExceeded,
    Flamegraphs,
    _is_valid_flamegraph,
    apply_stack_trace_rules,
    expand_inline_frames,
)
from sentry.lang.native.processing import (
    ELECTRON_FIRST_MODULE_REWRITE_RULES,
    _get_flamegraph_stacktraces,
    _merge_flamegraph_frames,
    _merge_frame,
    _merge_image,
    get_frames_for_symbolication,
    get_native_symbolication_functions,
    get_required_attachment_types,
    process_native_stacktraces,
)
from sentry.lang.native.symbolicator import Symbolicator, SymbolicatorFunction, SymbolicatorTaskKind
from sentry.models.eventerror import EventErrorType
from sentry.models.files.fileblob import FileBlob
from sentry.models.project import Project
from sentry.objectstore import UsecaseId, get_session
from sentry.stacktraces.processing import find_stacktraces_in_data
from sentry.tasks import store
from sentry.tasks.assemble import assemble_artifacts
from sentry.tasks.symbolication import SymbolicationTimeout, symbolicate_event
from sentry.testutils.helpers.features import Feature
from sentry.testutils.pytest.fixtures import django_db_all
from sentry.testutils.skips import requires_objectstore, requires_symbolicator
from sentry.utils.safe import get_path

MINIDUMP_PLACEHOLDER = {
    "type": "Minidump",
    "value": "Invalid Minidump",
    "mechanism": {"type": "minidump", "handled": False, "synthetic": True},
}

APPLECRASHREPORT_PLACEHOLDER = {
    "type": "AppleCrashReport",
    "value": "Invalid Apple Crash Report",
    "mechanism": {"type": "applecrashreport", "handled": False, "synthetic": True},
}

NATIVE_EXCEPTION = {
    "type": "EXCEPTION_ACCESS_VIOLATION_WRITE",
    "stacktrace": {"frames": [{"instruction_addr": "0x2a2a3d"}]},
}

FlamegraphPayload = dict[str, Any]
EventData = dict[str, Any]
CachedFlamegraph = tuple[EventData, FlamegraphPayload, mock.Mock]
MultipleFlamegraphs = tuple[EventData, FlamegraphPayload, FlamegraphPayload, mock.Mock]


def test_get_required_attachment_types() -> None:
    minidump_data: dict[str, object] = {"exception": {"values": [MINIDUMP_PLACEHOLDER]}}
    assert get_required_attachment_types(minidump_data) == {"event.minidump"}

    applecrashreport_data: dict[str, object] = {
        "exception": {"values": [APPLECRASHREPORT_PLACEHOLDER]}
    }
    assert get_required_attachment_types(applecrashreport_data) == {"event.applecrashreport"}

    ordinary_data: dict[str, object] = {"platform": "python"}
    assert not get_required_attachment_types(ordinary_data)


@django_db_all
@pytest.mark.parametrize(
    ("exceptions", "expected_functions"),
    [
        pytest.param(
            [MINIDUMP_PLACEHOLDER],
            [SymbolicatorFunction.minidump],
            id="simple_minidump",
        ),
        pytest.param(
            [MINIDUMP_PLACEHOLDER, NATIVE_EXCEPTION],
            [SymbolicatorFunction.native, SymbolicatorFunction.minidump],
            id="minidump_with_native_stacktrace",
        ),
        pytest.param(
            [MINIDUMP_PLACEHOLDER, APPLECRASHREPORT_PLACEHOLDER],  # unlikely but allowed
            [SymbolicatorFunction.minidump],
            id="minidump_with_applecrashreport",
        ),
        pytest.param(
            [APPLECRASHREPORT_PLACEHOLDER],
            [SymbolicatorFunction.applecrashreport],
            id="simple_applecrashreport",
        ),
        pytest.param(
            [APPLECRASHREPORT_PLACEHOLDER, NATIVE_EXCEPTION],
            [SymbolicatorFunction.native, SymbolicatorFunction.applecrashreport],
            id="applecrashreport_with_native",
        ),
        pytest.param(
            [NATIVE_EXCEPTION],
            [SymbolicatorFunction.native],
            id="native_stacktrace",
        ),
    ],
)
def test_get_native_symbolication_functions(
    default_project: Project,
    exceptions: list[dict[str, Any]],
    expected_functions: list[SymbolicatorFunction],
) -> None:
    # Relay sets the platform of minidump/applecrashreport events to "native",
    # so a native platform alone must not schedule a `native` symbolication run.
    data = {
        "platform": "native",
        "event_id": "cc3e6c2bb6b6498097f336d1e6979f4b",
        "exception": {"values": exceptions},
    }
    stacktraces = find_stacktraces_in_data(data)

    functions = list(get_native_symbolication_functions(data, stacktraces, default_project))

    assert functions == expected_functions


@django_db_all
def test_process_native_flamegraph(cached_flamegraph: CachedFlamegraph) -> None:
    data, _, symbolicator = cached_flamegraph
    payload: dict[str, Any] = {
        "version": "1",
        "platform": "cocoa",
        "debug_meta": {
            "images": [
                {
                    "type": "macho",
                    "debug_id": "84a04d24-0e60-3810-a8c0-90a65e2df61a",
                    "image_addr": "0x100000000",
                    "image_size": 8192,
                    "arch": "arm64",
                }
            ]
        },
        "frames": [
            {"instruction_addr": "0x100001000", "addr_mode": "abs", "custom": "retained"},
            {"instruction_addr": "0x100001200", "function": "unresolved"},
        ],
        "nodes": [
            {"frame_id": 0, "sample_count": 10, "children": [1]},
            {"frame_id": 0, "sample_count": 6, "children": [2]},
            {"frame_id": 1, "sample_count": 4},
        ],
        "trees": [{"thread_attributed": True, "roots": [0]}],
        "custom": "retained",
    }
    original = deepcopy(payload)
    store_attachments_for_event(
        symbolicator.project,
        data,
        [
            CachedAttachment(
                type="event.flamegraph",
                name="flamegraph.json",
                content_type="application/json",
                data=orjson.dumps(payload),
            )
        ],
        timeout=60,
    )
    data["debug_meta"] = {"images": [{"type": "elf", "debug_id": "event-image"}]}
    symbolicator.process_payload.return_value = {
        "status": "completed",
        "stacktraces": [
            {
                "frames": [
                    {
                        "function": "outer",
                        "status": "symbolicated",
                        "instruction_addr": "0x100000fff",
                    },
                    {
                        "function": "inlined",
                        "status": "symbolicated",
                        "filename": "Source.swift",
                        "lineno": 42,
                    },
                ]
            },
            {"frames": [{"status": "missing", "instruction_addr": "0x1000011ff"}]},
        ],
    }
    with (
        Feature({"organizations:flamegraph-attachments": True}),
        mock.patch("sentry.utils.metrics.incr") as incr,
        mock.patch("sentry.lang.native.flamegraphs.traces.get_current_span") as get_current_span,
    ):
        result = process_native_stacktraces(symbolicator, data)
    incr.assert_any_call("process.native.flamegraph.received")
    incr.assert_any_call("process.native.flamegraph.processed")
    get_current_span.return_value.set_attributes.assert_called_once_with(
        {
            "flamegraph.size": len(orjson.dumps(payload)),
            "flamegraph.frames": 2,
            "flamegraph.nodes": 3,
        }
    )
    symbolicator.process_payload.assert_called_once()
    request = symbolicator.process_payload.call_args.kwargs
    assert request["platform"] == "cocoa"
    assert request["modules"] == payload["debug_meta"]["images"]
    assert request["apply_source_context"] is False
    assert request["stacktraces"] == [
        {
            "frames": [
                {
                    "instruction_addr": "0x100001000",
                    "custom": "retained",
                    "adjust_instruction_addr": False,
                }
            ]
        },
        {
            "frames": [
                {
                    "instruction_addr": "0x100001200",
                    "function": "unresolved",
                    "adjust_instruction_addr": False,
                }
            ]
        },
    ]
    assert result is data
    processed = orjson.loads(next(get_attachments_for_event(data)).load_data(symbolicator.project))
    assert processed["frames"][0]["function"] == "outer"
    assert processed["frames"][0]["instruction_addr"] == "0x100001000"
    assert processed["frames"][0]["addr_mode"] == "abs"
    assert processed["frames"][1] == original["frames"][1]
    assert processed["frames"][2]["function"] == "inlined"
    assert processed["trees"] == original["trees"]
    assert processed["nodes"] == [
        {"frame_id": 0, "sample_count": 10, "children": [3]},
        {"frame_id": 0, "sample_count": 6, "children": [4]},
        {"frame_id": 1, "sample_count": 4},
        {"frame_id": 2, "sample_count": 10, "children": [1]},
        {"frame_id": 2, "sample_count": 6, "children": [2]},
    ]
    assert processed["debug_meta"] == original["debug_meta"]
    assert processed["custom"] == "retained"


def one_path(*frame_ids: int) -> dict[str, Any]:
    # A single root-to-leaf path through the given frames, caller first.
    nodes: list[dict[str, Any]] = [
        {"frame_id": frame_id, "sample_count": 5, "children": [index + 1]}
        for index, frame_id in enumerate(frame_ids)
    ]
    del nodes[-1]["children"]
    return {"nodes": nodes, "trees": [{"roots": [0]}]}


def unity_flamegraph_frames() -> list[dict[str, Any]]:
    # A Unity IL2CPP build: game and IL2CPP runtime code share GameAssembly, the engine is
    # UnityPlayer, and the executable is only a launcher. The SDK marked its executable in-app.
    return [
        {
            "instruction_addr": "0x1000",
            "function": "EnemyRouter_RerouteAll",
            "package": "/opt/game/GameAssembly.so",
            "abs_path": "/build/game/Assets/Scripts/EnemyRouter.cs",
            "in_app": False,
        },
        {
            "instruction_addr": "0x2000",
            "function": "il2cpp::vm::Runtime::Invoke",
            "package": "/opt/game/GameAssembly.so",
            "abs_path": "/build/game/Library/Il2cppBuildCache/il2cppOutput/cpp/Runtime.cpp",
            "in_app": False,
        },
        {
            "instruction_addr": "0x3000",
            "function": "PlayerMain",
            "package": "/opt/game/UnityPlayer.so",
            "abs_path": "/build/unity/Runtime/Player.cpp",
            "in_app": False,
        },
    ]


@django_db_all
def test_flamegraph_frames_get_built_in_stack_trace_rules(default_project: Project) -> None:
    payload: dict[str, Any] = {
        "platform": "native",
        "frames": unity_flamegraph_frames(),
        **one_path(2, 1, 0),
    }
    apply_stack_trace_rules(default_project, {}, payload)
    # As in event stack traces: only GameAssembly frames from the project's `Assets/` are the
    # developer's; the IL2CPP runtime and the engine are not.
    assert [frame["in_app"] for frame in payload["frames"]] == [True, False, False]
    # Only `in_app` is stored: the rules' category and `orig_in_app` would grow the attachment.
    assert all("data" not in frame for frame in payload["frames"])


@django_db_all
def test_flamegraph_frames_get_project_stack_trace_rules(default_project: Project) -> None:
    default_project.update_option("sentry:grouping_enhancements", "stack.function:PlayerMain +app")
    payload: dict[str, Any] = {
        "platform": "native",
        "frames": unity_flamegraph_frames(),
        **one_path(2, 1, 0),
    }
    apply_stack_trace_rules(default_project, {}, payload)
    assert [frame["in_app"] for frame in payload["frames"]] == [True, False, True]


@django_db_all
def test_flamegraph_frames_get_exception_stack_trace_rules(default_project: Project) -> None:
    default_project.update_option(
        "sentry:grouping_enhancements", "error.type:AppHang stack.function:PlayerMain +app"
    )
    event = {"exception": {"values": [{"type": "AppHang", "value": "App hanging for 2s"}]}}
    payload: dict[str, Any] = {
        "platform": "native",
        "frames": unity_flamegraph_frames(),
        **one_path(2, 1, 0),
    }
    apply_stack_trace_rules(default_project, event, payload)
    assert [frame["in_app"] for frame in payload["frames"]] == [True, False, True]


@django_db_all
def test_flamegraph_frames_keep_sdk_in_app_without_a_matching_rule(
    default_project: Project,
) -> None:
    # The SDK marks its executable in-app; no rule matches it, so that stays, as in events.
    frames = [
        {
            "instruction_addr": "0x1000",
            "function": "update_world",
            "package": "/opt/game/game",
            "abs_path": "/build/game/src/world.c",
            "in_app": True,
        },
        {
            "instruction_addr": "0x2000",
            "function": "nanosleep",
            "package": "/opt/game/libhelper.so",
            "in_app": False,
        },
    ]
    payload: dict[str, Any] = {"platform": "native", "frames": frames, **one_path(0, 1)}
    apply_stack_trace_rules(default_project, {}, payload)
    assert [frame["in_app"] for frame in payload["frames"]] == [True, False]


@django_db_all
def test_flamegraph_stack_trace_rules_run_per_path(default_project: Project) -> None:
    # The SDK's frame table is in first-seen order: a throw in one sample, then the hang's own
    # code in another. A built-in rule marks what `__cxa_throw` calls as not in-app; read as one
    # stack, the table would put the second sample's frames under it.
    def frame(function: str) -> dict[str, Any]:
        return {"function": function, "package": "/opt/game/game", "in_app": True}

    functions = ["main", "LoadLevel", "__cxa_throw", "FindPath", "ScoreTile"]
    payload: dict[str, Any] = {
        "platform": "native",
        "frames": [frame(function) for function in functions],
        "nodes": [
            {"frame_id": 0, "sample_count": 3, "children": [1, 3]},
            {"frame_id": 1, "sample_count": 1, "children": [2]},
            {"frame_id": 2, "sample_count": 1},
            {"frame_id": 3, "sample_count": 2, "children": [4]},
            {"frame_id": 4, "sample_count": 2},
        ],
        "trees": [{"roots": [0]}],
    }
    apply_stack_trace_rules(default_project, {}, payload)
    assert [frame["in_app"] for frame in payload["frames"]] == [True, True, False, True, True]


@django_db_all
@mock.patch("sentry.lang.native.flamegraphs.MAX_STACK_TRACE_RULE_FRAMES", 3)
def test_flamegraph_stack_trace_rules_budget_goes_to_the_heaviest_paths(
    default_project: Project,
) -> None:
    # Two paths of 3 frames end in `__cxa_throw`, which a built-in rule marks as not in-app.
    # The budget covers one path: the heavier one gets the rule, the other keeps the SDK's value.
    def frame(function: str) -> dict[str, Any]:
        return {"function": function, "package": "/opt/game/game", "in_app": True}

    payload: dict[str, Any] = {
        "platform": "native",
        "frames": [
            frame("main"),
            frame("LoadLevel"),
            frame("__cxa_throw"),
            frame("SaveGame"),
            frame("__cxa_throw"),
        ],
        "nodes": [
            # The walk visits the light path first: only the sort puts the heavy one first.
            {"frame_id": 0, "sample_count": 10, "children": [3, 1]},
            {"frame_id": 3, "sample_count": 1, "children": [2]},
            {"frame_id": 4, "sample_count": 1},
            {"frame_id": 1, "sample_count": 9, "children": [4]},
            {"frame_id": 2, "sample_count": 9},
        ],
        "trees": [{"roots": [0]}],
    }
    apply_stack_trace_rules(default_project, {}, payload)
    assert [frame["in_app"] for frame in payload["frames"]] == [True, True, False, True, True]


class CountingList(list[dict[str, Any]]):
    # Counts reads, to measure how much of the tree a walk touches.
    reads = 0

    def __getitem__(self, index: Any) -> Any:
        self.reads += 1
        return super().__getitem__(index)


@django_db_all
@mock.patch("sentry.lang.native.flamegraphs.MAX_STACK_TRACE_RULE_FRAMES", 1_000)
def test_flamegraph_stack_trace_rules_stop_building_paths_at_the_budget(
    default_project: Project,
) -> None:
    # A chain of 500 frames with a leaf at every level: its 500 paths hold about 125,000 frames
    # together, far more than the budget, so only the heaviest few may be built.
    depth = 500
    chain = [
        {"frame_id": level, "sample_count": depth - level, "children": [level + 1, depth + level]}
        for level in range(depth)
    ]
    chain[-1]["children"] = [2 * depth - 1]
    leaves = [{"frame_id": depth + level, "sample_count": 1} for level in range(depth)]
    nodes = CountingList(chain + leaves)
    payload: dict[str, Any] = {
        "platform": "native",
        "frames": [
            {"function": f"f{index}", "package": "/opt/game/game", "in_app": True}
            for index in range(2 * depth)
        ],
        "nodes": nodes,
        "trees": [{"roots": [0]}],
    }
    apply_stack_trace_rules(default_project, {}, payload)
    # Walking the tree once and sorting its leaves is linear; building every path is not.
    assert nodes.reads < 10_000


@django_db_all
@pytest.mark.parametrize("rules_fail", [False, True])
def test_process_native_flamegraph_applies_stack_trace_rules(
    cached_flamegraph: CachedFlamegraph, rules_fail: bool
) -> None:
    data, _, symbolicator = cached_flamegraph
    frames = unity_flamegraph_frames()
    payload: dict[str, Any] = {
        "version": "1",
        "platform": "native",
        "debug_meta": {
            "images": [
                {
                    "type": "elf",
                    "debug_id": "84a04d24-0e60-3810-a8c0-90a65e2df61a",
                    "image_addr": "0x0",
                    "image_size": 65536,
                }
            ]
        },
        "frames": [
            {"instruction_addr": frame["instruction_addr"], "in_app": False} for frame in frames
        ],
        "nodes": [
            {"frame_id": 2, "sample_count": 5, "children": [1]},
            {"frame_id": 1, "sample_count": 5, "children": [2]},
            {"frame_id": 0, "sample_count": 5},
        ],
        "trees": [{"thread_attributed": True, "roots": [0]}],
    }
    store_attachments_for_event(
        symbolicator.project,
        data,
        [
            CachedAttachment(
                type="event.flamegraph",
                name="flamegraph.json",
                content_type="application/json",
                data=orjson.dumps(payload),
            )
        ],
        timeout=60,
    )
    symbolicator.process_payload.return_value = {
        "status": "completed",
        "stacktraces": [
            {
                "frames": [
                    {
                        "status": "symbolicated",
                        "function": frame["function"],
                        "package": frame["package"],
                        "abs_path": frame["abs_path"],
                        "instruction_addr": frame["instruction_addr"],
                    }
                ]
            }
            for frame in frames
        ],
    }
    with (
        Feature({"organizations:flamegraph-attachments": True}),
        mock.patch(
            "sentry.lang.native.processing.apply_stack_trace_rules",
            side_effect=RuntimeError("rules") if rules_fail else apply_stack_trace_rules,
        ),
        mock.patch("sentry.utils.metrics.incr") as incr,
    ):
        process_native_stacktraces(symbolicator, data)
    processed = orjson.loads(next(get_attachments_for_event(data)).load_data(symbolicator.project))
    # A failure in the rules still saves the symbolicated frames, with the SDK's `in_app`.
    assert [frame["function"] for frame in processed["frames"]] == [
        "EnemyRouter_RerouteAll",
        "il2cpp::vm::Runtime::Invoke",
        "PlayerMain",
    ]
    expected_in_app = [False, False, False] if rules_fail else [True, False, False]
    assert [frame["in_app"] for frame in processed["frames"]] == expected_in_app
    assert (
        mock.call("process.native.flamegraph.stack_trace_rules_error") in incr.call_args_list
    ) == rules_fail


@django_db_all
def test_flamegraph_symbolication_is_idempotent(cached_flamegraph: CachedFlamegraph) -> None:
    data, _, symbolicator = cached_flamegraph
    with Feature({"organizations:flamegraph-attachments": True}):
        process_native_stacktraces(symbolicator, data)
        before = next(get_attachments_for_event(data)).load_data(symbolicator.project)
        assert process_native_stacktraces(symbolicator, data) is None
    symbolicator.process_payload.assert_called_once()
    assert next(get_attachments_for_event(data)).load_data(symbolicator.project) == before


@django_db_all
@pytest.mark.parametrize(
    ("enabled", "expected"), [(False, []), (True, [SymbolicatorFunction.native])]
)
def test_route_flamegraph_to_native_symbolication(
    default_project: Project, enabled: bool, expected: list[SymbolicatorFunction]
) -> None:
    data = {"platform": "other", "_attachments": [{"type": "event.flamegraph"}]}
    with Feature({"organizations:flamegraph-attachments": enabled}):
        assert get_native_symbolication_functions(data, [], default_project) == expected


@django_db_all
@pytest.mark.parametrize("attachments", [[], [{"type": "event.attachment"}]])
def test_route_without_flamegraph_skips_feature_check(
    default_project: Project, attachments: list[dict[str, str]]
) -> None:
    data = {"platform": "python", "_attachments": attachments}
    with mock.patch("sentry.features.has", return_value=True) as has:
        assert get_native_symbolication_functions(data, [], default_project) == []
    has.assert_not_called()


@django_db_all
@pytest.mark.parametrize("attachments", [[], [{"type": "event.attachment"}]])
def test_get_flamegraphs_without_flamegraph_skips_feature_check(
    default_project: Project, attachments: list[dict[str, str]]
) -> None:
    data = {"platform": "native", "_attachments": attachments}
    with mock.patch("sentry.features.has", return_value=True) as has:
        assert list(Flamegraphs(default_project, data).get_flamegraphs()) == []
    has.assert_not_called()


@django_db_all
@pytest.mark.parametrize("enabled", [False, True])
def test_route_native_stacktraces_with_flamegraph_flag(
    default_project: Project, enabled: bool
) -> None:
    data = {
        "platform": "native",
        "exception": {"values": [deepcopy(NATIVE_EXCEPTION)]},
        "_attachments": [{"type": "event.flamegraph"}],
    }
    with Feature({"organizations:flamegraph-attachments": enabled}):
        assert get_native_symbolication_functions(
            data, find_stacktraces_in_data(data), default_project
        ) == [SymbolicatorFunction.native]


@pytest.fixture
def flamegraph_payload() -> FlamegraphPayload:
    return {
        "version": "1",
        "platform": "cocoa",
        "frames": [{"instruction_addr": "0x100001000", "data": {"custom": "retained"}}],
        "debug_meta": {
            "images": [{"type": "macho", "debug_id": "84a04d24-0e60-3810-a8c0-90a65e2df61a"}]
        },
        "nodes": [{"frame_id": 0, "sample_count": 10}],
        "trees": [{"roots": [0]}],
    }


@pytest.mark.parametrize(
    "nodes",
    [
        [{"frame_id": 0, "sample_count": 10, "children": [0]}],
        [
            {"frame_id": 0, "sample_count": 10, "children": [1]},
            {"frame_id": 0, "sample_count": 10, "children": [0]},
        ],
        [
            {"frame_id": 0, "sample_count": 10, "children": [1, 1]},
            {"frame_id": 0, "sample_count": 5},
        ],
    ],
)
def test_flamegraph_indexed_inline_expansion(
    flamegraph_payload: FlamegraphPayload, nodes: list[dict[str, object]]
) -> None:
    flamegraph_payload["nodes"] = nodes
    original = deepcopy(flamegraph_payload)
    assert _is_valid_flamegraph(flamegraph_payload)

    output = _merge_flamegraph_frames(
        flamegraph_payload,
        [0],
        [{"frames": [{"function": "outer"}, {"function": "inner"}]}],
    )

    assert flamegraph_payload == original
    assert output["trees"] == original["trees"]
    assert len(output["nodes"]) == 2 * len(nodes)
    for index, node in enumerate(nodes):
        assert output["nodes"][index] == {
            "frame_id": 0,
            "sample_count": node["sample_count"],
            "children": [len(nodes) + index],
        }
        assert output["nodes"][len(nodes) + index] == {
            **node,
            "frame_id": 1,
        }
    assert _is_valid_flamegraph(output)


def test_flamegraph_inline_expansion_at_node_limit() -> None:
    nodes: list[dict[str, Any]] = [
        {"frame_id": 0, "sample_count": 10, "children": [1]},
        {"frame_id": 0, "sample_count": 10},
    ]
    with mock.patch("sentry.lang.native.flamegraphs.MAX_EXPANDED_NODES", 4):
        assert expand_inline_frames(nodes, {0: [0, 1]}) == [
            {"frame_id": 0, "sample_count": 10, "children": [2]},
            {"frame_id": 0, "sample_count": 10, "children": [3]},
            {"frame_id": 1, "sample_count": 10, "children": [1]},
            {"frame_id": 1, "sample_count": 10},
        ]


def test_flamegraph_inline_expansion_discards_partial_rewrite(
    flamegraph_payload: FlamegraphPayload,
) -> None:
    flamegraph_payload["nodes"] = [
        {"frame_id": 0, "sample_count": 10, "children": [1]},
        {"frame_id": 0, "sample_count": 10},
    ]
    original = deepcopy(flamegraph_payload)
    with (
        mock.patch("sentry.lang.native.flamegraphs.MAX_EXPANDED_NODES", 3),
        pytest.raises(FlamegraphExpansionLimitExceeded),
    ):
        _merge_flamegraph_frames(
            flamegraph_payload,
            [0],
            [{"frames": [{"function": "outer"}, {"function": "inner"}]}],
        )
    assert flamegraph_payload == original


def test_flamegraph_repeated_child_edges_are_not_materialized_as_paths(
    flamegraph_payload: FlamegraphPayload,
) -> None:
    depth = 31
    flamegraph_payload["nodes"] = [
        {"frame_id": 0, "sample_count": 2 ** (depth - index), "children": [index + 1, index + 1]}
        for index in range(depth - 1)
    ] + [{"frame_id": 0, "sample_count": 2}]
    assert _is_valid_flamegraph(flamegraph_payload)

    output = _merge_flamegraph_frames(
        flamegraph_payload,
        [0],
        [{"frames": [{"function": "outer"}, {"function": "inner"}]}],
    )

    assert len(output["nodes"]) == depth * 2
    assert output["nodes"][depth]["children"] == [1, 1]
    assert _is_valid_flamegraph(output)


@pytest.mark.parametrize(
    ("path", "value", "valid"),
    [
        (("version",), 1, False),
        (("version",), "2", False),
        (("platform",), 1, False),
        (("platform",), "", True),
        (("frames",), [], False),
        (("frames",), [None], False),
        (("frames",), [{}], False),
        (("frames",), [{"filename": "source.cpp"}], True),
        (("frames",), [{"function": " "}], True),
        (("frames",), [{"function": 42}], False),
        (("frames", 0, "filename"), 42, True),
        (("frames", 0, "instruction_addr"), 42, False),
        (("frames", 0, "addr_mode"), "", True),
        (("debug_meta",), None, False),
        (("debug_meta", "images"), [None], False),
        (("debug_meta", "images", 0, "debug_id"), None, True),
        (("debug_meta", "images", 0, "debug_id"), 42, False),
        (("nodes", 0, "frame_id"), True, False),
        (("nodes", 0, "frame_id"), "0", False),
        (("nodes", 0, "frame_id"), 0.0, False),
        (("nodes", 0, "sample_count"), True, False),
        (("nodes", 0, "sample_count"), "10", False),
        (("nodes", 0, "sample_count"), 10.0, False),
        (("nodes", 0, "sample_count"), 0, False),
        (("nodes", 0, "sample_count"), 9007199254740991, True),
        (("nodes", 0, "sample_count"), 9007199254740992, False),
        (("nodes", 0, "children"), [True], False),
        (("nodes", 0, "children"), [0.0], False),
        (("nodes", 0, "children"), ["0"], False),
        (("nodes", 0, "children"), [-1], False),
        (("nodes", 0, "children"), [1], False),
        (("trees",), [], False),
        (("trees",), [None], False),
    ],
)
def test_flamegraph_validation_preserves_types(
    flamegraph_payload: FlamegraphPayload, path: tuple[str | int, ...], value: object, valid: bool
) -> None:
    target: Any = flamegraph_payload
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    original = deepcopy(flamegraph_payload)

    assert _is_valid_flamegraph(flamegraph_payload) is valid
    assert flamegraph_payload == original


@pytest.mark.parametrize("roots", [[], [-1], [1], [True], [0.0], [{}], "invalid"])
def test_flamegraph_rejects_invalid_root_indices(
    flamegraph_payload: FlamegraphPayload, roots: object
) -> None:
    flamegraph_payload["trees"][0]["roots"] = roots
    assert not _is_valid_flamegraph(flamegraph_payload)


@pytest.mark.parametrize("nodes", [[], None, {}, ["invalid"]])
def test_flamegraph_rejects_invalid_node_tables(
    flamegraph_payload: FlamegraphPayload, nodes: object
) -> None:
    flamegraph_payload["nodes"] = nodes
    assert not _is_valid_flamegraph(flamegraph_payload)


def test_flamegraph_rejects_children_exceeding_parent_count(
    flamegraph_payload: FlamegraphPayload,
) -> None:
    flamegraph_payload["nodes"] = [
        {"frame_id": 0, "sample_count": 10, "children": [1, 1]},
        {"frame_id": 0, "sample_count": 6},
    ]
    assert not _is_valid_flamegraph(flamegraph_payload)


def test_flamegraph_validates_unreferenced_nodes(
    flamegraph_payload: FlamegraphPayload,
) -> None:
    flamegraph_payload["nodes"].append({"frame_id": 1, "sample_count": 10})
    assert not _is_valid_flamegraph(flamegraph_payload)


@pytest.fixture
def cached_flamegraph(
    default_project: Project, flamegraph_payload: FlamegraphPayload
) -> CachedFlamegraph:
    payload = flamegraph_payload
    data = {
        "platform": "other",
        "project": default_project.id,
        "event_id": "cc3e6c2bb6b6498097f336d1e6979f4b",
    }
    store_attachments_for_event(
        default_project,
        data,
        [
            CachedAttachment(
                type="event.flamegraph",
                name="flamegraph.json",
                content_type="application/json",
                data=orjson.dumps(payload),
            )
        ],
        timeout=60,
    )
    symbolicator = mock.Mock(project=default_project)
    symbolicator.with_function.return_value = symbolicator
    symbolicator.process_payload.return_value = {
        "status": "completed",
        "stacktraces": [
            {
                "frames": [
                    {"status": "symbolicated", "function": "outer"},
                    {"status": "symbolicated", "function": "inner"},
                ]
            }
        ],
    }
    return data, payload, symbolicator


@pytest.fixture
def javascript_flamegraph_payload() -> dict[str, Any]:
    return {
        "version": "1",
        "platform": "javascript",
        "debug_meta": {
            "images": [
                {
                    "type": "sourcemap",
                    "debug_id": "924e9c52-9cd6-4f52-9aca-e1d6968e23f2",
                    "code_file": "app:///index.bundle",
                }
            ]
        },
        "frames": [{"function": "a", "abs_path": "app:///index.bundle", "lineno": 1}],
        "nodes": [{"frame_id": 0, "sample_count": 1}],
        "trees": [{"roots": [0]}],
    }


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("abs_path", ["invalid"]),
        ("lineno", "invalid"),
        ("lineno", True),
        ("lineno", -1),
        ("lineno", 2**32),
        ("colno", -1),
        ("colno", False),
        ("colno", 2**32),
        ("function", {}),
    ],
)
def test_javascript_flamegraph_skips_invalid_frames(
    javascript_flamegraph_payload: dict[str, Any], field: str, value: object
) -> None:
    payload = javascript_flamegraph_payload
    frame = {**payload["frames"][0], "colno": 0}
    payload["frames"] = [{**frame, field: value}, frame]
    symbolication_input = get_js_flamegraph_stacktraces(payload)
    assert symbolication_input.frame_ids == [1]
    assert symbolication_input.stacktraces == [{"frames": [frame]}]


@pytest.mark.parametrize("code_file", [[], {}, 42, True, ""])
def test_javascript_flamegraph_skips_invalid_images(
    javascript_flamegraph_payload: dict[str, Any], code_file: object
) -> None:
    payload = javascript_flamegraph_payload
    image = payload["debug_meta"]["images"][0]
    payload["debug_meta"]["images"] = [{**image, "code_file": code_file}, image]
    assert get_js_flamegraph_stacktraces(payload).modules == [image]


@pytest.mark.parametrize("symbolicated", [(True, True), (True, False), (False, False)])
def test_javascript_flamegraph_symbolication_span_counts(
    javascript_flamegraph_payload: dict[str, Any], symbolicated: tuple[bool, bool]
) -> None:
    payload = javascript_flamegraph_payload
    frame = payload["frames"][0]
    payload["frames"] = [frame, frame]
    with mock.patch("sentry.lang.javascript.processing.traces.get_current_span") as get_span:
        symbolication_input = get_js_flamegraph_stacktraces(payload)
        merge_js_flamegraph_frames(
            payload,
            symbolication_input.frame_ids,
            [
                {"frames": [{**frame, "data": {"symbolicated": symbolicated[0]}}]},
                {"frames": [{**frame, "data": {"symbolicated": symbolicated[1]}}]},
            ],
        )
    get_span.return_value.set_attribute.assert_any_call(
        "flamegraph.symbolication.frames_submitted", 2
    )
    get_span.return_value.set_attribute.assert_any_call(
        "flamegraph.symbolication.frames_symbolicated", sum(symbolicated)
    )


def test_javascript_flamegraph_frame_selection(
    javascript_flamegraph_payload: dict[str, Any],
) -> None:
    payload = javascript_flamegraph_payload
    image = payload["debug_meta"]["images"][0]
    frame = payload["frames"][0]
    payload["debug_meta"]["images"] = [{"type": "macho"}, image]
    payload["frames"] = [
        {"function": "native", "abs_path": "[native code]", "lineno": 1},
        {"function": "unknown", "abs_path": "app:///index.bundle"},
        {"function": "native", "platform": "native", "instruction_addr": "0x1000"},
        frame,
        frame,
    ]
    with mock.patch("sentry.lang.javascript.processing.MAX_SYMBOLICATION_FRAMES", 4):
        symbolication_input = get_js_flamegraph_stacktraces(payload)
        assert symbolication_input.modules == [image]
        assert symbolication_input.frame_ids == [3]
        assert symbolication_input.stacktraces == [{"frames": [frame]}]
    payload["debug_meta"] = {"images": [{"type": "macho"}]}
    symbolication_input = get_js_flamegraph_stacktraces(payload)
    assert symbolication_input.modules == []
    assert symbolication_input.frame_ids == []
    assert symbolication_input.stacktraces == []


@django_db_all
@pytest.mark.parametrize(
    ("abs_path", "filename", "expected_in_app"),
    [
        ("app:///src/App.tsx", "src/App.tsx", True),
        ("app:///node_modules/react/index.js", "node_modules/react/index.js", False),
        ("https://example.com/source.js", "source.js", True),
    ],
)
def test_process_javascript_flamegraph(
    cached_flamegraph: CachedFlamegraph,
    javascript_flamegraph_payload: dict[str, Any],
    abs_path: str,
    filename: str,
    expected_in_app: bool,
) -> None:
    data, payload, symbolicator = cached_flamegraph
    payload["platform"] = "javascript"
    payload["debug_meta"] = javascript_flamegraph_payload["debug_meta"]
    original_frame = {
        "function": "a",
        "abs_path": "app:///index.bundle",
        "lineno": 1,
        "colno": 100,
        "in_app": True,
        "data": {"custom": "preserved"},
    }
    payload["frames"] = [
        original_frame,
        {"function": "native", "platform": "native", "instruction_addr": "0x1000"},
        {"function": "invalid", "abs_path": ["invalid"], "lineno": 1},
    ]
    original = deepcopy(payload)
    data.update(release="1.0", dist="42")
    # Stack trace rules are for native flamegraphs: JavaScript keeps its source map heuristic.
    symbolicator.project.update_option("sentry:grouping_enhancements", "stack.function:render -app")
    store_attachments_for_event(
        symbolicator.project,
        data,
        [CachedAttachment(type="event.flamegraph", data=orjson.dumps(payload))],
        timeout=60,
    )
    symbolicator.process_js.return_value = {
        "status": "completed",
        "stacktraces": [
            {
                "frames": [
                    {
                        "function": "render",
                        "abs_path": abs_path,
                        "filename": filename,
                        "lineno": 12,
                        "colno": 3,
                        "data": {"symbolicated": True},
                    }
                ]
            }
        ],
    }
    with Feature({"organizations:flamegraph-attachments": True}):
        assert process_native_stacktraces(symbolicator, data) is data
        output = orjson.loads(
            list(get_attachments_for_event(data))[0].load_data(symbolicator.project)
        )
        assert output["frames"][0] == {
            **original_frame,
            "function": "render",
            "abs_path": abs_path,
            "filename": filename,
            "lineno": 12,
            "colno": 3,
            "in_app": expected_in_app,
            "data": {"custom": "preserved", "symbolicated": True},
        }
        assert output["frames"][1] == original["frames"][1]
        assert output["frames"][2] == original["frames"][2]
        assert output["nodes"] == original["nodes"]
        assert output["trees"] == original["trees"]
        assert output["debug_meta"] == original["debug_meta"]
        assert output["_symbolication"] == {"status": "completed"}
        assert payload == original
        request = symbolicator.process_js.call_args.kwargs
        assert request["modules"] == payload["debug_meta"]["images"]
        assert request["stacktraces"] == [
            {
                "frames": [
                    {
                        "function": "a",
                        "abs_path": "app:///index.bundle",
                        "lineno": 1,
                        "colno": 100,
                    }
                ]
            }
        ]
        assert request["release"] == "1.0"
        assert request["dist"] == "42"
        assert request["apply_source_context"] is False
        assert process_native_stacktraces(symbolicator, data) is None
    symbolicator.process_js.assert_called_once()
    symbolicator.with_function.assert_called_once_with(SymbolicatorFunction.js)
    symbolicator.process_payload.assert_not_called()


@django_db_all
@pytest.mark.parametrize("parent_platform", ["javascript", "cocoa"])
def test_javascript_flamegraph_mixed_frame_table(
    cached_flamegraph: CachedFlamegraph,
    javascript_flamegraph_payload: dict[str, Any],
    parent_platform: str,
) -> None:
    data, payload, symbolicator = cached_flamegraph
    data["platform"] = parent_platform
    payload["platform"] = "javascript"
    payload["debug_meta"] = javascript_flamegraph_payload["debug_meta"]
    image = payload["debug_meta"]["images"][0]
    image["code_file"] = "app:///main.jsbundle"
    # The parent event's images must not replace the attachment's captured image table.
    data["debug_meta"] = {"images": [{**image, "debug_id": "dfb0df83-9405-4a84-98cf-d0a392433bdd"}]}
    payload["frames"] = [
        {
            "filename": "app:///main.jsbundle",
            "abs_path": "app:///main.jsbundle",
            "lineno": 1,
            "colno": 100,
            "platform": "javascript",
            "in_app": True,
        },
        {"function": "[Native] stringify", "in_app": False},
        {
            "function": "a",
            "abs_path": "app:///main.jsbundle",
            "lineno": 1,
            "colno": 200,
            "platform": "javascript",
            "in_app": True,
        },
        {"function": "[Native] sort", "in_app": False},
        {
            "function": "promise",
            "abs_path": "app:///InternalBytecode.js",
            "lineno": 1,
            "colno": 300,
            "platform": "javascript",
            "in_app": False,
        },
    ]
    payload["nodes"] = [
        {"frame_id": 0, "sample_count": 10, "children": [1, 2, 4]},
        {"frame_id": 1, "sample_count": 2},
        {"frame_id": 2, "sample_count": 5, "children": [3]},
        {"frame_id": 3, "sample_count": 3},
        {"frame_id": 4, "sample_count": 1},
    ]
    payload["trees"] = [{"roots": [0], "thread_id": "123", "thread_attributed": True}]
    original = deepcopy(payload)
    store_attachments_for_event(
        symbolicator.project,
        data,
        [CachedAttachment(type="event.flamegraph", data=orjson.dumps(payload))],
        timeout=60,
    )
    symbolicator.process_js.return_value = {
        "status": "completed",
        "errors": [{"type": "missing_source", "abs_path": "app:///InternalBytecode.js"}],
        "stacktraces": [
            {
                "frames": [
                    {
                        "function": "render",
                        "abs_path": "app:///src/App.tsx",
                        "filename": "src/App.tsx",
                        "lineno": 10,
                        "colno": 0,
                        "data": {"symbolicated": True},
                    }
                ]
            },
            {
                "frames": [
                    {
                        "function": "dispatch",
                        "abs_path": "app:///node_modules/react/index.js",
                        "filename": "node_modules/react/index.js",
                        "lineno": 20,
                        "colno": 4,
                        "data": {"symbolicated": True},
                    }
                ]
            },
            {"frames": [{**payload["frames"][4], "data": {"symbolicated": False}}]},
        ],
    }
    with Feature({"organizations:flamegraph-attachments": True}):
        functions = get_native_symbolication_functions(
            data, find_stacktraces_in_data(data), symbolicator.project
        )
        assert functions == [SymbolicatorFunction.native]
        assert process_native_stacktraces(symbolicator, data) is data
    output = orjson.loads(list(get_attachments_for_event(data))[0].load_data(symbolicator.project))
    assert output["frames"][0] == {
        **original["frames"][0],
        "function": "render",
        "abs_path": "app:///src/App.tsx",
        "filename": "src/App.tsx",
        "lineno": 10,
        "colno": 0,
        "data": {"symbolicated": True},
    }
    assert output["frames"][1] == original["frames"][1]
    assert output["frames"][2] == {
        **original["frames"][2],
        "function": "dispatch",
        "abs_path": "app:///node_modules/react/index.js",
        "filename": "node_modules/react/index.js",
        "lineno": 20,
        "colno": 4,
        "in_app": False,
        "data": {"symbolicated": True},
    }
    assert output["frames"][3] == original["frames"][3]
    assert output["frames"][4] == {**original["frames"][4], "data": {"symbolicated": False}}
    assert output["nodes"] == original["nodes"]
    assert output["trees"] == original["trees"]
    assert output["debug_meta"] == original["debug_meta"]
    assert "errors" not in data
    assert symbolicator.process_js.call_args.kwargs["modules"] == [image]
    assert symbolicator.process_js.call_args.kwargs["stacktraces"] == [
        {
            "frames": [
                {
                    "platform": "javascript",
                    "abs_path": "app:///main.jsbundle",
                    "lineno": 1,
                    "colno": 100,
                }
            ]
        },
        {
            "frames": [
                {
                    "platform": "javascript",
                    "function": "a",
                    "abs_path": "app:///main.jsbundle",
                    "lineno": 1,
                    "colno": 200,
                }
            ]
        },
        {
            "frames": [
                {
                    "platform": "javascript",
                    "function": "promise",
                    "abs_path": "app:///InternalBytecode.js",
                    "lineno": 1,
                    "colno": 300,
                }
            ]
        },
    ]
    symbolicator.process_payload.assert_not_called()


@requires_symbolicator
@django_db_all(transaction=True)
def test_javascript_flamegraph_debug_id_source_map(
    default_project: Project,
    live_server: LiveServer,
    set_sentry_option: Callable[[str, object], AbstractContextManager[None]],
) -> None:
    debug_id = str(uuid4())
    source_map = {
        "version": 3,
        "file": "main.jsbundle",
        "sources": ["src/App.js", "node_modules/library/index.js"],
        "sourcesContent": [
            "function render() { throw new Error('app'); }",
            "function dispatch() { throw new Error('library'); }",
        ],
        "names": ["render", "dispatch"],
        "mappings": "AAAA,SAASA;ACAT,SAASC",
    }
    bundle = BytesIO(b"SYSB")
    with zipfile.ZipFile(bundle, "a") as archive:
        archive.writestr(
            "files/main.jsbundle",
            "function a(){throw new Error('app');}\nfunction b(){throw new Error('library');}",
        )
        archive.writestr("files/main.jsbundle.map", orjson.dumps(source_map))
        archive.writestr(
            "manifest.json",
            orjson.dumps(
                {
                    "debug_id": str(uuid4()),
                    "files": {
                        "files/main.jsbundle": {
                            "url": "~/main.jsbundle",
                            "type": "minified_source",
                            "headers": {"debug-id": debug_id, "sourcemap": "main.jsbundle.map"},
                        },
                        "files/main.jsbundle.map": {
                            "url": "~/main.jsbundle.map",
                            "type": "source_map",
                            "headers": {"debug-id": debug_id},
                        },
                    },
                }
            ),
        )
    raw_bundle = bundle.getvalue()
    blob = FileBlob.from_file_with_organization(
        ContentFile(raw_bundle), default_project.organization
    )
    assemble_artifacts(
        org_id=default_project.organization_id,
        version="1.0",
        project_ids=[default_project.id],
        checksum=sha1(raw_bundle).hexdigest(),
        chunks=[blob.checksum],
    )
    default_project.update_option("sentry:scrape_javascript", False)
    payload = {
        "version": "1",
        "platform": "javascript",
        "debug_meta": {
            "images": [
                {"type": "sourcemap", "debug_id": debug_id, "code_file": "app:///main.jsbundle"}
            ]
        },
        "frames": [
            {
                "filename": "app:///main.jsbundle",
                "abs_path": "app:///main.jsbundle",
                "lineno": 1,
                "colno": 15,
                "in_app": True,
            },
            {
                "filename": "app:///main.jsbundle",
                "abs_path": "app:///main.jsbundle",
                "lineno": 2,
                "colno": 15,
                "in_app": True,
            },
        ],
        "nodes": [
            {"frame_id": 0, "sample_count": 10, "children": [1]},
            {"frame_id": 1, "sample_count": 5},
        ],
        "trees": [{"roots": [0]}],
    }
    data = {"platform": "cocoa", "project": default_project.id, "event_id": uuid4().hex}
    store_attachments_for_event(
        default_project,
        data,
        [CachedAttachment(type="event.flamegraph", data=orjson.dumps(payload))],
        timeout=60,
    )
    with (
        Feature({"organizations:flamegraph-attachments": True}),
        set_sentry_option("system.url-prefix", live_server.url),
        mock.patch("sentry.auth.system.is_internal_ip", return_value=True),
        override_settings(
            SYMBOLICATOR_POOL_URLS={
                "default": "http://native.invalid",
                "js": settings.SENTRY_SYMBOLICATOR_OPTIONS["url"],
            }
        ),
    ):
        symbolicator = Symbolicator(
            SymbolicatorTaskKind(SymbolicatorFunction.native),
            lambda: None,
            default_project,
            data["event_id"],
        )
        assert process_native_stacktraces(symbolicator, data) is data
    output = orjson.loads(list(get_attachments_for_event(data))[0].load_data(default_project))
    assert output["frames"][0]["function"] == "render"
    assert output["frames"][0]["abs_path"] == "app:///src/App.js"
    assert output["frames"][0]["filename"] == "src/App.js"
    assert output["frames"][0]["lineno"] == 1
    assert output["frames"][0]["colno"] == 10
    assert output["frames"][0]["in_app"] is True
    assert output["frames"][0]["data"]["symbolicated"] is True
    assert output["frames"][0]["data"]["sourcemap_found_by_debug_id"] is True
    assert output["frames"][1]["function"] == "dispatch"
    assert output["frames"][1]["abs_path"] == "app:///node_modules/library/index.js"
    assert output["frames"][1]["filename"] == "node_modules/library/index.js"
    assert output["frames"][1]["lineno"] == 1
    assert output["frames"][1]["colno"] == 10
    assert output["frames"][1]["in_app"] is False
    assert output["frames"][1]["data"]["symbolicated"] is True
    assert output["frames"][1]["data"]["sourcemap_found_by_debug_id"] is True
    assert output["nodes"] == payload["nodes"]
    assert output["trees"] == payload["trees"]


@django_db_all
@pytest.mark.parametrize(
    "response",
    [None, {"status": "failed"}, {"status": "completed", "stacktraces": []}],
)
def test_javascript_flamegraph_failed_response_preserves_attachment(
    cached_flamegraph: CachedFlamegraph,
    javascript_flamegraph_payload: dict[str, Any],
    response: dict[str, Any] | None,
) -> None:
    data, payload, symbolicator = cached_flamegraph
    payload["platform"] = "javascript"
    payload["debug_meta"] = javascript_flamegraph_payload["debug_meta"]
    payload["frames"] = [{**javascript_flamegraph_payload["frames"][0], "colno": 100}]
    raw = orjson.dumps(payload)
    store_attachments_for_event(
        symbolicator.project,
        data,
        [CachedAttachment(type="event.flamegraph", data=raw)],
        timeout=60,
    )
    symbolicator.process_js.return_value = response
    with Feature({"organizations:flamegraph-attachments": True}):
        assert process_native_stacktraces(symbolicator, data) is None
    assert list(get_attachments_for_event(data))[0].load_data(symbolicator.project) == raw


@pytest.fixture
def native_event_with_flamegraph(cached_flamegraph: CachedFlamegraph) -> CachedFlamegraph:
    data, payload, symbolicator = cached_flamegraph
    data["platform"] = "native"
    data["exception"] = {"values": [deepcopy(NATIVE_EXCEPTION)]}
    symbolicator.process_payload.side_effect = [
        {
            "status": "completed",
            "modules": [],
            "stacktraces": [
                {"frames": [{"original_index": 0, "function": "main", "status": "symbolicated"}]}
            ],
        },
        symbolicator.process_payload.return_value,
    ]
    return data, payload, symbolicator


@django_db_all
@pytest.mark.parametrize(
    ("target", "reason"),
    [
        ("sentry.attachments.CachedAttachment.load_data", "load_error"),
        ("sentry.lang.native.flamegraphs._is_valid_flamegraph", "invalid_schema"),
        ("sentry.lang.native.processing._get_flamegraph_stacktraces", "processing_error"),
        ("sentry.lang.native.processing._merge_flamegraph_frames", "merge_error"),
        ("sentry.lang.native.flamegraphs.Flamegraphs.save", "save_error"),
    ],
)
def test_flamegraph_exception_does_not_mark_event_fatal(
    native_event_with_flamegraph: CachedFlamegraph, target: str, reason: str
) -> None:
    data, _, symbolicator = native_event_with_flamegraph
    error = RuntimeError("attachment failure")
    with (
        Feature({"organizations:flamegraph-attachments": True}),
        mock.patch(target, side_effect=error),
        mock.patch("sentry.tasks.symbolication.Symbolicator", return_value=symbolicator),
        mock.patch.object(store, "submit_process") as submit,
        mock.patch("sentry_sdk.capture_exception") as capture,
        mock.patch("sentry.utils.metrics.incr") as incr,
    ):
        symbolicate_event(data=data)
    processed = submit.call_args.kwargs["data"]
    assert processed["exception"]["values"][0]["stacktrace"]["frames"][0]["function"] == "main"
    assert not processed.get("_metrics", {}).get("flag.processing.fatal", False)
    capture.assert_any_call(error)
    incr.assert_any_call("process.native.flamegraph.skipped", tags={"reason": reason})


@django_db_all
def test_flamegraph_timeout_stops_remaining_attachments(
    multiple_flamegraphs: MultipleFlamegraphs,
) -> None:
    data, _, _, symbolicator = multiple_flamegraphs
    data["platform"] = "native"
    data["exception"] = {"values": [deepcopy(NATIVE_EXCEPTION)]}
    error = SymbolicationTimeout()
    symbolicator.process_payload.side_effect = [
        {
            "status": "completed",
            "modules": [],
            "stacktraces": [
                {"frames": [{"original_index": 0, "function": "main", "status": "symbolicated"}]}
            ],
        },
        error,
    ]
    with (
        Feature({"organizations:flamegraph-attachments": True}),
        mock.patch("sentry.tasks.symbolication.Symbolicator", return_value=symbolicator),
        mock.patch.object(store, "submit_process") as submit,
        mock.patch("sentry_sdk.capture_exception") as capture,
        mock.patch("sentry.utils.metrics.incr") as incr,
    ):
        symbolicate_event(data=data)
    processed = submit.call_args.kwargs["data"]
    assert processed["exception"]["values"][0]["stacktrace"]["frames"][0]["function"] == "main"
    assert not processed.get("_metrics", {}).get("flag.processing.fatal", False)
    assert symbolicator.process_payload.call_count == 2
    capture.assert_any_call(error)
    incr.assert_any_call("process.native.flamegraph.skipped", tags={"reason": "timeout"})


@django_db_all
@pytest.mark.parametrize("response", [None, {"status": "failed"}])
def test_flamegraph_processed_after_failed_event_response(
    native_event_with_flamegraph: CachedFlamegraph, response: dict[str, str] | None
) -> None:
    data, _, symbolicator = native_event_with_flamegraph
    symbolicator.process_payload.side_effect = [response, symbolicator.process_payload.return_value]
    with Feature({"organizations:flamegraph-attachments": True}):
        assert process_native_stacktraces(symbolicator, data) is data
    processed = orjson.loads(next(get_attachments_for_event(data)).load_data(symbolicator.project))
    assert processed["_symbolication"]["status"] == "completed"
    assert processed["frames"][0]["function"] == "outer"
    assert data["errors"]


@django_db_all
def test_flamegraph_load_error_does_not_skip_later_attachments(
    multiple_flamegraphs: MultipleFlamegraphs,
) -> None:
    data, first, _, symbolicator = multiple_flamegraphs
    original_load = CachedAttachment.load_data

    def load(attachment: CachedAttachment, project: Project) -> bytes:
        if attachment.id == 0:
            raise RuntimeError("attachment unavailable")
        return original_load(attachment, project)

    with (
        Feature({"organizations:flamegraph-attachments": True}),
        mock.patch.object(CachedAttachment, "load_data", load),
    ):
        assert process_native_stacktraces(symbolicator, data) is data
    first_attachment, _, second_attachment = get_attachments_for_event(data)
    assert first_attachment.load_data(symbolicator.project) == orjson.dumps(first)
    processed = orjson.loads(second_attachment.load_data(symbolicator.project))
    assert processed["frames"][0]["function"] == "outer"
    assert processed["_symbolication"]["status"] == "completed"


@django_db_all
def test_flamegraph_node_limit_precedes_validation(cached_flamegraph: CachedFlamegraph) -> None:
    data, payload, symbolicator = cached_flamegraph
    with (
        Feature({"organizations:flamegraph-attachments": True}),
        mock.patch("sentry.lang.native.flamegraphs.MAX_EXPANDED_NODES", 0),
        mock.patch("sentry.lang.native.flamegraphs._is_valid_flamegraph") as validate,
        mock.patch("sentry.utils.metrics.incr") as incr,
    ):
        assert process_native_stacktraces(symbolicator, data) is None
    validate.assert_not_called()
    symbolicator.process_payload.assert_not_called()
    incr.assert_any_call("process.native.flamegraph.skipped", tags={"reason": "node_limit"})
    assert next(get_attachments_for_event(data)).load_data(symbolicator.project) == orjson.dumps(
        payload
    )


@pytest.mark.parametrize(
    ("field", "value"),
    [("data", "invalid"), ("data", None), ("addr_mode", 1), ("platform", [])],
)
def test_flamegraph_rejects_invalid_frame_fields(
    flamegraph_payload: FlamegraphPayload, field: str, value: object
) -> None:
    flamegraph_payload["frames"][0][field] = value
    assert not _is_valid_flamegraph(flamegraph_payload)


@pytest.mark.parametrize("field", ["debug_id", "id", "uuid"])
def test_flamegraph_rejects_invalid_image_identifiers(
    flamegraph_payload: FlamegraphPayload, field: str
) -> None:
    flamegraph_payload["debug_meta"]["images"][0][field] = []
    assert not _is_valid_flamegraph(flamegraph_payload)


def test_flamegraph_inline_frames_do_not_inherit_captured_metadata(
    flamegraph_payload: FlamegraphPayload,
) -> None:
    original = flamegraph_payload["frames"][0]
    original.update(
        filename="captured.cpp",
        lineno=42,
        function="captured",
        addr_mode="rel:0",
        platform="native",
    )
    before = deepcopy(flamegraph_payload)
    output = _merge_flamegraph_frames(
        flamegraph_payload,
        [0],
        [{"frames": [{"status": "symbolicated"}, {"status": "symbolicated"}]}],
    )
    assert output["frames"][0]["filename"] == "captured.cpp"
    assert output["frames"][0]["data"]["custom"] == "retained"
    inline = output["frames"][1]
    assert inline["instruction_addr"] == original["instruction_addr"]
    assert inline["addr_mode"] == "rel:0"
    assert inline["platform"] == "native"
    assert "filename" not in inline
    assert "lineno" not in inline
    assert "function" not in inline
    assert "custom" not in inline["data"]
    assert flamegraph_payload == before


@pytest.mark.parametrize("in_app", [True, False])
def test_flamegraph_inline_frames_inherit_in_app(
    flamegraph_payload: FlamegraphPayload, in_app: bool
) -> None:
    flamegraph_payload["frames"][0]["in_app"] = in_app
    output = _merge_flamegraph_frames(
        flamegraph_payload,
        [0],
        [{"frames": [{"function": "outer"}, {"function": "inlined"}]}],
    )
    assert [frame.get("in_app") for frame in output["frames"]] == [in_app, in_app]


@django_db_all
@pytest.mark.parametrize("error", [TimeoutError(), Timeout(), ConnectionError(), RuntimeError()])
def test_flamegraph_transport_error_does_not_block_event_symbolication(
    native_event_with_flamegraph: CachedFlamegraph, error: Exception
) -> None:
    data, payload, symbolicator = native_event_with_flamegraph
    event_response = next(symbolicator.process_payload.side_effect)
    symbolicator.process_payload.side_effect = [event_response, error]
    with (
        Feature({"organizations:flamegraph-attachments": True}),
        mock.patch("sentry.utils.metrics.incr") as incr,
    ):
        assert process_native_stacktraces(symbolicator, data) is data
    incr.assert_any_call("process.native.flamegraph.skipped", tags={"reason": "request_error"})
    assert symbolicator.process_payload.call_count == 2
    assert data["exception"]["values"][0]["stacktrace"]["frames"][0]["function"] == "main"
    assert next(get_attachments_for_event(data)).load_data(symbolicator.project) == orjson.dumps(
        payload
    )


@django_db_all
@pytest.mark.parametrize("error", [MissingAttachmentChunks(), FileNotFoundError()])
def test_flamegraph_unavailable_data_does_not_block_event_symbolication(
    native_event_with_flamegraph: CachedFlamegraph, error: Exception
) -> None:
    data, _, symbolicator = native_event_with_flamegraph
    with (
        Feature({"organizations:flamegraph-attachments": True}),
        mock.patch.object(CachedAttachment, "load_data", side_effect=error),
        mock.patch("sentry_sdk.capture_exception") as capture,
        mock.patch("sentry.utils.metrics.incr") as incr,
    ):
        assert process_native_stacktraces(symbolicator, data) is data
    assert data["exception"]["values"][0]["stacktrace"]["frames"][0]["function"] == "main"
    capture.assert_not_called()
    incr.assert_any_call("process.native.flamegraph.skipped", tags={"reason": "load_error"})


@django_db_all
def test_flamegraph_invalid_frame_does_not_block_event_symbolication(
    cached_flamegraph: CachedFlamegraph,
) -> None:
    data, payload, symbolicator = cached_flamegraph
    payload["frames"][0]["data"] = "invalid"
    raw = orjson.dumps(payload)
    store_attachments_for_event(
        symbolicator.project,
        data,
        [CachedAttachment(type="event.flamegraph", data=raw)],
        timeout=60,
    )
    data["platform"] = "native"
    data["exception"] = {"values": [deepcopy(NATIVE_EXCEPTION)]}
    symbolicator.process_payload.return_value = {
        "status": "completed",
        "modules": [],
        "stacktraces": [
            {"frames": [{"original_index": 0, "function": "main", "status": "symbolicated"}]}
        ],
    }
    with Feature({"organizations:flamegraph-attachments": True}):
        assert process_native_stacktraces(symbolicator, data) is data
    assert data["exception"]["values"][0]["stacktrace"]["frames"][0]["function"] == "main"
    assert next(get_attachments_for_event(data)).load_data(symbolicator.project) == raw


@django_db_all
def test_flamegraph_feature_disabled(cached_flamegraph: CachedFlamegraph) -> None:
    data, payload, symbolicator = cached_flamegraph
    with Feature({"organizations:flamegraph-attachments": False}):
        assert process_native_stacktraces(symbolicator, data) is None
    symbolicator.process_payload.assert_not_called()
    assert next(get_attachments_for_event(data)).load_data(symbolicator.project) == orjson.dumps(
        payload
    )


@django_db_all
@pytest.mark.parametrize("depth", [100, 1000])
def test_flamegraph_deep_inline_expansion(cached_flamegraph: CachedFlamegraph, depth: int) -> None:
    data, payload, symbolicator = cached_flamegraph
    payload["nodes"] = [
        {"frame_id": 0, "sample_count": 10, "children": [index + 1], "custom": "retained"}
        for index in range(depth - 1)
    ] + [{"frame_id": 0, "sample_count": 10, "custom": "retained"}]
    raw = rapidjson.dumps(payload).encode()
    store_attachments_for_event(
        symbolicator.project,
        data,
        [CachedAttachment(type="event.flamegraph", data=raw)],
        timeout=60,
    )
    with Feature({"organizations:flamegraph-attachments": True}):
        assert process_native_stacktraces(symbolicator, data) is data
    processed = rapidjson.loads(
        next(get_attachments_for_event(data)).load_data(symbolicator.project)
    )
    assert processed["frames"][0]["function"] == "outer"
    assert processed["frames"][1]["function"] == "inner"
    assert processed["trees"] == payload["trees"]
    assert len(processed["nodes"]) == depth * 2
    for index in range(depth - 1):
        node = processed["nodes"][index]
        assert node["frame_id"] == 0
        assert node["sample_count"] == 10
        assert node["custom"] == "retained"
        inline = processed["nodes"][node["children"][0]]
        assert inline == {"frame_id": 1, "sample_count": 10, "children": [index + 1]}
    assert processed["nodes"][-1] == {"frame_id": 1, "sample_count": 10}


@django_db_all
def test_flamegraph_large_frame_metadata_is_not_duplicated(
    cached_flamegraph: CachedFlamegraph,
) -> None:
    data, payload, symbolicator = cached_flamegraph
    payload["frames"][0]["custom"] = "x" * (6 * 1024 * 1024)
    raw = orjson.dumps(payload)
    store_attachments_for_event(
        symbolicator.project,
        data,
        [CachedAttachment(type="event.flamegraph", data=raw)],
        timeout=60,
    )
    with Feature({"organizations:flamegraph-attachments": True}):
        assert process_native_stacktraces(symbolicator, data) is data
    processed = orjson.loads(next(get_attachments_for_event(data)).load_data(symbolicator.project))
    assert processed["frames"][0]["custom"] == payload["frames"][0]["custom"]
    assert "custom" not in processed["frames"][1]
    assert processed["_symbolication"]["status"] == "completed"


@django_db_all
@pytest.mark.parametrize(("node_limit", "reason"), [(0, "node_limit"), (1, "expansion_limit")])
def test_flamegraph_node_limit_preserves_original(
    cached_flamegraph: CachedFlamegraph, node_limit: int, reason: str
) -> None:
    data, payload, symbolicator = cached_flamegraph
    original = deepcopy(data)
    with (
        Feature({"organizations:flamegraph-attachments": True}),
        mock.patch("sentry.lang.native.flamegraphs.MAX_EXPANDED_NODES", node_limit),
        mock.patch("sentry_sdk.capture_exception") as capture,
        mock.patch("sentry.utils.metrics.incr") as incr,
    ):
        assert process_native_stacktraces(symbolicator, data) is None
    capture.assert_not_called()
    incr.assert_any_call("process.native.flamegraph.skipped", tags={"reason": reason})
    assert data == original
    assert next(get_attachments_for_event(data)).load_data(symbolicator.project) == orjson.dumps(
        payload
    )


@django_db_all
def test_flamegraph_node_limit_does_not_block_event_symbolication(
    native_event_with_flamegraph: CachedFlamegraph,
) -> None:
    data, payload, symbolicator = native_event_with_flamegraph
    with (
        Feature({"organizations:flamegraph-attachments": True}),
        mock.patch("sentry.lang.native.flamegraphs.MAX_EXPANDED_NODES", 1),
    ):
        assert process_native_stacktraces(symbolicator, data) is data
    assert data["exception"]["values"][0]["stacktrace"]["frames"][0]["function"] == "main"
    assert next(get_attachments_for_event(data)).load_data(symbolicator.project) == orjson.dumps(
        payload
    )


@django_db_all
def test_flamegraph_oversized_rewrite_preserves_original(
    cached_flamegraph: CachedFlamegraph,
) -> None:
    data, payload, symbolicator = cached_flamegraph
    raw = orjson.dumps(payload)
    with (
        Feature({"organizations:flamegraph-attachments": True}),
        mock.patch("sentry.lang.native.flamegraphs.MAX_FLAMEGRAPH_SIZE", len(raw)),
        mock.patch("sentry.utils.metrics.incr") as incr,
    ):
        assert process_native_stacktraces(symbolicator, data) is None
    incr.assert_any_call("process.native.flamegraph.skipped", tags={"reason": "rewrite_size"})
    assert mock.call("process.native.flamegraph.processed") not in incr.call_args_list
    symbolicator.process_payload.assert_called_once()
    assert next(get_attachments_for_event(data)).load_data(symbolicator.project) == raw


@pytest.mark.parametrize(
    ("samples", "children", "adjust_caller"),
    [
        pytest.param((100, 1), [1], True, id="single-child"),
        pytest.param((80, 1), [1], False, id="single-child-with-sampled-parent"),
        pytest.param((50, 50), [1, 2], True, id="all-samples-continue"),
        pytest.param((80, 20), [1, 2], True, id="uneven-split"),
        pytest.param((40, 40), [1, 2], False, id="some-samples-end-at-caller"),
        pytest.param((50, 50), [1, 1], False, id="repeated-child"),
    ],
)
def test_flamegraph_caller_address_adjustment(
    flamegraph_payload: FlamegraphPayload,
    samples: tuple[int, int],
    children: list[int],
    adjust_caller: bool,
) -> None:
    flamegraph_payload["frames"] = [
        {"instruction_addr": "0x20"},
        {"instruction_addr": "0x30"},
        {"instruction_addr": "0x40"},
    ]
    flamegraph_payload["nodes"] = [
        {"frame_id": 0, "sample_count": 100, "children": children},
        {"frame_id": 1, "sample_count": samples[0]},
        {"frame_id": 2, "sample_count": samples[1]},
    ]

    request = _get_flamegraph_stacktraces(flamegraph_payload)

    assert [stack["frames"][0]["adjust_instruction_addr"] for stack in request.stacktraces] == [
        adjust_caller,
        False,
        False,
    ]


def test_flamegraph_frame_shared_by_caller_and_leaf(flamegraph_payload: FlamegraphPayload) -> None:
    flamegraph_payload["nodes"] = [
        {"frame_id": 0, "sample_count": 10, "children": [1]},
        {"frame_id": 0, "sample_count": 10},
    ]

    request = _get_flamegraph_stacktraces(flamegraph_payload)

    assert request.stacktraces[0]["frames"][0]["adjust_instruction_addr"] is False


@pytest.mark.parametrize("addr_mode", ["rel:1", "rel:84a04d24-0e60-3810-a8c0-90a65e2df61a"])
def test_flamegraph_relative_address_uses_filtered_module_index(
    flamegraph_payload: FlamegraphPayload, addr_mode: str
) -> None:
    flamegraph_payload["debug_meta"]["images"].insert(0, {"type": "macho", "image_addr": "0x2000"})
    flamegraph_payload["frames"][0]["addr_mode"] = addr_mode
    original = deepcopy(flamegraph_payload)
    symbolication_input = _get_flamegraph_stacktraces(flamegraph_payload)
    assert symbolication_input.modules == original["debug_meta"]["images"][1:]
    assert symbolication_input.frame_ids == [0]
    assert symbolication_input.stacktraces[0]["frames"][0]["addr_mode"] == "rel:0"
    processed = _merge_flamegraph_frames(
        flamegraph_payload,
        symbolication_input.frame_ids,
        [{"frames": [{"status": "symbolicated", "function": "main"}]}],
    )
    assert processed["frames"][0]["function"] == "main"
    assert processed["frames"][0]["addr_mode"] == addr_mode
    assert processed["frames"][0]["instruction_addr"] == "0x100001000"
    assert processed["debug_meta"] == original["debug_meta"]
    assert flamegraph_payload == original


@pytest.mark.parametrize(
    "addr_mode", ["rel:0", "rel:2", "rel:00000000-0000-0000-0000-000000000001"]
)
def test_flamegraph_relative_address_without_matching_image_is_preserved(
    flamegraph_payload: FlamegraphPayload, addr_mode: str
) -> None:
    flamegraph_payload["debug_meta"]["images"].insert(0, {"type": "macho", "image_addr": "0x2000"})
    flamegraph_payload["frames"][0]["addr_mode"] = addr_mode
    original = deepcopy(flamegraph_payload)
    symbolication_input = _get_flamegraph_stacktraces(flamegraph_payload)
    assert symbolication_input.modules == original["debug_meta"]["images"][1:]
    assert symbolication_input.frame_ids == []
    assert symbolication_input.stacktraces == []
    assert flamegraph_payload == original


@django_db_all
def test_flamegraph_frame_limit(cached_flamegraph: CachedFlamegraph) -> None:
    data, payload, symbolicator = cached_flamegraph
    payload["frames"] *= 2501
    store_attachments_for_event(
        symbolicator.project,
        data,
        [
            CachedAttachment(
                type="event.flamegraph",
                data=orjson.dumps(payload),
            )
        ],
        timeout=60,
    )
    symbolicator.process_payload.return_value = {
        "status": "completed",
        "stacktraces": [{"frames": []}] * 2500,
    }
    with Feature({"organizations:flamegraph-attachments": True}):
        process_native_stacktraces(symbolicator, data)
    assert len(symbolicator.process_payload.call_args.kwargs["stacktraces"]) == 2500
    processed = orjson.loads(next(get_attachments_for_event(data)).load_data(symbolicator.project))
    assert processed["frames"] == payload["frames"]
    assert processed["trees"] == payload["trees"]


@django_db_all
@pytest.mark.parametrize(
    ("response", "reason"),
    [
        ({"status": "failed"}, "request_error"),
        ({"status": "pending"}, "request_error"),
        ({"status": "completed", "stacktraces": []}, "invalid_response"),
    ],
)
def test_flamegraph_failure_preserves_attachment(
    cached_flamegraph: CachedFlamegraph, response: dict[str, object], reason: str
) -> None:
    data, payload, symbolicator = cached_flamegraph
    symbolicator.process_payload.return_value = response
    with (
        Feature({"organizations:flamegraph-attachments": True}),
        mock.patch("sentry.utils.metrics.incr") as incr,
    ):
        assert process_native_stacktraces(symbolicator, data) is None
    incr.assert_any_call("process.native.flamegraph.skipped", tags={"reason": reason})
    assert next(get_attachments_for_event(data)).load_data(symbolicator.project) == orjson.dumps(
        payload
    )


@django_db_all
@pytest.mark.parametrize(
    ("raw", "reason"),
    [
        (b"invalid json", "invalid_json"),
        (b"\xff", "invalid_json"),
        (b"null", "invalid_schema"),
        (b'{"version":"2"}', "invalid_schema"),
        (b" " * (10 * 1024 * 1024 + 1), "raw_size"),
    ],
)
def test_flamegraph_invalid_attachment(
    cached_flamegraph: CachedFlamegraph, raw: bytes, reason: str
) -> None:
    data, _, symbolicator = cached_flamegraph
    store_attachments_for_event(
        symbolicator.project,
        data,
        [
            CachedAttachment(
                type="event.flamegraph",
                data=raw,
            )
        ],
        timeout=60,
    )
    with (
        Feature({"organizations:flamegraph-attachments": True}),
        mock.patch("sentry_sdk.capture_exception") as capture,
        mock.patch("sentry.utils.metrics.incr") as incr,
    ):
        assert process_native_stacktraces(symbolicator, data) is None
    capture.assert_not_called()
    incr.assert_any_call("process.native.flamegraph.skipped", tags={"reason": reason})
    symbolicator.process_payload.assert_not_called()
    assert next(get_attachments_for_event(data)).load_data(symbolicator.project) == raw


@django_db_all
@pytest.mark.parametrize(
    "root",
    [
        {"frame_id": 1, "sample_count": 10},
        {"frame_id": True, "sample_count": 10},
        {"frame_id": 0, "sample_count": 0},
        {"frame_id": 0, "sample_count": True},
        {"frame_id": 0, "sample_count": 9007199254740992},
        {"frame_id": 0, "sample_count": 10, "children": "invalid"},
        {"frame_id": 0, "sample_count": 10, "children": [1]},
        {"frame_id": 0, "sample_count": 10, "children": [-1]},
        {"frame_id": 0, "sample_count": 10, "children": [True]},
        {"frame_id": 0, "sample_count": 10, "children": [0.0]},
        {"frame_id": 0, "sample_count": 10, "children": [{"frame_id": 0, "sample_count": 11}]},
    ],
)
def test_flamegraph_invalid_tree_is_not_symbolicated(
    cached_flamegraph: CachedFlamegraph, root: dict[str, object]
) -> None:
    data, payload, symbolicator = cached_flamegraph
    payload["nodes"] = [root]
    raw = orjson.dumps(payload)
    store_attachments_for_event(
        symbolicator.project,
        data,
        [CachedAttachment(type="event.flamegraph", data=raw)],
        timeout=60,
    )
    with Feature({"organizations:flamegraph-attachments": True}):
        assert process_native_stacktraces(symbolicator, data) is None
    symbolicator.process_payload.assert_not_called()
    assert next(get_attachments_for_event(data)).load_data(symbolicator.project) == raw


@django_db_all
def test_flamegraph_large_payload_is_not_duplicated(
    cached_flamegraph: CachedFlamegraph,
) -> None:
    data, payload, symbolicator = cached_flamegraph
    payload["frames"][0]["custom"] = "x" * (6 * 1024 * 1024)
    store_attachments_for_event(
        symbolicator.project,
        data,
        [CachedAttachment(type="event.flamegraph", data=orjson.dumps(payload))],
        timeout=60,
    )
    symbolicator.process_payload.return_value = {
        "status": "completed",
        "stacktraces": [{"frames": [{"status": "symbolicated", "function": "main"}]}],
    }
    with Feature({"organizations:flamegraph-attachments": True}):
        assert process_native_stacktraces(symbolicator, data) is data
    attachment = next(get_attachments_for_event(data))
    processed = orjson.loads(attachment.load_data(symbolicator.project))
    assert processed["frames"][0]["function"] == "main"
    assert processed["frames"][0]["custom"] == payload["frames"][0]["custom"]
    assert processed["trees"] == payload["trees"]
    assert attachment.size <= 10 * 1024 * 1024


@django_db_all
@requires_objectstore
def test_flamegraph_objectstore_attachment(cached_flamegraph: CachedFlamegraph) -> None:
    data, payload, symbolicator = cached_flamegraph
    session = get_session(UsecaseId.ATTACHMENTS, symbolicator.project)
    stored_id = session.put(orjson.dumps(payload))
    store_attachments_for_event(
        symbolicator.project,
        data,
        [
            CachedAttachment(
                type="event.flamegraph",
                name="flamegraph.json",
                content_type="application/json",
                stored_id=stored_id,
                size=len(orjson.dumps(payload)),
                retention_days=7,
            )
        ],
        timeout=60,
    )
    with Feature({"organizations:flamegraph-attachments": True}):
        process_native_stacktraces(symbolicator, data)
    attachment = next(get_attachments_for_event(data))
    assert attachment.stored_id == stored_id
    assert attachment.retention_days == 7
    stored = session.get(stored_id)
    assert stored is not None
    processed = orjson.loads(stored.payload.read())
    assert processed["frames"][0]["function"] == "outer"
    assert processed["frames"][1]["function"] == "inner"
    assert attachment.size == len(orjson.dumps(processed))


@pytest.fixture
def multiple_flamegraphs(cached_flamegraph: CachedFlamegraph) -> MultipleFlamegraphs:
    data, payload, symbolicator = cached_flamegraph
    second = deepcopy(payload)
    second["debug_meta"]["images"][0]["debug_id"] = "502fc0a5-1ec1-3e47-9998-684fa139dca7"
    store_attachments_for_event(
        symbolicator.project,
        data,
        [
            CachedAttachment(type="event.flamegraph", data=orjson.dumps(payload)),
            CachedAttachment(type="event.attachment", name="other.txt", data=b"unchanged"),
            CachedAttachment(type="event.flamegraph", data=orjson.dumps(second)),
        ],
        timeout=60,
    )
    return data, payload, second, symbolicator


@django_db_all
def test_flamegraph_multiple_attachments(multiple_flamegraphs: MultipleFlamegraphs) -> None:
    data, first, second, symbolicator = multiple_flamegraphs
    with Feature({"organizations:flamegraph-attachments": True}):
        assert process_native_stacktraces(symbolicator, data) is data
    assert symbolicator.process_payload.call_count == 2
    first_request, second_request = symbolicator.process_payload.call_args_list
    assert first_request.kwargs["modules"] == first["debug_meta"]["images"]
    assert second_request.kwargs["modules"] == second["debug_meta"]["images"]
    first_attachment, other_attachment, second_attachment = get_attachments_for_event(data)
    first_processed = orjson.loads(first_attachment.load_data(symbolicator.project))
    second_processed = orjson.loads(second_attachment.load_data(symbolicator.project))
    assert first_processed["frames"][0]["function"] == "outer"
    assert second_processed["frames"][0]["function"] == "outer"
    assert first_processed["_symbolication"]["status"] == "completed"
    assert second_processed["_symbolication"]["status"] == "completed"
    assert other_attachment.load_data(symbolicator.project) == b"unchanged"


@django_db_all
@pytest.mark.parametrize("missing_type", ["event.attachment", "event.flamegraph"])
def test_flamegraph_checkpoint_does_not_read_missing_attachments(
    multiple_flamegraphs: MultipleFlamegraphs, missing_type: str
) -> None:
    data, _, _, symbolicator = multiple_flamegraphs
    data["_attachments"][1]["type"] = missing_type
    _, missing, _ = get_attachments_for_event(data)
    missing.delete()
    original_metadata = dict(data["_attachments"][1])
    with Feature({"organizations:flamegraph-attachments": True}):
        assert process_native_stacktraces(symbolicator, data) is data
    first, missing, second = get_attachments_for_event(data)
    assert orjson.loads(first.load_data(symbolicator.project))["frames"][0]["function"] == "outer"
    assert orjson.loads(second.load_data(symbolicator.project))["frames"][0]["function"] == "outer"
    assert missing.meta() == original_metadata
    with pytest.raises(MissingAttachmentChunks):
        missing.load_data(symbolicator.project)


@django_db_all
@requires_objectstore
def test_flamegraph_checkpoints_do_not_rewrite_processed_objects(
    multiple_flamegraphs: MultipleFlamegraphs,
) -> None:
    data, first, second, symbolicator = multiple_flamegraphs
    session = get_session(UsecaseId.ATTACHMENTS, symbolicator.project)
    first_id = session.put(orjson.dumps(first))
    second_id = session.put(orjson.dumps(second))
    store_attachments_for_event(
        symbolicator.project,
        data,
        [
            CachedAttachment(type="event.flamegraph", stored_id=first_id),
            CachedAttachment(type="event.flamegraph", stored_id=second_id),
        ],
        timeout=60,
    )
    with (
        Feature({"organizations:flamegraph-attachments": True}),
        mock.patch("sentry.attachments.base.get_session", return_value=session),
        mock.patch.object(session, "put", wraps=session.put) as put,
    ):
        assert process_native_stacktraces(symbolicator, data) is data
    assert put.call_count == 2
    assert [call.kwargs["key"] for call in put.call_args_list] == [first_id, second_id]


@django_db_all
def test_flamegraph_checkpoint_survives_later_timeout(
    multiple_flamegraphs: MultipleFlamegraphs,
) -> None:
    data, _, second, symbolicator = multiple_flamegraphs
    symbolicator.process_payload.side_effect = [
        symbolicator.process_payload.return_value,
        TimeoutError(),
    ]
    with Feature({"organizations:flamegraph-attachments": True}):
        assert process_native_stacktraces(symbolicator, data) is data
    assert symbolicator.process_payload.call_count == 2
    first_attachment, other_attachment, second_attachment = get_attachments_for_event(data)
    first_processed = orjson.loads(first_attachment.load_data(symbolicator.project))
    assert first_processed["frames"][0]["function"] == "outer"
    assert first_processed["_symbolication"]["status"] == "completed"
    assert other_attachment.load_data(symbolicator.project) == b"unchanged"
    assert second_attachment.load_data(symbolicator.project) == orjson.dumps(second)


@django_db_all
@override_settings(
    SYMBOLICATOR_POOL_URLS={"default": "http://native.invalid", "js": "http://js.invalid"}
)
def test_mixed_flamegraph_checkpoint_survives_js_timeout(
    cached_flamegraph: CachedFlamegraph, javascript_flamegraph_payload: dict[str, Any]
) -> None:
    data, native_payload, native = cached_flamegraph
    js_payload = {**native_payload, **javascript_flamegraph_payload}
    js_response = {
        "status": "completed",
        "stacktraces": [
            {
                "frames": [
                    {
                        "function": "render",
                        "abs_path": "app:///src/App.js",
                        "filename": "src/App.js",
                        "data": {"symbolicated": True},
                    }
                ]
            }
        ],
    }
    native_response = native.process_payload.return_value
    client = Symbolicator(
        SymbolicatorTaskKind(SymbolicatorFunction.native),
        lambda: None,
        native.project,
        data["event_id"],
    )
    store_attachments_for_event(
        native.project,
        data,
        [
            CachedAttachment(type="event.flamegraph", data=orjson.dumps(native_payload)),
            CachedAttachment(type="event.flamegraph", data=orjson.dumps(js_payload)),
        ],
        timeout=60,
    )
    with (
        Feature({"organizations:flamegraph-attachments": True}),
        mock.patch.object(
            Symbolicator,
            "_process",
            autospec=True,
            side_effect=[native_response, SymbolicationTimeout(), js_response],
        ) as process,
    ):
        assert process_native_stacktraces(client, data) is data
        first, second = get_attachments_for_event(data)
        checkpoint = first.load_data(native.project)
        assert orjson.loads(checkpoint)["_symbolication"]["status"] == "completed"
        assert second.load_data(native.project) == orjson.dumps(js_payload)
        assert process_native_stacktraces(client, data) is data
    first, second = get_attachments_for_event(data)
    assert first.load_data(native.project) == checkpoint
    assert orjson.loads(second.load_data(native.project))["frames"][0]["function"] == "render"
    assert [call.args[0].base_url for call in process.call_args_list] == [
        "http://native.invalid",
        "http://js.invalid",
        "http://js.invalid",
    ]
    assert process.call_args.kwargs["json"]["modules"] == js_payload["debug_meta"]["images"]


def test_merge_symbolicator_image_empty() -> None:
    data: dict[str, Any] = {}
    _merge_image({}, {}, None, data)
    assert not data.get("errors")


def test_merge_symbolicator_image_basic() -> None:
    raw_image = {"instruction_addr": 0xFEEBEE, "other": "foo"}
    complete_image = {
        "debug_status": "found",
        "unwind_status": "found",
        "other2": "bar",
        "arch": "unknown",
    }

    data: dict[str, Any] = {}

    _merge_image(raw_image, complete_image, "linux", data)

    assert not data.get("errors")
    assert raw_image == {
        "debug_status": "found",
        "unwind_status": "found",
        "instruction_addr": 0xFEEBEE,
        "other": "foo",
        "other2": "bar",
    }


def test_merge_symbolicator_image_basic_success() -> None:
    raw_image = {"instruction_addr": 0xFEEBEE, "other": "foo"}
    complete_image = {
        "debug_status": "found",
        "unwind_status": "found",
        "other2": "bar",
        "arch": "foo",
    }
    data: dict[str, Any] = {}

    _merge_image(raw_image, complete_image, "linux", data)

    assert not data.get("errors")
    assert raw_image == {
        "debug_status": "found",
        "unwind_status": "found",
        "instruction_addr": 0xFEEBEE,
        "other": "foo",
        "other2": "bar",
        "arch": "foo",
    }


def test_merge_symbolicator_image_remove_unknown_arch() -> None:
    raw_image = {"instruction_addr": 0xFEEBEE}
    complete_image = {"debug_status": "found", "unwind_status": "found", "arch": "unknown"}
    data: dict[str, Any] = {}

    _merge_image(raw_image, complete_image, "linux", data)

    assert not data.get("errors")
    assert raw_image == {
        "debug_status": "found",
        "unwind_status": "found",
        "instruction_addr": 0xFEEBEE,
    }


def test_merge_frame_file_revision() -> None:
    new_frame: dict[str, Any] = {}
    _merge_frame(new_frame, {"file_revision": "12345"})
    assert new_frame["file_revision"] == "12345"


@pytest.mark.parametrize(
    "code_file,error",
    [
        ("/var/containers/Bundle/Application/asdf/foo", EventErrorType.NATIVE_MISSING_DSYM.value),
        (
            "/var/containers/Bundle/Application/asdf/Frameworks/foo",
            EventErrorType.NATIVE_MISSING_OPTIONALLY_BUNDLED_DSYM.value,
        ),
    ],
)
def test_merge_symbolicator_image_errors(code_file: str, error: EventErrorType) -> None:
    raw_image = {"instruction_addr": 0xFEEBEE, "other": "foo", "code_file": code_file}
    complete_image = {
        "debug_status": "found",
        "unwind_status": "missing",
        "other2": "bar",
        "arch": "unknown",
    }
    data: dict[str, Any] = {}

    _merge_image(raw_image, complete_image, "linux", data)

    (e,) = data["errors"]

    assert e["image_path"].endswith("/foo")
    assert e["type"] == error

    assert raw_image == {
        "debug_status": "found",
        "unwind_status": "missing",
        "instruction_addr": 0xFEEBEE,
        "other": "foo",
        "other2": "bar",
        "code_file": code_file,
    }


@django_db_all
@mock.patch("sentry.lang.native.processing.Symbolicator")
def test_cocoa_function_name(mock_symbolicator: mock.Mock, default_project: Project) -> None:
    data = {
        "platform": "cocoa",
        "project": default_project.id,
        "event_id": "1",
        "exception": {"values": [{"stacktrace": {"frames": [{"instruction_addr": 0}]}}]},
    }

    mock_symbolicator.return_value = mock_symbolicator
    mock_symbolicator.process_payload.return_value = {
        "status": "completed",
        "stacktraces": [
            {
                "frames": [
                    {
                        "original_index": 0,
                        "function": "thunk for @callee_guaranteed () -> ()",
                    }
                ],
            }
        ],
        "modules": [],
    }

    process_native_stacktraces(mock_symbolicator, data)

    function_name = get_path(data, "exception", "values", 0, "stacktrace", "frames", 0, "function")
    assert function_name == "thunk for closure"


def test_filter_frames() -> None:
    frames: list[dict[str, Any]] = [
        {
            "instruction_addr": None,
        },
        {
            "platform": "not native",
            "instruction_addr": "0xdeadbeef",
        },
        {
            "platform": "cocoa",
        },
    ]

    filtered_frames = get_frames_for_symbolication(frames, {"platform": "native"}, [])

    assert len(filtered_frames) == 0


def test_instruction_addr_adjustment_auto() -> None:
    frames = [
        {"instruction_addr": "0xdeadbeef", "platform": "native"},
        {"instruction_addr": "0xbeefdead", "platform": "native"},
    ]

    processed_frames = get_frames_for_symbolication(frames, {}, [], None)

    assert "adjust_instruction_addr" not in processed_frames[0].keys()
    assert "adjust_instruction_addr" not in processed_frames[1].keys()


def test_instruction_addr_adjustment_all() -> None:
    frames = [
        {"instruction_addr": "0xdeadbeef", "platform": "native"},
        {"instruction_addr": "0xbeefdead", "platform": "native"},
    ]

    processed_frames = get_frames_for_symbolication(frames, {}, [], "all")

    assert processed_frames[0]["adjust_instruction_addr"]
    assert "adjust_instruction_addr" not in processed_frames[1].keys()


def test_instruction_addr_adjustment_all_but_first() -> None:
    frames = [
        {"instruction_addr": "0xdeadbeef", "platform": "native"},
        {"instruction_addr": "0xbeefdead", "platform": "native"},
    ]

    processed_frames = get_frames_for_symbolication(frames, {}, [], "all_but_first")

    assert not processed_frames[0]["adjust_instruction_addr"]
    assert "adjust_instruction_addr" not in processed_frames[1].keys()


def test_instruction_addr_adjustment_none() -> None:
    frames = [
        {"instruction_addr": "0xdeadbeef", "platform": "native"},
        {"instruction_addr": "0xbeefdead", "platform": "native"},
    ]

    processed_frames = get_frames_for_symbolication(frames, {}, [], "none")

    assert not processed_frames[0]["adjust_instruction_addr"]
    assert not processed_frames[1]["adjust_instruction_addr"]


def test_rewrite_electron_debug_file() -> None:
    def rewrite(debug_file: str) -> str:
        for rule in ELECTRON_FIRST_MODULE_REWRITE_RULES:
            # Need to patch the regexes and replacement strings here
            # from Rust to Python syntax.
            # In regex: ?<group> -> ?P<group>
            # In replacement: $group -> \g<group>
            from_patched = re.sub("\\?<", "?P<", rule["from"])
            to_patched = re.sub("\\$(\\w+)", "\\\\g<\\1>", rule["to"])
            replaced = re.sub(from_patched, to_patched, debug_file)
            if replaced != debug_file:
                return replaced

        return debug_file

    assert rewrite("/home/My Awesome Crasher") == "/home/electron"
    assert (
        rewrite("/home/My Awesome Crasher Helper (Renderer)") == "/home/Electron Helper (Renderer)"
    )
    assert rewrite("/home/My Awesome Crasher Helper") == "/home/Electron Helper"
    assert (
        rewrite("C:/projects/src/out/Default/myapp.exe.pdb")
        == "C:/projects/src/out/Default/electron.exe.pdb"
    )
    assert (
        rewrite("C:\\projects\\src\\out\\Default\\myapp.exe.pdb")
        == "C:\\projects\\src\\out\\Default\\electron.exe.pdb"
    )
    assert (
        rewrite("C:\\projects\\src\\out\\Default\\myapp-exe-pdb")
        == "C:\\projects\\src\\out\\Default\\electron"
    )
    assert (
        rewrite("/home/************/usr/lib/slack/slack")
        == "/home/************/usr/lib/slack/electron"
    )


@django_db_all
@mock.patch("sentry.lang.native.processing.Symbolicator")
def test_il2cpp_symbolication(mock_symbolicator: mock.Mock, default_project: Project) -> None:
    data = {
        "event_id": "c87700da71534177b92bd912f21a062f",
        "timestamp": "2022-06-15T10:13:46.963575+00:00",
        "platform": "csharp",
        "project": default_project.id,
        "exception": {
            "values": [
                {
                    "type": "System.InvalidOperationException",
                    "value": "Exception from a lady beetle \ud83d\udc1e",
                    "module": "mscorlib, Version=4.0.0.0, Culture=neutral, PublicKeyToken=b77a5c561934e089",
                    "thread_id": 1,
                    "stacktrace": {
                        "frames": [
                            {
                                "function": "Process",
                                "module": "UnityEngine.EventSystems.StandaloneInputModule",
                                "in_app": True,
                                "package": "UnityEngine.UI, Version=1.0.0.0, Culture=neutral, PublicKeyToken=null",
                                "instruction_addr": "0x0095013A",
                            },
                            {
                                "function": "StackTraceExampleA",
                                "module": "BugFarmButtons",
                                "in_app": True,
                                "package": "Assembly-CSharp, Version=0.0.0.0, Culture=neutral, PublicKeyToken=null",
                                "instruction_addr": "0x004820C8",
                            },
                            {
                                "function": "StackTraceExampleB",
                                "module": "BugFarmButtons",
                                "in_app": True,
                                "package": "Assembly-CSharp, Version=0.0.0.0, Culture=neutral, PublicKeyToken=null",
                                "instruction_addr": "0x004820B4",
                            },
                        ]
                    },
                    "mechanism": {"type": "Unity.LogException", "handled": False},
                }
            ]
        },
        "level": "error",
        "debug_meta": {
            "images": [
                {
                    "type": "macho",
                    "image_addr": "0x00001000",
                    "debug_id": "a9669c0c72b33d2c952bd9096f65bc4f",
                    "code_file": "/Users/swatinem/Coding/sentry-unity/samples/unity-of-bugs/Builds/MacOS.app/Contents/Frameworks/GameAssembly.dylib",
                }
            ]
        },
    }

    mock_symbolicator.return_value = mock_symbolicator
    mock_symbolicator.process_payload.return_value = {
        "status": "completed",
        "stacktraces": [
            {
                "frames": [
                    {
                        "status": "symbolicated",
                        "original_index": 0,
                        "instruction_addr": "0x4820b4",
                        "package": "/Users/swatinem/Coding/sentry-unity/samples/unity-of-bugs/Builds/MacOS.app/Contents/Frameworks/GameAssembly.dylib",
                        "lang": "cpp",
                        "symbol": "BugFarmButtons_StackTraceExampleB_m2A05E98E60BAA84184F3674F339A2E47B7E09318",
                        "sym_addr": "0x482060",
                        "function": "BugFarmButtons_StackTraceExampleB_m2A05E98E60BAA84184F3674F339A2E47B7E09318",
                        "filename": "/Users/swatinem/Coding/sentry-unity/samples/unity-of-bugs/Assets/Scripts/BugFarmButtons.cs",
                        "lineno": 51,
                    },
                    {
                        "status": "symbolicated",
                        "original_index": 1,
                        "instruction_addr": "0x4820c7",
                        "package": "/Users/swatinem/Coding/sentry-unity/samples/unity-of-bugs/Builds/MacOS.app/Contents/Frameworks/GameAssembly.dylib",
                        "lang": "cpp",
                        "symbol": "BugFarmButtons_StackTraceExampleA_m3A729DCA84695DB390C9B590F7973541BE497553",
                        "sym_addr": "0x4820c0",
                        "function": "BugFarmButtons_StackTraceExampleA_m3A729DCA84695DB390C9B590F7973541BE497553",
                        "filename": "/Users/swatinem/Coding/sentry-unity/samples/unity-of-bugs/Assets/Scripts/BugFarmButtons.cs",
                        "lineno": 55,
                    },
                    {
                        "status": "symbolicated",
                        "original_index": 2,
                        "instruction_addr": "0x950139",
                        "package": "/Users/swatinem/Coding/sentry-unity/samples/unity-of-bugs/Builds/MacOS.app/Contents/Frameworks/GameAssembly.dylib",
                        "lang": "cpp",
                        "symbol": "StandaloneInputModule_ProcessMouseEvent_mCE1BA96E47D9A4448614CB9DAF5A406754F655DD",
                        "function": "StandaloneInputModule_ProcessMouseEvent_mCE1BA96E47D9A4448614CB9DAF5A406754F655DD",
                        "filename": "/Users/swatinem/Coding/sentry-unity/samples/unity-of-bugs/Library/PackageCache/com.unity.ugui@1.0.0/Runtime/EventSystem/InputModules/StandaloneInputModule.cs",
                        "lineno": 526,
                    },
                    {
                        "status": "symbolicated",
                        "original_index": 2,
                        "instruction_addr": "0x950139",
                        "package": "/Users/swatinem/Coding/sentry-unity/samples/unity-of-bugs/Builds/MacOS.app/Contents/Frameworks/GameAssembly.dylib",
                        "lang": "cpp",
                        "symbol": "StandaloneInputModule_Process_mBD949CC45BBCAB5A0FAF5E24F3BB4C3B22FF3E81",
                        "sym_addr": "0x9500e0",
                        "function": "StandaloneInputModule_Process_mBD949CC45BBCAB5A0FAF5E24F3BB4C3B22FF3E81",
                        "filename": "/Users/swatinem/Coding/sentry-unity/samples/unity-of-bugs/Library/PackageCache/com.unity.ugui@1.0.0/Runtime/EventSystem/InputModules/StandaloneInputModule.cs",
                        "lineno": 280,
                    },
                ]
            }
        ],
        "modules": [
            {
                "debug_status": "found",
                "arch": "x86_64",
                "type": "macho",
                "code_file": "/Users/swatinem/Coding/sentry-unity/samples/unity-of-bugs/Builds/MacOS.app/Contents/Frameworks/GameAssembly.dylib",
                "debug_id": "a9669c0c-72b3-3d2c-952b-d9096f65bc4f",
                "image_addr": "0x1000",
            }
        ],
    }

    process_native_stacktraces(mock_symbolicator, data)

    frame = get_path(data, "exception", "values", 0, "stacktrace", "frames", 3)

    # For il2cpp frames, we want to retain the original `function` and `package`
    # that are coming from the Unity/C# SDK. But we want to have the underlying
    # C++ symbol, and the re-mapped files/lines.
    assert frame["function"] == "StackTraceExampleB"
    assert (
        frame["package"] == "Assembly-CSharp, Version=0.0.0.0, Culture=neutral, PublicKeyToken=null"
    )
    assert (
        frame["symbol"]
        == "BugFarmButtons_StackTraceExampleB_m2A05E98E60BAA84184F3674F339A2E47B7E09318"
    )
    assert (
        frame["filename"]
        == "/Users/swatinem/Coding/sentry-unity/samples/unity-of-bugs/Assets/Scripts/BugFarmButtons.cs"
    )
    assert frame["lineno"] == 51
