from __future__ import annotations

from typing import Any

from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response

from sentry.api.base import cell_silo_endpoint
from sentry.api.bases import NoProjects
from sentry.api.paginator import ChainPaginator, GenericOffsetPaginator
from sentry.api.utils import handle_query_errors
from sentry.apidocs.response_types import as_validation_errors
from sentry.exceptions import InvalidSearchQuery
from sentry.models.organization import Organization
from sentry.sessions_v2.accounts import (
    ACCOUNT_SORTS,
    DEFAULT_ACCOUNT_KEY,
    DEFAULT_ACCOUNT_SORT,
    AccountDetail,
    AccountRow,
    AccountSort,
    fetch_account,
    fetch_accounts,
    validate_account_key,
)
from sentry.sessions_v2.endpoints.organization_sessions import (
    _SessionsEndpointBase,
    has_sessions_v2,
)


class AccountKeyField(serializers.CharField):
    def to_internal_value(self, data: Any) -> str:
        value = super().to_internal_value(data)
        try:
            return validate_account_key(value)
        except InvalidSearchQuery as error:
            raise serializers.ValidationError(str(error))


class AccountListSerializer(serializers.Serializer[dict[str, str]]):
    key = AccountKeyField(required=False, default=DEFAULT_ACCOUNT_KEY, max_length=100)
    query = serializers.CharField(required=False, allow_blank=True, default="", max_length=4000)
    sort = serializers.ChoiceField(choices=list(ACCOUNT_SORTS), default=DEFAULT_ACCOUNT_SORT)


class AccountDetailSerializer(serializers.Serializer[dict[str, str]]):
    key = AccountKeyField(required=False, default=DEFAULT_ACCOUNT_KEY, max_length=100)
    query = serializers.CharField(required=False, allow_blank=True, default="", max_length=4000)


@cell_silo_endpoint
class OrganizationSessionAccountsEndpoint(_SessionsEndpointBase):
    def get(self, request: Request, organization: Organization) -> Response:
        """Customer accounts with sessions in range, ranked by how much trouble they're having.

        An account is the value of the session attribute `key` (`account.id` by default; any
        session attribute, e.g. `organization.slug` or `plan`). Each row has the account's
        sessions, users, unhealthy and crashed sessions, users affected, error events and
        issues, the health markers its sessions tripped, its healthy rate per bucket, and that
        rate against its own baseline (the 7 days before) and against every other account.
        `status` is `degraded` (worse than its baseline), `struggling` (worse than the rest),
        `new` or `healthy`.

        `sort` is `trouble` (the default: flagged accounts first, then unhealthy sessions beyond
        what the all-accounts rate expects of their size), `change`, `healthy`, `sessions`,
        `unhealthy`, `users` or `lastSeen`. Totals over every account are the stats endpoint's.
        """
        if not has_sessions_v2(organization, request):
            return Response(status=404)
        serializer = AccountListSerializer(
            data={
                "key": request.GET.get("key") or DEFAULT_ACCOUNT_KEY,
                "query": request.GET.get("query", ""),
                "sort": request.GET.get("sort", DEFAULT_ACCOUNT_SORT),
            }
        )
        if not serializer.is_valid():
            return Response(as_validation_errors(serializer), status=400)
        try:
            snuba_params = self.get_snuba_params(request, organization)
        except NoProjects:
            return self.paginate(request=request, paginator=ChainPaginator([]))
        key: str = serializer.validated_data["key"]
        query: str = serializer.validated_data["query"]
        sort: AccountSort = serializer.validated_data["sort"]

        def data_fn(offset: int, limit: int) -> list[AccountRow]:
            rows, _ = fetch_accounts(snuba_params, key, query, sort, offset, limit)
            return rows

        with handle_query_errors():
            return self.paginate(
                request=request,
                paginator=GenericOffsetPaginator(data_fn=data_fn),
                default_per_page=25,
                max_per_page=100,
            )


@cell_silo_endpoint
class OrganizationSessionAccountsStatsEndpoint(_SessionsEndpointBase):
    def get(self, request: Request, organization: Organization) -> Response:
        """Every account together: how many, their sessions, users and healthy rate, and how
        many are degraded against their own baseline or struggling against the rest."""
        if not has_sessions_v2(organization, request):
            return Response(status=404)
        serializer = AccountDetailSerializer(
            data={
                "key": request.GET.get("key") or DEFAULT_ACCOUNT_KEY,
                "query": request.GET.get("query", ""),
            }
        )
        if not serializer.is_valid():
            return Response(as_validation_errors(serializer), status=400)
        try:
            snuba_params = self.get_snuba_params(request, organization)
        except NoProjects:
            return Response(status=404)
        with handle_query_errors():
            _, totals = fetch_accounts(
                snuba_params,
                serializer.validated_data["key"],
                serializer.validated_data["query"],
                DEFAULT_ACCOUNT_SORT,
                0,
                0,
            )
        return Response(totals)


@cell_silo_endpoint
class OrganizationSessionAccountDetailsEndpoint(_SessionsEndpointBase):
    def get(self, request: Request, organization: Organization, account: str) -> Response:
        """One account: its numbers as the list ranks them, its healthy rate over time beside
        every account's, and the issues its error events are in. Its users and sessions are the
        Users and Sessions pages filtered to `<key>:<account>`."""
        if not has_sessions_v2(organization, request):
            return Response(status=404)
        serializer = AccountDetailSerializer(
            data={
                "key": request.GET.get("key") or DEFAULT_ACCOUNT_KEY,
                "query": request.GET.get("query", ""),
            }
        )
        if not serializer.is_valid():
            return Response(as_validation_errors(serializer), status=400)
        try:
            snuba_params = self.get_snuba_params(request, organization)
        except NoProjects:
            return Response(status=404)
        with handle_query_errors():
            detail: AccountDetail | None = fetch_account(
                snuba_params,
                serializer.validated_data["key"],
                account,
                serializer.validated_data["query"],
            )
        if detail is None:
            return Response(status=404)
        return Response(detail)
