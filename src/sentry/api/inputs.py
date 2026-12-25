from __future__ import annotations

import re
import types
from collections.abc import Mapping, Sequence
from typing import Annotated, Any, TypeVar, Union, get_args, get_origin

import msgspec

T = TypeVar("T")

_AT_PATH = re.compile(r" - at `\$([^`]*)`")
_MISSING_FIELD = re.compile(r"Object missing required field `([^`]+)`")
_PATH_SEGMENT = re.compile(r"\.([A-Za-z_][A-Za-z0-9_]*)|\[(\d+)\]")


class InputValidationError(Exception):
    def __init__(self, errors: dict[str, Any]) -> None:
        super().__init__("Invalid input")
        self.errors = errors


def parse_input(data: object, schema: type[T], *, strict: bool = True) -> T:
    try:
        return msgspec.convert(data, schema, strict=strict)
    except msgspec.ValidationError as error:
        raise InputValidationError(_validation_errors(str(error), schema)) from None


def _validation_errors(message: str, schema: type[Any]) -> dict[str, Any]:
    path_match = _AT_PATH.search(message)
    missing_match = _MISSING_FIELD.search(message)
    segments: list[str] = []
    if path_match:
        for name, _ in _PATH_SEGMENT.findall(path_match.group(1)):
            if name:
                segments.append(name)
    if missing_match:
        segments.append(missing_match.group(1))

    safe_path = _resolve_path(schema, segments)
    safety_message = _safe_message(message)
    errors: dict[str, Any] = {}
    _add_error(errors, safe_path, safety_message)
    return errors


def _safe_message(message: str) -> str:
    if "missing required" in message:
        return "This field is required."
    if "got `null`" in message:
        return "This field may not be null."
    return "Invalid value."


def _struct_fields(annotation: Any) -> dict[str, Any]:
    if isinstance(annotation, type) and issubclass(annotation, msgspec.Struct):
        return {
            field.encode_name or field.name: field.type
            for field in msgspec.structs.fields(annotation)
        }
    return {}


def _unwrap_type(annotation: Any) -> Any:
    origin = get_origin(annotation)
    if origin is Annotated:
        return _unwrap_type(get_args(annotation)[0])
    if origin in (Union, types.UnionType):
        args = [
            arg
            for arg in get_args(annotation)
            if arg is not type(None) and arg is not msgspec.UnsetType
        ]
        return _unwrap_type(args[0]) if len(args) == 1 else annotation
    if origin in (list, tuple, set, frozenset):
        raw_args = get_args(annotation)
        return _unwrap_type(raw_args[0]) if raw_args else object
    if origin in (dict, Mapping):
        raw_args = get_args(annotation)
        return _unwrap_type(raw_args[1]) if len(raw_args) == 2 else object
    return annotation


def _resolve_path(schema: type[Any], segments: Sequence[str]) -> list[str]:
    current: Any = schema
    safe: list[str] = []
    for segment in segments:
        fields = _struct_fields(current)
        if segment not in fields:
            break
        safe.append(segment)
        current = _unwrap_type(fields[segment])
    return safe


def _add_error(errors: dict[str, Any], path: list[str], message: str) -> None:
    if not path:
        errors.setdefault("non_field_errors", []).append(message)
        return
    current = errors
    for segment in path[:-1]:
        child = current.setdefault(segment, {})
        if not isinstance(child, dict):
            return
        current = child
    bucket = current.setdefault(path[-1], [])
    if isinstance(bucket, list) and message not in bucket:
        bucket.append(message)
