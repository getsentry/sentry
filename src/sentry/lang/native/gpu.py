"""Apply teapot's GPU crash decode to the in-flight event (enrich only, never bills)."""

from __future__ import annotations

import logging
import re
from collections.abc import Mapping, MutableMapping
from typing import Any
from xml.sax.saxutils import unescape as _xml_unescape

from sentry.constants import MAX_CULPRIT_LENGTH, MAX_TAG_VALUE_LENGTH
from sentry.utils import metrics
from sentry.utils.strings import to_single_line_str, truncatechars

logger = logging.getLogger(__name__)

GPU_CRASH_DUMP_ATTACHMENT_TYPE = "event.nv_gpudmp"
CUDA_COREDUMP_ATTACHMENT_TYPE = "event.nv_cudadump"
CUDA_HANDLER = "cuda_coredump"

# Curated, non-PII subset of UE FGenericCrashContext (no CommandLine/MachineId/LoginId/UserName).
_UNREAL_FIELDS: dict[str, str] = {
    "CrashType": "crash_type",
    "ErrorMessage": "error_message",
    "EngineVersion": "engine_version",
    "BuildVersion": "build_version",
    "BuildConfiguration": "build_config",
    "GameName": "game",
    "PlatformFullName": "platform",
    "EngineMode": "engine_mode",
    "Misc.PrimaryGPUBrand": "gpu_brand",
    "Misc.CPUBrand": "cpu_brand",
    "Misc.OSVersionMajor": "os",
    "MemoryStats.TotalPhysicalGB": "total_ram_gb",
    "SecondsSinceStart": "seconds_since_start",
    "IsEnsure": "is_ensure",
    "IsStall": "is_stall",
    "IsAssert": "is_assert",
}
_UNREAL_BOOL_KEYS = {"is_ensure", "is_stall", "is_assert"}
_UNREAL_NUMERIC_KEYS = {"total_ram_gb", "seconds_since_start"}


def apply_gpu_crash_symbolication(
    data: MutableMapping[str, Any], response: Mapping[str, Any]
) -> MutableMapping[str, Any] | None:
    status = response.get("status")
    if status not in ("completed", "partial"):
        metrics.incr("process.gpu.event.skipped", tags={"status": status or "unknown"})
        return None
    if response.get("handler") == CUDA_HANDLER:
        return _apply_cuda_symbolication(data, response)

    fault = response.get("fault") or {}
    gpu_state = response.get("gpu_state") or {}
    primary_shader = _primary_shader(response)
    category = response.get("fault_category") or "unknown"
    unreal = _unreal_context(_raw_sections(response))
    last_op = _last_gpu_operation(response)

    exc_type = response.get("title") or f"GPU crash ({category})"
    subtitle_parts: list[str] = []
    if fault.get("virtual_address"):
        access = fault.get("access_type")
        va = fault["virtual_address"]
        subtitle_parts.append(f"{access} @ {va}" if access else f"@ {va}")
    elif gpu_state.get("device_status") and gpu_state["device_status"] != "Active":
        subtitle_parts.append(str(gpu_state["device_status"]))
    fault_type = fault.get("type")
    if fault_type and fault_type != "Unknown" and fault_type != gpu_state.get("device_status"):
        subtitle_parts.append(str(fault_type))
    if gpu_state.get("device_name"):
        subtitle_parts.append(str(gpu_state["device_name"]))
    if gpu_state.get("driver_version"):
        subtitle_parts.append(f"driver {gpu_state['driver_version']}")
    if last_op:
        subtitle_parts.append(f"during {last_op}")
    exc_value = " · ".join(subtitle_parts) or fault.get("description") or category

    data["platform"] = "native"
    data["level"] = "fatal"
    data["type"] = "error"
    data["fingerprint"] = list(response.get("fingerprint") or []) or ["gpu", category]
    data["exception"] = {
        "values": [
            {
                "type": exc_type,
                "value": exc_value,
                "stacktrace": {"frames": _normalize_gpu_frames(response.get("frames") or [])},
                "mechanism": {"type": "gpu_crash", "handled": False},
            }
        ]
    }

    contexts = data.get("contexts")
    if not isinstance(contexts, dict):
        contexts = {}
    contexts["gpu_crash"] = _build_gpu_crash_context(response)
    if unreal:
        contexts["unreal"] = {"type": "default", **unreal}
    if any(gpu_state.get(k) for k in ("device_name", "driver_version", "api")) or unreal.get(
        "gpu_brand"
    ):
        gpu_ctx = dict(contexts.get("gpu") or {})
        if gpu_state.get("device_name"):
            gpu_ctx["name"] = gpu_state["device_name"]
        if gpu_state.get("driver_version"):
            gpu_ctx["driver_version"] = gpu_state["driver_version"]
        if gpu_state.get("api"):
            gpu_ctx["api_type"] = gpu_state["api"]
        generation = _generation_name(gpu_state)
        if generation:
            gpu_ctx["generation"] = generation
        if unreal.get("gpu_brand"):
            gpu_ctx["brand"] = unreal["gpu_brand"]
        contexts["gpu"] = gpu_ctx

    if gpu_state.get("os_version") and "os" not in contexts:
        contexts["os"] = {"raw_description": str(gpu_state["os_version"]), "type": "os"}
    if gpu_state.get("application_name") and "app" not in contexts:
        contexts["app"] = {"app_name": gpu_state["application_name"], "type": "app"}
    data["contexts"] = contexts

    gpu_tags: dict[str, str] = {
        "gpu.fault_category": category,
        "gpu.fault_type": fault.get("type") or "Unknown",
    }

    def _tag(key: str, value: Any) -> None:
        if value is not None and str(value) != "":
            gpu_tags[key] = str(value)

    _tag("gpu.shader_hash", primary_shader.get("shader_hash"))
    shader_group = _shader_group(response)
    material, shader_class = _shader_group_parts(shader_group)
    _tag("gpu.shader_group", truncatechars(shader_group, MAX_TAG_VALUE_LENGTH))
    _tag("gpu.material", truncatechars(material, MAX_TAG_VALUE_LENGTH))
    _tag("gpu.shader_class", truncatechars(shader_class, MAX_TAG_VALUE_LENGTH))
    if shader_group:
        data["culprit"] = truncatechars(shader_group, MAX_CULPRIT_LENGTH)
    _tag("gpu.shader_type", primary_shader.get("shader_type"))
    _tag("gpu.device", gpu_state.get("device_name"))
    _tag("gpu.generation", _generation_name(gpu_state))
    _tag("gpu.driver", gpu_state.get("driver_version"))
    _tag("gpu.api", gpu_state.get("api"))
    _tag("gpu.device_status", gpu_state.get("device_status"))
    _tag("gpu.brand", unreal.get("gpu_brand"))
    if _faulting_resource(fault).get("was_destroyed"):
        gpu_tags["gpu.resource_destroyed"] = "true"
    _tag("unreal.engine_version", unreal.get("engine_version"))
    _tag("unreal.build_config", unreal.get("build_config"))
    _tag("unreal.game", unreal.get("game"))
    _tag("unreal.crash_type", unreal.get("crash_type"))
    data["tags"] = _merge_tags(data.get("tags"), gpu_tags)

    marker_breadcrumbs = _markers_to_breadcrumbs(response.get("markers") or [])
    if marker_breadcrumbs:
        existing = (data.get("breadcrumbs") or {}).get("values") or []
        data["breadcrumbs"] = {"values": [*existing, *marker_breadcrumbs]}

    metrics.incr("process.gpu.event.symbolicated", tags={"fault_category": category})
    return data


def _faulted_frame(response: Mapping[str, Any]) -> dict[str, Any]:
    """The frame of the shader that faulted, which teapot marks with `data.faulted`.

    The frames follow the order of the active shaders. Without a mark, the first
    frame is the faulted one on a hang, but on a page fault it can be any shader
    that was running, so there is none.
    """
    frames = [frame for frame in response.get("frames") or [] if isinstance(frame, dict)]
    for frame in frames:
        if (frame.get("data") or {}).get("faulted") is True:
            return frame
    if not frames or response.get("fault_category") == "page_fault":
        return {}
    return frames[0]


def _primary_shader(response: Mapping[str, Any]) -> dict[str, Any]:
    """The active shader of the faulted frame. When that frame has no hash, the first
    active shader, except on a page fault (see `_faulted_frame`)."""
    active = [
        s
        for s in (response.get("shader_context") or {}).get("active_shaders") or []
        if isinstance(s, dict)
    ]
    shader_hash = (_faulted_frame(response).get("data") or {}).get("shader_hash")
    if shader_hash:
        return next((s for s in active if s.get("shader_hash") == shader_hash), {})
    if response.get("fault_category") == "page_fault":
        return {}
    return active[0] if active else {}


def _shader_group(response: Mapping[str, Any]) -> str | None:
    """The UE shader group recorded with the faulted frame's dxil debug file, if any."""
    group = (_faulted_frame(response).get("data") or {}).get("shader_group")
    return group if isinstance(group, str) and group else None


def _shader_group_parts(group: str | None) -> tuple[str | None, str | None]:
    """``(material, shader_class)`` from ``Material/Quality/VertexFactory/ShaderClass/Permutation``
    or ``Global/ShaderClass/Permutation``."""
    if not group:
        return None, None
    parts = [part for part in group.split("/") if part]
    if len(parts) < 2:
        return None, None
    if parts[0] == "Global":
        return None, parts[1]
    return parts[0], parts[-2] if len(parts) >= 3 else None


def _raw_sections(response: Mapping[str, Any]) -> dict[str, Any]:
    raw = (response.get("shader_context") or {}).get("raw")
    out: dict[str, Any] = {}
    if isinstance(raw, list):
        for section in raw:
            if isinstance(section, dict):
                out.update(section)
    return out


def _decode_data_chunk(node: Any) -> str | None:
    if isinstance(node, dict):
        chunk = node.get("Data chunk")
        if isinstance(chunk, list) and chunk and all(isinstance(b, int) for b in chunk):
            text = bytes(b & 0xFF for b in chunk).split(b"\x00", 1)[0].decode("utf-8", "replace")
            return text.strip() or None
        for value in node.values():
            found = _decode_data_chunk(value)
            if found:
                return found
    elif isinstance(node, list):
        for value in node:
            found = _decode_data_chunk(value)
            if found:
                return found
    return None


def _last_gpu_operation(response: Mapping[str, Any]) -> str | None:
    executing = None
    fallback = None
    for marker in response.get("markers") or []:
        if not isinstance(marker, dict) or marker.get("kind") != "aftermath":
            continue
        data = marker.get("data")
        text = _decode_data_chunk(data)
        if not text:
            continue
        event = data.get("Event") if isinstance(data, dict) else None
        status = event.get("Status") if isinstance(event, dict) else None
        if status == "Executing":
            executing = text
        elif status is None:
            fallback = text
    return executing or fallback


def _marker_callstack(marker_data: Any) -> list[str] | None:
    event = marker_data.get("Event") if isinstance(marker_data, dict) else None
    stack = ((event or {}).get("Callstack") or {}).get("Stack") if isinstance(event, dict) else None
    if not isinstance(stack, list) or not stack:
        return None
    frames: list[str] = []
    for entry in stack:
        e = entry.get("Entry") if isinstance(entry, dict) else None
        if not isinstance(e, dict):
            continue
        module = e.get("Module name") or "?"
        ptr = e.get("Pointer")
        frames.append(f"{module} @ {ptr:#x}" if isinstance(ptr, int) else str(module))
    return frames or None


def _warp_count(sections: Mapping[str, Any]) -> int | None:
    active = sections.get("Active Warps")
    if not isinstance(active, list) or not active:
        return None
    total = 0
    for warp in active:
        n = warp.get("Warp count") if isinstance(warp, dict) else None
        total += n if isinstance(n, int) else 1
    return total or len(active)


def _faulted_warps(sections: Mapping[str, Any]) -> list[dict[str, Any]]:
    raw = sections.get("Faulted Warps")
    out: list[dict[str, Any]] = []
    if isinstance(raw, list):
        for warp in raw:
            if not isinstance(warp, dict):
                continue
            row = {
                "fault_name": warp.get("Fault Name"),
                "fault_detail": warp.get("Fault Description"),
                "pc": warp.get("Shader GPU PC Address"),
                "shader_mapping": warp.get("Shader mapping"),
            }
            cleaned = {k: v for k, v in row.items() if v is not None}
            if cleaned:
                out.append(cleaned)
    return out


def _device_state(sections: Mapping[str, Any]) -> str | None:
    info = sections.get("Device info")
    state = info.get("Device state") if isinstance(info, dict) else None
    return state if isinstance(state, str) and state else None


def _shader_size(sections: Mapping[str, Any]) -> int | None:
    infos = sections.get("Shader infos")
    info = infos.get("Info") if isinstance(infos, dict) else None
    if isinstance(info, list):
        info = info[0] if info else None
    size = info.get("Shader size") if isinstance(info, dict) else None
    return size if isinstance(size, int) else None


def _generation_name(gpu_state: Mapping[str, Any]) -> str | None:
    gpus = gpu_state.get("gpus") or []
    if gpus and isinstance(gpus[0], dict):
        return gpus[0].get("generation_name")
    return None


def _faulting_resource(fault: Mapping[str, Any]) -> dict[str, Any]:
    resources = fault.get("resources") or []
    named = [r for r in resources if isinstance(r, dict)]
    for r in named:
        if r.get("debug_name") or r.get("was_destroyed"):
            return r
    return named[0] if named else {}


def _find_unreal_xml(sections: Mapping[str, Any]) -> str | None:
    for value in sections.values():
        if isinstance(value, str) and "FGenericCrashContext" in value:
            return value
    return None


def _unreal_context(sections: Mapping[str, Any]) -> dict[str, Any]:
    xml = _find_unreal_xml(sections)
    if not xml:
        return {}
    out: dict[str, Any] = {}
    for tag, key in _UNREAL_FIELDS.items():
        match = re.search(rf"<{re.escape(tag)}>(.*?)</{re.escape(tag)}>", xml, re.DOTALL)
        if not match:
            continue
        value = _xml_unescape(match.group(1).strip(), {"&quot;": '"', "&apos;": "'"})
        if not value:
            continue
        if key in _UNREAL_BOOL_KEYS:
            out[key] = value.lower() == "true"
        elif key in _UNREAL_NUMERIC_KEYS:
            out[key] = _to_number(value)
        else:
            out[key] = value
    return out


def _to_number(value: str) -> int | float | str:
    try:
        return int(value)
    except ValueError:
        pass
    try:
        return float(value)
    except ValueError:
        return value


def _build_gpu_crash_context(response: Mapping[str, Any]) -> dict[str, Any]:
    fault = response.get("fault") or {}
    gpu_state = response.get("gpu_state") or {}
    primary_shader = _primary_shader(response)
    primary_frame = _faulted_frame(response)
    resource = _faulting_resource(fault)
    sections = _raw_sections(response)
    faulted = _faulted_warps(sections)
    first_faulted = faulted[0] if faulted else {}
    shader_group = _shader_group(response)
    material, shader_class = _shader_group_parts(shader_group)

    flat: dict[str, Any] = {
        "type": "gpu_crash",
        "fault_category": response.get("fault_category"),
        "fault_type": fault.get("type"),
        "fault_code": fault.get("code"),
        "fault_description": fault.get("description"),
        "last_gpu_operation": _last_gpu_operation(response),
        "virtual_address": fault.get("virtual_address"),
        "access_type": fault.get("access_type"),
        "engine": fault.get("engine"),
        "client": fault.get("client"),
        "device_status": gpu_state.get("device_status"),
        "device_state": _device_state(sections),
        "engine_reset": gpu_state.get("engine_reset"),
        "adapter_reset": gpu_state.get("adapter_reset"),
        "active_warps": _warp_count(sections),
        "faulting_pc": primary_frame.get("instruction_addr"),
        "fault_name": first_faulted.get("fault_name"),
        "fault_detail": first_faulted.get("fault_detail"),
        "resource": resource.get("debug_name"),
        "resource_destroyed": resource.get("was_destroyed") or None,
        "shader_hash": primary_shader.get("shader_hash"),
        "shader_type": primary_shader.get("shader_type"),
        "shader_group": shader_group,
        "material": material,
        "shader_class": shader_class,
        "shader_size": _shader_size(sections),
        "shader_debug_info_uid": primary_shader.get("shader_debug_info_uid"),
        "status": response.get("status"),
        "handler": response.get("handler"),
        "sdk_version": response.get("sdk_version"),
        "decode_time_ms": response.get("decode_time_ms"),
        "missing_dif_count": len(response.get("missing_difs") or []),
    }
    out = {k: v for k, v in flat.items() if v is not None}
    if faulted:
        out["faulted_warps"] = faulted
    warnings = response.get("warnings") or []
    if warnings:
        out["warnings"] = warnings
    return out


def _merge_tags(existing: Any, extra: Mapping[str, str]) -> list[tuple[str, str]]:
    merged: dict[str, str] = {}
    if isinstance(existing, dict):
        for k, v in existing.items():
            if k is not None and v is not None:
                merged[str(k)] = str(v)
    elif isinstance(existing, list):
        for entry in existing:
            if isinstance(entry, (list, tuple)) and len(entry) == 2:
                key, value = entry
                if key is not None and value is not None:
                    merged[str(key)] = str(value)
            elif isinstance(entry, dict) and "key" in entry and "value" in entry:
                merged[str(entry["key"])] = str(entry["value"])
    for k, v in extra.items():
        if v is not None:
            merged[k] = str(v)
    return list(merged.items())


def _markers_to_breadcrumbs(markers: list[Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for m in markers:
        if not isinstance(m, dict):
            continue
        kind = m.get("kind") or "marker"
        label = m.get("label") or kind
        data = m.get("data")

        if isinstance(data, str) and "FGenericCrashContext" in data:
            continue

        text = _decode_data_chunk(data) if isinstance(data, dict) else None
        if text:
            event = data.get("Event") if isinstance(data, dict) else None
            if not isinstance(event, dict):
                event = {}
            info = {k: event.get(k) for k in ("Pipe", "Status", "Type") if event.get(k)}
            out.append(
                {
                    "category": "gpu.marker",
                    "message": text[:512],
                    "type": "info",
                    "level": "info",
                    "data": info or None,
                }
            )
            continue

        stack = _marker_callstack(data)
        if stack:
            out.append(
                {
                    "category": "gpu.marker.callstack",
                    "message": f"GPU marker callstack ({len(stack)} frames)",
                    "type": "info",
                    "level": "info",
                    "data": {"frames": stack},
                }
            )
            continue

        msg = (
            f"{label}: {data}" if data is not None and not isinstance(data, (dict, list)) else label
        )
        out.append(
            {
                "category": f"gpu.{kind}",
                "message": str(msg)[:512],
                "type": "info",
                "level": "info",
                "data": data if isinstance(data, (dict, list)) else None,
            }
        )
    return out


def _normalize_gpu_frames(teapot_frames: list[Any]) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    for raw in teapot_frames:
        if not isinstance(raw, dict):
            continue
        frame: dict[str, Any] = {}
        for field in (
            "function",
            "raw_function",
            "module",
            "filename",
            "abs_path",
            "lineno",
            "colno",
            "instruction_addr",
            "pre_context",
            "context_line",
            "post_context",
        ):
            value = raw.get(field)
            if value is not None:
                frame[field] = value
        raw_data = raw.get("data") or {}
        if raw_data:
            frame["data"] = dict(raw_data)

        shader_hash = raw_data.get("shader_hash")
        if shader_hash and not frame.get("package"):
            frame["package"] = (
                shader_hash if shader_hash.startswith("shader_") else f"shader_{shader_hash}"
            )
        if not frame.get("module") and frame.get("package"):
            frame["module"] = frame["package"]
        group = raw_data.get("shader_group")
        if isinstance(group, str) and group and not frame.get("filename"):
            frame["filename"] = group

        frame.setdefault("data", {})
        frame["data"].setdefault("symbolicator_status", "symbolicated")
        frame.setdefault("in_app", True)
        normalized.append(frame)
    return normalized


# `ErrorEvent.extract_metadata` cuts the exception type at this length.
_MAX_EXCEPTION_TYPE_LENGTH = 128
_MAX_CUDA_EXCEPTION_LENGTH = 40
_MAX_CUDA_SOURCE_LENGTH = 60

# A coredump doesn't record its Xid. These are the ones observed on R580, R590 and R620.
# One crash can have a different name on each driver (R580: `ILLEGAL_ADDRESS` and
# `INVALID_PC`; R590: `MMU_FAULT` and `PC_OVERFLOW`). Left out, as they came with
# different Xids: `ILLEGAL_INSTRUCTION`, `ILLEGAL_INSTR_ENCODING`,
# `INVALID_ADDRESS_SPACE` and `OUT_OF_RANGE_ADDRESS`.
_CUDA_EXCEPTION_XID = {
    "WARP_ILLEGAL_ADDRESS": 31,
    "WARP_MMU_FAULT": 31,
    "WARP_MISALIGNED_ADDRESS": 13,
    "WARP_INVALID_PC": 43,
    "WARP_PC_OVERFLOW": 43,
    "WARP_ASSERT": 43,
}

_CUDA_CONTEXT_FIELDS = (
    "kernel_mangled",
    "error_pc_valid",
    "kernel_offset",
    "module_signature",
    "pc_source",
    "device",
    "sm",
    "warp",
    "lane",
    "grid_id",
    "faulting_warps",
)


def _cuda_location(prefix: str, kernel: str, source: str | None, limit: int) -> str:
    """`<prefix><kernel> (<source>)`, shortening the kernel so the line is never cut."""
    if source and len(source) > _MAX_CUDA_SOURCE_LENGTH:
        source = "…" + source[1 - _MAX_CUDA_SOURCE_LENGTH :]
    suffix = f" ({source})" if source else ""
    room = limit - len(prefix) - len(suffix)
    if len(kernel) > room and kernel.endswith(")"):
        depth = 0
        for i in range(len(kernel) - 1, 0, -1):
            depth += (kernel[i] == ")") - (kernel[i] == "(")
            if depth == 0:
                kernel = kernel[:i]
                break
    if len(kernel) > room:
        tail = room // 3
        kernel = kernel[: room - tail - 1] + "…" + kernel[len(kernel) - tail :]
    return f"{prefix}{kernel}{suffix}"


def _cuda_source(filename: Any, line: Any) -> str | None:
    return to_single_line_str(f"{filename}:{line}") if filename and line else None


def _cuda_coords(value: Any) -> str | None:
    return f"({','.join(str(v) for v in value)})" if value else None


def _reported_xid(gpu_ctx: Mapping[str, Any], tags: Mapping[str, str]) -> int | None:
    for value in (gpu_ctx.get("xid"), tags.get("gpu.xid"), tags.get("xid")):
        try:
            xid = int(str(value))
        except ValueError:
            continue
        if 1 <= xid <= 999:
            return xid
    return None


def _apply_cuda_symbolication(
    data: MutableMapping[str, Any], response: Mapping[str, Any]
) -> MutableMapping[str, Any]:
    """Builds everything before touching `data`, so a malformed response leaves the
    event as it was."""
    fault = response.get("fault") or {}
    gpu_state = response.get("gpu_state") or {}
    cuda = response.get("cuda") or {}
    category = response.get("fault_category") or "unknown"
    exception_name = fault.get("type")
    exception = (fault.get("code") or "").removeprefix("CUDBG_EXCEPTION_")
    kernel = to_single_line_str(cuda.get("kernel") or "")
    source = _cuda_source(cuda.get("file"), cuda.get("line"))
    block, thread = _cuda_coords(cuda.get("block")), _cuda_coords(cuda.get("thread"))

    contexts = dict(data.get("contexts") or {})
    gpu_ctx = dict(contexts.get("gpu") or {})
    gpu_ctx["api_type"] = gpu_state.get("api") or "CUDA"
    if gpu_state.get("device_name"):
        gpu_ctx["name"] = gpu_state["device_name"]
    if gpu_state.get("sm_arch"):
        gpu_ctx["sm_arch"] = gpu_state["sm_arch"]

    tags = dict(_merge_tags(data.get("tags"), {}))
    xid, xid_source = _reported_xid(gpu_ctx, tags), "reported"
    if xid is None:
        xid, xid_source = _CUDA_EXCEPTION_XID.get(exception), "inferred"

    frames = _normalize_gpu_frames(response.get("frames") or [])
    signature, sm_arch = cuda.get("module_signature"), gpu_state.get("sm_arch")
    package = " ".join(filter(None, ("cubin", signature, sm_arch and f"({sm_arch})")))
    for frame in frames:
        frame["package"] = package
        if not frame.get("function"):
            frame["data"]["symbolicator_status"] = "missing_symbol"

    if kernel:
        offset = cuda.get("kernel_offset")
        exc_type = _cuda_location(
            f"CUDA {truncatechars(exception_name or 'crash', _MAX_CUDA_EXCEPTION_LENGTH)} in ",
            kernel,
            source or (f"pc+{offset}" if offset else None),
            _MAX_EXCEPTION_TYPE_LENGTH,
        )
        culprit: str | None = _cuda_location("", kernel, source, MAX_CULPRIT_LENGTH)
    else:
        exc_type = to_single_line_str(response.get("title") or f"CUDA {exception_name or 'crash'}")
        # The faulting PC is in no function: blame the innermost caller that is.
        culprit = next(
            (
                _cuda_location(
                    "",
                    to_single_line_str(frame["function"]),
                    _cuda_source(frame.get("filename"), frame.get("lineno")),
                    MAX_CULPRIT_LENGTH,
                )
                for frame in reversed(frames)
                if frame.get("function")
            ),
            None,
        )

    subtitle_parts = (
        exception_name,
        " ".join(filter(None, (block and f"block {block}", thread and f"thread {thread}"))),
        gpu_ctx.get("name"),
        gpu_ctx.get("driver_version") and f"driver {gpu_ctx['driver_version']}",
    )

    crash_ctx = {
        "type": "gpu_crash",
        "fault_category": category,
        "fault_type": exception_name,
        "fault_code": fault.get("code"),
        "kernel": kernel,
        "source": source,
        # Asserts have no valid error PC: teapot then takes the offset from `pc`.
        "error_pc": cuda.get("error_pc") if cuda.get("error_pc_valid") else None,
        "pc": cuda.get("pc") or _faulted_frame(response).get("instruction_addr"),
        "block": block,
        "thread": thread,
        "xid": xid,
        "xid_source": xid_source if xid else None,
        "status": response.get("status"),
        "handler": response.get("handler"),
        "decode_time_ms": response.get("decode_time_ms"),
        "warnings": response.get("warnings") or None,
        **{field: cuda.get(field) for field in _CUDA_CONTEXT_FIELDS},
    }
    contexts["gpu"] = gpu_ctx
    contexts["gpu_crash"] = {k: v for k, v in crash_ctx.items() if v is not None and v != ""}

    gpu_tags = {
        "gpu.fault_category": category,
        "gpu.fault_type": exception_name or "Unknown",
        "cuda.exception": exception,
        "cuda.kernel": kernel,
        "cuda.xid": xid,
        "cuda.xid_source": xid and xid_source,
        "cuda.sm_arch": sm_arch,
        "gpu.device": gpu_ctx.get("name"),
        "gpu.driver": gpu_ctx.get("driver_version"),
        "gpu.api": gpu_ctx["api_type"],
        "gpu.uuid": tags.get("gpu.uuid") or gpu_ctx.get("uuid"),
    }
    update: dict[str, Any] = {
        "platform": "native",
        "level": "fatal",
        "type": "error",
        "fingerprint": list(response.get("fingerprint") or [])
        or ["cuda", category, exception or "unknown"],
        "exception": {
            "values": [
                {
                    "type": exc_type,
                    "value": " · ".join(str(part) for part in subtitle_parts if part) or category,
                    "stacktrace": {"frames": frames},
                    "mechanism": {"type": "gpu_crash", "handled": False},
                }
            ]
        },
        "contexts": contexts,
        "tags": _merge_tags(
            tags,
            {k: truncatechars(str(v), MAX_TAG_VALUE_LENGTH) for k, v in gpu_tags.items() if v},
        ),
    }
    if culprit:
        update["culprit"] = culprit
    data.update(update)

    metrics.incr(
        "process.gpu.event.symbolicated", tags={"fault_category": category, "handler": "cuda"}
    )
    return data
