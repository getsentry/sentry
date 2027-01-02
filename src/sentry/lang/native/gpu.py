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

# The dumps teapot decodes: Aftermath `.nv-gpudmp` and CUDA `.nvcudmp`.
GPU_CRASH_DUMP_TYPES = ("event.nv_gpudmp", "event.nv_cudmp")

CUDA_HANDLER = "cuda"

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


# What the error event type keeps of an exception's type, which is the issue title.
_MAX_EXCEPTION_TYPE_LENGTH = 128


def _fit_function(prefix: str, function: str, suffix: str, limit: int) -> str:
    """`<prefix><function><suffix>` in `limit` characters, by shortening the function.

    A C++ name can be longer than the title by itself. Cutting the line at its end
    loses what follows the name (the source line) and the end of the name, which is
    the function's own part of it. The middle of the name goes instead.
    """
    room = limit - len(prefix) - len(suffix)
    if len(function) > room >= 8:
        tail = room // 3
        function = f"{function[: room - tail - 1]}…{function[len(function) - tail :]}"
    return truncatechars(f"{prefix}{function}{suffix}", limit)


def _cuda_coordinates(value: Any) -> str | None:
    """`[5, 0, 0]` as CUDA writes a block or a thread index: `(5,0,0)`."""
    if not isinstance(value, (list, tuple)) or not value:
        return None
    return f"({','.join(str(v) for v in value)})"


def _apply_cuda_symbolication(
    data: MutableMapping[str, Any], response: Mapping[str, Any]
) -> MutableMapping[str, Any]:
    """Write teapot's decode of a CUDA core dump into the event.

    A CUDA fault is in a kernel, a function that runs on the GPU as many threads
    in blocks. The event says which kernel and function, where in the source, and
    which thread of which block, in place of the shader and pipeline that an
    Aftermath decode names. Everything is built before `data` is touched.
    """
    fault = response.get("fault") or {}
    focus = fault.get("focus") or {}
    gpu_state = response.get("gpu_state") or {}
    category = response.get("fault_category") or "unknown"
    fault_type = fault.get("type")
    fault_code = fault.get("code")
    # Only a frame teapot marked: CUDA frames run from the kernel inwards, so the
    # first frame is the kernel, and a warp that stopped with no exception has
    # no faulted frame at all.
    faulted = _faulted_frame(response, marked_only=True)

    kernel = to_single_line_str(fault.get("kernel") or "") or None
    # teapot names the function whenever it can blame one. A frame is no substitute:
    # without a stack teapot sends a placeholder frame whose function is a label.
    function = to_single_line_str(fault.get("function") or "") or None
    source = None
    if faulted.get("filename") and faulted.get("lineno"):
        source = to_single_line_str(f"{faulted['filename']}:{faulted['lineno']}")
    block = _cuda_coordinates(focus.get("block"))
    thread = _cuda_coordinates(focus.get("thread"))
    message = fault.get("message")

    contexts = dict(data.get("contexts") or {})
    gpu_ctx = dict(contexts.get("gpu") or {})
    gpu_ctx["api_type"] = gpu_state.get("api") or "CUDA"
    if gpu_state.get("device_name"):
        gpu_ctx["name"] = gpu_state["device_name"]
    if gpu_state.get("sm_arch"):
        gpu_ctx["sm_arch"] = gpu_state["sm_arch"]
    # The dump is from the GPU that faulted and records the driver that wrote it,
    # so its values replace what the SDK reported, as for an Aftermath dump.
    dump_driver = gpu_state.get("driver_version")
    if isinstance(dump_driver, str) and dump_driver:
        gpu_ctx["driver_version"] = dump_driver
    gpu_ctx.setdefault("type", "gpu")

    crash_ctx = {
        "type": "gpu_crash",
        "fault_category": category,
        "fault_type": fault_type,
        "fault_code": fault_code,
        "kernel": kernel,
        "function": function,
        # teapot leaves the symbol out when the function it blames is not the one
        # the fault's address is in; the faulted frame's symbol is another function's.
        "symbol": fault.get("symbol"),
        "function_offset": fault.get("function_offset"),
        "source": source,
        "message": to_single_line_str(message) if isinstance(message, str) and message else None,
        # `pc_source` says whether the hardware reported the address or it is where
        # the lane stopped; `lane_pc` is given when the two differ.
        "faulting_pc": fault.get("pc"),
        "pc_source": fault.get("pc_source"),
        "lane_pc": fault.get("lane_pc"),
        "faulting_warps": fault.get("faulting_warps"),
        "module_signature": fault.get("module_signature"),
        "device_type": gpu_state.get("device_type"),
        "cuda_version": gpu_state.get("cuda_version"),
        "grid_id": focus.get("grid"),
        "grid_dim": _cuda_coordinates(fault.get("grid_dim")),
        "block_dim": _cuda_coordinates(fault.get("block_dim")),
        "block": block,
        "thread": thread,
        "device": focus.get("device"),
        "sm": focus.get("sm"),
        "warp": focus.get("warp"),
        "lane": focus.get("lane"),
        "status": response.get("status"),
        "handler": response.get("handler"),
        "sdk_version": response.get("sdk_version"),
        "decode_time_ms": response.get("decode_time_ms"),
        "warnings": response.get("warnings") or None,
    }
    contexts["gpu"] = gpu_ctx
    contexts["gpu_crash"] = {k: v for k, v in crash_ctx.items() if v is not None and v != ""}

    position = " ".join(
        part for part in (block and f"block {block}", thread and f"thread {thread}") if part
    )
    title = to_single_line_str(response.get("title") or f"CUDA {fault_type or 'fault'}")
    if function and title.endswith(function):
        title = _fit_function(title[: -len(function)], function, "", _MAX_EXCEPTION_TYPE_LENGTH)
    # The issue title is the exception's type and value joined, and teapot's title
    # already has the fault type in it.
    subtitle_parts = (
        fault_type if fault_type and fault_type not in title else None,
        position,
        gpu_ctx.get("name"),
        gpu_ctx.get("driver_version") and f"driver {gpu_ctx['driver_version']}",
    )

    gpu_tags = {
        "gpu.fault_category": category,
        "gpu.fault_type": fault_type or "Unknown",
        "gpu.device": gpu_ctx.get("name"),
        "gpu.driver": gpu_ctx.get("driver_version"),
        "gpu.api": gpu_ctx["api_type"],
        "cuda.exception": (fault_code or "").removeprefix("CUDBG_EXCEPTION_"),
        "cuda.kernel": kernel,
        "cuda.function": function,
        "cuda.sm_arch": gpu_state.get("sm_arch"),
        "cuda.version": gpu_state.get("cuda_version"),
    }

    update: dict[str, Any] = {
        "platform": "native",
        "level": "fatal",
        "type": "error",
        "fingerprint": list(response.get("fingerprint") or []) or ["cuda", category],
        "exception": {
            "values": [
                {
                    "type": title,
                    "value": " · ".join(str(part) for part in subtitle_parts if part) or category,
                    "stacktrace": {"frames": _normalize_gpu_frames(response.get("frames") or [])},
                    "mechanism": {"type": "gpu_crash", "handled": False},
                }
            ]
        },
        "contexts": contexts,
        "tags": _merge_tags(
            data.get("tags"),
            {k: truncatechars(str(v), MAX_TAG_VALUE_LENGTH) for k, v in gpu_tags.items() if v},
        ),
    }
    if function:
        update["culprit"] = _fit_function(
            "", function, f" ({source})" if source else "", MAX_CULPRIT_LENGTH
        )
    data.update(update)

    metrics.incr(
        "process.gpu.event.symbolicated", tags={"fault_category": category, "handler": CUDA_HANDLER}
    )
    return data


def _faulted_frame(response: Mapping[str, Any], marked_only: bool = False) -> dict[str, Any]:
    """The frame of the shader that faulted, which teapot marks with `data.faulted`.

    The frames follow the order of the active shaders. Without a mark, the first
    frame is the faulted one on a hang, but on a page fault it can be any shader
    that was running, so there is none. `marked_only` leaves that guess out.
    """
    frames = [frame for frame in response.get("frames") or [] if isinstance(frame, dict)]
    for frame in frames:
        if (frame.get("data") or {}).get("faulted") is True:
            return frame
    if marked_only or not frames or response.get("fault_category") == "page_fault":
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
            "symbol",
            "symbol_addr",
            "module",
            "package",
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

        if frame.get("function"):
            frame.setdefault("data", {}).setdefault("symbolicator_status", "symbolicated")
        frame.setdefault("in_app", True)
        normalized.append(frame)
    return normalized
