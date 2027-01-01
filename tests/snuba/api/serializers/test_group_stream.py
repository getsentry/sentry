from datetime import datetime, timedelta
from unittest import mock

import pytest
from django.utils import timezone

from sentry.api.event_search import SearchFilter, SearchKey, SearchValue
from sentry.api.serializers import serialize
from sentry.api.serializers.models.group import snuba_tsdb
from sentry.api.serializers.models.group_stream import StreamGroupSerializerSnuba
from sentry.models.environment import Environment
from sentry.models.group import Group
from sentry.testutils.cases import APITestCase, BaseMetricsTestCase
from sentry.testutils.helpers.datetime import before_now, freeze_time

pytestmark = pytest.mark.sentry_metrics


class StreamGroupSerializerTestCase(APITestCase, BaseMetricsTestCase):
    def test_environment(self) -> None:
        group = self.group
        organization_id = group.project.organization_id

        environment = Environment.get_or_create(group.project, "production")

        with mock.patch(
            "sentry.api.serializers.models.group_stream.snuba_tsdb.get_range",
            side_effect=snuba_tsdb.get_range,
        ) as get_range:
            serialize(
                [group],
                serializer=StreamGroupSerializerSnuba(
                    environment_ids=[environment.id],
                    stats_period="14d",
                    organization_id=organization_id,
                ),
                request=self.make_request(),
            )
            assert get_range.call_count == 1
            for args, kwargs in get_range.call_args_list:
                assert kwargs["environment_ids"] == [environment.id]

        with mock.patch(
            "sentry.api.serializers.models.group.snuba_tsdb.get_range",
            side_effect=snuba_tsdb.get_range,
        ) as get_range:
            serialize(
                [group],
                serializer=StreamGroupSerializerSnuba(
                    environment_ids=None, stats_period="14d", organization_id=organization_id
                ),
                request=self.make_request(),
            )
            assert get_range.call_count == 1
            for args, kwargs in get_range.call_args_list:
                assert kwargs["environment_ids"] is None

    @freeze_time(before_now(days=1).replace(hour=12, minute=30, second=0, microsecond=0))
    def test_session_count(self) -> None:
        group = self.group
        prod = self.create_environment(project=group.project, name="prod")
        dev = self.create_environment(project=group.project, name="dev")
        no_sessions = self.create_environment(project=group.project, name="no_sessions")

        now = timezone.now()
        for environment, status, started in (
            (dev, "ok", now - timedelta(hours=2)),
            (prod, "ok", now - timedelta(hours=2)),
            (prod, "crashed", now - timedelta(hours=2)),
            (dev, "ok", now - timedelta(days=18)),
        ):
            self.store_session(
                self.build_session(
                    environment=environment, status=status, started=started.timestamp()
                )
            )

        def session_count(
            group: Group,
            environment: Environment | None = None,
            start: datetime = now - timedelta(days=14),
            end: datetime = now,
        ) -> int | None:
            [result] = serialize(
                [group],
                serializer=StreamGroupSerializerSnuba(
                    environment_ids=[environment.id] if environment else None,
                    stats_period="14d",
                    start=start,
                    end=end,
                    expand=["sessions"],
                    organization_id=group.project.organization_id,
                ),
                request=self.make_request(),
            )
            return result["sessionCount"]

        assert session_count(group) == 3
        assert session_count(group, prod) == 2
        assert session_count(group, dev) == 1
        assert session_count(group, no_sessions) is None
        assert (
            session_count(group, start=now - timedelta(days=30), end=now - timedelta(days=15)) == 1
        )

        other_project = self.create_project(organization=self.organization)
        assert session_count(self.create_group(project=other_project)) is None

    def test_skipped_date_timestamp_filters(self) -> None:
        group = self.create_group()
        serializer = StreamGroupSerializerSnuba(
            search_filters=[
                SearchFilter(
                    SearchKey("timestamp"),
                    ">",
                    SearchValue(before_now(hours=1)),
                ),
                SearchFilter(
                    SearchKey("timestamp"),
                    "<",
                    SearchValue(before_now(seconds=1)),
                ),
                SearchFilter(
                    SearchKey("date"),
                    ">",
                    SearchValue(before_now(hours=1)),
                ),
                SearchFilter(
                    SearchKey("date"),
                    "<",
                    SearchValue(before_now(seconds=1)),
                ),
            ]
        )
        assert not serializer.conditions
        result = serialize(
            [group],
            self.user,
            serializer=serializer,
            request=self.make_request(),
        )
        assert result[0]["id"] == str(group.id)

    def test_error_has_continuous_profile_filter(self) -> None:
        group = self.create_group()
        result = serialize(
            [group],
            self.user,
            serializer=StreamGroupSerializerSnuba(
                stats_period="24h",
                organization_id=group.project.organization_id,
                search_filters=[
                    SearchFilter(SearchKey("profiler.id"), "!=", SearchValue("")),
                ],
            ),
            request=self.make_request(),
        )
        assert result[0]["id"] == str(group.id)
