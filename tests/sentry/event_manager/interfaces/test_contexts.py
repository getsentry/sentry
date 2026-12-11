from typing import Any

import jsonschema
import pytest

from sentry.event_manager import EventManager
from sentry.interfaces.contexts import Contexts, GpuContextType, contexts_response_schema
from sentry.services import eventstore
from sentry.testutils.pytest.fixtures import InstaSnapshotter
from tests.sentry.event_manager.interfaces import CustomSnapshotter as CustomSnapshotterBase

SnapshotInput = dict[str, Any]
CustomSnapshotter = CustomSnapshotterBase[SnapshotInput]


@pytest.fixture
def make_ctx_snapshot(insta_snapshot: InstaSnapshotter) -> CustomSnapshotter:
    def inner(data: SnapshotInput) -> None:
        mgr = EventManager(data={"contexts": data, "event_id": "d718bb6c40be4ac9a0c55c4df1640130"})
        mgr.normalize()
        evt = eventstore.backend.create_event(project_id=1, data=mgr.get_data())
        interface = evt.interfaces.get("contexts")
        assert interface is not None

        insta_snapshot(
            {
                "errors": evt.data.get("errors"),
                "to_json": interface.to_json(),
                "tags": sorted(interface.iter_tags()),
            }
        )

    return inner


def test_os(make_ctx_snapshot: CustomSnapshotter) -> None:
    make_ctx_snapshot(
        {"os": {"os": "Windows 95", "name": "Windows", "version": "95", "rooted": True}}
    )


def test_null_values(make_ctx_snapshot: CustomSnapshotter) -> None:
    make_ctx_snapshot({"os": None})


def test_null_values2(make_ctx_snapshot: CustomSnapshotter) -> None:
    make_ctx_snapshot({"os": {}})


def test_null_values3(make_ctx_snapshot: CustomSnapshotter) -> None:
    make_ctx_snapshot({"os": {"name": None}})


def test_os_normalization(make_ctx_snapshot: CustomSnapshotter) -> None:
    make_ctx_snapshot({"os": {"raw_description": "Microsoft Windows 6.1.7601 S"}})


def test_runtime(make_ctx_snapshot: CustomSnapshotter) -> None:
    make_ctx_snapshot(
        {"runtime": {"runtime": "Java 1.2.3", "name": "Java", "version": "1.2.3", "build": "BLAH"}}
    )


def test_runtime_normalization(make_ctx_snapshot: CustomSnapshotter) -> None:
    make_ctx_snapshot(
        {"runtime": {"raw_description": ".NET Framework 4.0.30319.42000", "build": "461808"}}
    )


def test_browser(make_ctx_snapshot: CustomSnapshotter) -> None:
    make_ctx_snapshot(
        {"browser": {"browser": "Chrome 132.0.6834.0", "name": "Chrome", "version": "132.0.6834.0"}}
    )


def test_device(make_ctx_snapshot: CustomSnapshotter) -> None:
    make_ctx_snapshot(
        {
            "device": {
                "name": "My iPad",
                "model": "iPad",
                "model_id": "1234AB",
                "version": "1.2.3",
                "arch": "arm64",
                "device_type": "Handheld",
            }
        }
    )


def test_device_with_alias(make_ctx_snapshot: CustomSnapshotter) -> None:
    make_ctx_snapshot(
        {
            "my_device": {
                "type": "device",
                "title": "My Title",
                "name": "My iPad",
                "model": "iPad",
                "model_id": "1234AB",
                "version": "1.2.3",
                "arch": "arm64",
            }
        }
    )


def test_default(make_ctx_snapshot: CustomSnapshotter) -> None:
    make_ctx_snapshot(
        {"whatever": {"foo": "bar", "blub": "blah", "biz": [1, 2, 3], "baz": {"foo": "bar"}}}
    )


def test_app(make_ctx_snapshot: CustomSnapshotter) -> None:
    make_ctx_snapshot({"app": {"app_id": "1234", "device_app_hash": "5678"}})


def test_gpu(make_ctx_snapshot: CustomSnapshotter) -> None:
    make_ctx_snapshot(
        {"gpu": {"name": "AMD Radeon Pro 560", "vendor_name": "Apple", "version": "Metal"}}
    )


def test_gpu_compute_capability_tag() -> None:
    gpu = {"name": "NVIDIA H100", "uuid": "GPU-f029aded", "compute_capability": "9.0"}
    assert sorted(GpuContextType("gpu", gpu).iter_tags()) == [
        ("gpu.compute_capability", "9.0"),
        ("gpu.name", "NVIDIA H100"),
    ]


def test_large_numbers() -> None:
    data = {
        "large_numbers": {
            "decimal_number": 123456.789,
            "number": 123456789,
            "negative_number": -123456789,
            "big_decimal_number": 123456789.123456789,
            "big_number": 123456789123456789,
            "big_negative_number": -123456789123456789,
        }
    }
    numeric_keys = {"decimal_number", "number", "negative_number"}
    string_keys = {"big_decimal_number", "big_number", "big_negative_number"}

    mgr = EventManager(data={"contexts": data})
    mgr.normalize()
    evt = eventstore.backend.create_event(project_id=1, data=mgr.get_data())
    interface = evt.interfaces.get("contexts")
    assert interface is not None
    ctx_data = interface.to_json()["large_numbers"]
    for key in numeric_keys:
        assert isinstance(ctx_data[key], (int, float))
    for key in string_keys:
        assert isinstance(ctx_data[key], str)


def test_large_nested_numbers() -> None:
    data = {
        "large_numbers": {
            "dictionary": {"key_1": 608548899684111178, "key_2": -123456789123456789},
            "nested_dictionary": {
                "key_1": {"key_2": -123456789123456789, "key_3": 1},
                "key_4": 123456789.1234567,
            },
            "tuple": tuple((608548899684111178, 123456.789)),
            "nested_tuple": ((608548899684111178, "value"), (1, -123456789123456789)),
            "list": [1, 608548899684111178],
            "nested_list": [[1, 608548899684111178], -123456789123456789],
            "mixed_nesting": [
                (1, 608548899684111178),
                -123456789123456789,
                "something",
                {"key_1": 123456789.1234567, "key_2": [-123456789123456789, "value"]},
            ],
        }
    }

    mgr = EventManager(data={"contexts": data})
    mgr.normalize()
    evt = eventstore.backend.create_event(project_id=1, data=mgr.get_data())
    interface = evt.interfaces.get("contexts")
    assert interface is not None
    ctx_data = interface.to_json()["large_numbers"]

    expected_data = {
        "dictionary": {"key_1": "608548899684111178", "key_2": "-123456789123456789"},
        "nested_dictionary": {
            "key_1": {"key_2": "-123456789123456789", "key_3": 1},
            "key_4": "123456789.1234567",
        },
        "tuple": ["608548899684111178", 123456.789],
        "nested_tuple": [["608548899684111178", "value"], [1, "-123456789123456789"]],
        "list": [1, "608548899684111178"],
        "nested_list": [[1, "608548899684111178"], "-123456789123456789"],
        "mixed_nesting": [
            [1, "608548899684111178"],
            "-123456789123456789",
            "something",
            {"key_1": "123456789.1234567", "key_2": ["-123456789123456789", "value"]},
        ],
        "type": "default",
    }
    assert ctx_data == expected_data


def test_unity(make_ctx_snapshot: CustomSnapshotter) -> None:
    make_ctx_snapshot(
        {
            "unity": {
                "active_scene_name": "MainScene",
                "editor_version": "2022.3.1f1",
                "install_mode": "Store",
                "is_main_thread": True,
                "rendering_threading_mode": "MultiThreaded",
                "target_frame_rate": "60",
            }
        }
    )


def test_reserved_context_alias_self() -> None:
    """Test that 'self' can be used as a context alias without causing TypeError."""
    # Data with 'self' as a context alias (not as a key within context data)
    data = {
        "self": {
            "type": "default",
            "some_key": "some_value",
        },
        "valid_context": {
            "type": "default",
            "valid_key": "valid_value",
        },
    }

    # Should not raise TypeError: Interface.__init__() got multiple values for argument 'self'
    result = Contexts.to_python(data)

    # Verify result exists
    assert result is not None

    # Verify 'self' context is now preserved (was previously filtered out)
    json_data = result.to_json()
    assert "self" in json_data
    assert json_data["self"]["some_key"] == "some_value"

    # Verify valid_context was preserved
    assert "valid_context" in json_data
    assert json_data["valid_context"]["valid_key"] == "valid_value"


def _validate_contexts(contexts: dict[str, Any]) -> None:
    schema = contexts_response_schema()["additionalProperties"]
    for context in contexts.values():
        jsonschema.validate(context, schema)


def test_response_schema_matches_serialized_contexts() -> None:
    mgr = EventManager(
        data={
            "contexts": {
                "os": {"name": "Windows", "version": "95", "rooted": True},
                "device": {"model": "iPhone", "memory_size": 1234567890123456, "charging": True},
                "gpu": {"id": 4318, "name": "GeForce"},
                "trace": {"trace_id": "a" * 32, "span_id": "b" * 16, "op": "http.server"},
                "otel": {"attributes": {"http.status": 200, "tags": ["a", "b"]}},
                "unity": {"type": "unity", "install_mode": "Store"},
                "custom": {"type": "custom", "count": 3, "nested": {"x": [1, "y"]}},
            },
            "event_id": "d718bb6c40be4ac9a0c55c4df1640130",
        }
    )
    mgr.normalize()
    evt = eventstore.backend.create_event(project_id=1, data=mgr.get_data())
    interface = evt.interfaces.get("contexts")
    assert interface is not None
    contexts = interface.to_json()
    assert contexts["device"]["memory_size"] == "1234567890123456"
    assert contexts["custom"]["type"] == "default"
    _validate_contexts(contexts)


@pytest.mark.parametrize(
    "drifted",
    [
        {"type": "os", "rooted": "yes"},
        {"type": "gpu", "id": 1.5},
        {"type": "otel", "attributes": {"nested": {"x": 1}}},
        {"type": "custom"},
        {"name": "Windows"},
    ],
)
def test_response_schema_rejects_drift(drifted: dict[str, Any]) -> None:
    with pytest.raises(jsonschema.ValidationError):
        _validate_contexts({"drifted": drifted})
