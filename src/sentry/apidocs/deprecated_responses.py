"""Finding an endpoint method's deprecated response fields at request time, from the
responses its @extend_schema declares.
"""

from __future__ import annotations

import functools
import types
import typing
from collections.abc import Mapping
from typing import Annotated, Any, get_type_hints, is_typeddict

from drf_spectacular.utils import OpenApiResponse
from rest_framework.fields import empty

# from omissions, since spectacular_ports would import back into sentry.api from sentry.api.base
from sentry.apidocs.omissions import (
    DEPRECATED_FIELDS_OVERRIDE,
    DeprecatedField,
    is_response_serializer,
    typed_dict_override_values,
)


class _Scope:
    """What drf-spectacular's is_in_scope reads, for a method outside a schema build"""

    def __init__(self, method: str) -> None:
        self.method = method
        self.view = self
        self.request = None
        self.kwargs: dict[str, Any] = {}

    def determine_version(self, request: Any, **kwargs: Any) -> tuple[None, None]:
        return None, None


def declared_responses(view_cls: type, method: str) -> Any:
    """The responses @extend_schema declares for one method of an endpoint
    `view_cls` the endpoint class
    `method` the HTTP method, i.e "GET"
    Returns the responses value, or None when the method declares none
    """
    handler = getattr(view_cls, method.lower(), None)
    schema_cls = getattr(handler, "kwargs", {}).get("schema")
    if schema_cls is None:
        return None
    scope = _Scope(method.upper())
    # @extend_schema keeps responses= only in the closure of the schema class it generates.
    # calling get_response_serializers() instead would fall back to guessing the view's
    # serializer when none was declared, which logs an error on every request
    for klass in schema_cls.__mro__:
        func = klass.__dict__.get("get_response_serializers")
        if func is None or func.__closure__ is None:
            continue
        cells = dict(zip(func.__code__.co_freevars, func.__closure__))
        if "responses" not in cells or "is_in_scope" not in cells:
            continue
        responses = cells["responses"].cell_contents
        if responses is not empty and cells["is_in_scope"].cell_contents(scope):
            return responses
    return None


def _status(key: Any) -> int | None:
    """The status code of a responses key
    `key` an int, a string like "200", or a (status, media type) tuple
    Returns the status, or None when the key isn't one
    """
    if isinstance(key, tuple):
        key = key[0]
    try:
        return int(key)
    except (TypeError, ValueError):
        return None


def _success_responses(responses: Any) -> list[Any]:
    """The 2xx entries of a responses value
    `responses` a dict keyed by status, or one response for every status
    """
    if not isinstance(responses, dict):
        return [responses]
    entries = []
    for key, value in responses.items():
        status = _status(key)
        if status is not None and 200 <= status < 300:
            entries.append(value)
    return entries


def _collect_typed_dicts(hint: Any, found: set[Any]) -> None:
    """Adds the TypedDicts a response returns at its top level
    `hint` a response: OpenApiResponse, inline serializer, response Serializer, TypedDict,
    list[...] or a union of them
    `found` the set the TypedDicts are added to
    """
    if isinstance(hint, OpenApiResponse):
        _collect_typed_dicts(hint.response, found)
        return
    # inline_sentry_response_serializer keeps the type on the class it makes
    type_schema = getattr(hint, "typeSchema", None)
    if type_schema is not None:
        _collect_typed_dicts(type_schema, found)
        return
    if is_typeddict(hint):
        found.add(hint)
        return
    if is_response_serializer(hint):
        # the schema is what serialize() is typed to return, as SentryResponseSerializerExtension reads it
        try:
            returned = get_type_hints(hint.serialize).get("return")
        except (NameError, TypeError):
            # an unresolvable return type is skipped, which can only leave a deprecated field out
            return
        _collect_typed_dicts(returned, found)
        return
    # dict[str, X] keys aren't field names, and DRF serializers have no TypedDict, so both are skipped
    origin = typing.get_origin(hint)
    if origin is Annotated:
        _collect_typed_dicts(typing.get_args(hint)[0], found)
    elif origin is list or origin is typing.Union or origin is types.UnionType:
        for arg in typing.get_args(hint):
            _collect_typed_dicts(arg, found)


@functools.cache
def deprecated_response_fields(view_cls: type, method: str) -> Mapping[str, DeprecatedField]:
    """The deprecated top-level fields of one endpoint method's 2xx responses
    `view_cls` the endpoint class
    `method` the HTTP method, i.e "GET"
    Returns each field and its declaration, empty when nothing is deprecated or the method
    declares no responses. Cached, since declarations don't change while the process runs
    """
    responses = declared_responses(view_cls, method)
    if responses is None:
        return types.MappingProxyType({})
    found: set[Any] = set()
    for entry in _success_responses(responses):
        _collect_typed_dicts(entry, found)
    fields: dict[str, DeprecatedField] = {}
    for typed_dict in found:
        fields.update(typed_dict_override_values(typed_dict, DEPRECATED_FIELDS_OVERRIDE))
    # read-only, since the cache hands the same mapping to every request
    return types.MappingProxyType(fields)
