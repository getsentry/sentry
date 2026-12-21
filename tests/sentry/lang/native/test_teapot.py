"""
Unit tests for the teapot client + GPU event enrichment.
"""

from __future__ import annotations

import contextlib
import hashlib
import hmac
import logging
from collections.abc import Iterator
from typing import Any
from unittest import mock

import meteorjson as orjson
import pytest
import requests

from sentry.lang.native.gpu import apply_gpu_crash_symbolication
from sentry.lang.native.teapot import (
    TeapotClient,
    TeapotRequestError,
    TeapotUnavailable,
    _uid_from_nvdbg_filename,
    submit_to_teapot,
)


class _FakeProject:
    def __init__(self, id: int = 42, organization_id: int = 7) -> None:
        self.id = id
        self.organization_id = organization_id


class _FakeAttachment:
    def __init__(
        self,
        data: bytes = b"",
        attachment_type: str = "event.nv_gpudmp",
        name: str = "dump.nv-gpudmp",
        stored_id: str | None = "obj-id",
    ) -> None:
        self.type = attachment_type
        self.name = name
        self.stored_id = stored_id


class _FakeResponse:
    def __init__(self, status_code: int, body: Any = None, raise_on_json: bool = False) -> None:
        self.status_code = status_code
        self._body = body if body is not None else {}
        self.text = "" if isinstance(body, dict) or body is None else str(body)
        self._raise_on_json = raise_on_json

    def json(self) -> Any:
        if self._raise_on_json:
            raise ValueError("not JSON")
        return self._body


def _completed_response(**overrides: Any) -> dict[str, Any]:
    """Minimal `status=completed` teapot response with the new top-level fields.

    Tests that care about a specific field can override individual keys.
    """

    base: dict[str, Any] = {
        "status": "completed",
        "handler": "aftermath",
        "sdk_version": "2025.5.0",
        "decode_time_ms": 241,
        "fault_category": "shader_hang",
        "title": "GPU hang in vertex_02",
        "fingerprint": ["gpu", "shader_hang", "abc123"],
        "markers": [],
        "fault": {"type": "Timeout"},
        "gpu_state": {"device_name": "RTX 4090"},
        "shader_context": {
            "active_shaders": [{"shader_hash": "abc123", "shader_type": "Vertex"}],
        },
        "frames": [{"function": "Vertex", "module": "shader_abc123"}],
        "missing_difs": [],
    }
    base.update(overrides)
    return base


@contextlib.contextmanager
def _configured_teapot(url: str = "http://teapot.test") -> Iterator[None]:
    """Context manager: sets SENTRY_TEAPOT_URL so the client resolves an endpoint."""

    from django.conf import settings

    with mock.patch.object(settings, "SENTRY_TEAPOT_URL", url, create=True):
        yield


@pytest.fixture(autouse=True)
def _skip_retry_backoff() -> Iterator[None]:
    """Skip the retry policy's inter-retry backoff sleep so retry tests stay instant."""
    with mock.patch("sentry.utils.retries.time.sleep"):
        yield


@pytest.fixture(autouse=True)
def mock_objectstore() -> Iterator[mock.Mock]:
    # teapot presigns each attachment via objectstore.get_internal_download_url.
    get_url = mock.Mock(side_effect=lambda _session, key: f"http://objectstore/{key}?sig=abc")
    with (
        mock.patch("sentry.lang.native.teapot.get_session", return_value=mock.Mock()),
        mock.patch("sentry.lang.native.teapot.get_internal_download_url", get_url),
    ):
        yield get_url


def _relay_gpu_event() -> dict[str, Any]:
    return {
        "event_id": "g" * 32,
        "platform": "native",
        "contexts": {"trace": {"trace_id": "a" * 32, "span_id": "b" * 16}},
        "release": "game@1.2.3",
        "environment": "prod",
        "tags": [["cpu_event_id", "cpu-1"]],
    }


def test_apply_gpu_crash_symbolication_shape() -> None:
    data = _relay_gpu_event()
    response = _completed_response(
        fault={"type": "PageFault", "virtual_address": "0xdeadbeef", "description": "write"},
        gpu_state={"device_name": "RTX 4090", "driver_version": "555.1", "api": "D3D12"},
        shader_context={"active_shaders": [{"shader_hash": "abc123", "shader_type": "Vertex"}]},
        frames=[{"function": "Vertex", "module": "shader_abc123"}],
    )

    out = apply_gpu_crash_symbolication(data, response)

    assert out is data  # mutated in place
    # teapot's fingerprint drives grouping.
    assert data["fingerprint"] == ["gpu", "shader_hang", "abc123"]
    # Relay-owned fields are preserved, not overwritten.
    assert data["contexts"]["trace"]["trace_id"] == "a" * 32
    # tags are the pipeline's list-of-pairs form; the Relay-set tag survives.
    tags = dict(data["tags"])
    assert tags["cpu_event_id"] == "cpu-1"
    assert data["release"] == "game@1.2.3"
    # teapot's decode is applied.
    assert data["level"] == "fatal"
    # Typed as an error so the title comes from the exception, not "<unlabeled event>".
    assert data["type"] == "error"
    exc = data["exception"]["values"][0]
    assert exc["type"] == "GPU hang in vertex_02"
    assert exc["mechanism"] == {"type": "gpu_crash", "handled": False}
    assert exc["stacktrace"]["frames"][0]["function"] == "Vertex"
    assert data["contexts"]["gpu_crash"]["fault_category"] == "shader_hang"
    assert tags["gpu.fault_category"] == "shader_hang"
    assert tags["gpu.shader_hash"] == "abc123"
    # Standard gpu context uses the schema's `api_type` field, not `api`.
    assert data["contexts"]["gpu"] == {
        "name": "RTX 4090",
        "driver_version": "555.1",
        "api_type": "D3D12",
    }


def test_apply_fingerprint_fallback() -> None:
    """A response without a fingerprint still groups deterministically."""
    data = _relay_gpu_event()
    apply_gpu_crash_symbolication(
        data, _completed_response(fingerprint=[], fault_category="page_fault")
    )
    assert data["fingerprint"] == ["gpu", "page_fault"]


def test_apply_handles_missing_optional_fields() -> None:
    """A minimal completed response (no gpu_state/frames/shader_context) still
    yields a valid event with sensible defaults."""
    data = _relay_gpu_event()
    out = apply_gpu_crash_symbolication(
        data, {"status": "completed", "fault_category": "page_fault"}
    )

    assert out is data
    assert data["type"] == "error"
    assert data["fingerprint"] == ["gpu", "page_fault"]
    exc = data["exception"]["values"][0]
    assert exc["type"] == "GPU crash (page_fault)"  # no title -> synthesized
    assert exc["stacktrace"]["frames"] == []
    assert data["contexts"]["gpu_crash"]["missing_dif_count"] == 0
    assert "gpu.shader_hash" not in dict(data["tags"])


def test_apply_skips_failed_status() -> None:
    data = _relay_gpu_event()
    out = apply_gpu_crash_symbolication(data, {"status": "failed"})

    assert out is None
    assert "exception" not in data
    assert "fingerprint" not in data


def test_apply_fills_os_from_gpu_state_as_raw_description() -> None:
    """With no SDK os scope, teapot's combined os string fills `raw_description`
    (not `name`, which drives OS filtering)."""
    data = _relay_gpu_event()  # no os context
    apply_gpu_crash_symbolication(
        data, _completed_response(gpu_state={"os_version": "Windows 10 (19H1)"})
    )
    assert data["contexts"]["os"] == {"raw_description": "Windows 10 (19H1)", "type": "os"}


def test_apply_merges_gpu_context_preserving_sdk_fields() -> None:
    """teapot overlays its crash-dump fields onto an SDK-provided gpu context
    without wiping SDK-only fields (memory_size, vendor_id)."""
    data = _relay_gpu_event()
    data["contexts"] = {"gpu": {"memory_size": 8192, "vendor_id": "0x10de", "name": "old"}}
    apply_gpu_crash_symbolication(
        data,
        _completed_response(gpu_state={"device_name": "RTX 4090", "api": "Vulkan"}),
    )
    gpu = data["contexts"]["gpu"]
    assert gpu["memory_size"] == 8192  # SDK-only field survives
    assert gpu["vendor_id"] == "0x10de"  # SDK-only field survives
    assert gpu["name"] == "RTX 4090"  # teapot's crash-dump value wins
    assert gpu["api_type"] == "Vulkan"


def test_apply_appends_markers_to_existing_breadcrumbs() -> None:
    """teapot markers append to (not replace) breadcrumbs already on the split event."""
    data = _relay_gpu_event()
    data["breadcrumbs"] = {"values": [{"category": "app.start", "message": "boot"}]}
    apply_gpu_crash_symbolication(
        data,
        _completed_response(markers=[{"kind": "draw", "label": "DrawIndexed", "data": {"n": 3}}]),
    )
    values = data["breadcrumbs"]["values"]
    assert values[0]["message"] == "boot"  # SDK breadcrumb preserved, still first
    assert values[-1]["category"] == "gpu.draw"  # GPU marker appended last


def test_apply_marker_without_data_omits_none_from_message() -> None:
    """A label-only marker (no data) renders just the label, not 'label: None'."""
    data = _relay_gpu_event()
    apply_gpu_crash_symbolication(
        data, _completed_response(markers=[{"kind": "barrier", "label": "PipelineBarrier"}])
    )
    bc = data["breadcrumbs"]["values"][0]
    assert bc["message"] == "PipelineBarrier"
    assert bc["data"] is None


_UE_XML = (
    '<?xml version="1.0"?><FGenericCrashContext><RuntimeProperties>'
    "<CrashType>GPUCrash</CrashType><EngineVersion>5.5.4</EngineVersion>"
    "<BuildConfiguration>Shipping</BuildConfiguration><GameName>UE-Example</GameName>"
    "<Misc.PrimaryGPUBrand>NVIDIA GeForce RTX 4090</Misc.PrimaryGPUBrand>"
    "<IsEnsure>false</IsEnsure><MemoryStats.TotalPhysicalGB>64</MemoryStats.TotalPhysicalGB>"
    "<MachineId>SECRET</MachineId><UserName>alice</UserName>"
    "<CommandLine>D:\\proj\\game.uproject</CommandLine>"
    "</RuntimeProperties></FGenericCrashContext>"
)


def test_apply_enriches_from_raw_sections_and_unreal() -> None:
    data = _relay_gpu_event()
    apply_gpu_crash_symbolication(
        data,
        _completed_response(
            title="GPU page_fault: read",
            fault_category="page_fault",
            fault={
                "type": "PageFault",
                "virtual_address": "0x2144",
                "access_type": "read",
                "engine": "Graphics",
                "client": "GraphicsProcessingCluster",
            },
            gpu_state={
                "device_name": "AD102-A",
                "driver_version": "617.14",
                "api": "D3D12",
                "gpus": [{"adapter_name": "AD102-A", "generation_name": "Ada"}],
            },
            markers=[
                {
                    "kind": "aftermath",
                    "label": "CommandQueue",
                    "data": {
                        "Event": {
                            "Library": {
                                "Data": {
                                    "Data chunk": [
                                        68,
                                        114,
                                        97,
                                        119,
                                        32,
                                        84,
                                        114,
                                        105,
                                        97,
                                        110,
                                        103,
                                        108,
                                        101,
                                        0,
                                    ]
                                }
                            },
                            "Pipe": "Bottom",
                            "Status": "Executing",
                        }
                    },
                },
                {"kind": "user_defined", "label": "UserDefined+0", "data": _UE_XML},
            ],
            shader_context={
                "active_shaders": [{"shader_hash": "abc", "shader_type": "Compute"}],
                "raw": [
                    {"Device info": {"Device state": "Error_DMA_PageFault"}},
                    {"Active Warps": [{"GPU PC Address": "compute_01 @ 0x1ab0", "Warp count": 2}]},
                    {
                        "Faulted Warps": [
                            {
                                "Fault Name": "MMU Fault Error",
                                "Fault Description": "A shader instruction caused an MMU fault.",
                                "Shader GPU PC Address": "compute_01 @ 0x18c0",
                                "Shader mapping": None,
                            }
                        ]
                    },
                    {"Shader infos": {"Info": {"Shader size": 4864}}},
                    {"UserDefined+0": _UE_XML},
                ],
            },
        ),
    )

    gc = data["contexts"]["gpu_crash"]
    assert gc["fault_name"] == "MMU Fault Error"
    assert gc["fault_detail"].startswith("A shader instruction")
    assert gc["device_state"] == "Error_DMA_PageFault"
    assert gc["active_warps"] == 2
    assert gc["shader_size"] == 4864
    assert gc["faulted_warps"][0]["pc"] == "compute_01 @ 0x18c0"

    unreal = data["contexts"]["unreal"]
    assert unreal["crash_type"] == "GPUCrash"
    assert unreal["game"] == "UE-Example"
    assert unreal["is_ensure"] is False and unreal["total_ram_gb"] == 64
    assert "SECRET" not in str(unreal)
    assert "user_name" not in unreal and "command_line" not in unreal

    gpu = data["contexts"]["gpu"]
    assert gpu["generation"] == "Ada"
    assert gpu["brand"] == "NVIDIA GeForce RTX 4090"

    tags = dict(data["tags"])
    assert tags["gpu.generation"] == "Ada"
    assert tags["gpu.brand"] == "NVIDIA GeForce RTX 4090"
    assert tags["unreal.game"] == "UE-Example"
    assert tags["unreal.crash_type"] == "GPUCrash"

    value = data["exception"]["values"][0]["value"]
    assert "read @ 0x2144" in value and "during Draw Triangle" in value

    crumbs = data["breadcrumbs"]["values"]
    marker = next(c for c in crumbs if c["category"] == "gpu.marker")
    assert marker["message"] == "Draw Triangle"
    assert marker["data"] == {"Pipe": "Bottom", "Status": "Executing"}
    assert not any("FGenericCrashContext" in str(c.get("message")) for c in crumbs)


def test_apply_marker_with_non_dict_event_still_decodes() -> None:
    data = _relay_gpu_event()
    out = apply_gpu_crash_symbolication(
        data,
        _completed_response(
            markers=[
                {
                    "kind": "aftermath",
                    "label": "CommandQueue",
                    "data": {
                        "Event": ["unexpected"],
                        "Library": {"Data": {"Data chunk": [68, 114, 97, 119, 0]}},
                    },
                }
            ],
        ),
    )
    assert out is data
    marker = data["breadcrumbs"]["values"][0]
    assert marker["message"] == "Draw"
    assert marker["data"] is None


def _aftermath_marker(text: str, status: str | None) -> dict[str, Any]:
    event: dict[str, Any] = {"Library": {"Data": {"Data chunk": [*text.encode(), 0]}}}
    if status is not None:
        event["Status"] = status
    return {"kind": "aftermath", "label": "CommandQueue", "data": {"Event": event}}


def test_apply_last_gpu_operation_prefers_executing_marker() -> None:
    data = _relay_gpu_event()
    apply_gpu_crash_symbolication(
        data,
        _completed_response(
            markers=[
                _aftermath_marker("Setup", "Finished"),
                _aftermath_marker("Untagged", None),
                _aftermath_marker("Draw Triangle", "Executing"),
                _aftermath_marker("Present", "Not Started"),
            ]
        ),
    )
    assert data["contexts"]["gpu_crash"]["last_gpu_operation"] == "Draw Triangle"
    assert "during Draw Triangle" in data["exception"]["values"][0]["value"]


def test_apply_last_gpu_operation_picks_innermost_executing_marker() -> None:
    data = _relay_gpu_event()
    apply_gpu_crash_symbolication(
        data,
        _completed_response(
            markers=[
                _aftermath_marker("Frame 2841", "Executing"),
                _aftermath_marker("BasePass", "Executing"),
                _aftermath_marker("DrawIndexed Rock_LOD0", "Executing"),
                _aftermath_marker("Present", "Not Started"),
            ]
        ),
    )
    assert data["contexts"]["gpu_crash"]["last_gpu_operation"] == "DrawIndexed Rock_LOD0"
    assert "during DrawIndexed Rock_LOD0" in data["exception"]["values"][0]["value"]


def test_apply_last_gpu_operation_ignores_finished_and_pending_markers() -> None:
    data = _relay_gpu_event()
    apply_gpu_crash_symbolication(
        data,
        _completed_response(
            markers=[
                _aftermath_marker("Setup", "Finished"),
                _aftermath_marker("Present", "Not Started"),
            ]
        ),
    )
    assert "last_gpu_operation" not in data["contexts"]["gpu_crash"]
    assert "during" not in data["exception"]["values"][0]["value"]


def test_apply_unreal_numeric_fields_accept_fractions() -> None:
    xml = (
        "<FGenericCrashContext><RuntimeProperties>"
        "<SecondsSinceStart>39.5</SecondsSinceStart>"
        "<MemoryStats.TotalPhysicalGB>64</MemoryStats.TotalPhysicalGB>"
        "</RuntimeProperties></FGenericCrashContext>"
    )
    data = _relay_gpu_event()
    apply_gpu_crash_symbolication(
        data,
        _completed_response(shader_context={"active_shaders": [], "raw": [{"UserDefined+0": xml}]}),
    )
    unreal = data["contexts"]["unreal"]
    assert unreal["seconds_since_start"] == 39.5
    assert unreal["total_ram_gb"] == 64


def test_apply_marker_callstack_is_flattened() -> None:
    data = _relay_gpu_event()
    apply_gpu_crash_symbolication(
        data,
        _completed_response(
            markers=[
                {
                    "kind": "aftermath",
                    "label": "CommandQueue",
                    "data": {
                        "Event": {
                            "Callstack": {
                                "Stack": [
                                    {"Entry": {"Module name": "nvwgf2umx.dll", "Pointer": 0x1234}},
                                    {"Entry": {"Module name": "game.exe", "Pointer": 0x5678}},
                                ]
                            }
                        }
                    },
                }
            ],
        ),
    )
    stack = next(
        c for c in data["breadcrumbs"]["values"] if c["category"] == "gpu.marker.callstack"
    )
    assert stack["data"]["frames"] == ["nvwgf2umx.dll @ 0x1234", "game.exe @ 0x5678"]


# ---------------------------------------------------------------------------
# TeapotClient — request wire format
# ---------------------------------------------------------------------------


def test_client_sends_presigned_urls(mock_objectstore: mock.Mock) -> None:
    project = _FakeProject()
    dump = _FakeAttachment(stored_id="dump-obj-id")
    nvdbg = _FakeAttachment(
        attachment_type="event.nv_shader_debug",
        name="cafebabecafebabecafebabecafebabe.nvdbg",
        stored_id="nvdbg-obj-id",
    )

    with (
        _configured_teapot(),
        mock.patch("sentry.lang.native.teapot.requests.post") as mock_post,
    ):
        mock_post.return_value = _FakeResponse(200, _completed_response())
        TeapotClient(project, "abc").symbolicate(dump, [nvdbg])

    args, kwargs = mock_post.call_args
    assert args[0] == "http://teapot.test/symbolicate"
    assert kwargs.get("files") is None  # JSON, not multipart
    assert kwargs["headers"]["Content-Type"] == "application/json"
    assert kwargs["headers"]["Idempotency-Key"] == "abc"

    body = orjson.loads(kwargs["data"])
    assert body["event_id"] == "abc"
    assert body["project_id"] == "42"
    assert body["dump"] == {"storage_url": "http://objectstore/dump-obj-id?sig=abc"}
    assert "storage_token" not in body["dump"]
    shader = body["shader_debug_info"][0]
    assert shader["uid"] == "cafebabecafebabecafebabecafebabe"  # recovered from filename
    assert shader["storage_url"] == "http://objectstore/nvdbg-obj-id?sig=abc"

    # Both attachments (dump + shader) are presigned via the shared internal
    # objectstore helper, keyed by their stored_id.
    assert mock_objectstore.call_count == 2
    assert {call.args[1] for call in mock_objectstore.call_args_list} == {
        "dump-obj-id",
        "nvdbg-obj-id",
    }


def test_client_sends_sources_only_when_given(mock_objectstore: mock.Mock) -> None:
    source = {"type": "sentry", "id": "sentry:project", "url": "http://s/dsyms/", "token": "t"}
    with (
        _configured_teapot(),
        mock.patch("sentry.lang.native.teapot.requests.post") as mock_post,
    ):
        mock_post.return_value = _FakeResponse(200, _completed_response())
        TeapotClient(_FakeProject(), "abc").symbolicate(_FakeAttachment(stored_id="dump"))
        TeapotClient(_FakeProject(), "abc").symbolicate(
            _FakeAttachment(stored_id="dump"), sources=[source]
        )

    without, with_sources = (orjson.loads(c.kwargs["data"]) for c in mock_post.call_args_list)
    assert "sources" not in without
    assert with_sources["sources"] == [source]


@pytest.mark.parametrize(("timeout", "max_decode_ms"), [(15, 13000), (2, 1000)])
def test_client_gives_teapot_a_budget_below_its_timeout(
    mock_objectstore: mock.Mock, timeout: int, max_decode_ms: int
) -> None:
    with (
        _configured_teapot(),
        mock.patch("sentry.lang.native.teapot._timeout", return_value=timeout),
        mock.patch("sentry.lang.native.teapot.requests.post") as mock_post,
    ):
        mock_post.return_value = _FakeResponse(200, _completed_response())
        TeapotClient(_FakeProject(), "abc").symbolicate(_FakeAttachment(stored_id="dump"))

    kwargs = mock_post.call_args.kwargs
    assert kwargs["timeout"] == timeout
    assert orjson.loads(kwargs["data"])["options"] == {"max_decode_ms": max_decode_ms}


def test_client_redacts_source_tokens_from_errors(
    mock_objectstore: mock.Mock, caplog: pytest.LogCaptureFixture
) -> None:
    token = "system-token-0123456789abcdef0123456789abcdef"
    source = {"type": "sentry", "id": "sentry:project", "url": "http://s/dsyms/", "token": token}
    echoed = f'{{"status": "failed", "error": {{"message": "bad JSON body; last read: {token}"}}}}'
    with (
        _configured_teapot(),
        mock.patch("sentry.lang.native.teapot.requests.post") as mock_post,
        caplog.at_level(logging.WARNING, logger="sentry.lang.native.teapot"),
    ):
        mock_post.return_value = _FakeResponse(400, echoed)
        with pytest.raises(TeapotRequestError) as exc:
            TeapotClient(_FakeProject(), "abc").symbolicate(
                _FakeAttachment(stored_id="dump"), sources=[source]
            )

    assert token not in str(exc.value)
    assert "<redacted>" in str(exc.value)
    (record,) = [r for r in caplog.records if r.getMessage() == "teapot.request_failed"]
    assert token not in str(record.__dict__)


def test_client_signs_request_when_secret_set(mock_objectstore: mock.Mock) -> None:
    from django.conf import settings

    with (
        _configured_teapot(),
        mock.patch.object(settings, "SENTRY_TEAPOT_SHARED_SECRET", "s3cr3t", create=True),
        mock.patch("sentry.lang.native.teapot.requests.post") as mock_post,
    ):
        mock_post.return_value = _FakeResponse(200, _completed_response())
        TeapotClient(_FakeProject(), "abc").symbolicate(_FakeAttachment())

    kwargs = mock_post.call_args.kwargs
    # Signature is the HMAC-SHA256 of the exact body bytes sent.
    expected = hmac.new(b"s3cr3t", kwargs["data"], hashlib.sha256).hexdigest()
    assert kwargs["headers"]["Authorization"] == f"Rpcsignature rpc0:{expected}"


def test_client_unsigned_when_secret_unset(mock_objectstore: mock.Mock) -> None:
    from django.conf import settings

    with (
        _configured_teapot(),
        mock.patch.object(settings, "SENTRY_TEAPOT_SHARED_SECRET", "", create=True),
        mock.patch("sentry.lang.native.teapot.requests.post") as mock_post,
    ):
        mock_post.return_value = _FakeResponse(200, _completed_response())
        TeapotClient(_FakeProject(), "abc").symbolicate(_FakeAttachment())

    assert "Authorization" not in mock_post.call_args.kwargs["headers"]


@pytest.mark.parametrize(
    "filename,expected",
    [
        # Production SDKs ship the full 32-hex uid.
        ("59339c1ea893474000000210749de540.nvdbg", "59339c1ea893474000000210749de540"),
        # The NVIDIA D3D12HelloNsightAftermath sample splits id[0]/id[1] with a dash.
        ("shader-59339c1ea8934740-00000210749de540.nvdbg", "59339c1ea893474000000210749de540"),
        # Uppercase normalizes to the decoder's lowercase key.
        ("ABCDEF0123456789ABCDEF0123456789.nvdbg", "abcdef0123456789abcdef0123456789"),
        # No parseable uid (caller falls back to the raw filename).
        ("garbage.txt", None),
    ],
)
def test_uid_from_nvdbg_filename(filename: str, expected: str | None) -> None:
    assert _uid_from_nvdbg_filename(filename) == expected


@pytest.mark.parametrize(
    "first_attempt",
    [_FakeResponse(503), requests.ConnectionError("boom")],
    ids=["retryable_5xx", "network_error"],
)
def test_client_retries_then_succeeds(first_attempt: Any) -> None:
    with (
        _configured_teapot(),
        mock.patch("sentry.lang.native.teapot.requests.post") as mock_post,
    ):
        mock_post.side_effect = [first_attempt, _FakeResponse(200, _completed_response())]
        result = TeapotClient(_FakeProject(), "abc").symbolicate(_FakeAttachment())

    assert result["status"] == "completed"
    assert mock_post.call_count == 2


def test_client_exhausts_retries() -> None:
    project = _FakeProject()
    dump = _FakeAttachment(b"dump")

    with (
        _configured_teapot(),
        mock.patch("sentry.lang.native.teapot.requests.post") as mock_post,
    ):
        mock_post.return_value = _FakeResponse(503)

        with pytest.raises(TeapotUnavailable):
            TeapotClient(project, "abc").symbolicate(dump)

    assert mock_post.call_count == 2


def test_client_400_is_not_retried() -> None:
    project = _FakeProject()
    dump = _FakeAttachment(b"dump")

    with (
        _configured_teapot(),
        mock.patch("sentry.lang.native.teapot.requests.post") as mock_post,
    ):
        mock_post.return_value = _FakeResponse(400, "bad request")

        # A 4xx is a client error, not an outage.
        with pytest.raises(TeapotRequestError):
            TeapotClient(project, "abc").symbolicate(dump)

    assert mock_post.call_count == 1


def test_client_non_json_body() -> None:
    project = _FakeProject()
    dump = _FakeAttachment(b"dump")

    with (
        _configured_teapot(),
        mock.patch("sentry.lang.native.teapot.requests.post") as mock_post,
    ):
        mock_post.return_value = _FakeResponse(200, "not-json", raise_on_json=True)

        with pytest.raises(TeapotUnavailable):
            TeapotClient(project, "abc").symbolicate(dump)


def test_client_missing_url_raises() -> None:
    from django.conf import settings

    with mock.patch.object(settings, "SENTRY_TEAPOT_URL", None, create=True):
        with pytest.raises(TeapotRequestError):
            TeapotClient(_FakeProject(), "abc")


def test_client_skips_when_attachment_not_stored() -> None:
    project = _FakeProject()
    dump = _FakeAttachment(stored_id=None)

    with (
        _configured_teapot(),
        mock.patch("sentry.lang.native.teapot.requests.post") as mock_post,
    ):
        with pytest.raises(TeapotRequestError):
            TeapotClient(project, "abc").symbolicate(dump)
        # A missing attachment is a data error, so submit_to_teapot skips (None),
        # never contacting teapot.
        assert submit_to_teapot(project, "abc", dump, []) is None

    assert mock_post.call_count == 0


def test_submit_to_teapot_returns_none_on_request_error() -> None:
    # A request/data error (here: URL not configured) is not an outage: skip
    # (None) so the caller doesn't trip the breaker.
    from django.conf import settings

    with mock.patch.object(settings, "SENTRY_TEAPOT_URL", None, create=True):
        assert submit_to_teapot(_FakeProject(), "abc", _FakeAttachment(b"dump"), []) is None


def test_submit_to_teapot_raises_on_outage() -> None:
    # A genuine outage (exhausted 5xx) propagates so the caller trips the breaker.
    with (
        _configured_teapot(),
        mock.patch("sentry.lang.native.teapot.requests.post", return_value=_FakeResponse(503)),
    ):
        with pytest.raises(TeapotUnavailable):
            submit_to_teapot(_FakeProject(), "abc", _FakeAttachment(b"dump"), [])


def test_submit_to_teapot_swallows_unexpected() -> None:
    project = _FakeProject()
    dump = _FakeAttachment(b"dump")
    with (
        _configured_teapot(),
        mock.patch("sentry.lang.native.teapot.TeapotClient") as mock_client,
        mock.patch("sentry.lang.native.teapot.sentry_sdk.capture_exception") as cap,
    ):
        mock_client.return_value.symbolicate.side_effect = RuntimeError("unexpected")
        assert submit_to_teapot(project, "abc", dump, []) is None
        cap.assert_called_once()


def _cuda_response(**overrides: Any) -> dict[str, Any]:
    """What teapot's `cuda` handler returns for a kernel that read a bad address."""
    base: dict[str, Any] = {
        "status": "completed",
        "handler": "cuda",
        "sdk_version": "libcudacore@f4b99985",
        "decode_time_ms": 52,
        "fault_category": "page_fault",
        "title": "CUDA Warp MMU Fault in sample_field",
        "fingerprint": ["cuda", "page_fault", "integrate", "sample_field"],
        "markers": [],
        "shader_context": None,
        "fault": {
            "type": "Warp MMU Fault",
            "code": "CUDBG_EXCEPTION_WARP_MMU_FAULT",
            "pc": "0x1300eb33e0",
            "pc_source": "error_pc",
            "lane_pc": "0x1300eb33f0",
            "faulting_warps": 1,
            "module_signature": "2a8ebce3a498",
            "function": "sample_field",
            "symbol": "_Z12sample_fieldPKfff",
            "function_offset": "0x2e0",
            "kernel": "integrate",
            "grid_dim": [256, 1, 1],
            "block_dim": [256, 1, 1],
            "focus": {
                "grid": 11,
                "device": 0,
                "sm": 4,
                "warp": 10,
                "lane": 0,
                "block": [5, 0, 0],
                "thread": [32, 0, 0],
            },
        },
        "gpu_state": {
            "api": "CUDA",
            "device_name": "NVIDIA GeForce RTX 3080",
            "device_type": "GA102-A",
            "sm_arch": "sm_86",
            "num_sms": 68,
            "device_index": 0,
            "device_count": 1,
            "driver_version": "621.14",
            "cuda_version": "13.5",
        },
        "frames": [
            {
                "function": "integrate",
                "symbol": "_Z9integrateP8ParticleiPKff",
                "filename": "sample.cu",
                "lineno": 70,
                "instruction_addr": "0x1300eb0390",
            },
            {
                "function": "sample_field",
                "symbol": "_Z12sample_fieldPKfff",
                "symbol_addr": "0x1300eb3100",
                "package": "cubin 2a8ebce3a498",
                "filename": "sample.cu",
                "lineno": 41,
                "instruction_addr": "0x1300eb33e0",
                "data": {"faulted": True},
            },
        ],
        "missing_difs": [],
    }
    base.update(overrides)
    return base


def test_apply_cuda_symbolication_shape() -> None:
    data = _relay_gpu_event()

    out = apply_gpu_crash_symbolication(data, _cuda_response())

    assert out is data
    assert data["level"] == "fatal"
    assert data["fingerprint"] == ["cuda", "page_fault", "integrate", "sample_field"]
    assert data["culprit"] == "sample_field (sample.cu:41)"
    exc = data["exception"]["values"][0]
    assert exc["type"] == "CUDA Warp MMU Fault in sample_field"
    # The fault type is in the title, so the value does not repeat it.
    assert exc["value"] == "block (5,0,0) thread (32,0,0) · NVIDIA GeForce RTX 3080 · driver 621.14"
    assert exc["mechanism"] == {"type": "gpu_crash", "handled": False}
    frames = exc["stacktrace"]["frames"]
    assert [f["function"] for f in frames] == ["integrate", "sample_field"]
    assert frames[1]["symbol"] == "_Z12sample_fieldPKfff"
    assert frames[1]["symbol_addr"] == "0x1300eb3100"
    # The module the frame's address is in; a frame outside it has none.
    assert frames[1]["package"] == "cubin 2a8ebce3a498"
    assert "package" not in frames[0]

    # The kernel is what the application launched; the function is where it faulted.
    crash = data["contexts"]["gpu_crash"]
    assert crash["kernel"] == "integrate"
    assert crash["function"] == "sample_field"
    assert crash["symbol"] == "_Z12sample_fieldPKfff"
    assert crash["function_offset"] == "0x2e0"
    assert crash["source"] == "sample.cu:41"
    assert crash["faulting_pc"] == "0x1300eb33e0"
    assert crash["pc_source"] == "error_pc"
    assert crash["lane_pc"] == "0x1300eb33f0"
    assert "error_pc" not in crash
    assert crash["faulting_warps"] == 1
    assert crash["module_signature"] == "2a8ebce3a498"
    assert crash["device_type"] == "GA102-A"
    assert crash["cuda_version"] == "13.5"
    assert "message" not in crash
    assert crash["block"] == "(5,0,0)"
    assert crash["thread"] == "(32,0,0)"
    assert crash["grid_dim"] == "(256,1,1)"
    assert (crash["grid_id"], crash["device"], crash["sm"], crash["warp"], crash["lane"]) == (
        11,
        0,
        4,
        10,
        0,
    )
    assert crash["fault_code"] == "CUDBG_EXCEPTION_WARP_MMU_FAULT"
    assert crash["handler"] == "cuda"
    assert not [key for key in crash if key.startswith("shader")]

    assert data["contexts"]["gpu"] == {
        "type": "gpu",
        "api_type": "CUDA",
        "name": "NVIDIA GeForce RTX 3080",
        "sm_arch": "sm_86",
        "driver_version": "621.14",
    }
    assert data["contexts"]["trace"]["trace_id"] == "a" * 32
    tags = dict(data["tags"])
    assert tags["cpu_event_id"] == "cpu-1"
    assert tags["gpu.fault_category"] == "page_fault"
    assert tags["gpu.api"] == "CUDA"
    assert tags["cuda.exception"] == "WARP_MMU_FAULT"
    assert tags["cuda.kernel"] == "integrate"
    assert tags["cuda.function"] == "sample_field"
    assert tags["cuda.sm_arch"] == "sm_86"
    assert tags["cuda.version"] == "13.5"
    assert tags["gpu.driver"] == "621.14"


def test_apply_cuda_handles_a_decode_with_little_in_it() -> None:
    # A release build with an outdated reader: no code, no source, no focus.
    data = _relay_gpu_event()
    response = _cuda_response(
        status="partial",
        fault_category="unknown",
        title="CUDA Unknown Exception",
        fingerprint=[],
        fault={"type": "Unknown Exception"},
        gpu_state={"api": "CUDA"},
        frames=[],
    )

    out = apply_gpu_crash_symbolication(data, response)

    assert out is data
    exc = data["exception"]["values"][0]
    assert exc["type"] == "CUDA Unknown Exception"
    assert exc["value"] == "unknown"
    assert exc["stacktrace"]["frames"] == []
    assert data["fingerprint"] == ["cuda", "unknown"]
    assert "culprit" not in data
    assert data["contexts"]["gpu_crash"] == {
        "type": "gpu_crash",
        "fault_category": "unknown",
        "fault_type": "Unknown Exception",
        "status": "partial",
        "handler": "cuda",
        "sdk_version": "libcudacore@f4b99985",
        "decode_time_ms": 52,
    }


def test_apply_cuda_keeps_the_frames_teapot_marks() -> None:
    # A release build: the lane had left the faulting function when it stopped, so
    # teapot gives the fault's frame and, marked as inferred, the frame the lane was
    # in. A device assert stops in the runtime, and teapot adds the kernel's entry.
    data = _relay_gpu_event()
    response = _cuda_response(
        status="partial",
        frames=[
            {
                "function": "integrate",
                "instruction_addr": "0x1300ea9bb0",
                "data": {"kernel_entry": True},
            },
            {
                "function": "apply_force",
                "raw_function": "apply_force(Particle&, float const*, float) [clone integrate()]",
                "instruction_addr": "0x1300ea9d90",
                "data": {"inferred": True},
            },
            {
                "function": "sample_field",
                "instruction_addr": "0x1300ea9e50",
                "data": {"faulted": True},
            },
        ],
        warnings=[{"code": "cuda_imprecise_fault", "message": "the lane had left"}],
    )

    apply_gpu_crash_symbolication(data, response)

    frames = data["exception"]["values"][0]["stacktrace"]["frames"]
    assert [f["function"] for f in frames] == ["integrate", "apply_force", "sample_field"]
    assert frames[0]["data"]["kernel_entry"] is True
    assert frames[1]["data"]["inferred"] is True
    assert frames[1]["raw_function"].startswith("apply_force(Particle&")
    assert frames[2]["data"]["faulted"] is True
    assert data["culprit"] == "sample_field"
    assert data["contexts"]["gpu_crash"]["warnings"] == [
        {"code": "cuda_imprecise_fault", "message": "the lane had left"}
    ]


def test_apply_cuda_takes_no_source_from_a_frame_teapot_did_not_mark() -> None:
    # A warp that stopped with no exception: teapot marks no frame as faulted.
    # CUDA frames run from the kernel inwards, so the first frame is the kernel,
    # not the place the function in the title is at.
    data = _relay_gpu_event()
    base = _cuda_response()
    frames = [{k: v for k, v in frame.items() if k != "data"} for frame in base["frames"]]
    fault = {k: v for k, v in base["fault"].items() if k != "code"}
    response = _cuda_response(
        status="partial",
        fault_category="unknown",
        title="CUDA Warp Stopped in sample_field",
        fingerprint=["cuda", "unknown", "stopped_warp", "integrate", "sample_field"],
        fault={**fault, "type": "Warp Stopped"},
        frames=frames,
    )

    apply_gpu_crash_symbolication(data, response)

    assert data["culprit"] == "sample_field"
    assert "source" not in data["contexts"]["gpu_crash"]
    assert [f["function"] for f in data["exception"]["values"][0]["stacktrace"]["frames"]] == [
        "integrate",
        "sample_field",
    ]


def test_apply_cuda_does_not_take_a_symbol_teapot_left_out() -> None:
    # A device assert stops in the runtime and teapot blames the kernel. It gives the
    # fault no symbol then, and the runtime frame's symbol is not the kernel's.
    data = _relay_gpu_event()
    response = _cuda_response(
        fault={
            "type": "Warp Assert",
            "code": "CUDBG_EXCEPTION_WARP_ASSERT",
            "kernel": "dev_assert",
            "function": "dev_assert",
        },
        frames=[
            {
                "function": "dev_assert",
                "symbol": "_Z10dev_assertPi",
                "instruction_addr": "0x1300ea8200",
            },
            {
                "function": "__assert_fail",
                "symbol": "__assertfail",
                "instruction_addr": "0x1300ea8580",
                "data": {"faulted": True},
            },
        ],
    )

    apply_gpu_crash_symbolication(data, response)

    crash = data["contexts"]["gpu_crash"]
    assert crash["function"] == "dev_assert"
    assert "symbol" not in crash


def test_apply_cuda_shortens_a_long_function_in_the_title_and_the_culprit() -> None:
    function = "solver::" + "Stage<" * 40 + "float" + ">" * 40 + "::integrate"
    data = _relay_gpu_event()
    response = _cuda_response(title=f"CUDA Warp MMU Fault in {function}")
    response["fault"]["function"] = function

    apply_gpu_crash_symbolication(data, response)

    # The fault type and both ends of the name stay in what the issue title keeps.
    title = data["exception"]["values"][0]["type"]
    assert len(title) == 128
    assert title.startswith("CUDA Warp MMU Fault in solver::Stage<")
    assert title.endswith(">::integrate")
    assert "…" in title
    # The source line stays at the end of the culprit.
    assert len(data["culprit"]) == 200
    assert data["culprit"].startswith("solver::Stage<")
    assert data["culprit"].endswith(">::integrate (sample.cu:41)")
    # Nothing else is shortened.
    assert data["contexts"]["gpu_crash"]["function"] == function


def test_apply_cuda_carries_the_drivers_message() -> None:
    data = _relay_gpu_event()
    response = _cuda_response()
    response["fault"]["message"] = (
        "Warp: 0, lane: 0 exceeds stack memory limit,\n  stack pointer: 0x00fff8c0"
    )

    apply_gpu_crash_symbolication(data, response)

    assert data["contexts"]["gpu_crash"]["message"] == (
        "Warp: 0, lane: 0 exceeds stack memory limit, stack pointer: 0x00fff8c0"
    )


@pytest.mark.parametrize("message", [["error"], {"text": "x"}, 7, "", None])
def test_apply_cuda_ignores_a_message_that_is_not_text(message: Any) -> None:
    data = _relay_gpu_event()
    response = _cuda_response()
    response["fault"]["message"] = message

    out = apply_gpu_crash_symbolication(data, response)

    assert out is data
    assert "message" not in data["contexts"]["gpu_crash"]
    assert data["exception"]["values"][0]["type"] == "CUDA Warp MMU Fault in sample_field"


@pytest.mark.parametrize("sdk_version", [None, "", "591.44"])
def test_apply_cuda_takes_the_dumps_driver_version_over_the_sdks(sdk_version: Any) -> None:
    data = _relay_gpu_event()
    data["contexts"]["gpu"] = {"type": "gpu", "driver_version": sdk_version}

    apply_gpu_crash_symbolication(data, _cuda_response())

    assert data["contexts"]["gpu"]["driver_version"] == "621.14"
    assert dict(data["tags"])["gpu.driver"] == "621.14"


def test_apply_cuda_ignores_a_driver_version_that_is_not_text() -> None:
    data = _relay_gpu_event()
    response = _cuda_response()
    response["gpu_state"]["driver_version"] = {"major": 621}

    apply_gpu_crash_symbolication(data, response)

    assert "driver_version" not in data["contexts"]["gpu"]
    assert "gpu.driver" not in dict(data["tags"])


def test_apply_cuda_does_not_take_a_placeholder_frame_for_a_function() -> None:
    # A dump with no exception: teapot has no function to blame and sends one
    # placeholder frame for the issue UI.
    data = _relay_gpu_event()
    response = _cuda_response(
        status="partial",
        fault_category="unknown",
        title="CUDA core dump without a fault",
        fingerprint=["cuda", "unknown", "no_fault"],
        fault={"type": "No Exception"},
        frames=[
            {
                "function": "CUDA core dump without a fault",
                "in_app": True,
                "data": {"synthetic": True},
            }
        ],
    )

    apply_gpu_crash_symbolication(data, response)

    assert "culprit" not in data
    assert "function" not in data["contexts"]["gpu_crash"]
    assert "cuda.function" not in dict(data["tags"])
    exc = data["exception"]["values"][0]
    assert exc["type"] == "CUDA core dump without a fault"
    assert exc["value"] == "No Exception · NVIDIA GeForce RTX 3080 · driver 621.14"


def test_apply_cuda_says_where_the_address_came_from() -> None:
    # A device assert: the hardware reports no address, so the one given is where
    # the lane stopped.
    data = _relay_gpu_event()
    response = _cuda_response()
    response["fault"].update({"pc": "0x1300ea8580", "pc_source": "lane_pc"})
    del response["fault"]["lane_pc"]

    apply_gpu_crash_symbolication(data, response)

    crash = data["contexts"]["gpu_crash"]
    assert crash["faulting_pc"] == "0x1300ea8580"
    assert crash["pc_source"] == "lane_pc"
    assert "error_pc" not in crash
    assert "lane_pc" not in crash


def test_apply_cuda_frames_are_in_the_app_and_symbolicated_only_with_a_function() -> None:
    # The fault's address is in no function of the module: teapot gives the frame
    # an address and nothing else.
    data = _relay_gpu_event()
    response = _cuda_response(
        frames=[
            {"function": "integrate", "instruction_addr": "0x1300ea8200", "in_app": False},
            {"instruction_addr": "0x1300ea8580", "data": {"faulted": True}},
        ],
    )

    apply_gpu_crash_symbolication(data, response)

    frames = data["exception"]["values"][0]["stacktrace"]["frames"]
    # Which frames are the program's is left to the project's stack trace rules.
    assert [f["in_app"] for f in frames] == [True, True]
    assert frames[0]["data"]["symbolicator_status"] == "symbolicated"
    assert frames[1]["data"] == {"faulted": True}


def test_apply_cuda_keeps_inlined_frames_that_share_an_address() -> None:
    # An optimised build: the fault is in code inlined into the kernel. teapot gives
    # one frame per function, all at the fault's address.
    data = _relay_gpu_event()
    response = _cuda_response(
        frames=[
            {
                "function": "integrate",
                "symbol_addr": "0x1300ea9b00",
                "lineno": 70,
                "filename": "sample.cu",
                "instruction_addr": "0x1300ea9c40",
            },
            {
                "function": "apply_force",
                "lineno": 45,
                "filename": "sample.cu",
                "instruction_addr": "0x1300ea9c40",
                "data": {"inlined": True},
            },
            {
                "function": "sample_field",
                "lineno": 41,
                "filename": "sample.cu",
                "instruction_addr": "0x1300ea9c40",
                "data": {"faulted": True, "inlined": True},
            },
        ],
    )

    apply_gpu_crash_symbolication(data, response)

    frames = data["exception"]["values"][0]["stacktrace"]["frames"]
    assert [(f["function"], f["lineno"]) for f in frames] == [
        ("integrate", 70),
        ("apply_force", 45),
        ("sample_field", 41),
    ]
    assert {f["instruction_addr"] for f in frames} == {"0x1300ea9c40"}
    assert frames[1]["data"]["inlined"] is True
    assert frames[2]["data"]["inlined"] is True and frames[2]["data"]["faulted"] is True
    assert data["culprit"] == "sample_field (sample.cu:41)"


def test_apply_cuda_keeps_what_the_sdk_put_in_the_gpu_context() -> None:
    data = _relay_gpu_event()
    data["contexts"]["gpu"] = {"type": "gpu", "name": "GPU 0", "memory_size": 10240}

    apply_gpu_crash_symbolication(data, _cuda_response())

    gpu = data["contexts"]["gpu"]
    assert gpu["memory_size"] == 10240
    assert gpu["name"] == "NVIDIA GeForce RTX 3080"
