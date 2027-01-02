from __future__ import annotations

import logging
import posixpath
from collections.abc import Callable, Mapping, MutableMapping, Sequence
from functools import partial
from typing import Any

import sentry_sdk
from symbolic.debuginfo import normalize_debug_id
from symbolic.exceptions import ParseDebugIdError

from sentry import features, options
from sentry.lang.java import processing as java_processing
from sentry.lang.java.utils import JAVA_PLATFORMS, has_proguard_file
from sentry.lang.javascript import processing as javascript_processing
from sentry.lang.javascript.utils import JAVASCRIPT_PLATFORMS
from sentry.lang.native.error import SymbolicationFailed, write_error
from sentry.lang.native.flamegraphs import (
    MAX_SYMBOLICATION_FRAMES,
    FlamegraphExpansionLimitExceeded,
    Flamegraphs,
    FlamegraphSymbolicationInput,
    Stacktrace,
    expand_inline_frames,
)
from sentry.lang.native.symbolicator import FrameOrder, Symbolicator, SymbolicatorFunction
from sentry.lang.native.utils import (
    get_event_attachment,
    get_os_from_event,
    has_native_stacktraces,
    image_name,
    is_applecrashreport_event,
    is_minidump_event,
    is_native_event,
    is_native_image,
    is_native_platform,
    native_images_from_data,
    signal_from_data,
)
from sentry.models.eventerror import EventErrorType
from sentry.models.project import Project
from sentry.options.rollout import in_random_rollout
from sentry.stacktraces.functions import trim_function_name
from sentry.stacktraces.processing import StacktraceInfo, find_stacktraces_in_data
from sentry.utils import metrics
from sentry.utils.in_app import is_known_third_party, is_optional_package
from sentry.utils.safe import get_path, set_path, setdefault_path, trim

logger = logging.getLogger(__name__)


IMAGE_STATUS_FIELDS = frozenset(("unwind_status", "debug_status"))

# Attachment type used for minidump files
MINIDUMP_ATTACHMENT_TYPE = "event.minidump"

# Attachment type used for Apple Crash Reports
APPLECRASHREPORT_ATTACHMENT_TYPE = "event.applecrashreport"

# Rules for rewriting the debug file of the first module
# in an Electron minidump.
#
# Such minidumps frequently contain root modules
# with nonsensical debug file names, which results from packagers like
# electron-forge. Consequently, the module won't be found on the official
# Electron symbol source.
#
# To fix this, we rewrite the debug file name of the first module
# according to these rules for Electron minidumps before doing the lookup.
# The rules are tried in order and only the first that matches is applied.
#
# The rewrites we perform are as follows:
#
# * /PATH/TO/FILE Framework -> /PATH/TO/Electron Framework
# * /PATH/TO/FILE Helper (FOOBAR) -> /PATH/TO/Electron Helper (FOOBAR)
# * /PATH/TO/FILE.exe.pdb -> /PATH/TO/electron.exe.pdb
# * /PATH/TO/FILE -> /PATH/TO/electron
#
# These were determined by examining logs of successful downloads from the Electron symbol
# source.
#
# The rewriting itself is performed by Symbolicator. We can't do it before
# because we only gain access to the modules contained in the minidump
# during stackwalking.
#
# NOTE: These regexes and replacement strings are written in the syntax the Rust regex crate accepts!
ELECTRON_FIRST_MODULE_REWRITE_RULES = [
    {"from": "[^/\\\\]+ (?<suffix>Framework|Helper( \\(.+\\))?)$", "to": "Electron $suffix"},
    {"from": "[^/\\\\]+\\.exe\\.pdb$", "to": "electron.exe.pdb"},
    {"from": "[^/\\\\]+$", "to": "electron"},
]


def _merge_frame(
    new_frame: dict[str, Any], symbolicated: Mapping[str, Any], platform: str = "native"
) -> None:
    # il2cpp events which have the "csharp" platform have good (C#) names
    # coming from the SDK, we do not want to override those with bad (mangled) C++ names.
    if platform != "csharp" and symbolicated.get("function"):
        raw_func = trim(symbolicated["function"], 256)
        func = trim(trim_function_name(symbolicated["function"], platform), 256)

        # if function and raw function match, we can get away without
        # storing a raw function
        if func == raw_func:
            new_frame["function"] = raw_func
        # otherwise we store both
        else:
            new_frame["raw_function"] = raw_func
            new_frame["function"] = func
    if symbolicated.get("instruction_addr"):
        new_frame["instruction_addr"] = symbolicated["instruction_addr"]
    if symbolicated.get("function_id"):
        new_frame["function_id"] = symbolicated["function_id"]
    if symbolicated.get("symbol"):
        new_frame["symbol"] = symbolicated["symbol"]
    if symbolicated.get("abs_path"):
        new_frame["abs_path"] = symbolicated["abs_path"]
        new_frame["filename"] = posixpath.basename(symbolicated["abs_path"])
    if symbolicated.get("filename"):
        new_frame["filename"] = symbolicated["filename"]
    if symbolicated.get("lineno"):
        new_frame["lineno"] = symbolicated["lineno"]
    if symbolicated.get("colno"):
        new_frame["colno"] = symbolicated["colno"]
    # similarly as with `function` above, we do want to retain the original "package".
    if platform != "csharp" and symbolicated.get("package"):
        new_frame["package"] = symbolicated["package"]
    if symbolicated.get("trust"):
        new_frame["trust"] = symbolicated["trust"]
    if symbolicated.get("pre_context"):
        new_frame["pre_context"] = symbolicated["pre_context"]
    if symbolicated.get("context_line") is not None:
        new_frame["context_line"] = symbolicated["context_line"]
    if symbolicated.get("post_context"):
        new_frame["post_context"] = symbolicated["post_context"]
    if symbolicated.get("source_link"):
        new_frame["source_link"] = symbolicated["source_link"]
    if symbolicated.get("vars"):
        new_frame["vars"] = symbolicated["vars"]
    if symbolicated.get("file_revision"):
        new_frame["file_revision"] = symbolicated["file_revision"]

    addr_mode = symbolicated.get("addr_mode")
    if addr_mode is None:
        new_frame.pop("addr_mode", None)
    else:
        new_frame["addr_mode"] = addr_mode

    if symbolicated.get("status"):
        frame_meta = new_frame.setdefault("data", {})
        frame_meta["symbolicator_status"] = symbolicated["status"]


def _handle_image_status(
    status: str, image: dict[str, Any], os: str | None, data: MutableMapping[str, Any]
) -> None:
    if status in ("found", "unused"):
        return
    elif status == "unsupported":
        error = SymbolicationFailed(type=EventErrorType.NATIVE_UNSUPPORTED_DSYM)
    elif status == "missing":
        package = image.get("code_file")
        if not package:
            return
        # TODO(mitsuhiko): This check seems wrong?  This call seems to
        # mirror the one in the ios symbol server support.  If we change
        # one we need to change the other.
        if is_known_third_party(package, os):
            return

        # FIXME(swatinem): .NET never had debug images before, and it is possible
        # to send fully symbolicated events from the SDK.
        # Updating to an SDK that does send images would otherwise trigger these
        # errors all the time if debug files were missing, even though the event
        # was already fully symbolicated on the client.
        # We are just completely filtering out these errors here. Ideally, we
        # would rather do this selectively, only for images that were referenced
        # from non-symbolicated frames.
        if image.get("type") == "pe_dotnet":
            return

        if is_optional_package(package):
            error = SymbolicationFailed(type=EventErrorType.NATIVE_MISSING_OPTIONALLY_BUNDLED_DSYM)
        else:
            error = SymbolicationFailed(type=EventErrorType.NATIVE_MISSING_DSYM)
    elif status == "malformed":
        error = SymbolicationFailed(type=EventErrorType.NATIVE_BAD_DSYM)
    elif status == "too_large":
        error = SymbolicationFailed(type=EventErrorType.FETCH_TOO_LARGE)
    elif status == "fetching_failed":
        error = SymbolicationFailed(type=EventErrorType.FETCH_GENERIC_ERROR)
    elif status == "timeout":
        error = SymbolicationFailed(type=EventErrorType.FETCH_TIMEOUT)
    elif status == "other":
        error = SymbolicationFailed(type=EventErrorType.UNKNOWN_ERROR)
    else:
        logger.error("Unknown status: %s", status)
        return

    error.image_arch = image.get("arch")
    error.image_path = image.get("code_file")
    error.image_name = image_name(image.get("code_file"))
    error.image_uuid = image.get("debug_id")

    write_error(error, data)


def _merge_image(
    raw_image: dict[str, Any],
    complete_image: Mapping[str, Any],
    os: str | None,
    data: MutableMapping[str, Any],
) -> None:
    statuses = set()

    # Set image data from symbolicator as symbolicator might know more
    # than the SDK, especially for minidumps
    for k, v in complete_image.items():
        if k in IMAGE_STATUS_FIELDS:
            statuses.add(v)
        if not (v is None or (v == "unknown" and k in ("arch", "type"))):
            raw_image[k] = v

    for status in set(statuses):
        _handle_image_status(status, raw_image, os, data)


def _handle_response_status(
    event_data: MutableMapping[str, Any], response_json: Mapping[str, Any]
) -> bool | None:
    if not response_json:
        error = SymbolicationFailed(type=EventErrorType.NATIVE_INTERNAL_FAILURE)
    elif response_json["status"] == "completed":
        return True
    elif response_json["status"] == "failed":
        error = SymbolicationFailed(
            message=response_json.get("message") or None,
            type=EventErrorType.NATIVE_SYMBOLICATOR_FAILED,
        )
    else:
        logger.error("Unexpected symbolicator status: %s", response_json["status"])
        error = SymbolicationFailed(type=EventErrorType.NATIVE_INTERNAL_FAILURE)

    write_error(error, event_data)
    return None


def _merge_system_info(data: dict[str, Any], system_info: Mapping[str, Any]) -> None:
    set_path(data, "contexts", "os", "type", value="os")  # Required by "get_os_from_event"

    os_name = system_info.get("os_name")
    os_version = system_info.get("os_version")
    os_build = system_info.get("os_build")

    if os_version:
        setdefault_path(data, "contexts", "os", "version", value=os_version)
    if os_build:
        setdefault_path(data, "contexts", "os", "build", value=os_build)
    if os_name and not os_version and not os_build:
        setdefault_path(data, "contexts", "os", "raw_description", value=os_name)
    elif os_name:
        setdefault_path(data, "contexts", "os", "name", value=os_name)

    set_path(data, "contexts", "device", "type", value="device")
    setdefault_path(data, "contexts", "device", "arch", value=system_info.get("cpu_arch"))

    device_model = system_info.get("device_model")
    if device_model:
        setdefault_path(data, "contexts", "device", "model", value=device_model)


def _merge_full_response(data: dict[str, Any], response: Mapping[str, Any]) -> None:
    data["platform"] = "native"
    # Specifically for Unreal events: Do not overwrite the level as it has already been set in Relay when merging the context.
    if response.get("crashed") is not None and data.get("level") is None:
        data["level"] = "fatal" if response["crashed"] else "info"

    if response.get("system_info"):
        _merge_system_info(data, response["system_info"])

    os = get_os_from_event(data)

    images: list[dict[str, Any]] = []
    set_path(data, "debug_meta", "images", value=images)

    for complete_image in response["modules"]:
        image: dict[str, Any] = {}
        _merge_image(image, complete_image, os, data)
        images.append(image)

    # Extract the crash reason and infos
    data_exception = get_path(data, "exception", "values", 0)
    if response.get("assertion"):
        data_exception["value"] = "Assertion Error: {}".format(response["assertion"])
    elif response.get("crash_details"):
        data_exception["value"] = response["crash_details"]
    elif response.get("crash_reason"):
        data_exception["value"] = "Fatal Error: {}".format(response["crash_reason"])
    else:
        # We're merging a full response, so there was no initial payload
        # submitted. Assuming that this still contains the placeholder, remove
        # it rather than showing a default value.
        data_exception.pop("value", None)

    if response.get("crash_reason"):
        data_exception["type"] = response["crash_reason"]

    data_threads: list[dict[str, Any]] = []
    if response["stacktraces"]:
        data["threads"] = {"values": data_threads}
    else:
        logger.info("minidump has no thread list", extra={"response": response})
        error = SymbolicationFailed(
            message="minidump has no thread list", type=EventErrorType.NATIVE_SYMBOLICATOR_FAILED
        )
        write_error(error, data)

    for complete_stacktrace in response["stacktraces"]:
        is_requesting = complete_stacktrace.get("is_requesting")
        thread_id = complete_stacktrace.get("thread_id")
        thread_name = complete_stacktrace.get("thread_name")

        data_thread = {"id": thread_id}
        if thread_name:
            data_thread["name"] = thread_name

        if is_requesting:
            if response.get("crashed"):
                data_thread["crashed"] = True
            else:
                data_thread["current"] = True
        data_threads.append(data_thread)

        if is_requesting:
            data_exception["thread_id"] = thread_id
            data_stacktrace = data_exception.setdefault("stacktrace", {})
            data_stacktrace["frames"] = []
        else:
            data_thread["stacktrace"] = data_stacktrace = {"frames": []}

        if complete_stacktrace.get("registers"):
            data_stacktrace["registers"] = complete_stacktrace["registers"]

        for complete_frame in reversed(complete_stacktrace["frames"]):
            new_frame: dict[str, Any] = {}
            _merge_frame(new_frame, complete_frame)
            data_stacktrace["frames"].append(new_frame)


def process_minidump(symbolicator: Symbolicator, data: Any) -> Any:
    minidump = get_event_attachment(data, MINIDUMP_ATTACHMENT_TYPE)
    if not minidump:
        logger.error("Missing minidump for minidump event")
        return

    # We do module rewriting only for Electron minidumps.
    # See the documentation of `ELECTRON_FIRST_MODULE_REWRITE_RULES`.
    #
    # Electron minidumps can be detected via the "prod" key in the
    # "crashpad" context.
    if get_path(data, "contexts", "crashpad", "prod") == "Electron":
        rewrite_first_module = ELECTRON_FIRST_MODULE_REWRITE_RULES
    else:
        rewrite_first_module = []

    metrics.incr("process.native.symbolicate.request")
    response = symbolicator.process_minidump(data.get("platform"), minidump, rewrite_first_module)

    if _handle_response_status(data, response):
        _merge_full_response(data, response)

        # Emit Apple symbol stats
        apple_symbol_stats = response.get("apple_symbol_stats")
        if apple_symbol_stats:
            try:
                emit_apple_symbol_stats(apple_symbol_stats, data)
            except Exception as e:
                sentry_sdk.capture_exception(e)

    return data


def process_applecrashreport(symbolicator: Symbolicator, data: Any) -> Any:
    report = get_event_attachment(data, APPLECRASHREPORT_ATTACHMENT_TYPE)
    if not report:
        logger.error("Missing applecrashreport for event")
        return

    metrics.incr("process.native.symbolicate.request")
    response = symbolicator.process_applecrashreport(data.get("platform"), report)

    if _handle_response_status(data, response):
        _merge_full_response(data, response)

        # Emit Apple symbol stats
        apple_symbol_stats = response.get("apple_symbol_stats")
        if apple_symbol_stats:
            try:
                emit_apple_symbol_stats(apple_symbol_stats, data)
            except Exception as e:
                sentry_sdk.capture_exception(e)

    return data


def _handles_frame(data: Mapping[str, Any], frame: Mapping[str, Any] | None) -> bool:
    if not frame:
        return False

    if get_path(frame, "data", "symbolicator_status") is not None:
        return False

    # TODO: Consider ignoring platform
    platform = frame.get("platform") or data.get("platform")
    return is_native_platform(platform) and frame.get("instruction_addr") is not None


def get_frames_for_symbolication(
    frames: Sequence[Mapping[str, Any]],
    data: Mapping[str, Any],
    modules: Sequence[Mapping[str, Any]],
    adjustment: str | None = None,
) -> list[dict[str, Any]]:
    modules_by_debug_id = None
    rv = []
    adjustment = adjustment or "auto"

    for frame in reversed(frames):
        if not _handles_frame(data, frame):
            continue
        s_frame = dict(frame)

        if adjustment == "none":
            s_frame["adjust_instruction_addr"] = False

        # validate and expand addressing modes.  If we can't validate and
        # expand it, we keep None which is absolute.  That's not great but
        # at least won't do damage.
        addr_mode = s_frame.pop("addr_mode", None)
        sanitized_addr_mode: str | None = None

        # None and abs mean absolute addressing explicitly.
        if addr_mode in (None, "abs"):
            pass
        # this is relative addressing to module by index or debug id.
        elif addr_mode.startswith("rel:"):
            arg = addr_mode[4:]
            idx = None

            if modules_by_debug_id is None:
                modules_by_debug_id = {x.get("debug_id"): idx for idx, x in enumerate(modules)}
            try:
                idx = modules_by_debug_id.get(normalize_debug_id(arg))
            except ParseDebugIdError:
                pass

            if idx is None and arg.isdigit():
                idx = int(arg)

            if idx is not None:
                sanitized_addr_mode = "rel:%d" % idx

        if sanitized_addr_mode is not None:
            s_frame["addr_mode"] = sanitized_addr_mode
        rv.append(s_frame)

    if len(rv) > 0:
        first_frame = rv[0]
        if adjustment == "all":
            first_frame["adjust_instruction_addr"] = True
        elif adjustment == "all_but_first":
            first_frame["adjust_instruction_addr"] = False

    return rv


def _flamegraph_caller_frame_ids(nodes: list[dict[str, Any]]) -> set[int]:
    # As in Relay's culprit selection, we know this is a return address only if
    # every sample continues into a callee. Repeated child references count once.
    callers: set[int] = set()
    endpoints: set[int] = set()
    for node in nodes:
        frame_id = node["frame_id"]
        if frame_id >= MAX_SYMBOLICATION_FRAMES or frame_id in endpoints:
            continue

        children = node.get("children")
        if not children:
            endpoints.add(frame_id)
            continue

        if len(children) == 1:
            child_samples = nodes[children[0]]["sample_count"]
        else:
            child_samples = sum(nodes[child]["sample_count"] for child in set(children))

        if child_samples == node["sample_count"]:
            callers.add(frame_id)
        else:
            endpoints.add(frame_id)

    # Each frame gets one lookup. Preserve the sampled address if any sample ends here.
    return callers - endpoints


def _get_flamegraph_stacktraces(payload: dict[str, Any]) -> FlamegraphSymbolicationInput:
    frame_ids = []
    stacktraces: list[Stacktrace] = []
    original_modules = payload.get("debug_meta", {}).get("images", [])
    modules: list[dict[str, object]] = []
    module_indices: dict[int, int] = {}
    for index, image in enumerate(original_modules):
        if is_native_image(image):
            module_indices[index] = len(modules)
            modules.append(image)
    if not modules:
        return FlamegraphSymbolicationInput(modules=[], frame_ids=[], stacktraces=[])
    caller_ids = _flamegraph_caller_frame_ids(payload["nodes"])
    for frame_id, frame in enumerate(payload["frames"][:MAX_SYMBOLICATION_FRAMES]):
        adjustment = "all" if frame_id in caller_ids else "none"
        frames = get_frames_for_symbolication(
            [frame], payload, original_modules, adjustment=adjustment
        )
        if not frames:
            continue
        # Resolve against the captured image table before remapping to the filtered request.
        addr_mode = frames[0].get("addr_mode")
        if frame.get("addr_mode", "").startswith("rel:") and addr_mode is None:
            continue
        if addr_mode is not None:
            module_index = module_indices.get(int(addr_mode[4:]))
            if module_index is None:
                continue
            frames[0]["addr_mode"] = f"rel:{module_index}"
        frame_ids.append(frame_id)
        stacktraces.append({"frames": frames})
    return FlamegraphSymbolicationInput(
        modules=modules, frame_ids=frame_ids, stacktraces=stacktraces
    )


def _merge_flamegraph_frames(
    payload: dict[str, Any], frame_ids: list[int], stacktraces: list[dict[str, Any]]
) -> dict[str, Any]:
    output = {**payload, "frames": list(payload["frames"])}
    chains = {}
    for frame_id, stacktrace in zip(frame_ids, stacktraces):
        original = payload["frames"][frame_id]
        resolved = stacktrace.get("frames", [])
        if not resolved or any(
            frame.get("status") not in (None, "symbolicated") for frame in resolved
        ):
            continue
        chain = []
        for position, frame in enumerate(resolved):
            merged = dict(original) if position == 0 else {}
            # Inlined functions live in the captured frame's binary, so they share its platform
            # and in-app classification, as they do in event stack traces.
            for field in ("platform", "in_app"):
                if field in original:
                    merged[field] = original[field]
            if "data" in merged:
                merged["data"] = dict(merged["data"])
            _merge_frame(merged, frame, original.get("platform", payload["platform"]))
            # Symbolicator may adjust addresses or normalize relative addressing modes.
            # The diagnostic must retain its captured symbolication inputs.
            merged["instruction_addr"] = original["instruction_addr"]
            if "addr_mode" in original:
                merged["addr_mode"] = original["addr_mode"]
            else:
                merged.pop("addr_mode", None)
            if position == 0:
                output["frames"][frame_id] = merged
                chain.append(frame_id)
            else:
                chain.append(len(output["frames"]))
                output["frames"].append(merged)
        chains[frame_id] = chain
    output["nodes"] = expand_inline_frames(payload["nodes"], chains)
    output["_symbolication"] = {"status": "completed"}
    return output


def process_native_stacktraces(symbolicator: Symbolicator, data: Any) -> Any:
    event_changed = _process_native_event_stacktraces(symbolicator, data)
    attachments_changed = _process_flamegraphs(symbolicator, data)
    return data if event_changed or attachments_changed else None


def _process_flamegraphs(symbolicator: Symbolicator, data: Any) -> bool:
    # Imported at invocation time to avoid the symbolication task's processing import cycle.
    from sentry.tasks.symbolication import SymbolicationTimeout

    attachments_changed = False
    try:
        flamegraphs = Flamegraphs(symbolicator.project, data)
        for attachment_index, payload in flamegraphs.get_flamegraphs():
            reason = "processing_error"
            try:
                get_stacktraces: Callable[[dict[str, Any]], FlamegraphSymbolicationInput]
                process: Callable[..., dict[str, Any]]
                merge_frames: Callable[
                    [dict[str, Any], list[int], list[dict[str, Any]]], dict[str, Any]
                ]
                if payload["platform"] in JAVASCRIPT_PLATFORMS:
                    get_stacktraces = javascript_processing.get_flamegraph_stacktraces
                    process = partial(
                        symbolicator.with_function(SymbolicatorFunction.js).process_js,
                        release=data.get("release"),
                        dist=data.get("dist"),
                    )
                    merge_frames = javascript_processing.merge_flamegraph_frames
                elif payload["platform"] in JAVA_PLATFORMS and has_proguard_file(payload):
                    get_stacktraces = java_processing.get_flamegraph_stacktraces
                    process = partial(
                        symbolicator.with_function(SymbolicatorFunction.jvm).process_jvm,
                        exceptions=[],
                        classes=[],
                    )
                    merge_frames = partial(
                        java_processing.merge_flamegraph_frames,
                        release_package=java_processing.get_release_package(
                            symbolicator.project, data.get("release")
                        ),
                    )
                else:
                    get_stacktraces = _get_flamegraph_stacktraces
                    process = symbolicator.process_payload
                    merge_frames = _merge_flamegraph_frames
                symbolication_input = get_stacktraces(payload)
                if not symbolication_input.stacktraces:
                    metrics.incr(
                        "process.native.flamegraph.skipped", tags={"reason": "no_stacktraces"}
                    )
                    continue
                reason = "request_error"
                response = process(
                    platform=payload["platform"],
                    stacktraces=symbolication_input.stacktraces,
                    modules=symbolication_input.modules,
                    frame_order=FrameOrder.caller_first,
                    apply_source_context=False,
                )
                if not response or response.get("status") != "completed":
                    metrics.incr(
                        "process.native.flamegraph.skipped", tags={"reason": "request_error"}
                    )
                    continue
                resolved_stacktraces = response.get("stacktraces", [])
                if len(resolved_stacktraces) != len(symbolication_input.frame_ids):
                    metrics.incr(
                        "process.native.flamegraph.skipped", tags={"reason": "invalid_response"}
                    )
                    continue
                reason = "merge_error"
                output = merge_frames(payload, symbolication_input.frame_ids, resolved_stacktraces)
                reason = "save_error"
                if flamegraphs.save(attachment_index, output):
                    attachments_changed = True
                    metrics.incr("process.native.flamegraph.processed")
            except SymbolicationTimeout as error:
                sentry_sdk.capture_exception(error)
                metrics.incr("process.native.flamegraph.skipped", tags={"reason": "timeout"})
                break
            except FlamegraphExpansionLimitExceeded:
                metrics.incr(
                    "process.native.flamegraph.skipped", tags={"reason": "expansion_limit"}
                )
            except Exception as error:
                sentry_sdk.capture_exception(error)
                metrics.incr("process.native.flamegraph.skipped", tags={"reason": reason})
    except Exception as error:
        sentry_sdk.capture_exception(error)
        metrics.incr("process.native.flamegraph.skipped", tags={"reason": "processing_error"})
    return attachments_changed


def _process_native_event_stacktraces(symbolicator: Symbolicator, data: Any) -> bool:
    stacktrace_infos = [
        stacktrace
        for stacktrace in find_stacktraces_in_data(data)
        if any(is_native_platform(x) for x in stacktrace.platforms)
    ]

    modules = native_images_from_data(data)

    stacktraces = [
        {
            "registers": sinfo.stacktrace.get("registers") or {},
            "frames": get_frames_for_symbolication(
                sinfo.stacktrace.get("frames") or (),
                data,
                modules,
                sinfo.stacktrace.get("instruction_addr_adjustment"),
            ),
        }
        for sinfo in stacktrace_infos
    ]

    if not any(stacktrace["frames"] for stacktrace in stacktraces):
        return False

    signal = signal_from_data(data)

    metrics.incr("process.native.symbolicate.request")
    response = symbolicator.process_payload(
        platform=data.get("platform"),
        stacktraces=stacktraces,
        modules=modules,
        # Frames were reversed in `get_frames_for_symbolication`,
        # so this has to be "callee_first".
        frame_order=FrameOrder.callee_first,
        signal=signal,
    )

    if not _handle_response_status(data, response):
        return True

    # Emit Apple symbol stats
    apple_symbol_stats = response.get("apple_symbol_stats")
    if apple_symbol_stats:
        try:
            emit_apple_symbol_stats(apple_symbol_stats, data)
        except Exception as e:
            sentry_sdk.capture_exception(e)

    assert len(modules) == len(response["modules"]), (modules, response)

    os = get_os_from_event(data)

    for raw_image, complete_image in zip(modules, response["modules"]):
        _merge_image(raw_image, complete_image, os, data)

    assert len(stacktraces) == len(response["stacktraces"]), (stacktraces, response)

    for sinfo, complete_stacktrace in zip(stacktrace_infos, response["stacktraces"]):
        complete_frames_by_idx: dict[int, list[dict[str, Any]]] = {}
        for complete_frame in complete_stacktrace.get("frames") or ():
            complete_frames_by_idx.setdefault(complete_frame["original_index"], []).append(
                complete_frame
            )

        new_frames = []
        native_frames_idx = 0

        for raw_frame in reversed(sinfo.stacktrace["frames"]):
            if not _handles_frame(data, raw_frame):
                new_frames.append(raw_frame)
                continue

            for complete_frame in complete_frames_by_idx.get(native_frames_idx) or ():
                merged_frame = dict(raw_frame)
                platform = merged_frame.get("platform") or data.get("platform") or "native"
                _merge_frame(merged_frame, complete_frame, platform)
                if merged_frame.get("package"):
                    raw_frame["package"] = merged_frame["package"]
                new_frames.append(merged_frame)

            native_frames_idx += 1

        if sinfo.container is not None and native_frames_idx > 0:
            sinfo.container["raw_stacktrace"] = {
                "frames": list(sinfo.stacktrace["frames"]),
                "registers": sinfo.stacktrace.get("registers"),
            }

        new_frames.reverse()
        sinfo.stacktrace["frames"] = new_frames

    return True


def emit_apple_symbol_stats(apple_symbol_stats: Mapping[str, Any], data: Mapping[str, Any]) -> None:
    os_name = get_path(data, "contexts", "os", "name") or get_path(
        data, "contexts", "os", "raw_description"
    )
    os_version = get_path(data, "contexts", "os", "version")
    # See https://develop.sentry.dev/sdk/data-model/event-payloads/contexts/
    is_simulator = get_path(data, "contexts", "device", "simulator", default=False)

    if os_version:
        os_version = os_version.split(".", 1)[0]

    if neither := apple_symbol_stats.get("neither"):
        metrics.incr(
            "apple_symbol_availability_v2",
            amount=neither,
            tags={
                "availability": "neither",
                "os_name": os_name,
                "os_version": os_version,
                "is_simulator": is_simulator,
            },
            sample_rate=1.0,
        )

    if both := apple_symbol_stats.get("both"):
        metrics.incr(
            "apple_symbol_availability_v2",
            amount=both,
            tags={
                "availability": "both",
                "os_name": os_name,
                "os_version": os_version,
                "is_simulator": is_simulator,
            },
            sample_rate=1.0,
        )

    if old := apple_symbol_stats.get("old"):
        metrics.incr(
            "apple_symbol_availability_v2",
            amount=len(old),
            tags={
                "availability": "old",
                "os_name": os_name,
                "os_version": os_version,
                "is_simulator": is_simulator,
            },
            sample_rate=1.0,
        )

        # This is done to temporally collect information about the events for which symx is not working correctly.
        if in_random_rollout("symbolicate.symx-logging-rate") and os_name and os_version:
            os_description = os_name + str(os_version)
            if os_description in options.get("symbolicate.symx-os-description-list"):
                with sentry_sdk.isolation_scope() as scope:
                    scope.set_tag("os", os_description)
                    scope.set_context(
                        "Event Info",
                        {
                            "project": data.get("project"),
                            "id": data.get("event_id"),
                            "modules": old,
                            "os": os_description,
                        },
                    )
                    sentry_sdk.capture_message("Failed to find symbols using symx")

    if symx := apple_symbol_stats.get("symx"):
        metrics.incr(
            "apple_symbol_availability_v2",
            amount=symx,
            tags={
                "availability": "symx",
                "os_name": os_name,
                "os_version": os_version,
                "is_simulator": is_simulator,
            },
            sample_rate=1.0,
        )


def get_native_symbolication_functions(
    data: Mapping[str, Any], stacktraces: list[StacktraceInfo], project: Project
) -> list[SymbolicatorFunction]:
    """
    Yields the symbolication functions that will process the event,
    based on the Event `data` and the supplied `stacktraces`.
    """
    functions = []
    if is_minidump_event(data):
        functions.append(SymbolicatorFunction.minidump)
    elif is_applecrashreport_event(data):
        functions.append(SymbolicatorFunction.applecrashreport)
    elif is_native_event(data, stacktraces):
        functions.append(SymbolicatorFunction.native)
        return functions  # early return to prevent duplicates

    if has_native_stacktraces(stacktraces) or (
        any(
            attachment.get("type") == "event.flamegraph"
            for attachment in data.get("_attachments", [])
        )
        and features.has("organizations:flamegraph-attachments", project.organization)
    ):
        # Run native symbolication first, to prevent sending minidump / ACR events to
        # symbolicator twice (after symbolication a minidump event will have native stacktraces).
        functions.insert(0, SymbolicatorFunction.native)

    return functions


def get_required_attachment_types(data: Mapping[str, object]) -> set[str]:
    if is_minidump_event(data):
        return {MINIDUMP_ATTACHMENT_TYPE}
    elif is_applecrashreport_event(data):
        return {APPLECRASHREPORT_ATTACHMENT_TYPE}
    else:
        return set()
