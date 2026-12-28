from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any, get_args, get_type_hints

import msgspec

_DROPPED_KEYS = frozenset(
    {"$schema", "$id", "$defs", "definitions", "title", "if", "then", "else", "optional"}
)
_UNION_KEYS = ("anyOf", "oneOf", "allOf")
_COMPONENT_REF_PREFIX = "#/components/schemas/"


def msgspec_struct_schema(
    struct: type[msgspec.Struct],
    component_ref: Callable[[type[msgspec.Struct]], dict[str, Any]],
) -> dict[str, Any]:
    """
    Convert a Struct to an OpenAPI schema. Structs nested in it become references to
    their own components, so the generated API client exports a type for each of them.
    """
    raw = msgspec.json.schema(struct)
    if not isinstance(raw, dict):
        raise TypeError(f"msgspec.json.schema returned {type(raw).__name__}")
    definitions = dict(raw.get("$defs", {}))
    for nested in _nested_structs(struct):
        if nested.__name__ in definitions:
            definitions[nested.__name__] = component_ref(nested)
    return _convert(raw, definitions, ())


def _nested_structs(struct: type[msgspec.Struct]) -> set[type[msgspec.Struct]]:
    nested: set[type[msgspec.Struct]] = set()
    pending: list[object] = list(get_type_hints(struct, include_extras=True).values())
    while pending:
        annotation = pending.pop()
        if not (isinstance(annotation, type) and issubclass(annotation, msgspec.Struct)):
            pending.extend(get_args(annotation))
        elif annotation is not struct and annotation not in nested:
            nested.add(annotation)
            pending.extend(get_type_hints(annotation, include_extras=True).values())
    return nested


def _wrap_ref(schema: dict[str, Any]) -> dict[str, Any]:
    # OpenAPI 3.0 ignores the siblings of a $ref.
    if "$ref" not in schema or len(schema) == 1:
        return schema
    return {"allOf": [{"$ref": schema.pop("$ref")}], **schema}


def _convert(
    node: Mapping[str, Any], definitions: Mapping[str, Any], resolving: tuple[str, ...]
) -> dict[str, Any]:
    ref = node.get("$ref")
    if isinstance(ref, str):
        if ref.startswith(_COMPONENT_REF_PREFIX):
            return {"$ref": ref}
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
        return _wrap_ref({**converted, **siblings})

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
    return _wrap_ref(result)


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
