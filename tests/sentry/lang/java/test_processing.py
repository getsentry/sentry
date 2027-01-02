from __future__ import annotations

from copy import deepcopy
from typing import Any
from unittest import mock

import pytest

from sentry.lang.java.processing import get_flamegraph_stacktraces, merge_flamegraph_frames

PROGUARD_UUID = "5ede6395-c2f4-4707-b935-6a6a7c1c7612"


@pytest.fixture
def flamegraph_payload() -> dict[str, Any]:
    return {
        "version": "1",
        "platform": "java",
        "debug_meta": {"images": [{"type": "proguard", "uuid": PROGUARD_UUID.upper()}]},
        "frames": [
            {
                "function": "a",
                "module": "io.sentry.samples.android.f",
                "filename": "r8-map-id-170ce832",
                "lineno": 278,
            }
        ],
        "nodes": [{"frame_id": 0, "sample_count": 1}],
        "trees": [{"roots": [0]}],
    }


def test_flamegraph_stacktraces(flamegraph_payload: dict[str, Any]) -> None:
    flamegraph_payload["debug_meta"]["images"].append({"type": "macho", "uuid": "abc"})
    symbolication_input = get_flamegraph_stacktraces(flamegraph_payload)
    assert symbolication_input.modules == [{"uuid": PROGUARD_UUID, "type": "proguard"}]
    assert symbolication_input.frame_ids == [0]
    assert symbolication_input.stacktraces == [
        {
            "frames": [
                {
                    "index": 0,
                    "function": "a",
                    "module": "io.sentry.samples.android.f",
                    "filename": "r8-map-id-170ce832",
                    "lineno": 278,
                }
            ]
        }
    ]


@pytest.mark.parametrize(
    "debug_meta",
    [
        {},
        {"images": []},
        {"images": [{"type": "proguard"}]},
        {"images": [{"type": "jvm", "debug_id": PROGUARD_UUID}]},
    ],
)
def test_flamegraph_stacktraces_without_proguard_image(
    flamegraph_payload: dict[str, Any], debug_meta: dict[str, Any]
) -> None:
    flamegraph_payload["debug_meta"] = debug_meta
    symbolication_input = get_flamegraph_stacktraces(flamegraph_payload)
    assert symbolication_input.modules == []
    assert symbolication_input.frame_ids == []
    assert symbolication_input.stacktraces == []


@pytest.mark.parametrize(
    "invalid",
    [
        {"function": None},
        {"function": ""},
        {"function": {}},
        {"module": None},
        {"module": ""},
        {"module": ["invalid"]},
        {"filename": 1},
        {"abs_path": ["invalid"]},
        {"lineno": "1"},
        {"lineno": True},
        {"lineno": 1.0},
        {"lineno": -1},
        {"lineno": 2**32},
        {"platform": "native"},
    ],
)
def test_flamegraph_stacktraces_skip_invalid_frames(
    flamegraph_payload: dict[str, Any], invalid: dict[str, Any]
) -> None:
    frame = flamegraph_payload["frames"][0]
    flamegraph_payload["frames"] = [{**frame, **invalid}, frame]
    symbolication_input = get_flamegraph_stacktraces(flamegraph_payload)
    assert symbolication_input.frame_ids == [1]
    assert len(symbolication_input.stacktraces) == 1


def test_flamegraph_stacktraces_frame_selection(flamegraph_payload: dict[str, Any]) -> None:
    frame = flamegraph_payload["frames"][0]
    flamegraph_payload["frames"] = [
        {"function": "native", "platform": "native", "instruction_addr": "0x1000"},
        {"filename": "Unknown.java"},
        {**frame, "platform": "java"},
        frame,
    ]
    with mock.patch("sentry.lang.java.processing.MAX_SYMBOLICATION_FRAMES", 3):
        symbolication_input = get_flamegraph_stacktraces(flamegraph_payload)
    assert symbolication_input.frame_ids == [2]
    assert symbolication_input.stacktraces[0]["frames"][0]["platform"] == "java"


def test_merge_flamegraph_frames_expands_inlined_methods(
    flamegraph_payload: dict[str, Any],
) -> None:
    payload = flamegraph_payload
    payload["frames"] = [
        {"function": "dispatch", "module": "android.view.View", "lineno": 1},
        {
            "function": "a",
            "module": "io.sentry.samples.android.f",
            "filename": "r8-map-id-170ce832",
            "lineno": 278,
            "platform": "java",
            "data": {"custom": "preserved"},
        },
    ]
    payload["nodes"] = [
        {"frame_id": 0, "sample_count": 3, "children": [1]},
        {"frame_id": 1, "sample_count": 2},
    ]
    original = deepcopy(payload)
    output = merge_flamegraph_frames(
        payload,
        [1],
        [
            {
                "frames": [
                    {
                        "index": 0,
                        "function": "onClick",
                        "module": "io.sentry.samples.android.MainActivity",
                        "filename": "MainActivity.kt",
                        "abs_path": "MainActivity.kt",
                        "lineno": 40,
                    },
                    {
                        "index": 0,
                        "function": "sleep",
                        "module": "io.sentry.samples.android.Util",
                        "filename": "Util.kt",
                        "lineno": 12,
                    },
                ]
            }
        ],
        release_package="io.sentry.samples.android",
    )
    assert output["frames"] == [
        original["frames"][0],
        {
            "function": "onClick",
            "module": "io.sentry.samples.android.MainActivity",
            "filename": "MainActivity.kt",
            "abs_path": "MainActivity.kt",
            "lineno": 40,
            "platform": "java",
            "in_app": True,
            "data": {"custom": "preserved"},
        },
        {
            "function": "sleep",
            "module": "io.sentry.samples.android.Util",
            "filename": "Util.kt",
            "lineno": 12,
            "platform": "java",
            "in_app": True,
        },
    ]
    assert output["nodes"] == [
        {"frame_id": 0, "sample_count": 3, "children": [1]},
        {"frame_id": 1, "sample_count": 2, "children": [2]},
        {"frame_id": 2, "sample_count": 2},
    ]
    assert output["trees"] == original["trees"]
    assert output["_symbolication"] == {"status": "completed"}
    assert payload == original


def test_merge_flamegraph_frames_in_app(flamegraph_payload: dict[str, Any]) -> None:
    payload = flamegraph_payload
    frame = payload["frames"][0]
    payload["frames"] = [frame, {**frame, "in_app": False}, frame, frame]
    payload["nodes"] = [{"frame_id": index, "sample_count": 1} for index in range(4)]
    output = merge_flamegraph_frames(
        payload,
        [0, 1, 2, 3],
        [
            {"frames": [{"index": 0, "function": "onClick", "module": "io.sentry.samples.A"}]},
            {"frames": [{"index": 0, "function": "onClick", "module": "io.sentry.samples.A"}]},
            {"frames": [{"index": 0, "function": "init", "module": "com.android.Zygote"}]},
            {
                "frames": [
                    {
                        "index": 0,
                        "function": "lambda",
                        "module": "io.sentry.samples.A",
                        "method_synthesized": True,
                    }
                ]
            },
        ],
        release_package="io.sentry.samples",
    )
    assert [frame.get("in_app") for frame in output["frames"]] == [True, False, None, False]
    assert output["frames"][3]["method_synthesized"] is True


def test_merge_flamegraph_frames_keeps_unresolved_frames(
    flamegraph_payload: dict[str, Any],
) -> None:
    payload = flamegraph_payload
    frame = payload["frames"][0]
    payload["frames"] = [frame, frame]
    payload["nodes"] = [{"frame_id": 0, "sample_count": 2, "children": [1]}]
    payload["nodes"].append({"frame_id": 1, "sample_count": 1})
    original = deepcopy(payload)
    output = merge_flamegraph_frames(
        payload,
        [0, 1],
        [{"frames": []}, {"frames": [{"index": 0, "function": "b", "module": "c"}]}],
    )
    assert output["frames"][0] == original["frames"][0]
    assert output["frames"][1] == {"function": "b", "module": "c", "lineno": 278}
    assert output["nodes"] == original["nodes"]
