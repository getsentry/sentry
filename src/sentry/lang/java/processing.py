import logging
import re
from typing import Any

from sentry.lang.java.exceptions import Exceptions
from sentry.lang.java.utils import JAVA_PLATFORMS, get_jvm_images, get_proguard_images
from sentry.lang.java.view_hierarchies import ViewHierarchies
from sentry.lang.native.error import SymbolicationFailed, write_error
from sentry.lang.native.flamegraphs import (
    MAX_SYMBOLICATION_FRAMES,
    FlamegraphSymbolicationInput,
    Stacktrace,
    expand_inline_frames,
)
from sentry.lang.native.symbolicator import FrameOrder, Symbolicator
from sentry.models.eventerror import EventErrorType
from sentry.models.project import Project
from sentry.models.release import Release
from sentry.stacktraces.processing import find_stacktraces_in_data
from sentry.utils import metrics
from sentry.utils.safe import get_path

logger = logging.getLogger(__name__)


def deobfuscate_exception_value(data: Any) -> Any:
    # Deobfuscate the exception value by regex replacing
    # Mapping constructed by taking the last lines from the deobfuscated stacktrace and raw stacktrace
    exception = get_path(data, "exception", "values", -1)
    frame = get_path(exception, "stacktrace", "frames", -1)
    raw_frame = get_path(exception, "raw_stacktrace", "frames", -1)
    if (
        frame
        and raw_frame
        and frame.get("module")
        and frame.get("function")
        and raw_frame.get("module")
        and raw_frame.get("function")
        and exception.get("value")
    ):
        deobfuscated_method_name = f"{frame['module']}.{frame['function']}"
        raw_method_name = f"{raw_frame['module']}.{raw_frame['function']}"
        exception["value"] = re.sub(
            re.escape(raw_method_name), deobfuscated_method_name, exception["value"]
        )

    return data


def _merge_frame(new_frame: dict[str, Any], symbolicated: dict[str, Any]) -> None:
    """Merges `symbolicated` into `new_frame`. This updates
    `new_frame` in place."""

    if symbolicated.get("function"):
        new_frame["function"] = symbolicated["function"]

    if symbolicated.get("abs_path"):
        new_frame["abs_path"] = symbolicated["abs_path"]

    # Clear abs_path if Symbolicator unset it
    elif new_frame.get("abs_path"):
        del new_frame["abs_path"]

    if symbolicated.get("filename"):
        new_frame["filename"] = symbolicated["filename"]

    # Clear filename if Symbolicator unset it
    elif new_frame.get("filename"):
        del new_frame["filename"]

    if symbolicated.get("lineno") is not None:
        new_frame["lineno"] = symbolicated["lineno"]
    if symbolicated.get("module"):
        new_frame["module"] = symbolicated["module"]

    if symbolicated.get("pre_context"):
        new_frame["pre_context"] = symbolicated["pre_context"]
    if symbolicated.get("context_line"):
        new_frame["context_line"] = symbolicated["context_line"]
    if symbolicated.get("post_context"):
        new_frame["post_context"] = symbolicated["post_context"]

    # Frames with synthesized methods were made up by the compiler,
    # so we mark them as not in app.
    if symbolicated.get("method_synthesized"):
        new_frame["method_synthesized"] = True
        new_frame["in_app"] = False


def fixup_frame_in_app(frame: dict[str, Any], release_package: str | None) -> None:
    """Sets a frame's `in_app` field to `True` if it's unset and the frame's
    `module` field matches the `release_package`."""

    if not release_package or "in_app" in frame:
        return

    if (frame.get("module") or "").startswith(release_package):
        frame["in_app"] = True


def _handles_frame(frame: dict[str, Any], platform: str) -> bool:
    "Returns whether the frame should be symbolicated by JVM symbolication."

    return (
        "function" in frame
        and "module" in frame
        and (frame.get("platform", None) or platform) in JAVA_PLATFORMS
    )


FRAME_FIELDS = ("platform", "abs_path", "lineno", "function", "module", "filename")


def _normalize_frame(raw_frame: dict[str, Any], index: int) -> dict[str, Any]:
    "Normalizes the frame into just the fields necessary for symbolication and adds an index."

    frame = {"index": index}
    for key in FRAME_FIELDS:
        if (value := raw_frame.get(key)) is not None:
            frame[key] = value

    return frame


def get_flamegraph_stacktraces(payload: dict[str, Any]) -> FlamegraphSymbolicationInput:
    modules: list[dict[str, object]] = [
        {"uuid": uuid, "type": "proguard"} for uuid in sorted(get_proguard_images(payload))
    ]
    if not modules:
        return FlamegraphSymbolicationInput(modules=[], frame_ids=[], stacktraces=[])
    frame_ids = []
    stacktraces: list[Stacktrace] = []
    for frame_id, frame in enumerate(payload["frames"][:MAX_SYMBOLICATION_FRAMES]):
        if not all(
            isinstance(frame.get(field), str) and frame[field] for field in ("function", "module")
        ):
            continue
        if any(
            frame.get(field) is not None and not isinstance(frame[field], str)
            for field in ("abs_path", "filename")
        ):
            continue
        lineno = frame.get("lineno")
        if lineno is not None and (type(lineno) is not int or not 0 <= lineno < 2**32):
            continue
        if _handles_frame(frame, payload["platform"]):
            frame_ids.append(frame_id)
            stacktraces.append({"frames": [_normalize_frame(frame, 0)]})
    return FlamegraphSymbolicationInput(
        modules=modules, frame_ids=frame_ids, stacktraces=stacktraces
    )


def merge_flamegraph_frames(
    payload: dict[str, Any],
    frame_ids: list[int],
    stacktraces: list[dict[str, Any]],
    release_package: str | None = None,
) -> dict[str, Any]:
    output = {**payload, "frames": list(payload["frames"])}
    chains = {}
    for frame_id, stacktrace in zip(frame_ids, stacktraces):
        original = payload["frames"][frame_id]
        resolved = stacktrace.get("frames") or []
        if not resolved:
            continue
        chain = []
        for position, returned in enumerate(resolved):
            merged = dict(original) if position == 0 else {}
            for field in ("platform", "in_app"):
                if field in original:
                    merged[field] = original[field]
            if "data" in merged:
                merged["data"] = dict(merged["data"])
            _merge_frame(merged, returned)
            fixup_frame_in_app(merged, release_package)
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


def _handle_response_status(event_data: Any, response_json: dict[str, Any]) -> bool | None:
    """Checks the response from Symbolicator and reports errors.
    Returns `True` on success."""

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


def get_release_package(project: Project, release_name: str | None) -> str | None:
    """Gets the release package for the given project and release."""

    if not release_name:
        return None

    release = Release.get(project=project, version=release_name)
    return release.package if release else None


def map_symbolicator_process_jvm_errors(
    errors: list[dict[str, Any]] | None,
) -> list[dict[str, Any]]:
    "Maps processing errors reported by Symbolicator to existing Python errors."

    if errors is None:
        return []

    mapped_errors = []

    for error in errors:
        ty = error["type"]
        uuid = error["uuid"]

        if ty == "missing":
            mapped_errors.append(
                {
                    "symbolicator_type": ty,
                    "type": EventErrorType.PROGUARD_MISSING_MAPPING,
                    "mapping_uuid": uuid,
                }
            )
        # according to the `test_error_on_resolving` test, a completely
        # broken file should result in a `PROGUARD_MISSING_LINENO` error
        elif ty == "no_line_info" or ty == "invalid":
            mapped_errors.append(
                {
                    "symbolicator_type": ty,
                    "type": EventErrorType.PROGUARD_MISSING_LINENO,
                    "mapping_uuid": uuid,
                }
            )

    return mapped_errors


def process_jvm_stacktraces(symbolicator: Symbolicator, data: Any) -> Any:
    """Uses Symbolicator to symbolicate a JVM event."""

    modules = []
    modules.extend([{"uuid": id, "type": "proguard"} for id in get_proguard_images(data)])
    modules.extend([{"uuid": id, "type": "source"} for id in get_jvm_images(data)])

    stacktrace_infos = find_stacktraces_in_data(data)
    stacktraces = [
        {
            **(
                {
                    "exception": {
                        "type": sinfo.exception_type,
                        "module": sinfo.exception_module or "",
                    }
                }
                if sinfo.exception_type
                else {}
            ),
            "frames": [
                _normalize_frame(frame, index)
                for index, frame in enumerate(sinfo.stacktrace.get("frames") or ())
                if _handles_frame(frame, data.get("platform", "unknown"))
            ],
        }
        for sinfo in stacktrace_infos
    ]

    view_hierarchies = ViewHierarchies(symbolicator.project, data)
    window_class_names = view_hierarchies.get_window_class_names()

    exceptions = Exceptions(data)
    processable_exceptions = exceptions.get_processable_exceptions()
    exception_class_names = exceptions.get_exception_class_names()

    metrics.incr("proguard.symbolicator.events")

    if (
        not any(stacktrace["frames"] for stacktrace in stacktraces)
        and not processable_exceptions
        and not window_class_names
        and not exception_class_names
    ):
        metrics.incr("proguard.symbolicator.events.skipped")
        return

    release_package = get_release_package(symbolicator.project, data.get("release"))
    metrics.incr("process.java.symbolicate.request")
    response = symbolicator.process_jvm(
        platform=data.get("platform"),
        exceptions=[
            {"module": exc.get("module") or "", "type": exc["type"]}
            for exc in processable_exceptions
        ],
        stacktraces=stacktraces,
        modules=modules,
        classes=window_class_names + exception_class_names,
        # We are sending frames in the same order in which
        # they were stored in the event, so this has to be "caller_first".
        frame_order=FrameOrder.caller_first,
    )

    if not _handle_response_status(data, response):
        return

    processing_errors = response.get("errors", [])
    if processing_errors:
        data.setdefault("errors", []).extend(map_symbolicator_process_jvm_errors(processing_errors))

    for sinfo, complete_stacktrace in zip(stacktrace_infos, response["stacktraces"]):
        raw_frames = sinfo.stacktrace["frames"]
        complete_frames = complete_stacktrace["frames"]
        new_frames = []

        for index, raw_frame in enumerate(raw_frames):
            # If symbolicator returned any matching frames for this raw_frame, use them,
            # otherwise use the raw_frame itself.
            matching_frames = [frame for frame in complete_frames if frame["index"] == index]
            if matching_frames:
                for returned in matching_frames:
                    new_frame = dict(raw_frame)
                    _merge_frame(new_frame, returned)
                    fixup_frame_in_app(new_frame, release_package)
                    new_frames.append(new_frame)
            elif not _handles_frame(raw_frame, data.get("platform", "unknown")):
                new_frames.append(raw_frame)

        sinfo.stacktrace["frames"] = new_frames

        if sinfo.container is not None:
            sinfo.container["raw_stacktrace"] = {
                "frames": raw_frames,
            }

    classes = response.get("classes")
    if classes is not None:
        view_hierarchies.deobfuscate_and_save(classes)
    exceptions.deobfuscate_and_save(classes, response["exceptions"])

    return data
