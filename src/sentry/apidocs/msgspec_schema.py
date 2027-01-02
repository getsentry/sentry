from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import msgspec

_DROPPED_KEYS = frozenset(
    {"$schema", "$id", "$defs", "definitions", "title", "if", "then", "else", "optional"}
)
_UNION_KEYS = ("anyOf", "oneOf", "allOf")


def msgspec_struct_schema(struct: type[msgspec.Struct]) -> dict[str, Any]:
    raw = msgspec.json.schema(struct)
    if not isinstance(raw, dict):
        raise TypeError(f"msgspec.json.schema returned {type(raw).__name__}")
    definitions = raw.get("$defs", {})
    return _convert(raw, definitions if isinstance(definitions, dict) else {}, ())


def _convert(
    node: Mapping[str, Any], definitions: Mapping[str, Any], resolving: tuple[str, ...]
) -> dict[str, Any]:
    ref = node.get("$ref")
    if isinstance(ref, str):
        if not ref.startswith("#/$defs/"):
            raise ValueError(f"unsupported msgspec schema reference: {ref}")
        name = ref.removeprefix("#/$defs/")
        if name in resolving:
            raise ValueError(f"recursive msgspec schema is not supported: {name}")
        definition = definitions.get(name)
        if not isinstance(definition, dict):
            raise ValueError(f"missing msgspec schema definition: {name}")
        converted = _convert(definition, definitions, (*resolving, name))
        siblings = {
            key: _convert_value(value, definitions, resolving)
            for key, value in node.items()
            if key != "$ref" and key not in _DROPPED_KEYS
        }
        return {**converted, **siblings}

    result: dict[str, Any] = {}
    for key, value in node.items():
        if key in _DROPPED_KEYS:
            continue
        if key == "properties" and isinstance(value, dict):
            result[key] = {
                name: _convert(spec, definitions, resolving) if isinstance(spec, dict) else spec
                for name, spec in value.items()
            }
        elif key in ("items", "additionalProperties", "not") and isinstance(value, dict):
            result[key] = _convert(value, definitions, resolving)
        elif key in _UNION_KEYS and isinstance(value, list):
            converted_branches = [
                _convert(branch, definitions, resolving) if isinstance(branch, dict) else branch
                for branch in value
            ]
            _merge_union(result, key, converted_branches)
        elif key == "const":
            result["enum"] = [value]
        elif key == "type" and isinstance(value, list):
            non_null = [item for item in value if item != "null"]
            if "null" in value:
                result["nullable"] = True
            if non_null:
                result["type"] = non_null[0]
        elif key == "required" and not value:
            continue
        else:
            result[key] = _convert_value(value, definitions, resolving)
    return result


def _convert_value(value: Any, definitions: Mapping[str, Any], resolving: tuple[str, ...]) -> Any:
    if isinstance(value, dict):
        return _convert(value, definitions, resolving)
    if isinstance(value, list):
        return [_convert_value(item, definitions, resolving) for item in value]
    return value


def _merge_union(result: dict[str, Any], key: str, branches: list[Any]) -> None:
    non_null = [
        branch
        for branch in branches
        if not (isinstance(branch, dict) and branch.get("type") == "null" and len(branch) == 1)
    ]
    has_null = len(non_null) != len(branches)
    if len(non_null) == 1 and isinstance(non_null[0], dict):
        result.update(non_null[0])
        if has_null:
            result["nullable"] = True
        return
    if non_null:
        result[key] = non_null
        if has_null:
            result["nullable"] = True
    elif has_null:
        result["nullable"] = True
