"""Withholding part of a serializer from the public API schema. Omitted parts
vanish from every generated SDK but are still accepted at runtime.
"""

from __future__ import annotations

import datetime
import typing
from collections.abc import Callable, Mapping, Sequence
from dataclasses import KW_ONLY, dataclass
from typing import Any, TypeVar, get_type_hints, is_typeddict

import msgspec
from drf_spectacular.drainage import get_override, set_override
from rest_framework.serializers import BaseSerializer

from sentry.apidocs.omission_paths import _descend, nested_field_message, parse_path

# Override keys holding ``{path: reason}``. Read by SentrySchema and by the
# linter; drf-spectacular itself ignores them.
OMISSION_REASONS_OVERRIDE = "sentry_omission_reasons"
DEPRECATION_REASONS_OVERRIDE = "sentry_deprecation_reasons"
# holds ``{field: DeprecatedField}``, read at request time for X-Sentry-Deprecated-Fields
DEPRECATED_FIELDS_OVERRIDE = "sentry_deprecated_fields"

T = TypeVar("T", bound=type)


@dataclass(frozen=True)
class DeprecatedField:
    """A deprecated field, what replaces it and when its brownouts start
    `reason` what callers should know about the deprecation
    `replacement` the field in the same response that replaces it, or None when nothing does
    `date` the day brownouts start, or None when none is scheduled
    `no_replacement_reason` why nothing replaces it, required when `replacement` is None
    """

    reason: str
    _: KW_ONLY
    # no default, so every deprecation has to say whether something replaces the field
    replacement: str | None
    date: datetime.date | None = None
    no_replacement_reason: str | None = None


def _check_reasons(declared: dict[str, str], keyword: str, remedy: str) -> None:
    for path, reason in declared.items():
        parse_path(path)
        if not reason or not reason.strip():
            raise ValueError(
                f"{keyword}['{path}'] needs a reason explaining why the field is not "
                f"part of the public API surface. {remedy}"
            )


def sentry_schema_serializer(
    *,
    omit_from_public_schema: dict[str, str] | None = None,
    deprecate: dict[str, DeprecatedField] | None = None,
    deprecate_fields: Sequence[str] | None = None,
) -> Callable[[T], T]:
    """Withhold or deprecate parts of the generated schema, recording why.

    A key names a field, or ``field.choice`` to withhold one choice value.
    ``deprecate_fields`` is the older list form.
    """
    omit_from_public_schema = omit_from_public_schema or {}
    deprecate = deprecate or {}
    if not omit_from_public_schema and not deprecate and not deprecate_fields:
        raise ValueError(
            "sentry_schema_serializer() requires at least one path in "
            "omit_from_public_schema or deprecate; remove the decorator instead."
        )

    both = sorted(set(omit_from_public_schema) & set(deprecate))
    if both:
        raise ValueError(
            f"{both[0]!r} is both withheld and deprecated; a path that is absent from "
            f"the schema cannot also be marked in it."
        )

    _check_reasons(
        omit_from_public_schema,
        "omit_from_public_schema",
        "If the field is simply undocumented, add a help_text to it instead of omitting it.",
    )
    deprecation_reasons: dict[str, str] = {}
    for path, field in deprecate.items():
        deprecation_reasons[path] = field.reason
        _check_replacement(path, field)
    _check_reasons(deprecation_reasons, "deprecate", "Say why it's deprecated.")

    too_deep = sorted(path for path in omit_from_public_schema if path.count(".") > 1)
    if too_deep:
        raise ValueError(
            f"omit_from_public_schema[{too_deep[0]!r}] is deeper than 'field.choice'. To "
            f"withhold part of a nested serializer, declare it on that serializer."
        )
    dotted_deprecations = sorted(path for path in deprecate if "." in path)
    if dotted_deprecations:
        raise ValueError(
            f"deprecate[{dotted_deprecations[0]!r}] must name a whole field. The generated "
            f"enum cannot mark one choice, and a nested field is deprecated on its own "
            f"serializer."
        )

    def decorator(klass: T) -> T:
        if is_response_serializer(klass):
            returned = _returned_type_name(klass)
            raise ValueError(
                f"{klass.__name__} is a response Serializer, so its schema is the TypedDict "
                f"its serialize() returns. Field omissions are declared on the class that "
                f"defines the field: move this decorator to {returned or 'that TypedDict'}."
            )
        choice_paths = _deep(omit_from_public_schema)
        if choice_paths and not issubclass(klass, BaseSerializer):
            raise ValueError(
                f"{klass.__name__} declares {choice_paths[0]!r}, but only a serializer has the "
                f"choice fields such a path is resolved against."
            )
        declared_fields = getattr(klass, "_declared_fields", {})
        for path in choice_paths:
            field_name, _, rest = path.partition(".")
            nested = _descend(declared_fields.get(field_name))
            if nested is not None:
                raise ValueError(nested_field_message(path, type(nested).__name__, rest))
        if deprecate:
            _check_deprecated_against(klass, deprecate)
        _merge_reasons(klass, OMISSION_REASONS_OVERRIDE, omit_from_public_schema)
        _merge_reasons(klass, DEPRECATION_REASONS_OVERRIDE, deprecation_reasons)
        _merge_reasons(klass, DEPRECATED_FIELDS_OVERRIDE, deprecate)

        # A field is dropped natively by drf-spectacular. A choice is withheld by
        # SentrySchema while mapping this serializer.
        _merge_native(klass, "exclude_fields", _shallow(omit_from_public_schema))
        _merge_native(klass, "deprecate_fields", _shallow(deprecate))
        if deprecate_fields:
            _merge_native(klass, "deprecate_fields", list(deprecate_fields))
        return klass

    return decorator


def _check_replacement(path: str, field: DeprecatedField) -> None:
    """Rejects a replacement that can't be checked, or a missing reason for having none
    `path` the deprecated field
    `field` its declaration
    Returns nothing. Raises ValueError for a bad declaration
    """
    if field.replacement is None:
        if not field.no_replacement_reason or not field.no_replacement_reason.strip():
            raise ValueError(
                f"deprecate[{path!r}] has no replacement, so it needs a no_replacement_reason "
                f"saying why nothing replaces it."
            )
        return
    if field.no_replacement_reason is not None:
        raise ValueError(
            f"deprecate[{path!r}] names replacement={field.replacement!r}, so it can't also "
            f"have a no_replacement_reason."
        )
    # check a plain name against the class's fields
    if not field.replacement.isidentifier():
        # otherwise other forms would pass unchecked
        raise ValueError(
            f"deprecate[{path!r}] has replacement={field.replacement!r}, but only a field in "
            f"the same response is supported yet, not nested paths or endpoints."
        )


def _check_deprecated_against(klass: type, deprecate: Mapping[str, DeprecatedField]) -> None:
    """Checks the deprecations against the class they're declared on
    `klass` the decorated TypedDict or request serializer
    `deprecate` the deprecated fields and their declarations
    Returns nothing. Raises ValueError when a replacement isn't a field of `klass`, or a request
    field has a date
    """
    is_request_serializer = isinstance(klass, type) and issubclass(klass, BaseSerializer)
    is_struct = isinstance(klass, type) and issubclass(klass, msgspec.Struct)
    if is_typeddict(klass):
        fields = set(getattr(klass, "__required_keys__", ())) | set(
            getattr(klass, "__optional_keys__", ())
        )
    elif is_request_serializer:
        fields = set(getattr(klass, "_declared_fields", {}))
    elif is_struct:
        fields = {field.encode_name or field.name for field in msgspec.structs.fields(klass)}
    else:
        raise TypeError(
            f"{klass.__name__} declares deprecate=, which needs a TypedDict or a request "
            f"serializer to check the replacement against."
        )
    for path, field in deprecate.items():
        if (is_request_serializer or is_struct) and field.date is not None:
            # nothing browns out request fields, so a date would promise a brownout that won't happen
            raise ValueError(
                f"deprecate[{path!r}] on {klass.__name__} has a date, but request fields have "
                f"no brownout yet. Leave date as None."
            )
        if field.replacement is not None and field.replacement not in fields:
            raise ValueError(
                f"deprecate[{path!r}] has replacement={field.replacement!r}, which isn't a "
                f"field of {klass.__name__} or its bases."
            )


def _shallow(declared: Mapping[str, object]) -> list[str]:
    return [path for path in declared if "." not in path]


def _deep(declared: Mapping[str, object]) -> list[str]:
    return sorted(path for path in declared if "." in path)


def is_response_serializer(klass: type) -> bool:
    # Matched by name: importing sentry.api.serializers.base here would load models.
    return any(
        base.__module__ == "sentry.api.serializers.base" and base.__name__ == "Serializer"
        for base in getattr(klass, "__mro__", ())
    )


def typed_dict_lineage(hint: Any) -> list[Any]:
    """A TypedDict and every TypedDict it inherits from
    `hint` the TypedDict being resolved
    Returns them, `hint` first. A TypedDict subclass doesn't inherit the decorator's override, so
    each one has to be read
    """
    lineage: list[Any] = []
    pending = [hint]
    while pending:
        typed_dict = pending.pop()
        if typed_dict in lineage:
            continue
        lineage.append(typed_dict)
        for base in getattr(typed_dict, "__orig_bases__", ()):
            base = typing.get_origin(base) or base
            if is_typeddict(base):
                pending.append(base)
    return lineage


def typed_dict_override(hint: Any, key: str) -> set[str]:
    """The fields an override names on a TypedDict or any TypedDict it inherits from
    `hint` the TypedDict being resolved
    `key` the override, i.e "exclude_fields" or OMISSION_REASONS_OVERRIDE
    Returns the field names
    """
    names: set[str] = set()
    for typed_dict in typed_dict_lineage(hint):
        names.update(get_override(typed_dict, key, None) or ())
    return names


def typed_dict_override_values(hint: Any, key: str) -> dict[str, Any]:
    """What a {field: value} override declares on a TypedDict or any TypedDict it inherits from
    `hint` the TypedDict
    `key` the override, i.e DEPRECATED_FIELDS_OVERRIDE
    Returns each field's value. A subclass's value wins over a base's
    """
    values: dict[str, Any] = {}
    for typed_dict in typed_dict_lineage(hint):
        for name, value in (get_override(typed_dict, key, None) or {}).items():
            values.setdefault(name, value)
    return values


def _returned_type_name(klass: type) -> str | None:
    """The name of what serialize() is typed to return, when it can be resolved yet."""
    try:
        returned = get_type_hints(klass.serialize).get("return")  # type: ignore[attr-defined]
    except (NameError, TypeError, AttributeError):
        return None
    return getattr(returned, "__name__", None)


def _merge_native(klass: type, key: str, values: Sequence[str]) -> None:
    """Merge rather than replace: a stacked decorator or a base class may have
    set this already, and subclasses inherit the override."""
    if not values:
        return
    existing = get_override(klass, key, []) or []
    set_override(klass, key, list(dict.fromkeys([*existing, *values])))


def _merge_reasons(klass: type, key: str, declared: Mapping[str, object]) -> None:
    if not declared:
        return
    reasons = {**(get_override(klass, key, {}) or {})}
    reasons.update(declared)
    set_override(klass, key, reasons)
