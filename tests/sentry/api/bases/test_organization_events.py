from typing import Any

import pytest
from django.test import RequestFactory
from rest_framework.exceptions import ParseError

from sentry.api.bases.organization_events import (
    OrganizationEventsEndpointBase,
    requests_legacy_dataset,
    requests_legacy_replay_data_source,
)
from sentry.auth import access
from sentry.auth.services.auth import AuthenticatedToken
from sentry.snuba import discover, transactions
from sentry.snuba.sessions_rpc import Sessions
from sentry.snuba.spans_rpc import Spans
from sentry.testutils.cases import TestCase
from sentry.testutils.requests import drf_request_from_request


class OrganizationEventsRoutingHintTest(TestCase):
    def serialize_results(
        self, meta: dict[str, Any], data: list[dict[str, str]], standard_meta: bool = True
    ) -> dict[str, Any]:
        request = drf_request_from_request(RequestFactory().get("/", {"field": ["id"]}))
        return OrganizationEventsEndpointBase().handle_results_with_meta(
            request,
            self.organization,
            [],
            {"data": data, "meta": meta},
            standard_meta=standard_meta,
        )

    def test_routing_hint_preserves_standard_meta(self) -> None:
        meta = {
            "fields": {"id": "string"},
            "routing_hint": "opaque+/==",
            "full_scan": False,
            "bytes_scanned": 123,
        }
        result = self.serialize_results(meta, [{"id": "span-id"}])

        assert result["data"] == [{"id": "span-id"}]
        assert result["meta"]["routingHint"] == "opaque+/=="
        assert result["meta"]["fields"] == {"id": "string"}
        assert result["meta"]["units"] == {"id": None}
        assert result["meta"]["dataScanned"] == "partial"
        assert result["meta"]["bytesScanned"] == 123
        assert "routing_hint" not in result["meta"]

    def test_empty_result_retains_routing_hint(self) -> None:
        result = self.serialize_results({"fields": {}, "routing_hint": "opaque"}, [])

        assert result["data"] == []
        assert result["meta"]["routingHint"] == "opaque"

    def test_missing_routing_hint_is_omitted(self) -> None:
        result = self.serialize_results({"fields": {}}, [])

        assert "routingHint" not in result["meta"]

    def test_empty_routing_hint_is_omitted(self) -> None:
        result = self.serialize_results({"fields": {}, "routing_hint": ""}, [])

        assert "routingHint" not in result["meta"]

    def test_legacy_meta_is_unchanged(self) -> None:
        result = self.serialize_results(
            {"fields": {"id": "string"}, "routing_hint": "opaque"}, [], standard_meta=False
        )

        assert result["meta"] == {
            "id": "string",
            "isMetricsData": False,
            "isMetricsExtractedData": False,
        }


class OrganizationEventsEndpointBaseGetDatasetTest(TestCase):
    def resolve(self, dataset_label: str, **params: str) -> object:
        request = drf_request_from_request(
            RequestFactory().get("/", {"dataset": dataset_label, **params})
        )
        return OrganizationEventsEndpointBase().get_dataset(request, self.organization)

    def test_metrics_resolves_to_transactions(self) -> None:
        assert self.resolve("metrics") is transactions

    def test_on_demand_flag_uses_indexed_events(self) -> None:
        assert self.resolve("metrics", useOnDemandMetrics="true") is transactions

    def test_metrics_enhanced_resolves_to_transactions(self) -> None:
        assert self.resolve("metricsEnhanced") is transactions

    def test_span_metrics_resolves_to_indexed_spans(self) -> None:
        assert self.resolve("spansMetrics") is Spans

    def test_discover_is_unchanged(self) -> None:
        assert self.resolve("discover") is discover

    def test_transactions_is_unchanged(self) -> None:
        assert self.resolve("transactions") is transactions

    def test_sessions_needs_sessions_v2(self) -> None:
        with pytest.raises(ParseError):
            self.resolve("sessions")
        with self.feature("organizations:sessions-v2"):
            assert self.resolve("sessions") is Sessions


class OrganizationEventsEndpointBaseCaseInsensitiveTest(TestCase):
    def resolve(self, **params: str) -> bool:
        request = drf_request_from_request(
            self.make_request(
                user=self.user,
                GET={"project": str(self.project.id), "statsPeriod": "1h", **params},
            )
        )
        request.access = access.from_request(request, self.organization)
        snuba_params = OrganizationEventsEndpointBase().get_snuba_params(request, self.organization)
        return snuba_params.case_insensitive

    def test_one_enables_case_insensitive(self) -> None:
        assert self.resolve(caseInsensitive="1") is True

    def test_true_enables_case_insensitive(self) -> None:
        assert self.resolve(caseInsensitive="true") is True

    def test_zero_keeps_case_sensitive(self) -> None:
        assert self.resolve(caseInsensitive="0") is False

    def test_missing_keeps_case_sensitive(self) -> None:
        assert self.resolve() is False


class RequestsLegacyDatasetTest(TestCase):
    def check(
        self,
        params: dict[str, str],
        *,
        token: bool = True,
        replay_count: bool = False,
        flag: bool = True,
    ) -> bool:
        request = RequestFactory().get("/", params)
        if token:
            request.auth = AuthenticatedToken(kind="api_token", user_id=self.user.id)
        predicate = requests_legacy_replay_data_source if replay_count else requests_legacy_dataset
        with self.feature({"organizations:legacy-datasets-api-brownout": flag}):
            return predicate(drf_request_from_request(request), self.organization)

    def test_legacy_datasets(self) -> None:
        assert self.check({"dataset": "discover"}) is True
        assert self.check({"dataset": "transactions"}) is True
        assert self.check({"dataset": "events"}) is True

    def test_legacy_metrics_datasets(self) -> None:
        assert self.check({"dataset": "metrics"}) is True
        assert self.check({"dataset": "metricsEnhanced"}) is True

    def test_missing_dataset_defaults_to_discover(self) -> None:
        assert self.check({}) is True

    def test_replacement_datasets(self) -> None:
        assert self.check({"dataset": "spans"}) is False
        assert self.check({"dataset": "errors"}) is False

    def test_orgs_without_flag_are_excluded(self) -> None:
        assert self.check({"dataset": "transactions"}, flag=False) is False

    def test_replay_data_source(self) -> None:
        assert self.check({"data_source": "transactions"}, replay_count=True) is True
        assert self.check({"data_source": "spans"}, replay_count=True) is False
        assert self.check({"dataset": "spans"}, replay_count=True) is True
