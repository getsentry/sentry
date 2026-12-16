from typing import Any
from unittest import mock
from urllib.parse import urlencode
from uuid import uuid4

from django.test import override_settings
from django.urls import reverse
from rest_framework.response import Response

from sentry.explore.models import (
    TraceItemAttributeContext,
    TraceItemAttributeTypes,
    TraceItemTypes,
)
from sentry.silo.base import SiloMode
from sentry.testutils.cases import (
    APITestCase,
    BaseSpansTestCase,
    OurLogTestCase,
    SnubaTestCase,
    TraceMetricsTestCase,
)
from sentry.testutils.helpers.datetime import before_now
from sentry.testutils.silo import assume_test_silo_mode
from sentry.utils import snuba_rpc
from sentry.viewer_context import Actor, ActorType, ViewerContext, encode_viewer_context

TRUNCATED_ATTRIBUTE_NAME_LIMIT = 5


class OrganizationTraceItemAttributeContextEndpointTest(
    APITestCase, BaseSpansTestCase, SnubaTestCase, OurLogTestCase, TraceMetricsTestCase
):
    viewname = "sentry-api-0-organization-trace-item-attribute-context"

    feature_flags = {
        "organizations:visibility-explore-view": True,
    }

    def setUp(self) -> None:
        super().setUp()
        self.login_as(user=self.user)

    def store_attribute(self, **tags: str) -> None:
        self.store_segment(
            self.project.id,
            uuid4().hex,
            uuid4().hex,
            organization_id=self.organization.id,
            timestamp=before_now(days=0, minutes=10).replace(microsecond=0),
            tags=tags,
        )

    def store_log_attribute(self, **attributes: str) -> None:
        self.store_eap_items([self.create_ourlog(attributes=attributes)])

    def do_request(
        self,
        key: str,
        data: dict[str, Any],
        query: dict[str, Any] | None = None,
        features: dict[str, bool] | None = None,
        **extra: Any,
    ) -> Response:
        if features is None:
            features = self.feature_flags
        if query is None:
            query = {"project": self.project.id, "statsPeriod": "7d"}
        url = reverse(
            self.viewname,
            kwargs={"organization_id_or_slug": self.organization.slug, "key": key},
        )
        with self.feature(features):
            response: Response[Any] = self.client.put(
                url,
                data,
                format="json",
                QUERY_STRING="&".join(f"{name}={value}" for name, value in query.items()),
                **extra,
            )
            return response

    def save_context(self, data: dict[str, Any], query: dict[str, Any] | None = None) -> None:
        response = self.do_request("my_custom_attr", data, query)
        assert response.status_code == 201, response.data

    def do_delete(
        self,
        key: str,
        features: dict[str, bool] | None = None,
        extra: dict[str, Any] | None = None,
        **query: Any,
    ) -> Response:
        url = reverse(
            self.viewname,
            kwargs={"organization_id_or_slug": self.organization.slug, "key": key},
        )
        query_params = {
            "project": self.project.id,
            "dataset": "spans",
            "attributeType": "string",
            **query,
        }
        with self.feature(self.feature_flags if features is None else features):
            response: Response[Any] = self.client.delete(
                f"{url}?{urlencode(query_params, doseq=True)}", **(extra or {})
            )
            return response

    def test_creates_context(self) -> None:
        self.store_attribute(my_custom_attr="value")

        response = self.do_request(
            "my_custom_attr",
            {
                "dataset": "spans",
                "attributeType": "string",
                "brief": "My custom attribute",
                "additionalContext": "Longer notes about the attribute.",
                "examples": ["value", "other"],
            },
        )

        assert response.status_code == 201, response.data
        assert response.data["attributeKey"] == "my_custom_attr"
        assert response.data["brief"] == "My custom attribute"
        assert response.data["additionalContext"] == "Longer notes about the attribute."
        assert response.data["examples"] == ["value", "other"]
        assert response.data["project"] == str(self.project.id)
        assert response.data["dataset"] == "spans"
        assert response.data["attributeType"] == "string"

        context = TraceItemAttributeContext.objects.get(
            organization=self.organization,
            project=self.project,
            attribute_key="my_custom_attr",
        )
        assert context.brief == "My custom attribute"
        assert context.additional_context == "Longer notes about the attribute."
        assert context.examples == ["value", "other"]
        assert context.item_type == TraceItemTypes.get_id_for_type_name("spans")
        assert context.attribute_type == TraceItemAttributeTypes.get_id_for_type_name("string")
        assert context.created_by_id == self.user.id
        assert context.updated_by_id == self.user.id

    @override_settings(SEER_API_SHARED_SECRET="service-account-secret")
    def test_creates_context_as_service_account(self) -> None:
        self.store_attribute(my_custom_attr="value")
        service_account = self.create_service_account(
            organization=self.organization,
            scope_list=["org:read", "event:write"],
            project_ids=[self.project.id],
        )
        viewer_context = encode_viewer_context(
            ViewerContext(
                actor=Actor(type=ActorType.SERVICE_ACCOUNT, actor_id=service_account.id),
                organization_id=self.organization.id,
            ),
            key="service-account-secret",
        )

        response = self.do_request(
            "my_custom_attr",
            {"dataset": "spans", "attributeType": "string", "brief": "My custom attribute"},
            features=self.feature_flags,
            HTTP_X_VIEWER_CONTEXT=viewer_context,
        )

        assert response.status_code == 201, response.data
        context = TraceItemAttributeContext.objects.get(id=response.data["id"])
        assert context.created_by_id is None
        assert context.created_by_service_account_id == service_account.id
        assert context.created_by_org_auth_token_id is None

    def test_updates_existing_context(self) -> None:
        self.store_attribute(my_custom_attr="value")

        first = self.do_request(
            "my_custom_attr",
            {
                "dataset": "spans",
                "attributeType": "string",
                "brief": "First",
                "additionalContext": "Longer notes about the attribute.",
                "examples": ["value", "other"],
            },
        )
        assert first.status_code == 201, first.data

        # A brief-only follow-up must not clear the stored optional fields.
        second = self.do_request(
            "my_custom_attr",
            {
                "dataset": "spans",
                "attributeType": "string",
                "brief": "Second",
            },
        )
        assert second.status_code == 200, second.data
        assert second.data["id"] == first.data["id"]
        assert second.data["brief"] == "Second"
        assert second.data["additionalContext"] == "Longer notes about the attribute."
        assert second.data["examples"] == ["value", "other"]

        assert (
            TraceItemAttributeContext.objects.filter(
                organization=self.organization, attribute_key="my_custom_attr"
            ).count()
            == 1
        )

    def test_canonicalizes_typed_tag_syntax(self) -> None:
        self.store_attribute(my_custom_attr="value")

        # Typed-tag syntax and the bare key canonicalize to the same stored row.
        typed = self.do_request(
            "tags[my_custom_attr,string]",
            {
                "dataset": "spans",
                "attributeType": "string",
                "brief": "From typed syntax",
            },
        )
        assert typed.status_code == 201, typed.data
        assert typed.data["attributeKey"] == "my_custom_attr"

        bare = self.do_request(
            "my_custom_attr",
            {
                "dataset": "spans",
                "attributeType": "string",
                "brief": "From bare key",
            },
        )
        assert bare.status_code == 200, bare.data
        assert bare.data["id"] == typed.data["id"]
        assert bare.data["brief"] == "From bare key"

        assert (
            TraceItemAttributeContext.objects.filter(
                organization=self.organization, attribute_key="my_custom_attr"
            ).count()
            == 1
        )

    def test_requires_brief_on_create(self) -> None:
        self.store_attribute(my_custom_attr="value")

        response = self.do_request(
            "my_custom_attr",
            {
                "dataset": "spans",
                "attributeType": "string",
                "examples": ["value"],
            },
        )

        assert response.status_code == 400, response.data
        assert response.data["brief"] == ["A brief is required to create context for spans."]
        assert not TraceItemAttributeContext.objects.filter(attribute_key="my_custom_attr").exists()

    def test_update_without_brief_keeps_stored_brief(self) -> None:
        self.store_attribute(my_custom_attr="value")
        data = {"dataset": "spans", "attributeType": "string"}
        self.save_context({**data, "brief": "My custom attribute", "examples": ["value"]})

        response = self.do_request("my_custom_attr", {**data, "examples": ["other"]})

        assert response.status_code == 200, response.data
        assert response.data["brief"] == "My custom attribute"
        assert response.data["examples"] == ["other"]
        context = TraceItemAttributeContext.objects.get(attribute_key="my_custom_attr")
        assert context.brief == "My custom attribute"
        assert context.examples == ["other"]

    def test_rejects_null_brief(self) -> None:
        self.store_attribute(my_custom_attr="value")
        data = {"dataset": "spans", "attributeType": "string"}
        self.save_context({**data, "brief": "My custom attribute"})

        response = self.do_request("my_custom_attr", {**data, "brief": None})

        assert response.status_code == 400, response.data
        assert "brief" in response.data
        context = TraceItemAttributeContext.objects.get(attribute_key="my_custom_attr")
        assert context.brief == "My custom attribute"

    def test_rejects_blank_brief(self) -> None:
        self.store_attribute(my_custom_attr="value")
        data = {"dataset": "spans", "attributeType": "string", "examples": ["value"]}
        self.save_context({**data, "brief": "My custom attribute"})

        response = self.do_request("my_custom_attr", {**data, "brief": ""})

        assert response.status_code == 400, response.data
        assert "brief" in response.data
        context = TraceItemAttributeContext.objects.get(attribute_key="my_custom_attr")
        assert context.brief == "My custom attribute"

    def test_clears_additional_context_when_blank(self) -> None:
        self.store_attribute(my_custom_attr="value")
        data = {"dataset": "spans", "attributeType": "string", "brief": "My custom attribute"}
        self.do_request("my_custom_attr", {**data, "additionalContext": "Longer notes."})

        response = self.do_request("my_custom_attr", {**data, "additionalContext": ""})

        assert response.status_code == 200, response.data
        assert response.data["additionalContext"] is None
        context = TraceItemAttributeContext.objects.get(attribute_key="my_custom_attr")
        assert context.additional_context is None

    def test_org_wide_context(self) -> None:
        self.store_attribute(my_custom_attr="value")

        response = self.do_request(
            "my_custom_attr",
            {
                "dataset": "spans",
                "attributeType": "string",
                "brief": "My custom attribute",
            },
            query={"project": -1, "statsPeriod": "7d"},
        )

        assert response.status_code == 201, response.data
        assert response.data["project"] is None
        context = TraceItemAttributeContext.objects.get(attribute_key="my_custom_attr")
        assert context.project_id is None

    def test_org_wide_context_all_projects_sentinel(self) -> None:
        self.store_attribute(my_custom_attr="value")

        # `$all` is the other all-projects sentinel and must also scope org-wide.
        response = self.do_request(
            "my_custom_attr",
            {
                "dataset": "spans",
                "attributeType": "string",
                "brief": "My custom attribute",
            },
            query={"project": "$all", "statsPeriod": "7d"},
        )

        assert response.status_code == 201, response.data
        assert response.data["project"] is None
        context = TraceItemAttributeContext.objects.get(attribute_key="my_custom_attr")
        assert context.project_id is None

    def test_rejects_sentry_convention_attribute(self) -> None:
        self.store_attribute(my_custom_attr="value")

        response = self.do_request(
            "span.op",
            {
                "dataset": "spans",
                "attributeType": "string",
                "brief": "My custom attribute",
            },
        )

        assert response.status_code == 400, response.data
        assert "reserved sentry attribute" in response.data["detail"]
        assert not TraceItemAttributeContext.objects.filter(attribute_key="span.op").exists()

    def test_rejects_sentry_convention_internal_name(self) -> None:
        self.store_attribute(my_custom_attr="value")

        # The internal name must be rejected the same as the public alias.
        response = self.do_request(
            "sentry.op",
            {
                "dataset": "spans",
                "attributeType": "string",
                "brief": "My custom attribute",
            },
        )

        assert response.status_code == 400, response.data
        assert "reserved sentry attribute" in response.data["detail"]

    def test_rejects_sentry_defined_column_without_convention(self) -> None:
        self.store_attribute(my_custom_attr="value")

        # `span.duration` is a Sentry-defined column absent from conventions, still reserved.
        response = self.do_request(
            "span.duration",
            {
                "dataset": "spans",
                "attributeType": "number",
                "brief": "My custom attribute",
            },
        )

        assert response.status_code == 400, response.data
        assert "reserved sentry attribute" in response.data["detail"]

    def test_rejects_custom_attribute_named_like_a_sentry_alias(self) -> None:
        response = self.do_request(
            "tags[organization.id,string]",
            {
                "dataset": "spans",
                "attributeType": "string",
                "brief": "My custom attribute",
            },
        )

        assert response.status_code == 400, response.data
        assert "reserved sentry attribute" in response.data["detail"]
        assert not TraceItemAttributeContext.objects.filter(
            attribute_key="organization.id"
        ).exists()

    def test_rejects_attribute_sentry_renames(self) -> None:
        self.store_log_attribute(**{"sentry.message.parameter.0": "value"})

        response = self.do_request(
            "message.parameter.0",
            {
                "dataset": "logs",
                "attributeType": "string",
                "brief": "My custom attribute",
            },
        )

        assert response.status_code == 400, response.data
        assert response.data["detail"] == (
            "`message.parameter.0` is a reserved sentry attribute in logs, therefore its context cannot be changed."
        )
        assert not TraceItemAttributeContext.objects.exists()

    def test_saves_no_context_when_any_dataset_reserves_the_attribute(self) -> None:
        self.store_log_attribute(is_starred_transaction="value")

        response = self.do_request(
            "is_starred_transaction",
            {
                "datasets": ["logs", "spans"],
                "attributeType": "string",
                "brief": "My custom attribute",
            },
        )

        assert response.status_code == 400, response.data
        assert response.data["detail"] == (
            "`is_starred_transaction` is a reserved sentry attribute in spans, therefore its context cannot be changed."
        )
        assert not TraceItemAttributeContext.objects.exists()

    def test_rejects_nonexistent_attribute(self) -> None:
        self.store_attribute(my_custom_attr="value")

        response = self.do_request(
            "does.not.exist",
            {
                "dataset": "spans",
                "attributeType": "string",
                "brief": "My custom attribute",
            },
        )

        assert response.status_code == 400, response.data
        assert "not found" in response.data["detail"]

    @mock.patch(
        "sentry.search.eap.utils.ATTRIBUTE_NAME_LIMIT",
        TRUNCATED_ATTRIBUTE_NAME_LIMIT,
    )
    def test_accepts_attribute_beyond_the_attribute_name_limit(self) -> None:
        tags = {f"my.tag.{i:03}": "hello" for i in range(TRUNCATED_ATTRIBUTE_NAME_LIMIT)}
        tags["zz_custom_attr"] = "value"
        self.store_attribute(**tags)

        response = self.do_request(
            "zz_custom_attr",
            {
                "dataset": "spans",
                "attributeType": "string",
                "brief": "My custom attribute",
            },
        )

        assert response.status_code == 201, response.data

    @mock.patch(
        "sentry.search.eap.utils.ATTRIBUTE_NAME_LIMIT",
        TRUNCATED_ATTRIBUTE_NAME_LIMIT,
    )
    @mock.patch(
        "sentry.search.eap.utils.snuba_rpc.attribute_names_rpc",
        wraps=snuba_rpc.attribute_names_rpc,
    )
    def test_accepts_an_attribute_whose_name_many_others_contain(
        self, mock_attribute_names_rpc: mock.MagicMock
    ) -> None:
        tags = {f"a_my_tag_{i:03}": "hello" for i in range(TRUNCATED_ATTRIBUTE_NAME_LIMIT * 2)}
        tags["my_tag"] = "value"
        self.store_attribute(**tags)

        response = self.do_request(
            "my_tag",
            {
                "dataset": "spans",
                "attributeType": "string",
                "brief": "My custom attribute",
            },
        )

        offsets = [
            call.args[0].page_token.offset for call in mock_attribute_names_rpc.call_args_list
        ]
        assert offsets == [
            offset * TRUNCATED_ATTRIBUTE_NAME_LIMIT for offset in range(len(offsets))
        ]
        assert len(offsets) > 1
        assert response.status_code == 201, response.data

    def test_ignores_time_range_filter(self) -> None:
        # The attribute was last seen well outside the narrow requested window.
        # Existence must be checked against all data, so a `statsPeriod` filter
        # that would exclude it is ignored and the request still succeeds.
        self.store_segment(
            self.project.id,
            uuid4().hex,
            uuid4().hex,
            organization_id=self.organization.id,
            timestamp=before_now(days=5).replace(microsecond=0),
            tags={"my_custom_attr": "value"},
        )

        response = self.do_request(
            "my_custom_attr",
            {
                "dataset": "spans",
                "attributeType": "string",
                "brief": "My custom attribute",
            },
            query={"project": self.project.id, "statsPeriod": "1h"},
        )

        assert response.status_code == 201, response.data

    def test_requires_feature_flag(self) -> None:
        self.store_attribute(my_custom_attr="value")

        response = self.do_request(
            "my_custom_attr",
            {
                "dataset": "spans",
                "attributeType": "string",
                "brief": "My custom attribute",
            },
            features={},
        )

        assert response.status_code == 404

    def test_invalid_payload(self) -> None:
        response = self.do_request(
            "my_custom_attr",
            {
                "attributeType": "string",
                "brief": "My custom attribute",
            },
        )

        assert response.status_code == 400, response.data
        assert "dataset" in response.data

    def test_accepts_attribute_name_containing_slashes(self) -> None:
        self.store_attribute(**{"checkout/payment/step": "value"})

        response = self.do_request(
            "checkout/payment/step",
            {
                "dataset": "spans",
                "attributeType": "string",
                "brief": "My custom attribute",
            },
        )

        assert response.status_code == 201, response.data
        assert response.data["attributeKey"] == "checkout/payment/step"

    def test_saves_context_for_several_datasets(self) -> None:
        self.store_attribute(my_custom_attr="value")
        self.store_log_attribute(my_custom_attr="value")

        response = self.do_request(
            "my_custom_attr",
            {
                "datasets": ["spans", "logs"],
                "attributeType": "string",
                "brief": "My custom attribute",
            },
        )

        assert response.status_code == 201, response.data
        assert [context["dataset"] for context in response.data["contexts"]] == [
            "spans",
            "logs",
        ]
        assert [context["brief"] for context in response.data["contexts"]] == [
            "My custom attribute",
            "My custom attribute",
        ]
        assert TraceItemAttributeContext.objects.filter(attribute_key="my_custom_attr").count() == 2

    def test_saves_context_for_spans_and_trace_metrics(self) -> None:
        self.store_attribute(my_custom_attr="value")
        self.store_eap_items(
            [
                self.create_trace_metric(
                    "my.metric", 1.0, "counter", attributes={"my_custom_attr": "value"}
                )
            ]
        )

        response = self.do_request(
            "my_custom_attr",
            {
                "datasets": ["spans", "tracemetrics"],
                "attributeType": "string",
                "brief": "My custom attribute",
            },
        )

        assert response.status_code == 201, response.data
        assert [context["dataset"] for context in response.data["contexts"]] == [
            "spans",
            "tracemetrics",
        ]

    def test_returns_200_when_every_dataset_already_has_context(self) -> None:
        self.store_attribute(my_custom_attr="value")
        self.store_log_attribute(my_custom_attr="value")
        data = {"datasets": ["spans", "logs"], "attributeType": "string"}
        self.do_request("my_custom_attr", {**data, "brief": "First"})

        response = self.do_request("my_custom_attr", {**data, "brief": "Second"})

        assert response.status_code == 200, response.data
        assert [context["brief"] for context in response.data["contexts"]] == [
            "Second",
            "Second",
        ]

    def test_returns_201_when_any_dataset_gets_new_context(self) -> None:
        self.store_attribute(my_custom_attr="value")
        self.store_log_attribute(my_custom_attr="value")
        self.do_request(
            "my_custom_attr",
            {"dataset": "spans", "attributeType": "string", "brief": "First"},
        )

        response = self.do_request(
            "my_custom_attr",
            {"datasets": ["spans", "logs"], "attributeType": "string", "brief": "Second"},
        )

        assert response.status_code == 201, response.data
        assert [context["brief"] for context in response.data["contexts"]] == [
            "Second",
            "Second",
        ]

    def test_updates_several_datasets_without_brief(self) -> None:
        self.store_attribute(my_custom_attr="value")
        self.store_log_attribute(my_custom_attr="value")
        self.do_request(
            "my_custom_attr",
            {"dataset": "spans", "attributeType": "string", "brief": "Spans brief"},
        )
        self.do_request(
            "my_custom_attr",
            {"dataset": "logs", "attributeType": "string", "brief": "Logs brief"},
        )

        response = self.do_request(
            "my_custom_attr",
            {"datasets": ["spans", "logs"], "attributeType": "string", "examples": ["value"]},
        )

        assert response.status_code == 200, response.data
        assert [context["brief"] for context in response.data["contexts"]] == [
            "Spans brief",
            "Logs brief",
        ]
        assert [context["examples"] for context in response.data["contexts"]] == [
            ["value"],
            ["value"],
        ]

    def test_saves_no_context_when_a_new_dataset_has_no_brief(self) -> None:
        self.store_attribute(my_custom_attr="value")
        self.store_log_attribute(my_custom_attr="value")
        # Datasets save in sorted order, so the existing logs row is updated
        # before the new spans row is rejected.
        self.do_request(
            "my_custom_attr",
            {"dataset": "logs", "attributeType": "string", "brief": "Logs brief"},
        )

        response = self.do_request(
            "my_custom_attr",
            {"datasets": ["spans", "logs"], "attributeType": "string", "examples": ["value"]},
        )

        assert response.status_code == 400, response.data
        assert response.data["brief"] == ["A brief is required to create context for spans."]
        # The logs update in the same request is rolled back too.
        context = TraceItemAttributeContext.objects.get(attribute_key="my_custom_attr")
        assert context.item_type == TraceItemTypes.get_id_for_type_name("logs")
        assert context.brief == "Logs brief"
        assert context.examples == []

    def test_saves_no_context_when_any_dataset_is_rejected(self) -> None:
        self.store_attribute(my_custom_attr="value")

        response = self.do_request(
            "my_custom_attr",
            {
                "datasets": ["spans", "logs"],
                "attributeType": "string",
                "brief": "My custom attribute",
            },
        )

        assert response.status_code == 400, response.data
        assert response.data["detail"] == "Attribute `my_custom_attr` was not found in logs."
        assert not TraceItemAttributeContext.objects.filter(attribute_key="my_custom_attr").exists()

    def test_saves_repeated_datasets_once(self) -> None:
        self.store_attribute(my_custom_attr="value")

        response = self.do_request(
            "my_custom_attr",
            {
                "datasets": ["spans", "spans"],
                "attributeType": "string",
                "brief": "My custom attribute",
            },
        )

        assert response.status_code == 201, response.data
        assert len(response.data["contexts"]) == 1

    def test_rejects_both_dataset_and_datasets(self) -> None:
        response = self.do_request(
            "my_custom_attr",
            {
                "dataset": "spans",
                "datasets": ["spans"],
                "attributeType": "string",
                "brief": "My custom attribute",
            },
        )

        assert response.status_code == 400, response.data
        assert "dataset" in response.data

    def test_rejects_empty_datasets(self) -> None:
        response = self.do_request(
            "my_custom_attr",
            {"datasets": [], "attributeType": "string", "brief": "My custom attribute"},
        )

        assert response.status_code == 400, response.data
        assert "datasets" in response.data

    def test_rejects_array_attribute_type(self) -> None:
        response = self.do_request(
            "my_custom_attr",
            {
                "dataset": "spans",
                "attributeType": "array",
                "brief": "My custom attribute",
            },
        )

        assert response.status_code == 400, response.data
        assert "attributeType" in response.data
        assert not TraceItemAttributeContext.objects.filter(attribute_key="my_custom_attr").exists()

    def test_member_role_can_write_context(self) -> None:
        # Authoring attribute context is scoped to `event:write`, which the
        # base member role has, rather than `org:write` (Manager/Owner only).
        self.store_attribute(my_custom_attr="value")

        member = self.create_user(is_superuser=False)
        self.create_member(
            user=member, organization=self.organization, role="member", teams=[self.team]
        )
        self.login_as(member)

        response = self.do_request(
            "my_custom_attr",
            {
                "dataset": "spans",
                "attributeType": "string",
                "brief": "My custom attribute",
            },
        )

        assert response.status_code == 201, response.data

    def test_deletes_context(self) -> None:
        self.store_attribute(my_custom_attr="value")
        self.save_context(
            {"dataset": "spans", "attributeType": "string", "brief": "My custom attribute"},
        )

        response = self.do_delete("my_custom_attr")

        assert response.status_code == 200, response.data
        assert not TraceItemAttributeContext.objects.filter(attribute_key="my_custom_attr").exists()

    def test_deletes_context_for_several_datasets(self) -> None:
        self.store_attribute(my_custom_attr="value")
        self.store_log_attribute(my_custom_attr="value")
        self.save_context(
            {
                "datasets": ["spans", "logs"],
                "attributeType": "string",
                "brief": "My custom attribute",
            },
        )

        response = self.do_delete("my_custom_attr", dataset=["spans", "logs"])

        assert response.status_code == 200, response.data
        assert response.data == {"deletedDatasets": ["logs", "spans"], "missingDatasets": []}
        assert not TraceItemAttributeContext.objects.filter(attribute_key="my_custom_attr").exists()

    def test_delete_lists_datasets_without_context(self) -> None:
        self.store_attribute(my_custom_attr="value")
        self.save_context(
            {"dataset": "spans", "attributeType": "string", "brief": "My custom attribute"},
        )

        response = self.do_delete("my_custom_attr", dataset=["spans", "logs"])

        assert response.status_code == 200, response.data
        assert response.data == {"deletedDatasets": ["spans"], "missingDatasets": ["logs"]}
        assert not TraceItemAttributeContext.objects.filter(attribute_key="my_custom_attr").exists()

    def test_deletes_context_only_for_the_requested_dataset_and_type(self) -> None:
        self.store_attribute(my_custom_attr="value")
        self.store_log_attribute(my_custom_attr="value")
        self.save_context(
            {
                "datasets": ["spans", "logs"],
                "attributeType": "string",
                "brief": "My custom attribute",
            },
        )

        wrong_type_response = self.do_delete(
            "my_custom_attr", dataset=["spans", "logs"], attributeType="number"
        )
        response = self.do_delete("my_custom_attr", dataset="spans")

        assert wrong_type_response.status_code == 404, wrong_type_response.data
        assert response.status_code == 200, response.data
        context = TraceItemAttributeContext.objects.get(attribute_key="my_custom_attr")
        assert context.item_type == TraceItemTypes.get_id_for_type_name("logs")

    def test_delete_keeps_org_wide_context_when_scoped_to_a_project(self) -> None:
        self.store_attribute(my_custom_attr="value")
        data = {"dataset": "spans", "attributeType": "string"}
        self.save_context(
            {**data, "brief": "Org-wide brief"},
            query={"project": -1, "statsPeriod": "7d"},
        )
        self.save_context({**data, "brief": "Project brief"})

        response = self.do_delete("my_custom_attr")

        assert response.status_code == 200, response.data
        context = TraceItemAttributeContext.objects.get(attribute_key="my_custom_attr")
        assert context.project_id is None
        assert context.brief == "Org-wide brief"

    def test_delete_keeps_project_context_when_org_wide(self) -> None:
        self.store_attribute(my_custom_attr="value")
        data = {"dataset": "spans", "attributeType": "string"}
        self.save_context(
            {**data, "brief": "Org-wide brief"},
            query={"project": -1, "statsPeriod": "7d"},
        )
        self.save_context({**data, "brief": "Project brief"})

        response = self.do_delete("my_custom_attr", project=-1)

        assert response.status_code == 200, response.data
        context = TraceItemAttributeContext.objects.get(attribute_key="my_custom_attr")
        assert context.project_id == self.project.id

    def test_deletes_context_when_attribute_is_no_longer_stored(self) -> None:
        with mock.patch(
            "sentry.api.endpoints.organization_trace_item_attribute_context"
            ".attribute_exists_in_storage",
            return_value=True,
        ):
            self.save_context(
                {"dataset": "spans", "attributeType": "string", "brief": "My custom attribute"},
            )

        response = self.do_delete("my_custom_attr")

        assert response.status_code == 200, response.data
        assert not TraceItemAttributeContext.objects.filter(attribute_key="my_custom_attr").exists()

    def test_delete_canonicalizes_typed_tag_syntax(self) -> None:
        self.store_attribute(my_custom_attr="value")
        self.save_context(
            {"dataset": "spans", "attributeType": "string", "brief": "My custom attribute"},
        )

        response = self.do_delete("tags[my_custom_attr,string]")

        assert response.status_code == 200, response.data
        assert not TraceItemAttributeContext.objects.filter(attribute_key="my_custom_attr").exists()

    def test_delete_rejects_array_attribute_type(self) -> None:
        response = self.do_delete("my_custom_attr", attributeType="array")

        assert response.status_code == 400, response.data
        assert "attributeType" in response.data

    def test_delete_rejects_sentry_convention_attribute(self) -> None:
        response = self.do_delete("span.op")

        assert response.status_code == 400, response.data
        assert (
            response.data["detail"]
            == "`span.op` is a reserved sentry attribute in spans, therefore its context cannot be changed."
        )

    def test_delete_rejects_sentry_defined_column_without_convention(self) -> None:
        response = self.do_delete("span.duration", attributeType="number")

        assert response.status_code == 400, response.data
        assert "reserved sentry attribute" in response.data["detail"]

    def test_delete_rejects_custom_attribute_named_like_a_sentry_alias(self) -> None:
        response = self.do_delete("tags[organization.id,string]")

        assert response.status_code == 400, response.data
        assert "reserved sentry attribute" in response.data["detail"]

    def test_delete_rejects_attribute_sentry_renames(self) -> None:
        response = self.do_delete("message.parameter.0", dataset="logs")

        assert response.status_code == 400, response.data
        assert response.data["detail"] == (
            "`message.parameter.0` is a reserved sentry attribute in logs, therefore its context cannot be changed."
        )

    def test_delete_keeps_context_when_any_dataset_reserves_the_attribute(self) -> None:
        self.store_log_attribute(is_starred_transaction="value")
        response = self.do_request(
            "is_starred_transaction",
            {"dataset": "logs", "attributeType": "string", "brief": "My custom attribute"},
        )
        assert response.status_code == 201, response.data

        response = self.do_delete("is_starred_transaction", dataset=["logs", "spans"])

        assert response.status_code == 400, response.data
        assert response.data["detail"] == (
            "`is_starred_transaction` is a reserved sentry attribute in spans, therefore its context cannot be changed."
        )
        assert TraceItemAttributeContext.objects.filter(
            attribute_key="is_starred_transaction"
        ).exists()

    def test_delete_returns_404_when_there_is_no_context(self) -> None:
        response = self.do_delete("my_custom_attr")

        assert response.status_code == 404, response.data
        assert response.data["detail"] == (
            "No context found for `my_custom_attr` in `spans` with attributeType `string` "
            f"for project `{self.project.slug}`."
        )

    def test_delete_404_names_every_dataset_and_org_wide_scope(self) -> None:
        response = self.do_delete(
            "my_custom_attr", dataset=["spans", "logs"], attributeType="number", project=-1
        )

        assert response.status_code == 404, response.data
        assert response.data["detail"] == (
            "No context found for `my_custom_attr` in `logs`, `spans` with attributeType "
            "`number` for all projects."
        )

    def test_delete_returns_404_when_context_is_in_another_scope(self) -> None:
        self.store_attribute(my_custom_attr="value")
        self.save_context(
            {"dataset": "spans", "attributeType": "string", "brief": "My custom attribute"},
            query={"project": -1, "statsPeriod": "7d"},
        )

        response = self.do_delete("my_custom_attr")

        assert response.status_code == 404, response.data
        assert TraceItemAttributeContext.objects.filter(attribute_key="my_custom_attr").exists()

    def test_delete_requires_dataset(self) -> None:
        response = self.do_delete("my_custom_attr", dataset=[])

        assert response.status_code == 400, response.data
        assert "dataset" in response.data

    def test_delete_rejects_several_projects(self) -> None:
        other_project = self.create_project(organization=self.organization)

        response = self.do_delete("my_custom_attr", project=[self.project.id, other_project.id])

        assert response.status_code == 400, response.data
        assert "single `project`" in response.data["detail"]

    def test_delete_requires_feature_flag(self) -> None:
        response = self.do_delete("my_custom_attr", features={})

        assert response.status_code == 404

    def test_member_without_event_admin_can_delete_context(self) -> None:
        self.store_attribute(my_custom_attr="value")
        self.save_context(
            {"dataset": "spans", "attributeType": "string", "brief": "My custom attribute"},
        )
        self.organization.update_option("sentry:events_member_admin", False)
        member = self.create_user(is_superuser=False)
        self.create_member(
            user=member, organization=self.organization, role="member", teams=[self.team]
        )
        self.login_as(member)

        response = self.do_delete("my_custom_attr")

        assert response.status_code == 200, response.data
        assert not TraceItemAttributeContext.objects.filter(attribute_key="my_custom_attr").exists()

    def test_delete_requires_event_write(self) -> None:
        self.store_attribute(my_custom_attr="value")
        self.save_context(
            {"dataset": "spans", "attributeType": "string", "brief": "My custom attribute"},
        )
        with assume_test_silo_mode(SiloMode.CONTROL):
            token = self.create_user_auth_token(
                user=self.user, scope_list=["org:read", "event:read"]
            )
            self.client.logout()

        response = self.do_delete(
            "my_custom_attr", extra={"HTTP_AUTHORIZATION": f"Bearer {token.plaintext_token}"}
        )

        assert response.status_code == 403, response.data
        assert TraceItemAttributeContext.objects.filter(attribute_key="my_custom_attr").exists()

    def test_delete_rejects_inaccessible_project(self) -> None:
        self.organization.flags.allow_joinleave = False
        self.organization.save()
        self.store_attribute(my_custom_attr="value")
        self.save_context(
            {"dataset": "spans", "attributeType": "string", "brief": "My custom attribute"},
        )
        member = self.create_user(is_superuser=False)
        self.create_member(user=member, organization=self.organization, role="member", teams=[])
        self.login_as(member)

        response = self.do_delete("my_custom_attr")

        assert response.status_code == 403, response.data
        assert TraceItemAttributeContext.objects.filter(attribute_key="my_custom_attr").exists()
