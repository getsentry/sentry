from __future__ import annotations

from collections.abc import Mapping
from datetime import date
from typing import TYPE_CHECKING, Any, TypedDict

from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework.request import Request
from rest_framework.response import Response

from sentry.api.base import Endpoint
from sentry.api.serializers.base import Serializer
from sentry.apidocs.constants import RESPONSE_BAD_REQUEST, RESPONSE_NO_CONTENT
from sentry.apidocs.deprecated_responses import declared_responses, deprecated_response_fields
from sentry.apidocs.omissions import DeprecatedField, sentry_schema_serializer
from sentry.apidocs.utils import inline_sentry_response_serializer


@sentry_schema_serializer(
    deprecate={
        "role": DeprecatedField("Use orgRole.", replacement="orgRole", date=date(2027, 3, 1))
    }
)
class MemberBase(TypedDict):
    orgRole: str
    role: str


# the deprecation is on the base, which a TypedDict subclass doesn't inherit
class Member(MemberBase):
    email: str


@sentry_schema_serializer(
    deprecate={"teams": DeprecatedField("Use teamRoles.", replacement="teamRoles")}
)
class Team(TypedDict):
    teams: list[str]
    teamRoles: list[str]


if TYPE_CHECKING:

    class TypeCheckingOnly(TypedDict):
        role: str


class MemberSerializer(Serializer):
    def serialize(self, obj: Any, attrs: Mapping[Any, Any], user: Any, **kwargs: Any) -> Member:
        raise NotImplementedError


# get_type_hints can't resolve a return type that only exists while type checking
class TypeCheckingOnlySerializer(Serializer):
    def serialize(
        self, obj: Any, attrs: Mapping[Any, Any], user: Any, **kwargs: Any
    ) -> TypeCheckingOnly:
        raise NotImplementedError


class Members(Endpoint):
    permission_classes = ()

    @extend_schema(responses={200: inline_sentry_response_serializer("MemberResponse", Member)})
    def get(self, request: Request) -> Response:
        return Response({})

    @extend_schema(responses={201: MemberSerializer, 400: RESPONSE_BAD_REQUEST})
    def post(self, request: Request) -> Response:
        return Response({})

    @extend_schema(
        responses={"200": inline_sentry_response_serializer("MemberTeams", list[Member] | Team)}
    )
    def put(self, request: Request) -> Response:
        return Response({})

    @extend_schema(
        responses={(200, "application/json"): OpenApiResponse(response=MemberSerializer)}
    )
    def patch(self, request: Request) -> Response:
        return Response({})


class EdgeCases(Endpoint):
    permission_classes = ()

    def get(self, request: Request) -> Response:
        return Response({})

    @extend_schema(summary="Declares no responses")
    def post(self, request: Request) -> Response:
        return Response({})

    @extend_schema(
        responses={
            204: RESPONSE_NO_CONTENT,
            400: inline_sentry_response_serializer("MemberError", Member),
        }
    )
    def put(self, request: Request) -> Response:
        return Response({})

    @extend_schema(responses=inline_sentry_response_serializer("AnyStatus", Member))
    def delete(self, request: Request) -> Response:
        return Response({})


class UnresolvableReturn(Endpoint):
    permission_classes = ()

    @extend_schema(
        responses={
            200: TypeCheckingOnlySerializer,
            201: inline_sentry_response_serializer("TeamResponse", Team),
        }
    )
    def get(self, request: Request) -> Response:
        return Response({})


def test_inline_serializer_reads_base_deprecation() -> None:
    assert deprecated_response_fields(Members, "GET") == {"role"}


def test_response_serializer_reads_serialize_return_type() -> None:
    assert deprecated_response_fields(Members, "POST") == {"role"}


def test_union_and_list_read_every_typed_dict() -> None:
    assert deprecated_response_fields(Members, "PUT") == {"role", "teams"}


def test_open_api_response_under_tuple_key_is_read() -> None:
    assert deprecated_response_fields(Members, "PATCH") == {"role"}


def test_method_without_extend_schema_has_none() -> None:
    assert deprecated_response_fields(EdgeCases, "GET") == frozenset()


def test_extend_schema_without_responses_has_none() -> None:
    assert declared_responses(EdgeCases, "POST") is None
    assert deprecated_response_fields(EdgeCases, "POST") == frozenset()


def test_error_response_field_not_listed() -> None:
    assert deprecated_response_fields(EdgeCases, "PUT") == frozenset()


def test_one_response_for_every_status_is_read() -> None:
    assert deprecated_response_fields(EdgeCases, "DELETE") == {"role"}


def test_missing_method_has_none() -> None:
    assert deprecated_response_fields(EdgeCases, "PATCH") == frozenset()


def test_unresolvable_serialize_return_type_is_skipped() -> None:
    assert deprecated_response_fields(UnresolvableReturn, "GET") == {"teams"}


def test_responses_read_from_extend_schema_closure() -> None:
    # breaks when a drf-spectacular upgrade stops keeping responses= in the generated
    # schema class's closure, which declared_responses depends on
    responses = declared_responses(Members, "POST")

    assert responses == {201: MemberSerializer, 400: RESPONSE_BAD_REQUEST}
