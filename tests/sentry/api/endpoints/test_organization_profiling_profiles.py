from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import MagicMock, patch
from uuid import uuid4

from django.http import HttpResponse
from django.urls import reverse
from rest_framework.exceptions import ErrorDetail
from snuba_sdk import And, Column, Condition, Function, Op, Or

from sentry.models.profilechunkattachment import ProfileChunkAttachment
from sentry.models.project import Project
from sentry.profiles.flamegraph import FlamegraphExecutor
from sentry.profiles.utils import proxy_profiling_service
from sentry.silo.base import SiloMode
from sentry.snuba.dataset import Dataset
from sentry.testutils.cases import APITestCase, ProfilesSnubaTestCase, SpanTestCase
from sentry.testutils.helpers.datetime import before_now, freeze_time
from sentry.testutils.silo import assume_test_silo_mode
from sentry.utils.samples import load_data
from sentry.utils.snuba import bulk_snuba_queries, raw_snql_query


class OrganizationProfilingFlamegraphTest(ProfilesSnubaTestCase, SpanTestCase):
    endpoint = "sentry-api-0-organization-profiling-flamegraph"
    features = {
        "organizations:profiling": True,
    }

    def setUp(self) -> None:
        self.login_as(user=self.user)
        self.url = reverse(self.endpoint, args=(self.organization.slug,))
        self.ten_mins_ago = before_now(minutes=10)
        self.hour_ago = before_now(hours=1).replace(minute=0, second=0, microsecond=0)

    def do_request(
        self,
        query: dict[str, Any],
        features: dict[str, bool] | list[str] | None = None,
        compat: bool = True,
        **kwargs: Any,
    ) -> Any:
        if features is None:
            features = self.features
        with self.feature(features):
            if compat:
                query["compat"] = "1"
            return self.client.get(
                self.url,
                query,
                format="json",
                **kwargs,
            )

    def store_transaction(
        self,
        transaction: str | None = None,
        profile_id: str | None = None,
        profiler_id: str | None = None,
        thread_id: str | None = None,
        transaction_id: str | None = None,
        project: Project | None = None,
    ) -> Any:
        data = load_data("transaction", timestamp=self.ten_mins_ago)

        if transaction is not None:
            data["transaction"] = transaction

        if profile_id is not None:
            data.setdefault("contexts", {}).setdefault("profile", {})["profile_id"] = profile_id

        if profiler_id is not None:
            data.setdefault("contexts", {}).setdefault("profile", {})["profiler_id"] = profiler_id

        if thread_id is not None:
            data.setdefault("contexts", {}).setdefault("trace", {}).setdefault("data", {})[
                "thread.id"
            ] = thread_id

        if transaction_id is not None:
            data["event_id"] = transaction_id

        self.store_event(data, project_id=project.id if project else self.project.id)

        return data

    def test_no_feature(self) -> None:
        response = self.do_request({}, features=[])
        assert response.status_code == 404, response.data

    def test_no_project(self) -> None:
        response = self.do_request({})
        assert response.status_code == 404, response.data

    def test_invalid_params(self) -> None:
        response = self.do_request(
            {
                "project": [self.project.id],
                "dataSource": "foo",
                "fingerprint": str(1 << 32),
            },
        )
        assert response.status_code == 400, response.content
        assert response.data == {
            "dataSource": [ErrorDetail('"foo" is not a valid choice.', code="invalid_choice")],
            "fingerprint": [
                ErrorDetail(
                    string="Ensure this value is less than or equal to 4294967295.",
                    code="max_value",
                )
            ],
        }

    def test_discover_dataset_with_fingerprint_invalid(self) -> None:
        response = self.do_request(
            {
                "project": [self.project.id],
                "dataSource": "transactions",
                "fingerprint": "1",
            },
        )
        assert response.status_code == 400, response.content
        assert response.data == {
            "detail": ErrorDetail(
                '"fingerprint" is only permitted when using dataSource: "functions"',
                code="parse_error",
            ),
        }

    def test_invalid_expand(self) -> None:
        response = self.do_request(
            {
                "project": [self.project.id],
                "expand": "foo",
            },
        )
        assert response.status_code == 400, response.content
        assert response.data == {
            "expand": [ErrorDetail('"foo" is not a valid choice.', code="invalid_choice")],
        }

    def test_expands_metrics(self) -> None:
        with (
            patch(
                "sentry.api.endpoints.organization_profiling_profiles.proxy_profiling_service"
            ) as mock_proxy_profiling_service,
            patch.object(
                FlamegraphExecutor,
                "get_profile_candidates",
            ) as mock_get_profile_candidates,
        ):
            mock_get_profile_candidates.return_value = {
                "continuous": [],
                "transactions": [],
            }
            mock_proxy_profiling_service.return_value = HttpResponse(status=200)
            response = self.do_request(
                {
                    "project": [self.project.id],
                    "expand": "metrics",
                },
            )

            assert response.status_code == 200, response.content

        mock_proxy_profiling_service.assert_called_once_with(
            method="POST",
            path=f"/organizations/{self.project.organization.id}/flamegraph",
            json_data={
                "transactions": [],
                "continuous": [],
                "generate_metrics": True,
            },
        )

    def test_queries_profile_candidates_from_functions(self) -> None:
        fingerprint = int(uuid4().hex[:8], 16)

        for query in [
            {
                "project": [self.project.id],
                "dataSource": "functions",
                "query": "transaction:foo",
                "fingerprint": str(fingerprint),
            },
            {
                "project": [self.project.id],
                "query": "transaction:foo",
                "fingerprint": str(fingerprint),
            },
        ]:
            with (
                patch(
                    "sentry.search.events.builder.base.raw_snql_query",
                    wraps=raw_snql_query,
                ) as mock_raw_snql_query,
                patch(
                    "sentry.api.endpoints.organization_profiling_profiles.proxy_profiling_service"
                ) as mock_proxy_profiling_service,
            ):
                mock_proxy_profiling_service.return_value = HttpResponse(status=200)

                response = self.do_request(query)
                assert response.status_code == 200, response.content

                mock_raw_snql_query.assert_called_once()

                call_args = mock_raw_snql_query.call_args.args
                snql_request = call_args[0]

                assert snql_request.dataset == Dataset.Functions.value
                assert (
                    Condition(
                        Function("toUInt32", [Column("fingerprint")], "fingerprint"),
                        Op.EQ,
                        fingerprint,
                    )
                    in snql_request.query.where
                )
                assert (
                    Condition(Column("transaction_name"), Op.EQ, "foo") in snql_request.query.where
                )

    def test_queries_profile_candidates_from_transactions(self) -> None:
        for query in [
            {
                "project": [self.project.id],
                "dataSource": "transactions",
                "query": "transaction:foo",
            },
            {
                "project": [self.project.id],
                "query": "transaction:foo",
            },
        ]:
            with (
                patch(
                    "sentry.search.events.builder.base.raw_snql_query",
                    wraps=raw_snql_query,
                ) as mock_raw_snql_query,
                patch(
                    "sentry.api.endpoints.organization_profiling_profiles.proxy_profiling_service"
                ) as mock_proxy_profiling_service,
            ):
                mock_proxy_profiling_service.return_value = HttpResponse(status=200)

                response = self.do_request(query)

                assert response.status_code == 200, response.content

                # The new implementation uses exponential time chunking, so it makes multiple calls
                assert mock_raw_snql_query.call_count > 0

                # Check the first call to verify it queries transactions correctly
                first_call_args = mock_raw_snql_query.call_args_list[0][0]
                snql_request = first_call_args[0]

                assert snql_request.dataset == Dataset.Discover.value
                assert (
                    Or(
                        conditions=[
                            Condition(Column("profile_id"), Op.IS_NOT_NULL),
                            And(
                                conditions=[
                                    Condition(Column("profiler_id"), Op.IS_NOT_NULL),
                                    Condition(
                                        Function(
                                            "has",
                                            [Column("contexts.key"), "trace.thread_id"],
                                        ),
                                        Op.EQ,
                                        1,
                                    ),
                                ],
                            ),
                        ],
                    )
                    in snql_request.query.where
                )
                assert Condition(Column("transaction"), Op.EQ, "foo") in snql_request.query.where

    def test_queries_profile_candidates_from_profiles(self) -> None:
        with (
            patch(
                "sentry.profiles.flamegraph.bulk_snuba_queries",
                wraps=bulk_snuba_queries,
            ) as mock_bulk_snuba_queries,
            patch(
                "sentry.api.endpoints.organization_profiling_profiles.proxy_profiling_service"
            ) as mock_proxy_profiling_service,
        ):
            mock_proxy_profiling_service.return_value = HttpResponse(status=200)

            response = self.do_request(
                {
                    "project": [self.project.id],
                    "dataSource": "profiles",
                },
            )

            assert response.status_code == 200, response.content

            mock_bulk_snuba_queries.assert_called_once()

            call_args = mock_bulk_snuba_queries.call_args.args
            [profiles_snql_request] = call_args[0]

            assert profiles_snql_request.dataset == Dataset.Profiles.value

            where_conditions = profiles_snql_request.query.where
            assert len(where_conditions) == 3
            assert Condition(Column("project_id"), Op.IN, [self.project.id]) in where_conditions
            condition_signatures = {
                (c.lhs.name, c.op) for c in where_conditions if isinstance(c, Condition)
            }
            assert condition_signatures == {
                ("project_id", Op.IN),
                ("start_timestamp", Op.LT),
                ("end_timestamp", Op.GTE),
            }

    @patch("sentry.profiles.flamegraph.bulk_snuba_queries", wraps=bulk_snuba_queries)
    @patch("sentry.search.events.builder.base.raw_snql_query", wraps=raw_snql_query)
    @patch("sentry.api.endpoints.organization_profiling_profiles.proxy_profiling_service")
    def test_queries_profile_candidates_from_functions_with_data(
        self,
        mock_proxy_profiling_service: MagicMock,
        mock_raw_snql_query: MagicMock,
        mock_bulk_snuba_queries: MagicMock,
    ) -> None:
        data = load_data("transaction", timestamp=self.hour_ago)
        data["transaction"] = "foo"
        profile_id = uuid4().hex
        data.setdefault("contexts", {}).setdefault("profile", {})["profile_id"] = profile_id

        stored_1 = self.store_functions(
            [
                {
                    "self_times_ns": [100_000_000],
                    "package": "foo",
                    "function": "bar",
                    "in_app": True,
                },
            ],
            project=self.project,
            transaction=data,
            timestamp=self.hour_ago,
        )
        stored_2 = self.store_functions_chunk(
            [
                {
                    "self_times_ns": [100_000_000],
                    "package": "foo",
                    "function": "bar",
                    "thread_id": "1",
                    "in_app": True,
                },
            ],
            project=self.project,
            timestamp=self.hour_ago,
        )

        chunk = {
            "project_id": self.project.id,
            "profiler_id": stored_2["profiler_id"],
            "chunk_id": stored_2["chunk_id"],
            "start_timestamp": self.hour_ago.isoformat(),
            "end_timestamp": (self.hour_ago + timedelta(microseconds=100_000)).isoformat(),
        }

        mock_bulk_snuba_queries.return_value = [{"data": [chunk]}]

        mock_proxy_profiling_service.return_value = HttpResponse(status=200)

        fingerprint = stored_1["functions"][0]["fingerprint"]

        response = self.do_request(
            {
                "project": [self.project.id],
                "dataSource": "functions",
                "fingerprint": str(fingerprint),
            },
        )
        assert response.status_code == 200, response.content

        mock_raw_snql_query.assert_called_once()

        call_args = mock_raw_snql_query.call_args.args
        snql_request = call_args[0]

        assert snql_request.dataset == Dataset.Functions.value
        assert (
            Condition(
                Function("toUInt32", [Column("fingerprint")], "fingerprint"),
                Op.EQ,
                fingerprint,
            )
            in snql_request.query.where
        )

        mock_proxy_profiling_service.assert_called_once_with(
            method="POST",
            path=f"/organizations/{self.project.organization.id}/flamegraph",
            json_data={
                "transaction": [
                    {
                        "project_id": self.project.id,
                        "profile_id": profile_id,
                    },
                ],
                "continuous": [
                    {
                        "project_id": self.project.id,
                        "profiler_id": stored_2["profiler_id"],
                        "chunk_id": stored_2["chunk_id"],
                        "thread_id": "1",
                        "start": str(int(self.hour_ago.timestamp() * 1e9)),
                        "end": str(
                            int((self.hour_ago + timedelta(microseconds=100_000)).timestamp() * 1e9)
                        ),
                    },
                ],
            },
        )

    @patch("sentry.profiles.flamegraph.FlamegraphExecutor._query_chunks_for_profilers")
    @patch("sentry.search.events.builder.base.raw_snql_query", wraps=raw_snql_query)
    @patch("sentry.api.endpoints.organization_profiling_profiles.proxy_profiling_service")
    def test_queries_profile_candidates_from_transactions_with_data(
        self,
        mock_proxy_profiling_service: MagicMock,
        mock_raw_snql_query: MagicMock,
        mock_query_chunks_for_profilers: MagicMock,
    ) -> None:
        # this transaction has no transaction profile or continuous profile
        self.store_transaction(transaction="foo", project=self.project)

        # this transaction has transaction profile
        profile_id = uuid4().hex
        profile_transaction_id = uuid4().hex
        self.store_transaction(
            transaction="foo",
            profile_id=profile_id,
            transaction_id=profile_transaction_id,
            project=self.project,
        )

        # this transaction has continuous profile with a matching chunk (to be mocked below)
        profiler_id = uuid4().hex
        thread_id = "12345"
        profiler_transaction_id = uuid4().hex
        profiler_transaction = self.store_transaction(
            transaction="foo",
            profiler_id=profiler_id,
            thread_id=thread_id,
            transaction_id=profiler_transaction_id,
            project=self.project,
        )
        start_timestamp = datetime.fromtimestamp(profiler_transaction["start_timestamp"])
        finish_timestamp = datetime.fromtimestamp(profiler_transaction["timestamp"])
        buffer = timedelta(seconds=3)

        # this transaction has continuous profile without a chunk
        self.store_transaction(
            transaction="foo",
            profiler_id=uuid4().hex,
            project=self.project,
        )

        # not able to write profile chunks to the table yet so mock it's response here
        # so that the profiler transaction looks like it has a profile chunk within
        # the specified time range
        chunk = {  # single chunk aligned to the transaction
            "project_id": self.project.id,
            "profiler_id": profiler_id,
            "chunk_id": uuid4().hex,
            "start_timestamp": (start_timestamp - buffer).isoformat(),
            "end_timestamp": (finish_timestamp + buffer).isoformat(),
        }
        mock_query_chunks_for_profilers.return_value = [{"data": [chunk]}]

        mock_proxy_profiling_service.return_value = HttpResponse(status=200)

        response = self.do_request(
            {
                "project": [self.project.id],
                "query": "transaction:foo",
            },
        )
        assert response.status_code == 200, response.content

        # The new implementation uses exponential time chunking, so it makes multiple calls
        assert mock_raw_snql_query.call_count > 0

        # Check the first call to verify it queries transactions correctly
        first_call_args = mock_raw_snql_query.call_args_list[0][0]
        snql_request = first_call_args[0]

        assert snql_request.dataset == Dataset.Discover.value
        assert (
            Or(
                conditions=[
                    Condition(Column("profile_id"), Op.IS_NOT_NULL),
                    And(
                        conditions=[
                            Condition(Column("profiler_id"), Op.IS_NOT_NULL),
                            Condition(
                                Function("has", [Column("contexts.key"), "trace.thread_id"]),
                                Op.EQ,
                                1,
                            ),
                        ],
                    ),
                ],
            )
            in snql_request.query.where
        )
        assert Condition(Column("transaction"), Op.EQ, "foo") in snql_request.query.where

        mock_proxy_profiling_service.assert_called_once_with(
            method="POST",
            path=f"/organizations/{self.project.organization.id}/flamegraph",
            json_data={
                "transaction": [
                    {
                        "project_id": self.project.id,
                        "profile_id": profile_id,
                    },
                ],
                "continuous": [
                    {
                        "project_id": self.project.id,
                        "profiler_id": profiler_id,
                        "chunk_id": chunk["chunk_id"],
                        "thread_id": thread_id,
                        "start": str(int(profiler_transaction["start_timestamp"] * 1e9)),
                        "end": str(int(profiler_transaction["timestamp"] * 1e9)),
                        "transaction_id": profiler_transaction_id,
                    },
                ],
            },
        )

    def test_queries_profile_candidates_from_profiles_with_continuous_profiles(
        self,
    ) -> None:
        profile_id = uuid4().hex
        span_with_transaction_profile = self.create_span(
            project=self.project, start_ts=self.ten_mins_ago, duration=1000
        )
        span_with_transaction_profile.update({"profile_id": profile_id, "is_segment": True})
        self.store_span(span_with_transaction_profile)

        profiler_id = uuid4().hex
        thread_id = "12345"
        span_with_continuous_profile = self.create_span(
            {"sentry_tags": {"profiler_id": profiler_id, "thread.id": thread_id}},
            project=self.project,
            start_ts=self.ten_mins_ago,
            duration=1000,
        )
        del span_with_continuous_profile["profile_id"]
        span_with_continuous_profile["is_segment"] = True
        self.store_span(span_with_continuous_profile)

        start_timestamp = datetime.fromtimestamp(
            span_with_continuous_profile["start_timestamp_precise"]
        )
        finish_timestamp = datetime.fromtimestamp(
            span_with_continuous_profile["end_timestamp_precise"]
        )
        buffer = timedelta(seconds=3)
        # not able to write profile chunks to the table yet so mock its response here
        # so that the span looks like it has a profile chunk within the specified time range
        chunk = {
            "project_id": self.project.id,
            "profiler_id": profiler_id,
            "chunk_id": uuid4().hex,
            "start_timestamp": (start_timestamp - buffer).isoformat(),
            "end_timestamp": (finish_timestamp + buffer).isoformat(),
        }

        with (
            patch(
                "sentry.profiles.flamegraph.FlamegraphExecutor._query_chunks_for_profilers"
            ) as mock_query_chunks_for_profilers,
            patch(
                "sentry.api.endpoints.organization_profiling_profiles.proxy_profiling_service"
            ) as mock_proxy_profiling_service,
        ):
            # Mock the chunks query for the profiler_meta
            mock_query_chunks_for_profilers.return_value = [{"data": [chunk]}]
            mock_proxy_profiling_service.return_value = HttpResponse(status=200)

            response = self.do_request(
                {
                    "project": [self.project.id],
                    "dataSource": "profiles",
                    "statsPeriod": "1h",
                },
            )

            assert response.status_code == 200, response.content

            # Verify that chunks were queried for the profiler
            mock_query_chunks_for_profilers.assert_called_once()

            mock_proxy_profiling_service.assert_called_once_with(
                method="POST",
                path=f"/organizations/{self.project.organization.id}/flamegraph",
                json_data={
                    "transaction": [
                        {
                            "project_id": self.project.id,
                            "profile_id": profile_id,
                        },
                    ],
                    "continuous": [
                        {
                            "project_id": self.project.id,
                            "profiler_id": profiler_id,
                            "chunk_id": chunk["chunk_id"],
                            "thread_id": thread_id,
                            "start": str(
                                int(span_with_continuous_profile["start_timestamp_precise"] * 1e9)
                            ),
                            "end": str(
                                int(span_with_continuous_profile["end_timestamp_precise"] * 1e9)
                            ),
                            "transaction_id": span_with_continuous_profile["event_id"],
                        },
                    ],
                },
            )

    @patch("sentry.profiles.flamegraph.bulk_snuba_queries")
    @patch("sentry.api.endpoints.organization_profiling_profiles.proxy_profiling_service")
    def test_queries_profile_candidates_from_spans(
        self,
        mock_proxy_profiling_service: MagicMock,
        mock_bulk_snuba_queries: MagicMock,
    ) -> None:
        # this span has a transaction profile
        profile_id = uuid4().hex

        span = self.create_span(project=self.project, start_ts=self.ten_mins_ago, duration=1000)
        span.update({"profile_id": profile_id})

        self.store_span(span)

        # this span has continuous profile with a matching chunk (to be mocked below)
        profiler_id = uuid4().hex
        thread_id = "12345"
        span_2 = self.create_span(
            {
                "sentry_tags": {
                    "profiler_id": profiler_id,
                    "thread.id": thread_id,
                }
            },
            project=self.project,
            start_ts=self.ten_mins_ago,
            duration=1000,
        )
        del span_2["profile_id"]

        self.store_span(span_2)

        # not able to write profile chunks to the table yet so mock it's response here
        # so that the span with a continuous profile looks like it has a profile chunk
        # within the specified time range
        chunk_1 = {
            "project_id": self.project.id,
            "profiler_id": profiler_id,
            "chunk_id": uuid4().hex,
            "start_timestamp": datetime.fromtimestamp(
                span_2["start_timestamp_precise"]
            ).isoformat(),
            "end_timestamp": datetime.fromtimestamp(span_2["end_timestamp_precise"]).isoformat(),
        }

        # this second chunk is out of range, so it should not be included in the list of chunks
        # to be returned as part of the continuous profile candidates
        chunk_2 = {
            "project_id": self.project.id,
            "profiler_id": profiler_id,
            "chunk_id": uuid4().hex,
            "start_timestamp": datetime.fromtimestamp(
                span_2["start_timestamp_precise"] - 10
            ).isoformat(),
            "end_timestamp": datetime.fromtimestamp(
                span_2["end_timestamp_precise"] - 10
            ).isoformat(),
        }

        mock_bulk_snuba_queries.return_value = [{"data": [chunk_1, chunk_2]}]

        mock_proxy_profiling_service.return_value = HttpResponse(status=200)

        self.do_request(
            {
                "query": "",
                "project": [self.project.id],
                "statsPeriod": "1h",
                "dataSource": "spans",
            },
        )

        mock_proxy_profiling_service.assert_called_once_with(
            method="POST",
            path=f"/organizations/{self.project.organization.id}/flamegraph",
            json_data={
                "transaction": [
                    {
                        "project_id": self.project.id,
                        "profile_id": profile_id,
                    },
                ],
                "continuous": [
                    {
                        "project_id": self.project.id,
                        "profiler_id": profiler_id,
                        "chunk_id": chunk_1["chunk_id"],
                        "thread_id": thread_id,
                        "start": str(int(span_2["start_timestamp_precise"] * 1e9)),
                        "end": str(int(span_2["end_timestamp_precise"] * 1e9)),
                    },
                ],
            },
        )


class OrganizationProfilingChunksTest(APITestCase):
    endpoint = "sentry-api-0-organization-profiling-chunks"
    features = {
        "organizations:continuous-profiling": True,
    }

    def setUp(self) -> None:
        self.login_as(user=self.user)
        self.url = reverse(self.endpoint, args=(self.organization.slug,))

    def test_no_project(self) -> None:
        with self.feature(self.features):
            response = self.client.get(self.url, {"profiler_id": uuid4().hex})

        assert response.status_code == 404

    def test_forbids_multiple_projects(self) -> None:
        projects = [self.create_project() for _ in range(3)]

        with self.feature(self.features):
            response = self.client.get(self.url, {"project": [project.id for project in projects]})

        assert response.status_code == 400
        assert response.data == {
            "detail": ErrorDetail(string="one project_id must be specified.", code="parse_error")
        }

    def test_requires_profiler_id(self) -> None:
        with self.feature(self.features):
            response = self.client.get(self.url, {"project": [self.project.id]})

        assert response.status_code == 400
        assert response.data == {
            "profiler_id": [ErrorDetail(string="This field is required.", code="required")]
        }

    def _use_token(self, scope_list: list[str]) -> None:
        with assume_test_silo_mode(SiloMode.CONTROL):
            self.client.logout()
            token = self.create_user_auth_token(user=self.user, scope_list=scope_list)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {token.token}")

    def test_telemetry_read_token_passes_permission(self) -> None:
        self._use_token(["telemetry:read"])

        with self.feature(self.features):
            response = self.client.get(self.url, {"project": [self.project.id]})

        # Past the permission check, so the request fails validation instead.
        assert response.status_code == 400

    def test_token_without_telemetry_scope_is_forbidden(self) -> None:
        self._use_token(["project:read"])

        with self.feature(self.features):
            response = self.client.get(self.url, {"project": [self.project.id]})

        assert response.status_code == 403

    @patch("sentry.api.endpoints.organization_profiling_profiles.get_chunk_ids")
    def test_rejects_invalid_profiler_id(self, mock_get_chunk_ids: MagicMock) -> None:
        with self.feature(self.features):
            response = self.client.get(
                self.url,
                {"project": [str(self.project.id)], "profiler_id": "not-a-uuid"},
            )

        assert response.status_code == 400
        mock_get_chunk_ids.assert_not_called()

    @patch(
        "sentry.api.endpoints.organization_profiling_profiles.proxy_profiling_service",
        wraps=proxy_profiling_service,
    )
    @patch("sentry.profiles.profile_chunks.raw_snql_query")
    @freeze_time("2024-07-11 00:00:00")
    def test_proxies_to_profiling_service(
        self, mock_raw_snql_query: MagicMock, mock_proxy_profiling_service: MagicMock
    ) -> None:
        profiler_id = uuid4().hex

        chunk_ids = [uuid4().hex for _ in range(3)]

        mock_raw_snql_query.return_value = {
            "data": [{"chunk_id": chunk_id} for chunk_id in chunk_ids]
        }

        with self.feature(self.features):
            self.client.get(
                self.url,
                {
                    "project": [str(self.project.id)],
                    "profiler_id": profiler_id,
                    "statsPeriod": "1d",
                },
            )

        end = datetime.fromisoformat("2024-07-11 00:00:00").replace(tzinfo=UTC)
        start = end - timedelta(days=1)

        mock_proxy_profiling_service.assert_called_with(
            method="POST",
            path=f"/organizations/{self.project.organization.id}/projects/{self.project.id}/chunks",
            json_data={
                "profiler_id": profiler_id,
                "chunk_ids": chunk_ids,
                "start": str(int(start.timestamp() * 1e9)),
                "end": str(int(end.timestamp() * 1e9)),
            },
        )


class OrganizationProfilingChunkAttachmentsTest(APITestCase):
    endpoint = "sentry-api-0-organization-profiling-chunk-attachments"
    features = {
        "organizations:continuous-profiling-perfetto": True,
    }

    def setUp(self) -> None:
        self.login_as(user=self.user)
        self.url = reverse(self.endpoint, args=(self.organization.slug,))
        self.profiler_id = uuid4().hex

    def create_attachment(
        self,
        chunk_id: str,
        name: str = "trace.perfetto",
        content_type: str = "application/x-perfetto",
    ) -> ProfileChunkAttachment:
        return ProfileChunkAttachment.objects.create(
            project_id=self.project.id,
            profiler_id=self.profiler_id,
            chunk_id=chunk_id,
            name=name,
            content_type=content_type,
            stored_id=uuid4().hex,
        )

    def test_no_feature(self) -> None:
        response = self.client.get(self.url, {"project": [self.project.id]})
        assert response.status_code == 404

    def test_no_project(self) -> None:
        with self.feature(self.features):
            response = self.client.get(self.url, {"profiler_id": self.profiler_id})
        assert response.status_code == 404

    def test_forbids_multiple_projects(self) -> None:
        projects = [self.create_project() for _ in range(3)]
        with self.feature(self.features):
            response = self.client.get(self.url, {"project": [project.id for project in projects]})
        assert response.status_code == 400
        assert response.data == {
            "detail": ErrorDetail(string="one project_id must be specified.", code="parse_error")
        }

    def test_requires_profiler_id(self) -> None:
        with self.feature(self.features):
            response = self.client.get(self.url, {"project": [self.project.id]})
        assert response.status_code == 400
        assert response.data == {
            "profiler_id": [ErrorDetail(string="This field is required.", code="required")]
        }

    @patch("sentry.api.endpoints.organization_profiling_profiles.get_chunk_ids")
    def test_rejects_invalid_profiler_id(self, mock_get_chunk_ids: MagicMock) -> None:
        with self.feature(self.features):
            response = self.client.get(
                self.url,
                {"project": [str(self.project.id)], "profiler_id": "not-a-uuid"},
            )

        assert response.status_code == 400
        mock_get_chunk_ids.assert_not_called()

    @patch("sentry.profiles.profile_chunks.raw_snql_query")
    def test_lists_attachments_for_resolved_chunks(self, mock_raw_snql_query: MagicMock) -> None:
        chunk_ids = [uuid4().hex for _ in range(2)]
        mock_raw_snql_query.return_value = {
            "data": [{"chunk_id": chunk_id} for chunk_id in chunk_ids]
        }

        attachment = self.create_attachment(chunk_ids[0])
        # An attachment on a chunk outside the resolved set must not be returned.
        self.create_attachment(uuid4().hex)

        with self.feature(self.features):
            response = self.client.get(
                self.url,
                {
                    "project": [str(self.project.id)],
                    "profiler_id": self.profiler_id,
                    "statsPeriod": "1d",
                },
            )

        assert response.status_code == 200
        assert [row["id"] for row in response.data] == [str(attachment.id)]
        assert response.data[0]["name"] == "trace.perfetto"
        assert response.data[0]["contentType"] == "application/x-perfetto"
        assert response.data[0]["chunkId"] == chunk_ids[0]

    @patch("sentry.profiles.profile_chunks.raw_snql_query")
    def test_does_not_leak_other_project_attachments(self, mock_raw_snql_query: MagicMock) -> None:
        chunk_id = uuid4().hex
        mock_raw_snql_query.return_value = {"data": [{"chunk_id": chunk_id}]}

        # Same profiler_id + chunk_id but a different project must not be returned.
        other_project = self.create_project(organization=self.organization)
        ProfileChunkAttachment.objects.create(
            project_id=other_project.id,
            profiler_id=self.profiler_id,
            chunk_id=chunk_id,
            name="trace.perfetto",
            content_type="application/x-perfetto",
            stored_id=uuid4().hex,
        )

        with self.feature(self.features):
            response = self.client.get(
                self.url,
                {
                    "project": [str(self.project.id)],
                    "profiler_id": self.profiler_id,
                    "statsPeriod": "1d",
                },
            )

        assert response.status_code == 200
        assert response.data == []

    @patch("sentry.profiles.profile_chunks.raw_snql_query")
    def test_chunk_id_param_short_circuits_snuba(self, mock_raw_snql_query: MagicMock) -> None:
        chunk_id = uuid4().hex
        attachment = self.create_attachment(chunk_id)

        with self.feature(self.features):
            response = self.client.get(
                self.url,
                {
                    "project": [str(self.project.id)],
                    "profiler_id": self.profiler_id,
                    "chunk_id": chunk_id,
                    "statsPeriod": "1d",
                },
            )

        assert response.status_code == 200
        assert mock_raw_snql_query.call_count == 0
        assert [row["id"] for row in response.data] == [str(attachment.id)]


class OrganizationProfilingHasChunksTest(APITestCase):
    endpoint = "sentry-api-0-organization-profiling-has-chunks"

    def setUp(self) -> None:
        self.login_as(user=self.user)
        self.url = reverse(self.endpoint, args=(self.organization.slug,))

    def test_no_project(self) -> None:
        with self.feature("organizations:profiling"):
            response = self.client.get(self.url)
        assert response.status_code == 404
