"""CUDA coredumps, as teapot's `cuda_coredump` handler answers for real dumps."""

from __future__ import annotations

from typing import Any

import pytest

from sentry.constants import MAX_CULPRIT_LENGTH, MAX_TAG_VALUE_LENGTH
from sentry.lang.native.gpu import apply_gpu_crash_symbolication

KERNEL = "oob_global_write(int*, int)"


def _response(**overrides: Any) -> dict[str, Any]:
    return {
        "status": "completed",
        "handler": "cuda_coredump",
        "decode_time_ms": 12,
        "fault_category": "page_fault",
        "title": f"CUDA Warp MMU Fault in {KERNEL} (crash.cu:23)",
        "fingerprint": ["cuda", "page_fault", "_Z16oob_global_writePii", "crash.cu:23"],
        "fault": {"type": "Warp MMU Fault", "code": "CUDBG_EXCEPTION_WARP_MMU_FAULT"},
        "gpu_state": {"api": "CUDA", "device_name": "NVIDIA GeForce RTX 3080", "sm_arch": "sm_86"},
        "cuda": {
            "exception": "CUDBG_EXCEPTION_WARP_MMU_FAULT",
            "exception_name": "Warp MMU Fault",
            "kernel": KERNEL,
            "kernel_mangled": "_Z16oob_global_writePii",
            "error_pc": "0x7f0000a777a0",
            "error_pc_valid": True,
            "kernel_offset": "0xa0",
            "pc": "0x7f0000a777b0",
            "pc_source": "error_pc",
            "file": "crash.cu",
            "line": 23,
            "device": 0,
            "sm": 3,
            "warp": 1,
            "lane": 0,
            "grid_id": 1,
            "block": [2, 0, 0],
            "thread": [32, 0, 0],
            "faulting_warps": 4,
            "module_signature": "3c7427427afb",
        },
        "frames": [
            {
                "function": KERNEL,
                "raw_function": "_Z16oob_global_writePii",
                "filename": "crash.cu",
                "lineno": 23,
                "instruction_addr": "0x7f0000a777a0",
                "data": {"faulted": True, "kernel_offset": "0xa0", "pc_source": "error_pc"},
            }
        ],
        **overrides,
    }


def _event(**overrides: Any) -> dict[str, Any]:
    return {
        "event_id": "c" * 32,
        "platform": "python",
        "contexts": {
            "gpu": {
                "name": "from the SDK",
                "uuid": "GPU-f029aded",
                "driver_version": "620.70.10",
                "compute_capability": "8.6",
            }
        },
        "tags": [["rank", "0"]],
        **overrides,
    }


def _exception(data: dict[str, Any]) -> dict[str, Any]:
    return data["exception"]["values"][0]


def test_cuda_event() -> None:
    data = _event()
    assert apply_gpu_crash_symbolication(data, _response()) is data

    assert data["platform"] == "native"
    assert data["level"] == "fatal"
    assert data["fingerprint"] == _response()["fingerprint"]
    assert data["culprit"] == f"{KERNEL} (crash.cu:23)"

    exc = _exception(data)
    assert exc["type"] == f"CUDA Warp MMU Fault in {KERNEL} (crash.cu:23)"
    assert exc["value"] == (
        "Warp MMU Fault · block (2,0,0) thread (32,0,0) · NVIDIA GeForce RTX 3080"
        " · driver 620.70.10"
    )
    (frame,) = exc["stacktrace"]["frames"]
    assert frame["package"] == "cubin 3c7427427afb (sm_86)"
    assert frame["data"]["symbolicator_status"] == "symbolicated"

    assert dict(data["tags"]) == {
        "rank": "0",
        "cuda.exception": "WARP_MMU_FAULT",
        "cuda.kernel": KERNEL,
        "cuda.xid": "31",
        "cuda.xid_source": "inferred",
        "cuda.sm_arch": "sm_86",
        "gpu.fault_category": "page_fault",
        "gpu.fault_type": "Warp MMU Fault",
        "gpu.device": "NVIDIA GeForce RTX 3080",
        "gpu.driver": "620.70.10",
        "gpu.api": "CUDA",
        "gpu.uuid": "GPU-f029aded",
    }
    assert data["contexts"]["gpu"] == {
        "name": "NVIDIA GeForce RTX 3080",
        "uuid": "GPU-f029aded",
        "driver_version": "620.70.10",
        "compute_capability": "8.6",
        "api_type": "CUDA",
        "sm_arch": "sm_86",
    }
    assert data["contexts"]["gpu_crash"] == {
        "type": "gpu_crash",
        "fault_category": "page_fault",
        "fault_type": "Warp MMU Fault",
        "fault_code": "CUDBG_EXCEPTION_WARP_MMU_FAULT",
        "kernel": KERNEL,
        "kernel_mangled": "_Z16oob_global_writePii",
        "source": "crash.cu:23",
        "error_pc": "0x7f0000a777a0",
        "error_pc_valid": True,
        "kernel_offset": "0xa0",
        "module_signature": "3c7427427afb",
        "pc": "0x7f0000a777b0",
        "pc_source": "error_pc",
        "device": 0,
        "sm": 3,
        "warp": 1,
        "lane": 0,
        "grid_id": 1,
        "block": "(2,0,0)",
        "thread": "(32,0,0)",
        "faulting_warps": 4,
        "xid": 31,
        "xid_source": "inferred",
        "status": "completed",
        "handler": "cuda_coredump",
        "decode_time_ms": 12,
    }


@pytest.mark.parametrize(
    "kernel,expected",
    [
        ("k" * 20 + "<(int)3>(float*, void (*)(int))", "k" * 20 + "<(int)3> ("),
        ("ns::" + "x" * 300 + "_tail(int)", "_tail ("),
        ("triton_" + "y" * 300, "y…y"),
    ],
)
def test_long_kernel_keeps_the_line(kernel: str, expected: str) -> None:
    response = _response()
    response["cuda"]["kernel"] = kernel
    response["cuda"]["file"] = "/src/" + "dir/" * 30 + "crash.cu"
    data = _event()
    apply_gpu_crash_symbolication(data, response)

    title = _exception(data)["type"]
    assert len(title) <= 128
    assert title.endswith("crash.cu:23)")
    assert len(data["culprit"]) <= MAX_CULPRIT_LENGTH
    assert data["culprit"].endswith("crash.cu:23)")
    assert len(dict(data["tags"])["cuda.kernel"]) <= MAX_TAG_VALUE_LENGTH
    assert expected in title


def test_line_breaks_stay_out_of_the_title() -> None:
    response = _response()
    response["cuda"]["kernel"] = "a\nb(int)"
    data = _event()
    apply_gpu_crash_symbolication(data, response)
    assert _exception(data)["type"] == "CUDA Warp MMU Fault in a b(int) (crash.cu:23)"
    assert dict(data["tags"])["cuda.kernel"] == "a b(int)"


def test_title_without_line_info_has_the_offset() -> None:
    response = _response()
    del response["cuda"]["file"], response["cuda"]["line"]
    data = _event()
    apply_gpu_crash_symbolication(data, response)
    assert _exception(data)["type"] == f"CUDA Warp MMU Fault in {KERNEL} (pc+0xa0)"
    assert data["culprit"] == KERNEL


@pytest.mark.parametrize(
    "xid,expected,source",
    [
        (13, "13", "reported"),
        ("43", "43", "reported"),
        ("n/a", "31", "inferred"),
        (0, "31", "inferred"),
        (10**30, "31", "inferred"),
    ],
)
def test_reported_xid(xid: Any, expected: str, source: str) -> None:
    data = _event(tags=[["xid", str(xid)]])
    apply_gpu_crash_symbolication(data, _response())
    assert dict(data["tags"])["cuda.xid"] == expected
    assert data["contexts"]["gpu_crash"]["xid_source"] == source
    assert dict(data["tags"])["cuda.xid_source"] == source


@pytest.mark.parametrize(
    "exception,xid",
    [
        ("WARP_ILLEGAL_ADDRESS", "31"),
        ("WARP_INVALID_PC", "43"),
        ("WARP_PC_OVERFLOW", "43"),
        ("WARP_ILLEGAL_INSTRUCTION", None),  # Xid 13, 31 and 43
        ("WARP_ILLEGAL_INSTR_ENCODING", None),  # Xid 31 and 43
        ("WARP_INVALID_ADDRESS_SPACE", None),  # Xid 13 and 31
        ("WARP_OUT_OF_RANGE_ADDRESS", None),  # Xid 13 (shared memory) and 43 (stack overflow)
    ],
)
def test_xid_guess(exception: str, xid: str | None) -> None:
    response = _response(fault={"type": "any", "code": f"CUDBG_EXCEPTION_{exception}"})
    data = _event()
    apply_gpu_crash_symbolication(data, response)
    tags = dict(data["tags"])
    assert tags.get("cuda.xid") == xid
    assert tags.get("cuda.xid_source") == (xid and "inferred")
    assert data["contexts"]["gpu_crash"].get("xid_source") == (xid and "inferred")
    assert data["fingerprint"] == _response()["fingerprint"]


def test_pc_in_data_blames_the_caller() -> None:
    response = _response(
        title="CUDA Warp Illegal Instruction Encoding at 0x200170a7700",
        cuda={"error_pc": "0x200170a7700", "error_pc_valid": True},
        frames=[
            {"function": "brkpt_kernel()", "filename": "crash.cu", "lineno": 44},
            {"instruction_addr": "0x200170a7700", "data": {"faulted": True}},
        ],
    )
    data = _event()
    apply_gpu_crash_symbolication(data, response)

    assert data["culprit"] == "brkpt_kernel() (crash.cu:44)"
    assert "cuda.kernel" not in dict(data["tags"])
    exc = _exception(data)
    assert exc["type"] == "CUDA Warp Illegal Instruction Encoding at 0x200170a7700"
    assert exc["stacktrace"]["frames"][-1]["data"]["symbolicator_status"] == "missing_symbol"


def test_assert_has_no_error_pc() -> None:
    response = _response()
    response["cuda"].update(error_pc="0x0", error_pc_valid=False, pc_source="lane_pc")
    data = _event()
    apply_gpu_crash_symbolication(data, response)
    ctx = data["contexts"]["gpu_crash"]
    assert "error_pc" not in ctx
    assert (ctx["pc"], ctx["pc_source"]) == ("0x7f0000a777b0", "lane_pc")


def test_sm_error_pc_comes_from_the_frame() -> None:
    response = _response()
    response["cuda"].update(
        error_pc="", error_pc_valid=False, pc_source="sm_error_pc", warp=None, lane=None
    )
    del response["cuda"]["pc"]
    data = _event()
    apply_gpu_crash_symbolication(data, response)
    ctx = data["contexts"]["gpu_crash"]
    assert (ctx["pc"], ctx["pc_source"]) == ("0x7f0000a777a0", "sm_error_pc")


def test_no_fault_location() -> None:
    warning = {"code": "cuda_no_fault_location", "message": "the dump holds no faulting warp"}
    response = _response(
        status="partial",
        fault_category="unknown",
        title="CUDA crash without a GPU fault location",
        fingerprint=["cuda", "unknown", "no_fault_location"],
        fault={"type": "No Fault Location", "code": None},
        cuda={"faulting_warps": 0},
        frames=[],
        warnings=[warning],
    )
    data = _event()
    apply_gpu_crash_symbolication(data, response)

    exc = _exception(data)
    assert exc["type"] == "CUDA crash without a GPU fault location"
    assert exc["stacktrace"]["frames"] == []
    assert "culprit" not in data
    assert "cuda.kernel" not in dict(data["tags"])
    assert data["contexts"]["gpu_crash"]["warnings"] == [warning]


def test_malformed_response_leaves_the_event_alone() -> None:
    data = _event()
    with pytest.raises(ValueError):
        apply_gpu_crash_symbolication(data, _response(frames=[{"data": "not an object"}]))
    assert data == _event()
