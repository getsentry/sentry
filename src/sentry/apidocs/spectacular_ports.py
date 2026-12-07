# Copyright © 2011-present, Encode OSS Ltd.
# Copyright © 2019-present, T. Franzel <tfranzel@gmail.com>, Cashlink Technologies GmbH.

# All rights reserved.

# Redistribution and use in source and binary forms, with or without
# modification, are permitted provided that the following conditions are met:

# * Redistributions of source code must retain the above copyright notice, this
#   list of conditions and the following disclaimer.

# * Redistributions in binary form must reproduce the above copyright notice,
#   this list of conditions and the following disclaimer in the documentation
#   and/or other materials provided with the distribution.

# * Neither the name of the copyright holder nor the names of its
#   contributors may be used to endorse or promote products derived from
#   this software without specific prior written permission.

# THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS" AND
# ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE IMPLIED
# WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE ARE
# DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR CONTRIBUTORS BE LIABLE
# FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL
# DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR
# SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER
# CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY,
# OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE
# OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.

import collections
import inspect
import os
import typing
from collections import defaultdict
from collections.abc import Iterable, Sequence
from enum import Enum
from types import UnionType
from typing import (
    Annotated,
    Any,
    Literal,
    NewType,
    NotRequired,
    ReadOnly,
    Required,
    Union,
    is_typeddict,
)
from typing import get_type_hints as _get_type_hints

import drf_spectacular
from drf_spectacular.drainage import get_override
from drf_spectacular.plumbing import (
    UnableToProceedError,
    build_basic_type,
    build_object_type,
    is_basic_type,
)
from drf_spectacular.plumbing import build_array_type as drf_build_array_type
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import _SchemaType

from sentry.apidocs.descriptions import ApiDescription, ApiSchema
from sentry.apidocs.formats import ApiFormat, ApiJsonValue
from sentry.apidocs.json_schemas import union_schema
from sentry.apidocs.omission_guard import (
    descended,
    omissions_enabled,
    record_typed_dict,
    record_typed_dict_deprecations,
)
from sentry.apidocs.omissions import DEPRECATION_REASONS_OVERRIDE, OMISSION_REASONS_OVERRIDE
from sentry.apidocs.response_coverage import CYCLE, FIELD_SOURCE, JSON_VALUE
from sentry.apidocs.utils import reload_module_with_type_checking_enabled

# This function is ported from the drf-spectacular library method here:
# https://github.com/tfranzel/drf-spectacular/blob/03d315ced245db71cef1e45fd05a082b7dedc7aa/drf_spectacular/plumbing.py#L1100
# with modifications to support our use case:
#   grabbing description from a TypedDict __doc__
#   grabbing field descriptions from Annotated[T, ApiDescription(...)]
#   adding schema keywords such as format from Annotated[T, ApiFormat(...)]
#   any JSON value from JsonValue, Annotated[object, ApiJsonValue()]
#   replacing the schema with Annotated[T, ApiSchema(...)]
#   support for TypedDict required fields
#   support for excluded fields via @extend_schema_serializer
#   support for deprecated fields via @sentry_schema_serializer(deprecate=...)

# TODO:
#   map TypedDicts in schema registry


TypeHint = Any


def get_type_hints(
    hint: TypeHint,
    globalns: dict[str, TypeHint] | None = None,
    localns: dict[str, TypeHint] | None = None,
    include_extras: bool = False,
) -> dict[str, TypeHint]:
    try:
        return _get_type_hints(hint, globalns, localns, include_extras)
    except NameError:
        # try to resolve a circular import from TYPE_CHECKING imports
        reload_module_with_type_checking_enabled(hint.__module__)
        return _get_type_hints(hint, globalns, localns, include_extras)
    except TypeError:
        raise UnableToProceedError(
            f"""Unable to resolve type hints for {hint}.
            Please use types imported from `typing` instead of the types enabled
            by PEP585 (`from __future__ import annotations`).
            e.g. instead of list[str], please use List[str]."""
        )


def _get_type_hint_origin(hint: TypeHint) -> tuple[TypeHint, tuple[TypeHint, ...]]:
    return typing.get_origin(hint), typing.get_args(hint)


def build_choice_description_list(choices: Sequence[tuple[object, object]]) -> str:
    """
    Override the default generated description for choicefields if the value and
    label are identical to be (* `value`) instead of (* `value` - `label`).
    """
    return "\n".join(
        f"* `{value}` - {label}" if value != label else f"* `{value}`" for value, label in choices
    )


# Monkey patch build_choice_description_list
drf_spectacular.plumbing.build_choice_description_list = build_choice_description_list


def build_array_type(
    schema: _SchemaType | None, min_length: int | None = None, max_length: int | None = None
) -> _SchemaType:
    """
    This function wraps the build_array_type from `drf-spectacular` because it is not type-safe.
    """
    if schema is None:
        raise ValueError("Schema cannot be None")
    return drf_build_array_type(schema=schema, min_length=min_length, max_length=max_length)


# The TypedDicts whose fields are being resolved right now, outermost first.
_typed_dicts_in_progress: list[Any] = []


def _field_description(hint: TypeHint) -> str | None:
    """The ApiDescription text on a TypedDict field hint read with `include_extras=True`."""
    while True:
        origin, args = _get_type_hint_origin(hint)
        if origin in (Required, NotRequired, ReadOnly):
            hint = args[0]
        elif origin is Annotated:
            for metadata in reversed(hint.__metadata__):
                if isinstance(metadata, ApiDescription):
                    return metadata.text
            hint = hint.__origin__
        else:
            return None


def _declaring_typed_dict(typed_dict: Any, field: str) -> Any:
    """The base TypedDict that declares an inherited field, which is where to edit it."""
    for base in getattr(typed_dict, "__orig_bases__", ()):
        base = typing.get_origin(base) or base
        if is_typeddict(base) and field in base.__annotations__:
            return _declaring_typed_dict(base, field)
    return typed_dict


def _field_schema(
    schema: Any, typed_dict: Any, field: str, description: str | None, deprecated: bool
) -> Any:
    extra: dict[str, str | bool] = {}
    if description is not None:
        extra["description"] = description
    if deprecated:
        extra["deprecated"] = True
    if os.environ.get("OPENAPIGENERATE"):
        # Read by the response coverage check; the deref step strips it.
        owner = _declaring_typed_dict(typed_dict, field)
        extra[FIELD_SOURCE] = f"{owner.__module__}.{owner.__qualname__}.{field}"
    return {**schema, **extra} if extra else schema


def _cycle_placeholder(hint: Any) -> dict[str, Any]:
    """Stand-in for a TypedDict met again while its own fields are being resolved."""
    placeholder: dict[str, Any] = {
        "type": "object",
        "description": f"Same as the {hint.__name__} this is inside. "
        "Its fields are left out here so it doesn't repeat forever.",
    }
    if os.environ.get("OPENAPIGENERATE"):
        # Read by the response coverage check; the deref step strips it.
        placeholder[CYCLE] = True
    return placeholder


def _json_value() -> dict[str, Any]:
    """Schema of a JsonValue field: any JSON value, listed by type."""
    schema: dict[str, Any] = {
        "description": "Any JSON value",
        "anyOf": [
            # OpenAPI 3.0 has no null type, and `nullable` needs a `type` next to it.
            {"type": "object", "additionalProperties": True, "nullable": True},
            {"type": "array", "items": {}},
            {"type": "string"},
            {"type": "number"},
            {"type": "boolean"},
        ],
    }
    if os.environ.get("OPENAPIGENERATE"):
        # Read by the response coverage check; the deref step strips it.
        schema[JSON_VALUE] = True
    return schema


def resolve_type_hint(hint: TypeHint) -> TypeHint:
    """drf-spectacular library method modified as described above"""
    if hint is type(None):
        # Validators reject "nullable" without a "type", so this keeps one.
        return {"type": "object", "nullable": True, "enum": [None]}

    origin, args = _get_type_hint_origin(hint)

    if origin in (Required, NotRequired, ReadOnly):
        return resolve_type_hint(args[0])
    if isinstance(hint, NewType):
        return resolve_type_hint(hint.__supertype__)
    if origin is Annotated:
        if any(isinstance(metadata, ApiJsonValue) for metadata in hint.__metadata__):
            return _json_value()
        for metadata in hint.__metadata__:
            if isinstance(metadata, ApiSchema):
                return metadata.build()
        schema = resolve_type_hint(hint.__origin__)
        for metadata in hint.__metadata__:
            if isinstance(metadata, ApiFormat):
                schema = {**schema, **metadata.schema()}
        return schema
    if hint is object:
        return build_basic_type(OpenApiTypes.ANY)
    if origin is None and is_basic_type(hint, allow_none=False):
        return build_basic_type(hint)
    elif origin is None and inspect.isclass(hint) and issubclass(hint, tuple):
        # a convoluted way to catch NamedTuple. suggestions welcome.
        if get_type_hints(hint):
            properties = {
                k: _resolve_at(v, "properties", k) for k, v in get_type_hints(hint).items()
            }
        else:
            properties = {k: build_basic_type(OpenApiTypes.ANY) for k in hint._fields}  # type: ignore[attr-defined]
        return build_object_type(properties=properties, required=properties.keys())
    elif origin is list or hint is list or origin is collections.abc.Sequence:
        return build_array_type(
            _resolve_at(args[0], "items") if args else build_basic_type(OpenApiTypes.ANY)
        )
    elif origin is tuple:
        if len(args) == 2 and args[1] is Ellipsis:
            return build_array_type(_resolve_at(args[0], "items"))
        # OpenAPI 3.0 has no tuples, so each item can be any of the tuple's types.
        return build_array_type(
            schema=union_schema(_resolve_at(arg, "items") for arg in args),
            max_length=len(args),
            min_length=len(args),
        )
    elif origin is dict or origin is defaultdict or origin is collections.abc.Mapping:
        schema = build_basic_type(OpenApiTypes.OBJECT)
        if args and args[1] is not typing.Any and schema is not None:
            schema["additionalProperties"] = _resolve_at(args[1], "additionalProperties")
        return schema
    elif origin is set:
        return build_array_type(_resolve_at(args[0], "items"))
    elif origin is frozenset:
        return build_array_type(_resolve_at(args[0], "items"))
    elif origin is Literal:
        # Literal only works for python >= 3.8 despite typing_extensions, because it
        # behaves slightly different w.r.t. __origin__
        choices = [choice.value if isinstance(choice, Enum) else choice for choice in args]
        schema = {"enum": choices}
        if all(type(choices[0]) is type(choice) for choice in choices):
            basic_type = build_basic_type(type(choices[0]))
            if basic_type is None:
                raise ValueError(f"Cannot update schema with None type: {type(choices[0])}")
            schema.update(basic_type)
        return schema
    elif inspect.isclass(hint) and issubclass(hint, Enum):
        schema = {"enum": [item.value for item in hint]}
        mixin_base_types = [t for t in hint.__mro__ if is_basic_type(t)]
        if mixin_base_types:
            basic_type = build_basic_type(mixin_base_types[0])
            if basic_type is None:
                raise ValueError(f"Cannot update schema with None type: {mixin_base_types[0]}")
            schema.update(basic_type)
        return schema
    elif is_typeddict(hint):
        if hint in _typed_dicts_in_progress:
            return _cycle_placeholder(hint)

        excluded_fields = _typed_dict_exclusions(hint)
        # Field types resolve from the hints with extras, so that ApiFormat metadata
        # reaches the schema; ApiDescription and required-ness are read from the same
        # hints.
        hints_with_extras = get_type_hints(hint, include_extras=True)
        deprecated_fields = _typed_dict_deprecations(hint, hints_with_extras)
        _typed_dicts_in_progress.append(hint)
        try:
            schema = build_object_type(
                properties={
                    k: _field_schema(
                        _resolve_at(v, "properties", k),
                        hint,
                        k,
                        _field_description(v),
                        k in deprecated_fields,
                    )
                    for k, v in hints_with_extras.items()
                    if k not in excluded_fields
                },
                description=inspect.cleandoc(hint.__doc__ or ""),
                required=[
                    k
                    for k in _typed_dict_required_keys(hint, hints_with_extras)
                    if k not in excluded_fields
                ],
            )
            # A TypedDict without fields describes a response that is always `{}`.
            if not hints_with_extras:
                schema["maxProperties"] = 0
            return schema
        finally:
            _typed_dicts_in_progress.pop()
    elif origin is Union or origin is UnionType:
        type_args = [arg for arg in args if arg is not type(None)]
        if len(type_args) > 1:
            # We use anyOf instead of oneOf (which DRF uses) b/c there's cases
            # where you can have int | float | long, where a valid value can be
            # multiple types but errors with oneOf.
            # TODO(schew2381): Create issue in drf-spectacular to see if this
            # fix makes sense
            schema = {
                "anyOf": [
                    _resolve_at(arg, "anyOf", str(index)) for index, arg in enumerate(type_args)
                ]
            }
        else:
            schema = resolve_type_hint(type_args[0])
        if type(None) in args and schema is not None:
            # There's an issue where if 3 or more types are OR'd together and one of
            # them is None, validating the schema will fail because "nullable: true"
            # with "anyOf" raises an error because there is no "type" key on the
            # schema. This works around it by including a proxy object in the
            # "anyOf" that only allows null.
            # See:
            #   - https://github.com/tfranzel/drf-spectacular/issues/925
            #   - https://github.com/OAI/OpenAPI-Specification/issues/1368.
            if len(args) > 2:
                schema["anyOf"].append(resolve_type_hint(type(None)))
            else:
                schema["nullable"] = True
        return schema
    elif origin is collections.abc.Iterable:
        return build_array_type(_resolve_at(args[0], "items"))
    else:
        raise UnableToProceedError(hint)


def _resolve_at(hint: Any, *keys: str) -> Any:
    """Resolve a hint nested at `keys` below its parent, for the build's omission check."""
    with descended(*keys):
        return resolve_type_hint(hint)


def _typed_dict_required_keys(hint: Any, hints_with_extras: dict[str, Any]) -> list[str]:
    """The keys a TypedDict requires, given its type hints read with `include_extras=True`.

    `__required_keys__` alone is wrong in modules with `from __future__ import annotations`:
    the class is built from strings, so it never sees `NotRequired[...]` or `Required[...]`
    and every key falls back to the class's `total`
    (https://github.com/python/cpython/issues/97727). The resolved hints still carry
    them, so they decide; keys without one keep `__required_keys__`, which gets `total`
    and inheritance right.
    """
    required = []
    for key, annotation in hints_with_extras.items():
        qualifiers = _typed_dict_qualifiers(annotation)
        if NotRequired in qualifiers:
            continue
        if Required in qualifiers or key in hint.__required_keys__:
            required.append(key)
    return required


def _typed_dict_qualifiers(annotation: Any) -> set[Any]:
    """The Required, NotRequired and ReadOnly wrapped around a TypedDict key's type."""
    qualifiers = set()
    while (origin := typing.get_origin(annotation)) in (Annotated, Required, NotRequired, ReadOnly):
        if origin is not Annotated:
            qualifiers.add(origin)
        annotation = typing.get_args(annotation)[0]
    return qualifiers


def _typed_dict_override(hint: Any, key: str) -> set[str]:
    """The fields an override names on a TypedDict or any TypedDict it inherits from
    `hint` the TypedDict being resolved
    `key` the override, i.e "exclude_fields" or OMISSION_REASONS_OVERRIDE
    Returns the field names. A TypedDict subclass doesn't inherit the decorator's override, so
    each base is read too
    """
    names: set[str] = set()
    seen: set[Any] = set()
    pending = [hint]
    while pending:
        typed_dict = pending.pop()
        if typed_dict in seen:
            continue
        seen.add(typed_dict)
        names.update(get_override(typed_dict, key, None) or ())
        for base in getattr(typed_dict, "__orig_bases__", ()):
            base = typing.get_origin(base) or base
            if is_typeddict(base):
                pending.append(base)
    return names


def _typed_dict_exclusions(hint: Any) -> set[str]:
    """The fields a TypedDict leaves out, recording the ones it declares as omissions
    `hint` the TypedDict being resolved
    Returns the field names. With omissions off, the fields with a reason are kept, so the guard
    sees their removal as the only difference between the two builds
    """
    excluded = _typed_dict_override(hint, "exclude_fields")
    declared = _typed_dict_override(hint, OMISSION_REASONS_OVERRIDE)
    if not omissions_enabled():
        return excluded - declared
    record_typed_dict(hint.__name__, declared)
    return excluded


def _typed_dict_deprecations(hint: Any, fields: Iterable[str]) -> set[str]:
    """The fields of a TypedDict to mark deprecated, recording the ones it declares
    `hint` the TypedDict being resolved
    `fields` its field names, inherited ones included
    Returns the field names. With omissions off, the fields with a reason are left out, so the
    guard sees deprecated: true as the only difference between the two builds
    """
    marked = _typed_dict_override(hint, "deprecate_fields") & set(fields)
    declared = _typed_dict_override(hint, DEPRECATION_REASONS_OVERRIDE) & set(fields)
    if not omissions_enabled():
        return marked - declared
    record_typed_dict_deprecations(hint.__name__, declared)
    return marked
