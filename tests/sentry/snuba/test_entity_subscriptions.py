import pytest
from sentry_protos.snuba.v1.endpoint_time_series_pb2 import Expression
from sentry_protos.snuba.v1.request_common_pb2 import TraceItemType
from sentry_protos.snuba.v1.trace_item_attribute_pb2 import (
    ExtrapolationMode as ProtoExtrapolationMode,
)
from sentry_protos.snuba.v1.trace_item_attribute_pb2 import Function as ProtoFunction
from snuba_sdk import And, Column, Condition, Entity, Function, Join, Op, Relationship

from sentry.exceptions import InvalidQuerySubscription, UnsupportedQuerySubscription
from sentry.models.group import GroupStatus
from sentry.sentry_metrics import indexer
from sentry.sentry_metrics.use_case_id_registry import UseCaseID
from sentry.sentry_metrics.utils import resolve, resolve_tag_key, resolve_tag_value
from sentry.snuba.dataset import Dataset
from sentry.snuba.entity_subscription import (
    EventsEntitySubscription,
    MetricsCountersEntitySubscription,
    MetricsSetsEntitySubscription,
    PerformanceSpansEAPRpcEntitySubscription,
    PerformanceTransactionsEntitySubscription,
    get_entity_subscription,
)
from sentry.snuba.metrics.naming_layer.mri import SessionMRI
from sentry.snuba.models import ExtrapolationMode, SnubaQuery, SnubaQueryEventType
from sentry.testutils.cases import TestCase
from sentry.testutils.skips import requires_snuba

pytestmark = [pytest.mark.sentry_metrics, requires_snuba]


@pytest.mark.snuba_ci
class EntitySubscriptionTestCase(TestCase):
    def setUp(self) -> None:
        super().setUp()
        for tag in [
            SessionMRI.RAW_SESSION.value,
            SessionMRI.RAW_USER.value,
            "session.status",
            "init",
            "crashed",
        ]:
            indexer.record(use_case_id=UseCaseID.SESSIONS, org_id=self.organization.id, string=tag)

    def test_performance_metrics_subscriptions_are_unsupported(self) -> None:
        with pytest.raises(UnsupportedQuerySubscription):
            get_entity_subscription(
                query_type=SnubaQuery.Type.PERFORMANCE,
                dataset=Dataset.PerformanceMetrics,
                aggregate="count()",
                time_window=3600,
                extra_fields={"org_id": self.organization.id},
            )

    def test_performance_subscriptions_on_session_metrics_are_unsupported(self) -> None:
        with pytest.raises(UnsupportedQuerySubscription):
            get_entity_subscription(
                query_type=SnubaQuery.Type.PERFORMANCE,
                dataset=Dataset.Metrics,
                aggregate="count()",
                time_window=3600,
                extra_fields={"org_id": self.organization.id},
            )

    def test_get_entity_subscriptions_for_sessions_dataset_non_supported_aggregate(self) -> None:
        aggregate = "count(sessions)"
        with pytest.raises(UnsupportedQuerySubscription):
            get_entity_subscription(
                query_type=SnubaQuery.Type.CRASH_RATE,
                dataset=Dataset.Metrics,
                aggregate=aggregate,
                time_window=3600,
                extra_fields={"org_id": self.organization.id},
            )

    def test_get_entity_subscriptions_for_sessions_dataset_missing_organization(self) -> None:
        aggregate = "percentage(sessions_crashed, sessions) AS _crash_rate_alert_aggregate"
        with pytest.raises(InvalidQuerySubscription):
            get_entity_subscription(
                query_type=SnubaQuery.Type.CRASH_RATE,
                dataset=Dataset.Metrics,
                aggregate=aggregate,
                time_window=3600,
            )

    def test_build_query_builder_invalid_fields_raise_error(self) -> None:
        entities = [
            get_entity_subscription(
                query_type=SnubaQuery.Type.CRASH_RATE,
                dataset=Dataset.Metrics,
                aggregate="percentage(sessions_crashed, sessions) AS _crash_rate_alert_aggregate",
                time_window=3600,
                extra_fields={"org_id": self.organization.id},
            ),
            get_entity_subscription(
                query_type=SnubaQuery.Type.ERROR,
                dataset=Dataset.Events,
                aggregate="count_unique(user)",
                time_window=3600,
            ),
        ]
        for entity in entities:
            with pytest.raises(Exception):
                entity.build_query_builder("timestamp:-24h", [self.project.id], None)

    def test_get_entity_subscription_for_metrics_dataset_non_supported_aggregate(self) -> None:
        aggregate = "count(sessions)"
        with pytest.raises(UnsupportedQuerySubscription):
            get_entity_subscription(
                query_type=SnubaQuery.Type.CRASH_RATE,
                dataset=Dataset.Metrics,
                aggregate=aggregate,
                time_window=3600,
                extra_fields={"org_id": self.organization.id},
            )

    def test_get_entity_subscription_for_metrics_dataset_missing_organization(self) -> None:
        aggregate = "percentage(sessions_crashed, sessions) AS _crash_rate_alert_aggregate"
        with pytest.raises(InvalidQuerySubscription):
            get_entity_subscription(
                query_type=SnubaQuery.Type.CRASH_RATE,
                dataset=Dataset.Metrics,
                aggregate=aggregate,
                time_window=3600,
            )

            org_id = self.organization.id
            use_case_id = UseCaseID.SESSIONS

            aggregate = "percentage(users_crashed, users) AS _crash_rate_alert_aggregate"
            entity_subscription = get_entity_subscription(
                query_type=SnubaQuery.Type.CRASH_RATE,
                dataset=Dataset.Metrics,
                aggregate=aggregate,
                time_window=3600,
                extra_fields={"org_id": self.organization.id},
            )
            assert isinstance(entity_subscription, MetricsSetsEntitySubscription)
            assert entity_subscription.aggregate == aggregate
            assert entity_subscription.get_entity_extra_params() == {
                "organization": self.organization.id,
                "granularity": 10,
            }
            assert entity_subscription.dataset == Dataset.Metrics
            session_status = resolve_tag_key(use_case_id, org_id, "session.status")
            session_status_crashed = resolve_tag_value(use_case_id, org_id, "crashed")
            metric_id = resolve(use_case_id, org_id, entity_subscription.metric_key.value)
            snql_query = entity_subscription.build_query_builder(
                "", [self.project.id], None, {"organization_id": self.organization.id}
            ).get_snql_query()
            key = lambda func: func.alias
            assert sorted(snql_query.query.select, key=key) == sorted(
                [
                    Function(
                        "uniqIf",
                        parameters=[
                            Column("value"),
                            Function("equals", [Column("metric_id"), metric_id]),
                        ],
                        alias="count",
                    ),
                    Function(
                        "uniqIf",
                        parameters=[
                            Column("value"),
                            Function(
                                "and",
                                parameters=[
                                    Function("equals", [Column("metric_id"), metric_id]),
                                    Function(
                                        "equals", [Column(session_status), session_status_crashed]
                                    ),
                                ],
                            ),
                        ],
                        alias="crashed",
                    ),
                ],
                key=key,
            )
            assert snql_query.query.where == [
                Condition(Column("org_id"), Op.EQ, self.organization.id),
                Condition(Column("project_id"), Op.IN, [self.project.id]),
                Condition(Column("metric_id"), Op.IN, [metric_id]),
            ]

    # This test has been kept in order to validate whether the old queries through metrics are supported, in the future
    # this should be removed.
    def test_get_entity_subscription_for_metrics_dataset_for_sessions(self) -> None:
        org_id = self.organization.id
        use_case_id = UseCaseID.SESSIONS
        aggregate = "percentage(sessions_crashed, sessions) AS _crash_rate_alert_aggregate"
        entity_subscription = get_entity_subscription(
            query_type=SnubaQuery.Type.CRASH_RATE,
            dataset=Dataset.Metrics,
            aggregate=aggregate,
            time_window=3600,
            extra_fields={"org_id": self.organization.id},
        )
        assert isinstance(entity_subscription, MetricsCountersEntitySubscription)
        assert entity_subscription.aggregate == aggregate
        assert entity_subscription.get_entity_extra_params() == {
            "organization": self.organization.id,
            "granularity": 10,
        }
        assert entity_subscription.dataset == Dataset.Metrics
        session_status = resolve_tag_key(use_case_id, org_id, "session.status")
        session_status_crashed = resolve_tag_value(use_case_id, org_id, "crashed")
        session_status_init = resolve_tag_value(use_case_id, org_id, "init")
        snql_query = entity_subscription.build_query_builder(
            "", [self.project.id], None, {"organization_id": self.organization.id}
        ).get_snql_query()
        key = lambda func: func.alias
        assert sorted(snql_query.query.select, key=key) == sorted(
            [
                Function(
                    function="sumIf",
                    parameters=[
                        Column("value"),
                        Function(
                            "equals", parameters=[Column(session_status), session_status_init]
                        ),
                    ],
                    alias="count",
                ),
                Function(
                    "sumIf",
                    parameters=[
                        Column(name="value"),
                        Function(
                            "equals", parameters=[Column(session_status), session_status_crashed]
                        ),
                    ],
                    alias="crashed",
                ),
            ],
            key=key,
        )
        assert snql_query.query.where == [
            Condition(Column("project_id"), Op.IN, [self.project.id]),
            Condition(Column("org_id"), Op.EQ, self.organization.id),
            Condition(
                Column("metric_id"),
                Op.EQ,
                resolve(use_case_id, self.organization.id, entity_subscription.metric_key.value),
            ),
            Condition(
                Column(session_status),
                Op.IN,
                [session_status_crashed, session_status_init],
            ),
        ]

    def test_get_entity_subscription_for_performance_transactions_dataset(self) -> None:
        aggregate = "percentile(transaction.duration,.95)"
        entity_subscription = get_entity_subscription(
            query_type=SnubaQuery.Type.PERFORMANCE,
            dataset=Dataset.Transactions,
            aggregate=aggregate,
            time_window=3600,
        )
        assert isinstance(entity_subscription, PerformanceTransactionsEntitySubscription)
        assert entity_subscription.aggregate == aggregate
        assert entity_subscription.get_entity_extra_params() == {}
        assert entity_subscription.dataset == Dataset.Transactions
        snql_query = entity_subscription.build_query_builder(
            "", [self.project.id], None
        ).get_snql_query()
        assert snql_query.query.select == [
            Function(
                "quantile(0.95)",
                parameters=[Column(name="duration")],
                alias="percentile_transaction_duration__95",
            )
        ]
        assert snql_query.query.where == [Condition(Column("project_id"), Op.IN, [self.project.id])]

    # This test has been kept in order to validate whether the old queries through metrics are supported, in the future
    # this should be removed.
    def test_get_entity_subscription_for_events_dataset(self) -> None:
        aggregate = "count_unique(user)"
        entity_subscription = get_entity_subscription(
            query_type=SnubaQuery.Type.ERROR,
            dataset=Dataset.Events,
            aggregate=aggregate,
            time_window=3600,
        )
        assert isinstance(entity_subscription, EventsEntitySubscription)
        assert entity_subscription.aggregate == aggregate
        assert entity_subscription.get_entity_extra_params() == {}
        assert entity_subscription.dataset == Dataset.Events

        entity = Entity(Dataset.Events.value, alias=Dataset.Events.value)

        snql_query = entity_subscription.build_query_builder(
            "release:latest", [self.project.id], None
        ).get_snql_query()
        assert snql_query.query.select == [
            Function(
                function="uniq",
                parameters=[Column(name="tags[sentry:user]", entity=entity)],
                alias="count_unique_user",
            )
        ]
        assert snql_query.query.where == [
            And(
                [
                    Condition(Column("type", entity=entity), Op.EQ, "error"),
                    Condition(
                        Function(
                            function="ifNull",
                            parameters=[Column(name="tags[sentry:release]", entity=entity), ""],
                        ),
                        Op.IN,
                        [""],
                    ),
                ]
            ),
            Condition(Column("project_id", entity=entity), Op.IN, [self.project.id]),
        ]

    def test_get_entity_subscription_for_events_dataset_with_join(self) -> None:
        aggregate = "count_unique(user)"
        entity_subscription = get_entity_subscription(
            query_type=SnubaQuery.Type.ERROR,
            dataset=Dataset.Events,
            aggregate=aggregate,
            time_window=3600,
        )
        assert isinstance(entity_subscription, EventsEntitySubscription)
        assert entity_subscription.aggregate == aggregate
        assert entity_subscription.get_entity_extra_params() == {}
        assert entity_subscription.dataset == Dataset.Events

        e_entity = Entity(Dataset.Events.value, alias=Dataset.Events.value)
        g_entity = Entity("group_attributes", alias="ga")

        snql_query = entity_subscription.build_query_builder(
            "status:unresolved", [self.project.id], None
        ).get_snql_query()
        assert snql_query.query.match == Join([Relationship(e_entity, "attributes", g_entity)])
        assert snql_query.query.select == [
            Function(
                function="uniq",
                parameters=[Column(name="tags[sentry:user]", entity=e_entity)],
                alias="count_unique_user",
            )
        ]
        assert snql_query.query.where == [
            And(
                [
                    Condition(Column("type", entity=e_entity), Op.EQ, "error"),
                    Condition(
                        Column("group_status", entity=g_entity), Op.IN, [GroupStatus.UNRESOLVED]
                    ),
                ]
            ),
            Condition(Column("project_id", entity=e_entity), Op.IN, [self.project.id]),
            Condition(Column("project_id", entity=g_entity), Op.IN, [self.project.id]),
        ]

    def test_events_subscription_count_upsampling_toggle(self) -> None:
        project = self.create_project(organization=self.organization)
        sub = get_entity_subscription(
            query_type=SnubaQuery.Type.ERROR,
            dataset=Dataset.Events,
            aggregate="count()",
            time_window=60,
        )

        # Not allowlisted → expect plain count and no sample_weight
        with self.options({"issues.client_error_sampling.project_allowlist": []}):
            qb = sub.build_query_builder(query="", project_ids=[project.id], environment=None)
            req = qb.get_snql_query()
            assert len(req.query.select) == 1
            func = req.query.select[0]
            assert getattr(func, "alias", None) == "count"

        # Allowlisted → expect full upsampled function structure
        with self.options({"issues.client_error_sampling.project_allowlist": [project.id]}):
            qb = sub.build_query_builder(query="", project_ids=[project.id], environment=None)
            req = qb.get_snql_query()
            assert len(req.query.select) == 1
            func = req.query.select[0]
            assert getattr(func, "alias", None) == "upsampled_count"
            # Expect: toInt64(sum(ifNull(sample_weight, 1))) structure
            assert isinstance(func, Function)
            assert func.function == "toInt64"
            assert len(func.parameters) == 1

            outer_sum = func.parameters[0]
            assert isinstance(outer_sum, Function)
            assert outer_sum.function == "sum"
            assert len(outer_sum.parameters) == 1

            inner_ifnull = outer_sum.parameters[0]
            assert isinstance(inner_ifnull, Function)
            assert inner_ifnull.function == "ifNull"
            assert len(inner_ifnull.parameters) == 2

            weight_col = inner_ifnull.parameters[0]
            assert isinstance(weight_col, Column)
            assert weight_col.name == "sample_weight"

    def test_get_entity_subscription_for_eap_rpc_query(self) -> None:
        aggregate = "count(span.duration)"
        query = "span.op:http.client"
        entity_subscription = get_entity_subscription(
            query_type=SnubaQuery.Type.PERFORMANCE,
            dataset=Dataset.EventsAnalyticsPlatform,
            aggregate=aggregate,
            time_window=3600,
            extra_fields={"org_id": self.organization.id},
        )
        assert isinstance(entity_subscription, PerformanceSpansEAPRpcEntitySubscription)
        assert entity_subscription.aggregate == aggregate
        assert entity_subscription.get_entity_extra_params() == {}
        assert entity_subscription.dataset == Dataset.EventsAnalyticsPlatform

        rpc_timeseries_request = entity_subscription.build_rpc_request(
            query, [self.project.id], None
        )

        assert rpc_timeseries_request.granularity_secs == 3600
        assert rpc_timeseries_request.filter.comparison_filter.value.val_str == "http.client"
        assert rpc_timeseries_request.expressions[0].aggregation.label == "count(span.duration)"
        assert (
            rpc_timeseries_request.expressions[0].aggregation.extrapolation_mode
            == ProtoExtrapolationMode.EXTRAPOLATION_MODE_SAMPLE_WEIGHTED
        )

    def test_get_entity_subscription_for_enrichment_attributes(self) -> None:
        entity_subscription = get_entity_subscription(
            query_type=SnubaQuery.Type.PERFORMANCE,
            dataset=Dataset.EventsAnalyticsPlatform,
            aggregate="count_unique(gen_ai.conversation.id)",
            time_window=3600,
            extra_fields={
                "org_id": self.organization.id,
                "event_types": [SnubaQueryEventType.EventType.TRACE_ITEM_ENRICHMENT],
            },
        )
        assert isinstance(entity_subscription, PerformanceSpansEAPRpcEntitySubscription)
        request = entity_subscription.build_rpc_request("", [self.project.id], None)
        assert request.meta.trace_item_type == TraceItemType.TRACE_ITEM_TYPE_ENRICHMENT_ATTRIBUTES

    def test_get_entity_subscription_for_eap_with_extrapolation_mode(self) -> None:
        aggregate = "count(span.duration)"
        query = "span.op:http.client"

        # Test with SERVER_WEIGHTED extrapolation mode
        entity_subscription = get_entity_subscription(
            query_type=SnubaQuery.Type.PERFORMANCE,
            dataset=Dataset.EventsAnalyticsPlatform,
            aggregate=aggregate,
            time_window=3600,
            extra_fields={
                "org_id": self.organization.id,
                "extrapolation_mode": ExtrapolationMode.SERVER_WEIGHTED,
            },
        )
        assert isinstance(entity_subscription, PerformanceSpansEAPRpcEntitySubscription)
        assert entity_subscription.extrapolation_mode == ExtrapolationMode.SERVER_WEIGHTED

        rpc_timeseries_request = entity_subscription.build_rpc_request(
            query, [self.project.id], None
        )

        # Verify the extrapolation mode is passed to the RPC request
        assert (
            rpc_timeseries_request.expressions[0].aggregation.extrapolation_mode
            == ProtoExtrapolationMode.EXTRAPOLATION_MODE_SERVER_ONLY
        )

    def test_get_entity_subscription_for_eap_equation(self) -> None:
        aggregate = "equation|sum(span.duration) / count(span.duration)"
        entity_subscription = get_entity_subscription(
            query_type=SnubaQuery.Type.PERFORMANCE,
            dataset=Dataset.EventsAnalyticsPlatform,
            aggregate=aggregate,
            time_window=3600,
            extra_fields={"org_id": self.organization.id},
        )
        assert isinstance(entity_subscription, PerformanceSpansEAPRpcEntitySubscription)

        rpc_timeseries_request = entity_subscription.build_rpc_request(
            "span.op:http.client", [self.project.id], None
        )

        # Snuba subscriptions require exactly one expression with an extrapolation mode on
        # every aggregation, so the equation must arrive as a single formula.
        assert len(rpc_timeseries_request.expressions) == 1
        expression = rpc_timeseries_request.expressions[0]
        assert expression.label == aggregate
        assert expression.formula.op == Expression.BinaryFormula.OP_DIVIDE
        assert expression.formula.left.aggregation.label == "sum(span.duration)"
        assert expression.formula.right.aggregation.label == "count(span.duration)"
        assert (
            expression.formula.left.aggregation.extrapolation_mode
            == ProtoExtrapolationMode.EXTRAPOLATION_MODE_SAMPLE_WEIGHTED
        )
        assert (
            expression.formula.right.aggregation.extrapolation_mode
            == ProtoExtrapolationMode.EXTRAPOLATION_MODE_SAMPLE_WEIGHTED
        )

    def test_get_entity_subscription_for_eap_logs_eps(self) -> None:
        entity_subscription = get_entity_subscription(
            query_type=SnubaQuery.Type.PERFORMANCE,
            dataset=Dataset.EventsAnalyticsPlatform,
            aggregate="eps()",
            time_window=600,
            extra_fields={
                "org_id": self.organization.id,
                "event_types": [SnubaQueryEventType.EventType.TRACE_ITEM_LOG],
            },
        )

        rpc_timeseries_request = entity_subscription.build_rpc_request("", [self.project.id], None)

        assert rpc_timeseries_request.meta.trace_item_type == TraceItemType.TRACE_ITEM_TYPE_LOG
        assert rpc_timeseries_request.granularity_secs == 600
        assert len(rpc_timeseries_request.expressions) == 1
        expression = rpc_timeseries_request.expressions[0]
        assert expression.label == "eps()"
        assert expression.formula.op == Expression.BinaryFormula.OP_DIVIDE
        assert expression.formula.left.aggregation.aggregate == ProtoFunction.FUNCTION_COUNT
        assert expression.formula.right.literal.val_double == 600
