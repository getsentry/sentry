from datetime import date
from typing import Any

from django.db.migrations.state import StateApps

from sentry.models.project import Project
from sentry.testutils.cases import TestMigrations


class UpdateIfSyntaxOnSpansTest(TestMigrations):
    run_until = date(2026, 10, 22)
    migrate_from = "0015_add_dataset_to_formulas"
    migrate_to = "0016_update_if_syntax_on_spans"
    app = "explore"

    def setup_initial_state(self) -> None:
        # Preserve the project flags previously set by SnubaTestCase without
        # requiring Snuba for these PostgreSQL-only query rewrites.
        self.project = self.create_project(
            name="Bar", slug="bar", flags=Project.flags.has_transactions
        )

    def setup_before_migration(self, apps: StateApps) -> None:
        ExploreSavedQuery = apps.get_model("explore", "ExploreSavedQuery")
        ExploreSavedQueryProject = apps.get_model("explore", "ExploreSavedQueryProject")

        def create_query(*, name: str, dataset: int, query: dict[str, object]) -> Any:
            saved = ExploreSavedQuery.objects.create(
                organization_id=self.organization.id,
                name=name,
                dataset=dataset,
                query=query,
            )
            ExploreSavedQueryProject.objects.create(
                project_id=self.project.id, explore_saved_query_id=saved.id
            )
            return saved

        # Basic aggregate + orderby rewrites (spans dataset)
        self.query_basic = create_query(
            name="Basic if combinators",
            dataset=0,
            query={
                "name": "Basic if combinators",
                "projects": [-1],
                "range": "7d",
                "query": [
                    {
                        "fields": [],
                        "query": "",
                        "mode": "samples",
                        "orderby": "-count_if(span.duration,greater,100)",
                        "aggregateField": [
                            {
                                "groupBy": "span.op",
                                "yAxes": ["count_if(span.duration,greater,100)"],
                                "chartType": 0,
                            },
                            {
                                "groupBy": "span.op",
                                "yAxes": ["count_if(span.duration,notEquals,100)"],
                                "chartType": 0,
                            },
                            {
                                "groupBy": "span.op",
                                "yAxes": ["count_if(span.duration,between,100,199)"],
                                "chartType": 0,
                            },
                            {
                                "groupBy": "span.op",
                                "chartType": 0,
                            },
                            {
                                "groupBy": "span.op",
                                "yAxes": ["avg_if(span.duration,span.duration,lessOrEquals,100)"],
                                "chartType": 0,
                            },
                            {
                                "groupBy": "span.op",
                                "yAxes": [
                                    "equation|avg_if(span.duration,span.duration,lessOrEquals,100) + count_if(span.duration,greaterOrEquals,100)"
                                ],
                                "chartType": 0,
                            },
                            {
                                "groupBy": "span.op",
                                "yAxes": ["failure_count_if(span.duration,lessOrEquals,100)"],
                                "chartType": 0,
                            },
                        ],
                    }
                ],
                "interval": "1m",
            },
        )

        # Patterns drawn from production saved queries (anonymized):
        # multi-_if equations, between, tags with commas, duration units, colon values
        self.query_equations = create_query(
            name="Equation if combinators",
            dataset=0,
            query={
                "name": "Equation if combinators",
                "projects": [-1],
                "range": "1h",
                "query": [
                    {
                        "mode": "samples",
                        "query": "",
                        "fields": ["id", "timestamp"],
                        "orderby": "-timestamp",
                        "aggregateField": [
                            {
                                "yAxes": [
                                    "equation|( count_if(http.response_status_code,greater,399) - count_if(http.response_status_code,greater,499)) / count() * 100"
                                ],
                            },
                            {
                                "yAxes": [
                                    "equation|( count_if(span.status_code,between,400,499) / count(span.duration) ) * 100"
                                ],
                            },
                            {
                                "yAxes": [
                                    "equation|( count_if(span.status,notEquals,ok) / count() ) * 100"
                                ],
                            },
                            {
                                "yAxes": [
                                    "equation|( count_if(tags[http.response.status_code,number],notEquals,202) / count() ) * 1"
                                ],
                            },
                            {
                                "yAxes": [
                                    "equation|count_if(span.description,equals,a:b:c) / count_if(span.description,equals,c:b:a)"
                                ],
                            },
                        ],
                        "caseInsensitive": False,
                    }
                ],
                "interval": "1m",
                "environment": [],
            },
        )

        # Duration-unit thresholds (dataset 101 / transactions-as-spans)
        self.query_duration_units = create_query(
            name="Duration unit if combinators",
            dataset=101,
            query={
                "end": None,
                "query": [
                    {
                        "mode": "samples",
                        "query": "is_transaction:1",
                        "fields": ["id"],
                        "orderby": "",
                        "aggregateField": [
                            {
                                "yAxes": ["equation|count_if(span.duration,greater,7s)"],
                            },
                            {
                                "yAxes": ["equation|count_if(span.duration,less,7s)"],
                            },
                            {
                                "yAxes": [
                                    "equation|count_if(span.duration,less,7s)/(count_if(span.duration,greater,7s)+count_if(span.duration,less,7s))"
                                ],
                            },
                        ],
                        "aggregateOrderby": None,
                    }
                ],
                "range": "30d",
                "start": None,
                "interval": None,
                "environment": [],
            },
        )

        # Already on new syntax — must stay unchanged (idempotent re-run)
        self.query_already_migrated = create_query(
            name="Already migrated if combinators",
            dataset=0,
            query={
                "name": "Already migrated if combinators",
                "projects": [-1],
                "range": "14d",
                "query": [
                    {
                        "mode": "samples",
                        "query": "",
                        "fields": ["id", "timestamp"],
                        "orderby": "-timestamp",
                        "aggregateField": [
                            {
                                "yAxes": [
                                    "count_if(`span.description:/api/0/organizations/{organization_id_or_slug}/events/`,span.duration)"
                                ],
                            },
                            {
                                "yAxes": [
                                    "equation|count_if(`span.description:*/events/`,span.duration)"
                                ],
                            },
                        ],
                        "caseInsensitive": False,
                    }
                ],
                "interval": "1h",
                "environment": [],
            },
        )

        return super().setup_before_migration(apps)

    def test_rewrites_saved_queries(self) -> None:
        # All scenarios share the same before/after state. Run the migration once
        # and keep separate failure reports for each set of read-only assertions.
        with self.subTest(scenario="basic_aggregates_and_orderby"):
            self._assert_basic_aggregates_and_orderby()
        with self.subTest(scenario="equation_patterns"):
            self._assert_equation_patterns()
        with self.subTest(scenario="duration_unit_thresholds"):
            self._assert_duration_unit_thresholds()
        with self.subTest(scenario="already_migrated_unchanged"):
            self._assert_already_migrated_unchanged()

    def _assert_basic_aggregates_and_orderby(self) -> None:
        self.query_basic.refresh_from_db()
        assert self.query_basic.query == {
            "name": "Basic if combinators",
            "projects": [-1],
            "range": "7d",
            "query": [
                {
                    "fields": [],
                    "query": "",
                    "mode": "samples",
                    "orderby": "-count_if(`span.duration:>100`)",
                    "aggregateField": [
                        {
                            "groupBy": "span.op",
                            "yAxes": ["count_if(`span.duration:>100`)"],
                            "chartType": 0,
                        },
                        {
                            "groupBy": "span.op",
                            "yAxes": ["count_if(`!span.duration:100`)"],
                            "chartType": 0,
                        },
                        {
                            "groupBy": "span.op",
                            "yAxes": ["count_if(`span.duration:>=100 and span.duration:<=199`)"],
                            "chartType": 0,
                        },
                        {
                            "groupBy": "span.op",
                            "chartType": 0,
                        },
                        {
                            "groupBy": "span.op",
                            "yAxes": ["avg_if(`span.duration:<=100`,span.duration)"],
                            "chartType": 0,
                        },
                        {
                            "groupBy": "span.op",
                            "yAxes": [
                                "equation|avg_if(`span.duration:<=100`,span.duration) + count_if(`span.duration:>=100`)"
                            ],
                            "chartType": 0,
                        },
                        # Untouched — failure_count_if is skipped
                        {
                            "groupBy": "span.op",
                            "yAxes": ["failure_count_if(span.duration,lessOrEquals,100)"],
                            "chartType": 0,
                        },
                    ],
                }
            ],
            "interval": "1m",
        }

    def _assert_equation_patterns(self) -> None:
        self.query_equations.refresh_from_db()
        y_axes = [
            field["yAxes"][0] for field in self.query_equations.query["query"][0]["aggregateField"]
        ]
        assert y_axes == [
            "equation|( count_if(`http.response_status_code:>399`) - count_if(`http.response_status_code:>499`)) / count() * 100",
            "equation|( count_if(`span.status_code:>=400 and span.status_code:<=499`) / count(span.duration) ) * 100",
            "equation|( count_if(`!span.status:ok`) / count() ) * 100",
            "equation|( count_if(`!tags[http.response.status_code,number]:202`) / count() ) * 1",
            "equation|count_if(`span.description:a:b:c`) / count_if(`span.description:c:b:a`)",
        ]

    def _assert_duration_unit_thresholds(self) -> None:
        self.query_duration_units.refresh_from_db()
        y_axes = [
            field["yAxes"][0]
            for field in self.query_duration_units.query["query"][0]["aggregateField"]
        ]
        assert y_axes == [
            "equation|count_if(`span.duration:>7s`)",
            "equation|count_if(`span.duration:<7s`)",
            "equation|count_if(`span.duration:<7s`)/(count_if(`span.duration:>7s`)+count_if(`span.duration:<7s`))",
        ]

    def _assert_already_migrated_unchanged(self) -> None:
        self.query_already_migrated.refresh_from_db()
        y_axes = [
            field["yAxes"][0]
            for field in self.query_already_migrated.query["query"][0]["aggregateField"]
        ]
        assert y_axes == [
            "count_if(`span.description:/api/0/organizations/{organization_id_or_slug}/events/`,span.duration)",
            "equation|count_if(`span.description:*/events/`,span.duration)",
        ]
