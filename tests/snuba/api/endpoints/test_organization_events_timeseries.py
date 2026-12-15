from __future__ import annotations

from datetime import timedelta
from typing import Any
from unittest import mock
from unittest.mock import MagicMock

import pytest
from django.urls import reverse
from rest_framework.response import Response

from sentry.api.bases.organization_events import (
    LEGACY_DATASETS_DEPRECATION_DATE,
    LEGACY_DATASETS_GONE_MESSAGE,
)
from sentry.api.endpoints.timeseries import IncompleteReason
from sentry.ingestion_delay.status import IngestionDelayStatus, IngestionStatus
from sentry.testutils.cases import APITestCase, SnubaTestCase
from sentry.testutils.helpers.datetime import before_now, freeze_time
from sentry.testutils.helpers.options import override_options
from sentry.utils.samples import load_data
from tests.sentry.issues.test_utils import SearchIssueTestMixin


class OrganizationEventsTimeseriesTransformationsTest(APITestCase):
    endpoint = "sentry-api-0-organization-events-timeseries"

    def setUp(self) -> None:
        super().setUp()
        self.login_as(self.user)
        self.org = self.create_organization(owner=self.user)

    def test_invalid_transformations_with_no_projects(self) -> None:
        with self.feature(
            {
                "organizations:discover-basic": True,
                "organizations:explore-interpolation-and-smoothing": True,
            }
        ):
            response = self.get_error_response(
                self.org.slug, **{"transformations[-1]": ["fill(locf)"]}, status_code=400
            )

        assert response.data == {"detail": "Invalid transformations index"}

    def test_invalid_transformation_function_with_no_projects(self) -> None:
        with self.feature(
            {
                "organizations:discover-basic": True,
                "organizations:explore-interpolation-and-smoothing": True,
            }
        ):
            response = self.get_error_response(
                self.org.slug, **{"transformations[0]": ["smooth(linear,3)"]}, status_code=400
            )

        assert response.data == {
            "detail": "smooth(linear,3): mode argument invalid: expected one of sma, ema, asap"
        }

    def test_transformations_rejected_when_feature_disabled(self) -> None:
        with self.feature(
            {
                "organizations:discover-basic": True,
                "organizations:explore-interpolation-and-smoothing": False,
            }
        ):
            response = self.get_error_response(
                self.org.slug,
                **{"dataset": "spans", "transformations[0]": ["fill(locf)"]},
                status_code=400,
            )

        assert response.data == {
            "detail": "Timeseries transformations are not enabled for this organization"
        }

    def test_transformations_rejected_for_unsupported_dataset(self) -> None:
        for dataset in [
            "discover",
            "errors",
            "transactions",
            "metrics",
            "metricsEnhanced",
            "profiles",
            "profileFunctions",
            "issuePlatform",
        ]:
            with self.feature(
                {
                    "organizations:discover-basic": True,
                    "organizations:explore-interpolation-and-smoothing": True,
                }
            ):
                response = self.get_error_response(
                    self.org.slug,
                    **{"dataset": dataset, "transformations[0]": ["fill(zero)"], "project": -1},
                    status_code=400,
                )

            assert response.data == {
                "detail": f"Timeseries transformations are not supported for dataset {dataset}"
            }

    def test_uptime_timeseries_rejected_with_no_projects(self) -> None:
        cases: list[tuple[bool, dict[str, Any]]] = [
            (False, {}),
            (True, {}),
            (False, {"transformations[0]": ["fill(zero)"]}),
            (True, {"transformations[0]": ["fill(zero)"]}),
            (True, {"topEvents": 5, "groupBy": "project.id"}),
            (True, {"comparisonDelta": 86400}),
        ]
        for enabled, params in cases:
            with self.feature(
                {
                    "organizations:discover-basic": True,
                    "organizations:explore-interpolation-and-smoothing": enabled,
                }
            ):
                response = self.get_error_response(
                    self.org.slug,
                    dataset="uptime_results",
                    **params,
                    status_code=400,
                )

            assert response.data == {
                "detail": "Timeseries queries are not supported for dataset uptime_results"
            }

    def test_uptime_timeseries_rejected_with_projects(self) -> None:
        project = self.create_project(organization=self.org, teams=[])
        with self.feature("organizations:discover-basic"):
            response = self.get_error_response(
                self.org.slug, dataset="uptime_results", project=project.id, status_code=400
            )

        assert response.data == {
            "detail": "Timeseries queries are not supported for dataset uptime_results"
        }

    def test_grouped_comparisons_rejected(self) -> None:
        for dataset, enabled, transformations in [
            ("spans", False, {}),
            ("spans", True, {}),
            ("spans", False, {"transformations[0]": ["fill(zero)"]}),
            ("spans", True, {"transformations[0]": ["fill(zero)"]}),
            ("discover", False, {}),
            ("discover", True, {"transformations[0]": ["fill(zero)"]}),
        ]:
            for comparison_delta in [0, 86400]:
                with self.feature(
                    {
                        "organizations:discover-basic": True,
                        "organizations:explore-interpolation-and-smoothing": enabled,
                    }
                ):
                    response = self.get_error_response(
                        self.org.slug,
                        **{
                            "dataset": dataset,
                            "topEvents": 5,
                            "groupBy": "project.id",
                            "comparisonDelta": comparison_delta,
                            **transformations,
                        },
                        status_code=400,
                    )

                assert response.data == {
                    "detail": "comparisonDelta is not supported with topEvents"
                }

    def test_non_aggregate_yaxis_rejected(self) -> None:
        project = self.create_project(organization=self.org)
        for dataset in ["errors", "discover"]:
            with self.feature("organizations:discover-basic"):
                response = self.client.get(
                    reverse(
                        self.endpoint,
                        kwargs={"organization_id_or_slug": self.org.slug},
                    ),
                    data={
                        "project": project.id,
                        "dataset": dataset,
                        "yAxis": ["count()", "release"],
                    },
                )

            assert response.status_code == 400, response.content
            assert response.data == {
                "detail": "Invalid yAxis 'release': expected a function or equation"
            }

    def test_no_transformations_when_feature_disabled(self) -> None:
        with self.feature(
            {
                "organizations:discover-basic": True,
                "organizations:explore-interpolation-and-smoothing": False,
            }
        ):
            response = self.get_success_response(self.org.slug, transformationsExtra="ignored")

        assert response.data == {"timeSeries": []}

    def test_invalid_transformations_when_feature_disabled(self) -> None:
        for params, detail in [
            ({"transformations[-1]": ["fill(locf)"]}, "Invalid transformations index"),
            (
                {"transformations[0]": ["smooth(linear,3)"]},
                "smooth(linear,3): mode argument invalid: expected one of sma, ema, asap",
            ),
        ]:
            with self.feature(
                {
                    "organizations:discover-basic": True,
                    "organizations:explore-interpolation-and-smoothing": False,
                }
            ):
                response = self.get_error_response(self.org.slug, **params, status_code=400)

            assert response.data == {"detail": detail}

    def test_supported_transformations_with_no_projects(self) -> None:
        for dataset in [
            "spans",
            "spansMetrics",
            "logs",
            "ourlogs",
            "tracemetrics",
            "preprodSize",
            "occurrences",
            "processing_errors",
            "profile_functions",
        ]:
            with self.feature(
                {
                    "organizations:discover-basic": True,
                    "organizations:explore-interpolation-and-smoothing": True,
                    "organizations:test-occurrences-dataset": True,
                }
            ):
                response = self.get_success_response(
                    self.org.slug,
                    **{"dataset": dataset, "transformations[0]": ["fill(zero)"]},
                )

            assert response.data == {"timeSeries": []}


class OrganizationEventsTimeseriesEndpointTest(APITestCase, SnubaTestCase, SearchIssueTestMixin):
    endpoint = "sentry-api-0-organization-events-timeseries"

    def setUp(self) -> None:
        super().setUp()
        self.login_as(user=self.user)
        self.authed_user = self.user

        self.start = before_now(days=1).replace(hour=10, minute=0, second=0, microsecond=0)
        self.end = self.start + timedelta(hours=2)

        self.project = self.create_project()
        self.project2 = self.create_project()
        self.user = self.create_user()
        self.user2 = self.create_user()
        transaction = load_data(
            "transaction",
            start_timestamp=self.start + timedelta(minutes=1),
            timestamp=self.start + timedelta(minutes=3),
        )
        transaction.update(
            {
                "transaction": "very bad",
                "tags": {"sentry:user": self.user.email},
            }
        )
        self.store_event(
            data=transaction,
            project_id=self.project.id,
        )
        transaction = load_data(
            "transaction",
            start_timestamp=self.start + timedelta(hours=1, minutes=1),
            timestamp=self.start + timedelta(hours=1, minutes=3),
        )
        transaction.update(
            {
                "transaction": "oh my",
                "tags": {"sentry:user": self.user2.email},
            }
        )
        self.store_event(
            data=transaction,
            project_id=self.project2.id,
        )
        transaction = load_data(
            "transaction",
            start_timestamp=self.start + timedelta(hours=1, minutes=2),
            timestamp=self.start + timedelta(hours=1, minutes=4),
        )
        transaction.update(
            {
                "transaction": "very bad",
                "tags": {"sentry:user": self.user2.email},
            }
        )
        self.store_event(
            data=transaction,
            project_id=self.project2.id,
        )
        self.url = reverse(
            "sentry-api-0-organization-events-timeseries",
            kwargs={"organization_id_or_slug": self.project.organization.slug},
        )

    def do_request(
        self,
        data: dict[str, Any],
        url: str | None = None,
        features: dict[str, bool] | None = None,
    ) -> Response:
        if features is None:
            features = {"organizations:discover-basic": True}
        with self.feature(features):
            response: Response = self.client.get(
                self.url if url is None else url, data=data, format="json"
            )
            return response

    def test_no_projects(self) -> None:
        org = self.create_organization(owner=self.user)
        self.login_as(user=self.user)

        url = reverse(self.endpoint, kwargs={"organization_id_or_slug": org.slug})
        response = self.do_request({}, url)

        assert response.status_code == 200, response.content
        data = response.data
        assert "timeSeries" in data
        assert len(data["timeSeries"]) == 0
        assert "meta" not in data

    @pytest.mark.querybuilder
    def test_simple(self) -> None:
        response = self.do_request(
            {
                "start": self.start,
                "end": self.end,
                "interval": "1h",
                "project": [self.project.id, self.project2.id],
            },
        )
        assert response.status_code == 200, response.content
        assert response.data["meta"] == {
            "dataset": "discover",
            "start": self.start.timestamp() * 1000,
            "end": self.end.timestamp() * 1000,
        }
        assert len(response.data["timeSeries"]) == 1
        timeseries = response.data["timeSeries"][0]
        assert len(timeseries["values"]) == 3
        assert timeseries["yAxis"] == "count()"
        assert timeseries["values"] == [
            {
                "incomplete": False,
                "timestamp": self.start.timestamp() * 1000,
                "value": 1,
            },
            {
                "incomplete": False,
                "timestamp": self.start.timestamp() * 1000 + 3_600_000 * 1,
                "value": 2,
            },
            {
                "incomplete": True,
                "incompleteReason": IncompleteReason.EXCEEDS_QUERY_RANGE,
                "timestamp": self.start.timestamp() * 1000 + 3_600_000 * 2,
                "value": 0,
            },
        ]
        assert timeseries["meta"] == {
            "valueType": "integer",
            "valueUnit": None,
            "interval": 3_600_000,
        }

    def test_legacy_transformations_rejected(self) -> None:
        response = self.do_request(
            {
                "start": self.start,
                "end": self.end,
                "interval": "1h",
                "project": [self.project.id, self.project2.id],
                "transformations[0]": ["fill(locf)", "smooth(sma,3)"],
            },
            features={
                "organizations:discover-basic": True,
                "organizations:explore-interpolation-and-smoothing": True,
            },
        )

        assert response.status_code == 400, response.content
        assert response.data == {
            "detail": "Timeseries transformations are not supported for dataset discover"
        }

    def test_simple_multiple_yaxis(self) -> None:
        response = self.do_request(
            data={
                "start": self.start,
                "end": self.end,
                "interval": "1h",
                "yAxis": ["count()", "count_unique(user)"],
                "project": [self.project.id, self.project2.id],
            },
        )

        assert response.status_code == 200, response.content
        assert response.data["meta"] == {
            "dataset": "discover",
            "start": self.start.timestamp() * 1000,
            "end": self.end.timestamp() * 1000,
        }
        assert len(response.data["timeSeries"]) == 2
        timeseries = response.data["timeSeries"][0]
        assert len(timeseries["values"]) == 3
        assert timeseries["yAxis"] == "count()"
        assert timeseries["values"] == [
            {
                "incomplete": False,
                "timestamp": self.start.timestamp() * 1000,
                "value": 1,
            },
            {
                "incomplete": False,
                "timestamp": self.start.timestamp() * 1000 + 3_600_000 * 1,
                "value": 2,
            },
            {
                "incomplete": True,
                "incompleteReason": IncompleteReason.EXCEEDS_QUERY_RANGE,
                "timestamp": self.start.timestamp() * 1000 + 3_600_000 * 2,
                "value": 0,
            },
        ]
        assert timeseries["meta"] == {
            "valueType": "integer",
            "valueUnit": None,
            "interval": 3_600_000,
        }

        timeseries = response.data["timeSeries"][1]
        assert len(timeseries["values"]) == 3
        assert timeseries["yAxis"] == "count_unique(user)"
        assert timeseries["values"] == [
            {
                "incomplete": False,
                "timestamp": self.start.timestamp() * 1000,
                "value": 1,
            },
            {
                "incomplete": False,
                "timestamp": self.start.timestamp() * 1000 + 3_600_000 * 1,
                "value": 1,
            },
            {
                "incomplete": True,
                "incompleteReason": IncompleteReason.EXCEEDS_QUERY_RANGE,
                "timestamp": self.start.timestamp() * 1000 + 3_600_000 * 2,
                "value": 0,
            },
        ]
        assert timeseries["meta"] == {
            "valueType": "integer",
            "valueUnit": None,
            "interval": 3_600_000,
        }

    def test_simple_top_events(self) -> None:
        response = self.do_request(
            data={
                "start": self.start,
                "end": self.end,
                "interval": "1h",
                "yAxis": ["count()", "p95()"],
                "groupBy": ["count()", "message"],
                "orderby": ["-count()"],
                "topEvents": 5,
                "project": [self.project.id, self.project2.id],
            },
        )

        assert response.status_code == 200, response.content
        assert response.data["meta"] == {
            "dataset": "discover",
            "start": self.start.timestamp() * 1000,
            "end": self.end.timestamp() * 1000,
        }
        assert len(response.data["timeSeries"]) == 4
        timeseries = response.data["timeSeries"][0]
        assert len(timeseries["values"]) == 3
        assert timeseries["yAxis"] == "count()"
        assert timeseries["groupBy"] == [{"key": "message", "value": "very bad"}]
        assert timeseries["meta"] == {
            "order": 0,
            "isOther": False,
            "valueType": "integer",
            "valueUnit": None,
            "interval": 3_600_000,
        }
        assert timeseries["values"] == [
            {
                "incomplete": False,
                "timestamp": self.start.timestamp() * 1000,
                "value": 1,
            },
            {
                "incomplete": False,
                "timestamp": self.start.timestamp() * 1000 + 3_600_000 * 1,
                "value": 1,
            },
            {
                "incomplete": True,
                "incompleteReason": IncompleteReason.EXCEEDS_QUERY_RANGE,
                "timestamp": self.start.timestamp() * 1000 + 3_600_000 * 2,
                "value": 0,
            },
        ]

        timeseries = response.data["timeSeries"][1]
        assert len(timeseries["values"]) == 3
        assert timeseries["yAxis"] == "p95()"
        assert timeseries["groupBy"] == [{"key": "message", "value": "very bad"}]
        assert timeseries["meta"] == {
            "order": 0,
            "isOther": False,
            "valueUnit": "millisecond",
            "valueType": "duration",
            "interval": 3_600_000,
        }
        assert timeseries["values"] == [
            {
                "incomplete": False,
                "timestamp": self.start.timestamp() * 1000,
                "value": 120000.0,
            },
            {
                "incomplete": False,
                "timestamp": self.start.timestamp() * 1000 + 3_600_000 * 1,
                "value": 120000.0,
            },
            {
                "incomplete": True,
                "incompleteReason": IncompleteReason.EXCEEDS_QUERY_RANGE,
                "timestamp": self.start.timestamp() * 1000 + 3_600_000 * 2,
                "value": 0,
            },
        ]

        timeseries = response.data["timeSeries"][2]
        assert len(timeseries["values"]) == 3
        assert timeseries["yAxis"] == "count()"
        assert timeseries["groupBy"] == [{"key": "message", "value": "oh my"}]
        assert timeseries["meta"] == {
            "order": 1,
            "isOther": False,
            "valueType": "integer",
            "valueUnit": None,
            "interval": 3_600_000,
        }
        assert timeseries["values"] == [
            {
                "incomplete": False,
                "timestamp": self.start.timestamp() * 1000,
                "value": 0,
            },
            {
                "incomplete": False,
                "timestamp": self.start.timestamp() * 1000 + 3_600_000 * 1,
                "value": 1,
            },
            {
                "incomplete": True,
                "incompleteReason": IncompleteReason.EXCEEDS_QUERY_RANGE,
                "timestamp": self.start.timestamp() * 1000 + 3_600_000 * 2,
                "value": 0,
            },
        ]

        timeseries = response.data["timeSeries"][3]
        assert len(timeseries["values"]) == 3
        assert timeseries["yAxis"] == "p95()"
        assert timeseries["groupBy"] == [{"key": "message", "value": "oh my"}]
        assert timeseries["meta"] == {
            "order": 1,
            "isOther": False,
            "valueUnit": "millisecond",
            "valueType": "duration",
            "interval": 3_600_000,
        }
        assert timeseries["values"] == [
            {
                "incomplete": False,
                "timestamp": self.start.timestamp() * 1000,
                "value": 0,
            },
            {
                "incomplete": False,
                "timestamp": self.start.timestamp() * 1000 + 3_600_000 * 1,
                "value": 120000.0,
            },
            {
                "incomplete": True,
                "incompleteReason": IncompleteReason.EXCEEDS_QUERY_RANGE,
                "timestamp": self.start.timestamp() * 1000 + 3_600_000 * 2,
                "value": 0,
            },
        ]

    def test_top_events_no_results(self) -> None:
        for dataset in ["errors", "discover", "transactions"]:
            response = self.do_request(
                data={
                    "start": self.start,
                    "end": self.end,
                    "interval": "1h",
                    "yAxis": ["count()", "count_unique(user)", "epm()"],
                    "groupBy": ["count()", "message"],
                    "orderby": ["-count()"],
                    "topEvents": 5,
                    "project": [self.project.id],
                    "dataset": dataset,
                    "query": "message:synthetic-no-match",
                },
            )

            assert response.status_code == 200, response.content
            assert len(response.data["timeSeries"]) == 3
            count, unique_users, events_per_minute = response.data["timeSeries"]
            assert count["yAxis"] == "count()"
            assert unique_users["yAxis"] == "count_unique(user)"
            assert events_per_minute["yAxis"] == "epm()"
            integer_meta = {
                "valueType": "integer",
                "valueUnit": None,
                "interval": 3_600_000,
            }
            assert count["meta"] == integer_meta
            assert unique_users["meta"] == integer_meta
            assert events_per_minute["meta"] == {
                "valueType": "rate",
                "valueUnit": "1/minute",
                "interval": 3_600_000,
            }
            expected_values: list[dict[str, Any]] = [
                {
                    "incomplete": False,
                    "timestamp": (self.start + timedelta(hours=hour)).timestamp() * 1000,
                    "value": 0,
                }
                for hour in range(2)
            ] + [
                {
                    "incomplete": True,
                    "incompleteReason": IncompleteReason.EXCEEDS_QUERY_RANGE,
                    "timestamp": self.end.timestamp() * 1000,
                    "value": 0,
                }
            ]
            assert count["values"] == expected_values
            assert unique_users["values"] == expected_values
            assert events_per_minute["values"] == expected_values

    def test_errors_top_events(self) -> None:
        for message, minutes in [("very bad", 1), ("very bad", 2), ("oh my", 3)]:
            self.store_event(
                data={
                    "message": message,
                    "timestamp": (self.start + timedelta(minutes=minutes)).isoformat(),
                    "fingerprint": [message],
                },
                project_id=self.project.id,
            )

        response = self.do_request(
            data={
                "start": self.start,
                "end": self.end,
                "interval": "1h",
                "yAxis": "count()",
                "groupBy": ["count()", "message"],
                "orderby": ["-count()"],
                "topEvents": 1,
                "project": [self.project.id],
                "dataset": "errors",
            },
        )

        assert response.status_code == 200, response.content
        assert len(response.data["timeSeries"]) == 2

        other, top = response.data["timeSeries"]
        assert top["groupBy"] == [{"key": "message", "value": "very bad"}]
        assert top["meta"]["isOther"] is False
        assert top["meta"]["order"] == 0
        assert top["values"][0]["value"] == 2

        assert other["groupBy"] is None
        assert other["meta"]["isOther"] is True
        assert other["meta"]["order"] == 1
        assert other["values"][0]["value"] == 1

    def test_incomplete_bucket(self) -> None:
        with freeze_time(self.end):
            response = self.do_request(
                {
                    "start": self.start,
                    "end": self.end,
                    "interval": "1h",
                    "project": [self.project.id, self.project2.id],
                },
            )
        assert response.status_code == 200, response.content
        assert response.data["meta"] == {
            "dataset": "discover",
            "start": self.start.timestamp() * 1000,
            "end": self.end.timestamp() * 1000,
        }
        assert len(response.data["timeSeries"]) == 1
        timeseries = response.data["timeSeries"][0]
        assert len(timeseries["values"]) == 3
        assert timeseries["yAxis"] == "count()"
        assert timeseries["values"] == [
            {
                "incomplete": False,
                "timestamp": self.start.timestamp() * 1000,
                "value": 1,
            },
            {
                "incomplete": True,
                "incompleteReason": IncompleteReason.INGESTION_PENDING,
                "timestamp": self.start.timestamp() * 1000 + 3_600_000 * 1,
                "value": 2,
            },
            {
                "incomplete": True,
                "incompleteReason": IncompleteReason.NOT_ELAPSED,
                "timestamp": self.start.timestamp() * 1000 + 3_600_000 * 2,
                "value": 0,
            },
        ]
        assert timeseries["meta"] == {
            "valueType": "integer",
            "valueUnit": None,
            "interval": 3_600_000,
        }

    def _api_token_request(self, data: dict[str, Any], features: dict[str, bool]) -> Response:
        api_key = self.create_api_key(organization=self.organization, scope_list=["org:read"])
        with self.feature(features):
            response: Response = self.client.get(
                self.url,
                data=data,
                format="json",
                HTTP_AUTHORIZATION=self.create_basic_auth_header(api_key.key),
            )
            return response

    @mock.patch("sentry.api.endpoints.organization_events_timeseries.sdk_logger")
    def test_legacy_dataset_log_fires_for_discover(self, mock_sdk_logger: mock.MagicMock) -> None:
        data = {
            "start": self.start,
            "end": self.end,
            "interval": "1h",
            "project": [self.project.id],
        }
        self._api_token_request(
            data,
            features={
                "organizations:discover-basic": True,
                "organizations:events-endpoint-transactions-discover-blocked": True,
            },
        )

        mock_sdk_logger.warning.assert_called_once()
        _, kwargs = mock_sdk_logger.warning.call_args
        assert kwargs["attributes"] == {
            "org_id": self.organization.id,
            "org_slug": self.organization.slug,
            "is_blocked": True,
            # no dataset param was passed, so the requested value is empty
            "requested_dataset": "",
            # but the default dataset is used
            "effective_dataset": "discover",
            "endpoint_name": "organization-events-timeseries",
        }

    @mock.patch("sentry.api.endpoints.organization_events_timeseries.sdk_logger")
    def test_legacy_dataset_log_fires_for_transactions(
        self, mock_sdk_logger: mock.MagicMock
    ) -> None:
        data = {
            "start": self.start,
            "end": self.end,
            "interval": "1h",
            "project": [self.project.id],
            "dataset": "transactions",
        }
        self._api_token_request(
            data,
            features={
                "organizations:discover-basic": True,
                "organizations:events-endpoint-transactions-discover-blocked": True,
            },
        )

        mock_sdk_logger.warning.assert_called_once()
        _, kwargs = mock_sdk_logger.warning.call_args
        assert kwargs["attributes"]["effective_dataset"] == "transactions"
        assert kwargs["attributes"]["requested_dataset"] == "transactions"

    @mock.patch("sentry.api.endpoints.organization_events_timeseries.sdk_logger")
    def test_legacy_dataset_log_fires_for_allowlisted_org(
        self, mock_sdk_logger: mock.MagicMock
    ) -> None:
        data = {
            "start": self.start,
            "end": self.end,
            "interval": "1h",
            "project": [self.project.id],
        }
        self._api_token_request(
            data,
            features={
                "organizations:discover-basic": True,
                "organizations:events-endpoint-transactions-discover-blocked": False,
            },
        )

        mock_sdk_logger.warning.assert_called_once()
        _, kwargs = mock_sdk_logger.warning.call_args
        assert kwargs["attributes"]["is_blocked"] is False

    @mock.patch("sentry.api.endpoints.organization_events_timeseries.sdk_logger")
    def test_legacy_dataset_log_not_fired_for_non_external_request(
        self, mock_sdk_logger: mock.MagicMock
    ) -> None:
        data = {
            "start": self.start,
            "end": self.end,
            "interval": "1h",
            "project": [self.project.id],
        }
        # do_request uses a session login, not an API token
        self.do_request(
            data,
            features={
                "organizations:discover-basic": True,
                "organizations:events-endpoint-transactions-discover-blocked": True,
            },
        )

        mock_sdk_logger.warning.assert_not_called()

    @mock.patch("sentry.api.endpoints.organization_events_timeseries.sdk_logger")
    def test_legacy_dataset_log_not_fired_for_non_legacy_dataset(
        self, mock_sdk_logger: mock.MagicMock
    ) -> None:
        data = {
            "start": self.start,
            "end": self.end,
            "interval": "1h",
            "project": [self.project.id],
            "dataset": "errors",
        }
        self._api_token_request(
            data,
            features={
                "organizations:discover-basic": True,
                "organizations:events-endpoint-transactions-discover-blocked": True,
            },
        )

        mock_sdk_logger.warning.assert_not_called()

    def test_legacy_dataset_brownout(self) -> None:
        data = {"interval": "1h", "statsPeriod": "1d", "project": [self.project.id]}
        brownout = LEGACY_DATASETS_DEPRECATION_DATE.replace(hour=12)
        with (
            self.settings(SENTRY_SELF_HOSTED=False, SENTRY_API_DEPRECATION_BROWNOUTS=True),
            freeze_time(brownout),
        ):
            response = self._api_token_request(
                data,
                features={
                    "organizations:discover-basic": True,
                    "organizations:legacy-datasets-api-brownout": True,
                },
            )

        assert response.status_code == 410
        assert response.data == {"message": LEGACY_DATASETS_GONE_MESSAGE}


class OrganizationEventsTimeseriesIngestionDelayTest(APITestCase):
    endpoint = "sentry-api-0-organization-events-timeseries"

    def setUp(self) -> None:
        super().setUp()
        self.login_as(user=self.user)
        self.end = before_now(days=1).replace(minute=0, second=0, microsecond=0)
        self.start = self.end - timedelta(hours=2)
        self.url = reverse(
            self.endpoint,
            kwargs={"organization_id_or_slug": self.organization.slug},
        )

    def _do_request(
        self,
        features: dict[str, bool],
        dataset: str = "spans",
        skip_past_windows: bool | None = False,
    ) -> Response:
        # The default window ended about a day ago, so the past window skip is off by default
        # here to exercise the lookup. Pass None to use the registered option default.
        data: dict[str, Any] = {
            "start": self.start,
            "end": self.end,
            "interval": "1h",
            "project": [self.project.id],
            "dataset": dataset,
        }
        option_overrides = (
            {}
            if skip_past_windows is None
            else {"ingestion-delay.skip-for-past-windows": skip_past_windows}
        )
        with self.feature(features), override_options(option_overrides):
            response: Response = self.client.get(self.url, data=data, format="json")
            return response

    @mock.patch("sentry.api.endpoints.organization_events_timeseries.get_ingestion_delay_status")
    def test_ingestion_delay_skipped_for_window_ended_over_a_day_ago(
        self, mock_lookup: MagicMock
    ) -> None:
        self.end = before_now(hours=25)
        self.start = self.end - timedelta(hours=1)
        response = self._do_request(
            {
                "organizations:visibility-explore-view": True,
                "organizations:measured-ingestion-delay-metadata": True,
            },
            skip_past_windows=None,
        )
        assert response.status_code == 200, response.content
        assert not mock_lookup.called
        assert "ingestion" not in response.data["meta"]

    @mock.patch("sentry.api.endpoints.organization_events_timeseries.get_ingestion_delay_status")
    def test_ingestion_delay_runs_for_old_window_when_skip_disabled(
        self, mock_lookup: MagicMock
    ) -> None:
        mock_lookup.return_value = IngestionDelayStatus(
            delay_seconds=None,
            complete_through=None,
            status=IngestionStatus.UNKNOWN,
        )
        self.end = before_now(hours=25)
        self.start = self.end - timedelta(hours=1)
        response = self._do_request(
            {
                "organizations:visibility-explore-view": True,
                "organizations:measured-ingestion-delay-metadata": True,
            },
            skip_past_windows=False,
        )
        assert response.status_code == 200, response.content
        assert mock_lookup.call_count == 1
        assert response.data["meta"]["ingestion"] == {"status": "unknown"}

    @mock.patch("sentry.api.endpoints.organization_events_timeseries.get_ingestion_delay_status")
    def test_ingestion_delay_runs_for_window_ending_now(self, mock_lookup: MagicMock) -> None:
        mock_lookup.return_value = IngestionDelayStatus(
            delay_seconds=None,
            complete_through=None,
            status=IngestionStatus.UNKNOWN,
        )
        self.end = before_now()
        self.start = self.end - timedelta(hours=1)
        response = self._do_request(
            {
                "organizations:visibility-explore-view": True,
                "organizations:measured-ingestion-delay-metadata": True,
            },
            skip_past_windows=True,
        )
        assert response.status_code == 200, response.content
        assert mock_lookup.call_count == 1
        assert response.data["meta"]["ingestion"] == {"status": "unknown"}

    @mock.patch("sentry.api.helpers.ingestion_delay.compute_ingestion_delay_status")
    def test_ingestion_delay_absent_without_flag(self, mock_measure: MagicMock) -> None:
        response = self._do_request({"organizations:visibility-explore-view": True})
        assert response.status_code == 200, response.content
        assert "ingestion" not in response.data["meta"]
        # The measurement costs a snuba query, so it must not run when unflagged.
        assert not mock_measure.called

    @mock.patch("sentry.api.helpers.ingestion_delay.compute_ingestion_delay_status")
    def test_ingestion_delay_present(self, mock_measure: MagicMock) -> None:
        complete_through = before_now(minutes=5)
        mock_measure.return_value = IngestionDelayStatus(
            delay_seconds=42.5,
            complete_through=complete_through,
            status=IngestionStatus.HEALTHY,
        )
        response = self._do_request(
            {
                "organizations:visibility-explore-view": True,
                "organizations:measured-ingestion-delay-metadata": True,
            }
        )
        assert response.status_code == 200, response.content
        assert response.data["meta"]["ingestion"] == {
            "status": "healthy",
            "delaySeconds": 42.5,
            # Milliseconds, matching start/end on the same object.
            "completeThrough": complete_through.timestamp() * 1000,
        }

    @mock.patch("sentry.api.helpers.ingestion_delay.compute_ingestion_delay_status")
    def test_unknown_status_is_reported_without_values(self, mock_measure: MagicMock) -> None:
        mock_measure.return_value = IngestionDelayStatus(
            delay_seconds=None,
            complete_through=None,
            status=IngestionStatus.UNKNOWN,
        )
        response = self._do_request(
            {
                "organizations:visibility-explore-view": True,
                "organizations:measured-ingestion-delay-metadata": True,
            }
        )
        assert response.status_code == 200, response.content
        assert response.data["meta"]["ingestion"] == {"status": "unknown"}

    @mock.patch("sentry.api.helpers.ingestion_delay.compute_ingestion_delay_status")
    def test_ingestion_delay_query_failure_does_not_break_the_response(
        self, mock_measure: MagicMock
    ) -> None:
        mock_measure.side_effect = Exception("snuba is down")
        response = self._do_request(
            {
                "organizations:visibility-explore-view": True,
                "organizations:measured-ingestion-delay-metadata": True,
            }
        )
        assert response.status_code == 200, response.content
        assert "ingestion" not in response.data["meta"]

    @mock.patch("sentry.api.helpers.ingestion_delay.compute_ingestion_delay_status")
    def test_complete_through_is_returned_in_milliseconds(self, mock_measure: MagicMock) -> None:
        complete_through = before_now(seconds=10)
        mock_measure.return_value = IngestionDelayStatus(
            delay_seconds=42.5,
            complete_through=complete_through,
            status=IngestionStatus.HEALTHY,
        )
        response = self._do_request(
            {
                "organizations:visibility-explore-view": True,
                "organizations:measured-ingestion-delay-metadata": True,
            }
        )
        assert response.status_code == 200, response.content
        assert response.data["meta"]["ingestion"]["delaySeconds"] == 42.5
        assert (
            response.data["meta"]["ingestion"]["completeThrough"]
            == complete_through.timestamp() * 1000
        )

    @mock.patch("sentry.api.helpers.ingestion_delay.compute_ingestion_delay_status")
    def test_buckets_are_marked_incomplete_from_measured_complete_through(
        self, mock_measure: MagicMock
    ) -> None:
        complete_through = self.end - timedelta(seconds=10)
        mock_measure.return_value = IngestionDelayStatus(
            delay_seconds=3600.0,
            complete_through=complete_through,
            status=IngestionStatus.HEALTHY,
        )
        response = self._do_request(
            {
                "organizations:visibility-explore-view": True,
                "organizations:measured-ingestion-delay-metadata": True,
            }
        )
        assert response.status_code == 200, response.content

        boundary_ms = complete_through.timestamp() * 1000
        interval_ms = response.data["timeSeries"][0]["meta"]["interval"]
        rows = response.data["timeSeries"][0]["values"]
        for row in rows:
            extends_past_boundary = row["timestamp"] + interval_ms >= boundary_ms
            assert row["incomplete"] is extends_past_boundary, row

    @mock.patch("sentry.api.helpers.ingestion_delay.compute_ingestion_delay_status")
    def test_buckets_fall_back_to_static_incomplete_boundary_when_no_measurement(
        self, mock_measure: MagicMock
    ) -> None:
        mock_measure.return_value = IngestionDelayStatus(
            delay_seconds=None,
            complete_through=None,
            status=IngestionStatus.UNKNOWN,
        )
        response = self._do_request(
            {
                "organizations:visibility-explore-view": True,
                "organizations:measured-ingestion-delay-metadata": True,
            }
        )
        assert response.status_code == 200, response.content
        assert "completeThrough" not in response.data["meta"]["ingestion"]
        assert not any(
            row.get("incompleteReason")
            in (IncompleteReason.INGESTION_PENDING, IncompleteReason.NOT_ELAPSED)
            for row in response.data["timeSeries"][0]["values"]
        )

    @mock.patch("sentry.quotas.backend.get_event_retention")
    @mock.patch("sentry.api.helpers.ingestion_delay.compute_ingestion_delay_status")
    def test_buckets_starting_before_retention_are_marked_outside_it(
        self, mock_measure: MagicMock, mock_retention: MagicMock
    ) -> None:
        mock_measure.return_value = IngestionDelayStatus(
            delay_seconds=1.0,
            complete_through=self.end,
            status=IngestionStatus.HEALTHY,
        )
        mock_retention.return_value = 1  # 1 day
        response = self._do_request(
            {
                "organizations:visibility-explore-view": True,
                "organizations:measured-ingestion-delay-metadata": True,
            }
        )
        assert response.status_code == 200, response.content

        rows = response.data["timeSeries"][0]["values"]
        assert rows[0]["incompleteReason"] == IncompleteReason.OUTSIDE_RETENTION
        assert rows[1]["incompleteReason"] == IncompleteReason.OUTSIDE_RETENTION
