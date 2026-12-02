from itertools import product

import pytest
from django.test import override_settings
from django.urls import NoReverseMatch, reverse

from sentry.api.serializers.models.exploresavedquery import QueryResponseType
from sentry.explore.models import (
    ExploreSavedQuery,
    ExploreSavedQueryDataset,
    ExploreSavedQueryLastVisited,
    ExploreSavedQueryProject,
    ExploreSavedQueryStarred,
)
from sentry.search.eap.constants import QueryPriorities
from sentry.silo.base import SiloMode
from sentry.testutils.cases import APITestCase, SnubaTestCase
from sentry.testutils.helpers.features import with_feature
from sentry.testutils.helpers.options import override_options
from sentry.testutils.silo import assume_test_silo_mode
from sentry.viewer_context import Actor, ActorType, ViewerContext, encode_viewer_context


class ExploreSavedQueryDetailTest(APITestCase, SnubaTestCase):
    feature_name = "organizations:visibility-explore-view"

    def setUp(self) -> None:
        super().setUp()
        self.login_as(user=self.user)
        self.org = self.create_organization(owner=self.user)
        self.org_without_access = self.create_organization()
        self.project_ids = [
            self.create_project(organization=self.org).id,
            self.create_project(organization=self.org).id,
        ]
        query = {"query": [{"fields": ["span.op"], "mode": "samples"}]}

        model = ExploreSavedQuery.objects.create(
            organization=self.org, created_by_id=self.user.id, name="Test query", query=query
        )

        model.set_projects(self.project_ids)

        self.query_id = model.id
        self.model = model

        invalid = ExploreSavedQuery.objects.create(
            organization=self.org_without_access, name="Query without access", query=query
        )
        invalid.set_projects(self.project_ids)

        self.query_id_without_access = invalid.id

    def test_invalid_id(self) -> None:
        with pytest.raises(NoReverseMatch):
            reverse("sentry-api-0-explore-saved-query-detail", args=[self.org.slug, "not-an-id"])

    def test_out_of_range_id(self) -> None:
        with self.feature(self.feature_name):
            url = reverse(
                "sentry-api-0-explore-saved-query-detail",
                args=[self.org.slug, "99999999999999999999"],
            )
            response = self.client.get(url)
        assert response.status_code == 404

    def test_get(self) -> None:
        with self.feature(self.feature_name):
            url = reverse(
                "sentry-api-0-explore-saved-query-detail", args=[self.org.slug, self.query_id]
            )
            response = self.client.get(url)

        assert response.status_code == 200, response.content
        assert response.data["id"] == str(self.query_id)
        assert set(response.data["projects"]) == set(self.project_ids)
        assert response.data["query"] == [{"fields": ["span.op"], "mode": "samples"}]

    def test_get_explore_query_flag(self) -> None:
        with self.feature(self.feature_name):
            url = reverse(
                "sentry-api-0-explore-saved-query-detail", args=[self.org.slug, self.query_id]
            )
            response = self.client.get(url)

        assert response.status_code == 200, response.content
        assert response.data["id"] == str(self.query_id)
        assert set(response.data["projects"]) == set(self.project_ids)
        assert response.data["query"] == [{"fields": ["span.op"], "mode": "samples"}]

    def test_get_org_without_access(self) -> None:
        with self.feature(self.feature_name):
            url = reverse(
                "sentry-api-0-explore-saved-query-detail",
                args=[self.org_without_access.slug, self.query_id],
            )
            response = self.client.get(url)

        assert response.status_code == 403, response.content

    def test_get_prebuilt_visible_without_project_access(self) -> None:
        # Prebuilt queries are product-level content; any org member must be able to open them
        # even when Open Membership is disabled and they have no project access.
        self.org.flags.allow_joinleave = False
        self.org.save()

        prebuilt = ExploreSavedQuery.objects.create(
            organization=self.org,
            created_by_id=None,
            name="Prebuilt query",
            query={"query": [{"fields": ["span.op"], "mode": "samples"}]},
            prebuilt_id=1,
            prebuilt_version=1,
        )

        outsider = self.create_user()
        self.create_member(user=outsider, organization=self.org, role="member", teams=[])
        self.login_as(outsider)

        with self.feature(self.feature_name):
            url = reverse(
                "sentry-api-0-explore-saved-query-detail", args=[self.org.slug, prebuilt.id]
            )
            response = self.client.get(url)

        assert response.status_code == 200, response.content
        assert response.data["id"] == str(prebuilt.id)

    def test_get_starred(self) -> None:
        ExploreSavedQueryStarred.objects.create(
            organization=self.org,
            user_id=self.user.id,
            explore_saved_query=self.model,
            position=1,
        )
        with self.feature(self.feature_name):
            url = reverse(
                "sentry-api-0-explore-saved-query-detail", args=[self.org.slug, self.query_id]
            )
            response = self.client.get(url)

        assert response.status_code == 200, response.content
        assert response.data["id"] == str(self.query_id)
        assert response.data["starred"] is True
        assert response.data["position"] == 1

    def test_get_with_cross_events(self) -> None:
        self.model.query = {
            "query": [{"fields": ["span.op"], "mode": "samples"}],
            "crossEvents": [
                {"query": "span.op:db", "type": "spans"},
                {"query": "severity:error", "type": "logs"},
            ],
        }
        self.model.save()

        with self.feature(self.feature_name):
            url = reverse(
                "sentry-api-0-explore-saved-query-detail", args=[self.org.slug, self.query_id]
            )
            response = self.client.get(url)

        assert response.status_code == 200, response.content
        assert response.data["crossEvents"] == [
            {"query": "span.op:db", "type": "spans"},
            {"query": "severity:error", "type": "logs"},
        ]

    def test_get_with_cross_events_metrics(self) -> None:
        self.model.query = {
            "query": [{"fields": ["span.op"], "mode": "samples"}],
            "crossEvents": [
                {
                    "query": "",
                    "type": "metrics",
                    "metric": {
                        "name": "http.response_time",
                        "type": "distribution",
                        "unit": "millisecond",
                    },
                },
            ],
        }
        self.model.save()

        with self.feature(self.feature_name):
            url = reverse(
                "sentry-api-0-explore-saved-query-detail", args=[self.org.slug, self.query_id]
            )
            response = self.client.get(url)

        assert response.status_code == 200, response.content
        assert response.data["crossEvents"] == [
            {
                "query": "",
                "type": "metrics",
                "metric": {
                    "name": "http.response_time",
                    "type": "distribution",
                    "unit": "millisecond",
                },
            },
        ]

    def test_put_adds_cross_events_metrics(self) -> None:
        with self.feature(self.feature_name):
            url = reverse(
                "sentry-api-0-explore-saved-query-detail", args=[self.org.slug, self.query_id]
            )

            response = self.client.put(
                url,
                {
                    "name": "With metrics cross events",
                    "projects": self.project_ids,
                    "range": "24h",
                    "query": [{"fields": ["span.op"], "mode": "samples"}],
                    "crossEvents": [
                        {
                            "query": "",
                            "type": "metrics",
                            "metric": {
                                "name": "http.response_time",
                                "type": "distribution",
                                "unit": "millisecond",
                            },
                        },
                    ],
                },
            )

        assert response.status_code == 200, response.content
        assert response.data["crossEvents"] == [
            {
                "query": "",
                "type": "metrics",
                "metric": {
                    "name": "http.response_time",
                    "type": "distribution",
                    "unit": "millisecond",
                },
            },
        ]

    def test_get_changed_reason(self) -> None:
        migrated_query = ExploreSavedQuery.objects.create(
            organization=self.org,
            created_by_id=self.user.id,
            name="Test query",
            query={"fields": ["span.op"], "mode": "samples"},
            changed_reason={
                "orderby": [
                    {"orderby": "total.count", "reason": "fields were dropped: total.count"}
                ],
                "equations": [],
                "columns": ["total.count"],
            },
        )

        migrated_query.set_projects(self.project_ids)
        with self.feature(self.feature_name):
            url = reverse(
                "sentry-api-0-explore-saved-query-detail", args=[self.org.slug, migrated_query.id]
            )
            url_2 = reverse(
                "sentry-api-0-explore-saved-query-detail", args=[self.org.slug, self.model.id]
            )
            response_1 = self.client.get(url)
            response_2 = self.client.get(url_2)

        assert response_1.status_code == 200, response_1.content
        assert response_1.data["changedReason"] is not None
        assert response_1.data["changedReason"]["orderby"] == [
            {"orderby": "total.count", "reason": "fields were dropped: total.count"}
        ]
        assert response_1.data["changedReason"]["equations"] == []
        assert response_1.data["changedReason"]["columns"] == ["total.count"]

        assert response_2.status_code == 200, response_2.content
        assert response_2.data["changedReason"] is None

    def test_put(self) -> None:
        with self.feature(self.feature_name):
            url = reverse(
                "sentry-api-0-explore-saved-query-detail", args=[self.org.slug, self.query_id]
            )

            response = self.client.put(
                url,
                {
                    "name": "New query",
                    "projects": self.project_ids,
                    "query": [{"caseInsensitive": False, "fields": [], "mode": "samples"}],
                    "range": "24h",
                    "orderby": "-timestamp",
                },
            )

        assert response.status_code == 200, response.content
        assert response.data["id"] == str(self.query_id)
        assert set(response.data["projects"]) == set(self.project_ids)
        assert response.data["query"] == [
            {"caseInsensitive": False, "fields": [], "mode": "samples"}
        ]

    def test_put_prebuilt_query(self) -> None:
        self.model.prebuilt_id = 1
        self.model.prebuilt_version = 1
        self.model.save(update_fields=["prebuilt_id", "prebuilt_version"])
        url = reverse(
            "sentry-api-0-explore-saved-query-detail", args=[self.org.slug, self.query_id]
        )

        with self.feature(self.feature_name):
            response = self.client.put(url, {"name": "Updated query"})

        assert response.status_code == 400, response.content
        assert response.data == {"detail": "Cannot modify prebuilt queries"}
        self.model.refresh_from_db()
        assert self.model.name == "Test query"

    def test_put_transformations(self) -> None:
        queries: list[tuple[str, QueryResponseType]] = [
            ("spans", {"mode": "aggregate"}),
            ("logs", {"mode": "aggregate"}),
            (
                "metrics",
                {
                    "mode": "aggregate",
                    "metric": {"name": "request.duration", "type": "distribution"},
                },
            ),
        ]
        for (dataset, query), visualization_field in product(
            queries,
            ["visualize", "aggregateField"],
        ):
            url = reverse(
                "sentry-api-0-explore-saved-query-detail", args=[self.org.slug, self.query_id]
            )
            with self.feature(
                [self.feature_name, "organizations:explore-interpolation-and-smoothing"]
            ):
                response = self.client.put(
                    url,
                    {
                        "name": "Transformed query",
                        "projects": self.project_ids,
                        "dataset": dataset,
                        "query": [
                            {
                                **query,
                                visualization_field: [
                                    {
                                        "yAxes": ["count()"],
                                        "transformations": ["smooth(sma,5)", "fill(locf)"],
                                    }
                                ],
                            }
                        ],
                    },
                )

            assert response.status_code == 200, response.content
            assert response.data["dataset"] == dataset
            expected = [{"yAxes": ["count()"], "transformations": ["smooth(sma,5)", "fill(locf)"]}]
            assert response.data["query"][0][visualization_field] == expected
            self.model.refresh_from_db()
            assert self.model.query["query"][0][visualization_field] == expected

            with self.feature(
                {
                    self.feature_name: True,
                    "organizations:explore-interpolation-and-smoothing": False,
                }
            ):
                response = self.client.get(url)

            assert response.status_code == 200, response.content
            assert response.data["query"][0][visualization_field] == expected

    def test_put_transformations_requires_feature(self) -> None:
        for visualization_field, transformations in product(
            ["visualize", "aggregateField"], [[], ["fill(locf)"]]
        ):
            url = reverse(
                "sentry-api-0-explore-saved-query-detail", args=[self.org.slug, self.query_id]
            )
            with self.feature(
                {
                    self.feature_name: True,
                    "organizations:explore-interpolation-and-smoothing": False,
                }
            ):
                response = self.client.put(
                    url,
                    {
                        "name": "Transformed query",
                        "projects": self.project_ids,
                        "query": [
                            {"mode": "aggregate"},
                            {
                                "mode": "aggregate",
                                visualization_field: [
                                    {"yAxes": ["count()"]},
                                    {"yAxes": ["count()"], "transformations": transformations},
                                ],
                            },
                        ],
                    },
                )

            assert response.status_code == 400, response.content
            assert response.data == {"detail": "You do not have access to query transformations."}
            self.model.refresh_from_db()
            assert self.model.name == "Test query"
            assert self.model.query == {"query": [{"fields": ["span.op"], "mode": "samples"}]}

    def test_put_invalid_transformation_function(self) -> None:
        for visualization_field in ["visualize", "aggregateField"]:
            url = reverse(
                "sentry-api-0-explore-saved-query-detail", args=[self.org.slug, self.query_id]
            )
            with self.feature(
                [self.feature_name, "organizations:explore-interpolation-and-smoothing"]
            ):
                response = self.client.put(
                    url,
                    {
                        "name": "Invalid transformations",
                        "projects": self.project_ids,
                        "query": [
                            {"mode": "aggregate"},
                            {
                                "mode": "aggregate",
                                visualization_field: [
                                    {"yAxes": ["count()"]},
                                    {
                                        "yAxes": ["count()"],
                                        "transformations": ["smooth(sma,0)"],
                                    },
                                ],
                            },
                        ],
                    },
                )

            assert response.status_code == 400, response.content
            assert response.data == {
                "detail": "smooth(sma,0): window_size argument invalid: Window size must be positive."
            }
            self.model.refresh_from_db()
            assert self.model.name == "Test query"
            assert self.model.query == {"query": [{"fields": ["span.op"], "mode": "samples"}]}

    def test_put_clears_transformations(self) -> None:
        for visualization_field, (visualization, transformations_enabled) in product(
            ["visualize", "aggregateField"],
            [
                ({"yAxes": ["count()"], "transformations": []}, True),
                ({"yAxes": ["count()"]}, False),
            ],
        ):
            self.model.query = {
                "query": [
                    {
                        "mode": "aggregate",
                        visualization_field: [
                            {"yAxes": ["count()"], "transformations": ["fill(locf)"]}
                        ],
                    }
                ]
            }
            self.model.save()
            url = reverse(
                "sentry-api-0-explore-saved-query-detail", args=[self.org.slug, self.query_id]
            )
            with self.feature(
                {
                    self.feature_name: True,
                    "organizations:explore-interpolation-and-smoothing": transformations_enabled,
                }
            ):
                response = self.client.put(
                    url,
                    {
                        "name": "Cleared transformations",
                        "projects": self.project_ids,
                        "query": [{"mode": "aggregate", visualization_field: [visualization]}],
                    },
                )

            assert response.status_code == 200, response.content
            assert response.data["query"][0][visualization_field] == [visualization]
            self.model.refresh_from_db()
            assert self.model.query["query"][0][visualization_field] == [visualization]

    def test_put_with_interval(self) -> None:
        with self.feature(self.feature_name):
            url = reverse(
                "sentry-api-0-explore-saved-query-detail", args=[self.org.slug, self.query_id]
            )

            response = self.client.put(
                url,
                {
                    "name": "New query",
                    "projects": self.project_ids,
                    "range": "24h",
                    "interval": "10m",
                    "orderby": "-count(span.duration)",
                    "query": [{"fields": ["span.op", "count(span.duration)"], "mode": "samples"}],
                },
            )

        assert response.status_code == 200, response.content
        assert response.data["interval"] == "10m"
        assert response.data["query"] == [
            {
                "caseInsensitive": False,
                "fields": ["span.op", "count(span.duration)"],
                "mode": "samples",
            }
        ]

    def test_put_adds_cross_events(self) -> None:
        with self.feature(self.feature_name):
            url = reverse(
                "sentry-api-0-explore-saved-query-detail", args=[self.org.slug, self.query_id]
            )

            response = self.client.put(
                url,
                {
                    "name": "With cross events",
                    "projects": self.project_ids,
                    "range": "24h",
                    "query": [{"fields": ["span.op"], "mode": "samples"}],
                    "crossEvents": [
                        {"query": "span.op:db", "type": "spans"},
                        {"query": "severity:error", "type": "logs"},
                    ],
                },
            )

        assert response.status_code == 200, response.content
        assert response.data["crossEvents"] == [
            {"query": "span.op:db", "type": "spans"},
            {"query": "severity:error", "type": "logs"},
        ]

    def test_put_removes_cross_events(self) -> None:
        self.model.query = {
            "query": [{"fields": ["span.op"], "mode": "samples"}],
            "crossEvents": [{"query": "span.op:db", "type": "spans"}],
        }
        self.model.save()

        with self.feature(self.feature_name):
            url = reverse(
                "sentry-api-0-explore-saved-query-detail", args=[self.org.slug, self.query_id]
            )

            response = self.client.put(
                url,
                {
                    "name": "Cross events cleared",
                    "projects": self.project_ids,
                    "range": "24h",
                    "query": [{"fields": ["span.op"], "mode": "samples"}],
                },
            )

        assert response.status_code == 200, response.content
        assert "crossEvents" not in response.data

    def test_put_invalid_cross_events(self) -> None:
        with self.feature(self.feature_name):
            url = reverse(
                "sentry-api-0-explore-saved-query-detail", args=[self.org.slug, self.query_id]
            )

            response = self.client.put(
                url,
                {
                    "name": "Too many cross events",
                    "projects": self.project_ids,
                    "range": "24h",
                    "query": [{"fields": ["span.op"], "mode": "samples"}],
                    "crossEvents": [
                        {"query": "a", "type": "spans"},
                        {"query": "b", "type": "logs"},
                        {"query": "c", "type": "spans"},
                    ],
                },
            )

        assert response.status_code == 400, response.content

    def test_put_query_without_access(self) -> None:
        with self.feature(self.feature_name):
            url = reverse(
                "sentry-api-0-explore-saved-query-detail",
                args=[self.org.slug, self.query_id_without_access],
            )

            response = self.client.put(
                url,
                {
                    "name": "New query",
                    "projects": self.project_ids,
                    "range": "24h",
                    "mode": "samples",
                },
            )

            assert response.status_code == 404

    def test_put_query_with_team(self) -> None:
        team = self.create_team(organization=self.org, members=[self.user])
        project = self.create_project(organization=self.org, teams=[team])
        query = ExploreSavedQuery.objects.create(
            organization=self.org,
            created_by_id=self.user.id,
            name="Test query",
            query={"fields": ["span.op"], "mode": "samples"},
        )
        query.set_projects([project.id])

        with self.feature(self.feature_name):
            url = reverse(
                "sentry-api-0-explore-saved-query-detail",
                args=[self.org.slug, query.id],
            )

            response = self.client.put(
                url,
                {
                    "name": "New query",
                    "projects": [],
                    "range": "24h",
                    "query": [{"fields": ["span.op"], "mode": "samples"}],
                },
            )

            assert response.status_code == 200

    def test_put_query_without_team(self) -> None:
        team = self.create_team(organization=self.org, members=[])
        project = self.create_project(organization=self.org, teams=[team])
        query = ExploreSavedQuery.objects.create(
            organization=self.org,
            created_by_id=self.user.id,
            name="Test query",
            query={"fields": ["span.op"], "mode": "samples"},
        )
        query.set_projects([project.id])

        with self.feature(self.feature_name):
            url = reverse(
                "sentry-api-0-explore-saved-query-detail",
                args=[self.org.slug, query.id],
            )

            response = self.client.put(url, {"name": "New query", "projects": [], "range": "24h"})

            assert response.status_code == 400
            assert "No Projects found, join a Team" == response.data["detail"]

    def test_put_org_without_access(self) -> None:
        with self.feature(self.feature_name):
            url = reverse(
                "sentry-api-0-explore-saved-query-detail",
                args=[self.org_without_access.slug, self.query_id],
            )
            response = self.client.put(
                url, {"name": "New query", "projects": self.project_ids, "range": "24h"}
            )

        assert response.status_code == 403, response.content

    def test_put_query_with_segment_spans(self) -> None:
        with self.feature(self.feature_name):
            segment_spans_query = ExploreSavedQuery.objects.create(
                organization=self.org,
                created_by_id=self.user.id,
                name="Test query",
                query={"fields": ["span.op"], "mode": "samples"},
                dataset=ExploreSavedQueryDataset.SEGMENT_SPANS,
                changed_reason={"orderby": [{"orderby": "span.op", "reason": "span.op dropped"}]},
            )
            url = reverse(
                "sentry-api-0-explore-saved-query-detail",
                args=[self.org.slug, segment_spans_query.id],
            )

            response = self.client.put(
                url,
                {
                    "name": "Updated query",
                    "projects": self.project_ids,
                    "range": "24h",
                    "dataset": "spans",
                    "query": [{"fields": ["span.op"], "mode": "samples"}],
                },
            )
            assert response.status_code == 200
            assert response.data["dataset"] == "spans"
            assert ExploreSavedQuery.objects.get(id=segment_spans_query.id).changed_reason is None

    def test_delete(self) -> None:
        with self.feature(self.feature_name):
            url = reverse(
                "sentry-api-0-explore-saved-query-detail", args=[self.org.slug, self.query_id]
            )

            response = self.client.delete(url)

            assert response.status_code == 204

            assert self.client.get(url).status_code == 404

    def test_delete_prebuilt_query(self) -> None:
        self.model.prebuilt_id = 1
        self.model.prebuilt_version = 1
        self.model.save(update_fields=["prebuilt_id", "prebuilt_version"])
        url = reverse(
            "sentry-api-0-explore-saved-query-detail", args=[self.org.slug, self.query_id]
        )

        with self.feature(self.feature_name):
            response = self.client.delete(url)

        assert response.status_code == 400, response.content
        assert response.data == {"detail": "Cannot delete prebuilt queries"}
        assert ExploreSavedQuery.objects.filter(id=self.query_id).exists()

    def test_delete_removes_projects(self) -> None:
        with self.feature(self.feature_name):
            url = reverse(
                "sentry-api-0-explore-saved-query-detail", args=[self.org.slug, self.query_id]
            )

            self.client.delete(url)

        projects = list(ExploreSavedQueryProject.objects.filter(explore_saved_query=self.query_id))

        assert projects == []

    def test_delete_query_without_access(self) -> None:
        with self.feature(self.feature_name):
            url = reverse(
                "sentry-api-0-explore-saved-query-detail",
                args=[self.org.slug, self.query_id_without_access],
            )

            response = self.client.delete(url)

            assert response.status_code == 404

    def test_delete_org_without_access(self) -> None:
        with self.feature(self.feature_name):
            url = reverse(
                "sentry-api-0-explore-saved-query-detail",
                args=[self.org_without_access.slug, self.query_id],
            )
            response = self.client.delete(url)

        assert response.status_code == 403, response.content

    def test_put_updates_query_priority(self) -> None:
        for dataset in ("spans", "logs"):
            saved = ExploreSavedQuery.objects.create(
                organization=self.org,
                created_by_id=self.user.id,
                name="Priority query",
                query={"query": [{"fields": ["timestamp"], "mode": "samples"}]},
                dataset=(
                    ExploreSavedQueryDataset.SPANS
                    if dataset == "spans"
                    else ExploreSavedQueryDataset.OURLOGS
                ),
                query_priority=QueryPriorities.FASTER,
            )
            url = reverse("sentry-api-0-explore-saved-query-detail", args=[self.org.slug, saved.id])
            with self.feature(self.feature_name):
                response = self.client.put(
                    url,
                    {
                        "name": "Priority query",
                        "projects": self.project_ids,
                        "dataset": dataset,
                        "query": [{"fields": ["timestamp"], "mode": "samples"}],
                        "range": "24h",
                        "queryPriority": "normal",
                    },
                )
            assert response.status_code == 200, response.content
            assert response.data["dataset"] == dataset
            assert response.data["queryPriority"] == "normal"
            saved.refresh_from_db()
            assert saved.query_priority == QueryPriorities.NORMAL

            with self.feature(self.feature_name):
                response = self.client.put(
                    url,
                    {
                        "name": "Renamed query",
                        "projects": self.project_ids,
                        "dataset": dataset,
                        "query": [{"fields": ["timestamp"], "mode": "samples"}],
                        "range": "24h",
                    },
                )
            assert response.status_code == 200, response.content
            assert response.data["queryPriority"] == "normal"
            saved.refresh_from_db()
            assert saved.name == "Renamed query"
            assert saved.query_priority == QueryPriorities.NORMAL


class OrganizationExploreQueryVisitTest(APITestCase, SnubaTestCase):
    feature_name = "organizations:visibility-explore-view"

    def setUp(self) -> None:
        super().setUp()
        self.login_as(user=self.user)
        self.org = self.create_organization(owner=self.user)
        self.org_without_access = self.create_organization()
        self.project_ids = [
            self.create_project(organization=self.org).id,
            self.create_project(organization=self.org).id,
        ]
        q = {"fields": ["span.op"], "mode": "samples"}

        self.query = ExploreSavedQuery.objects.create(
            organization=self.org, created_by_id=self.user.id, name="Test query", query=q
        )

        self.query.set_projects(self.project_ids)

    def url(self, id: str) -> str:
        return reverse(
            "sentry-api-0-explore-saved-query-visit",
            kwargs={"organization_id_or_slug": self.org.slug, "id": id},
        )

    def test_visit_query(self) -> None:
        last_visited = self.query.last_visited
        assert last_visited is not None
        assert self.query.visits == 1

        with self.feature(self.feature_name):
            response = self.client.post(self.url(str(self.query.id)))

        assert response.status_code == 204

        query = ExploreSavedQuery.objects.get(id=self.query.id)
        assert query.visits == 2
        assert query.last_visited is not None
        assert query.last_visited > last_visited

    @override_settings(SEER_API_SHARED_SECRET="service-account-secret")
    @with_feature("organizations:service-accounts")
    def test_visit_query_as_service_account(self) -> None:
        service_account = self.create_service_account(
            organization=self.org, scope_list=["saved_query:read"], project_ids=self.project_ids
        )
        viewer_context = encode_viewer_context(
            ViewerContext(
                actor=Actor(type=ActorType.SERVICE_ACCOUNT, actor_id=service_account.id),
                organization_id=self.org.id,
            ),
            key="service-account-secret",
        )

        with self.feature(self.feature_name):
            response = self.client.post(
                self.url(self.query.id), HTTP_X_VIEWER_CONTEXT=viewer_context
            )

        assert response.status_code == 204, response.content
        assert ExploreSavedQuery.objects.get(id=self.query.id).visits == 2
        assert not ExploreSavedQueryLastVisited.objects.filter(
            explore_saved_query=self.query
        ).exists()

    def _use_token(self, scope_list: list[str]) -> None:
        with assume_test_silo_mode(SiloMode.CONTROL):
            self.client.logout()
            token = self.create_user_auth_token(user=self.user, scope_list=scope_list)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {token.token}")

    @with_feature("organizations:granular-permission-scopes")
    def test_saved_query_read_can_record_visit(self) -> None:
        self._use_token(["saved_query:read"])
        with self.feature(self.feature_name):
            response = self.client.post(self.url(str(self.query.id)))
        assert response.status_code == 204, response.content
        assert ExploreSavedQuery.objects.get(id=self.query.id).visits == 2
        assert ExploreSavedQueryLastVisited.objects.filter(
            user_id=self.user.id, explore_saved_query=self.query
        ).exists()

    @with_feature("organizations:granular-permission-scopes")
    @override_options({"auth.deprecated-scope-translation.enabled": True})
    def test_org_read_token_is_translated(self) -> None:
        self._use_token(["org:read"])
        with self.feature(self.feature_name):
            response = self.client.post(self.url(str(self.query.id)))
        assert response.status_code == 204, response.content
        assert ExploreSavedQuery.objects.get(id=self.query.id).visits == 2

    @with_feature("organizations:granular-permission-scopes")
    def test_saved_query_write_cannot_record_visit(self) -> None:
        # Write does not imply read.
        self._use_token(["saved_query:write", "user_preference:read", "user_preference:write"])
        with self.feature(self.feature_name):
            response = self.client.post(self.url(str(self.query.id)))
        assert response.status_code == 403
        assert ExploreSavedQuery.objects.get(id=self.query.id).visits == 1

    def test_visit_query_no_access(self) -> None:
        last_visited = self.query.last_visited
        assert self.query.visits == 1

        with self.feature({self.feature_name: False}):
            response = self.client.post(self.url(str(self.query.id)))

        assert response.status_code == 404

        query = ExploreSavedQuery.objects.get(id=self.query.id)
        assert query.visits == 1
        assert query.last_visited == last_visited

    def test_visit_query_without_project_access(self) -> None:
        self.org.flags.allow_joinleave = False
        self.org.save()

        member_user = self.create_user()
        self.create_member(organization=self.org, user=member_user, role="member", teams=[])

        restricted_team = self.create_team(organization=self.org, members=[])
        restricted_project = self.create_project(organization=self.org, teams=[restricted_team])

        restricted_query = ExploreSavedQuery.objects.create(
            organization=self.org,
            created_by_id=self.user.id,
            name="Restricted query",
            query={"fields": ["span.op"], "mode": "samples"},
        )
        restricted_query.set_projects([restricted_project.id])

        last_visited = restricted_query.last_visited
        initial_visits = restricted_query.visits

        self.login_as(user=member_user)

        with self.feature(self.feature_name):
            response = self.client.post(self.url(str(restricted_query.id)))

        assert response.status_code == 403, response.content

        refreshed = ExploreSavedQuery.objects.get(id=restricted_query.id)
        assert refreshed.visits == initial_visits
        assert refreshed.last_visited == last_visited
