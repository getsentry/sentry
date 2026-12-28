from django.test import RequestFactory
from rest_framework.request import Request

from sentry.api.endpoints.organization_trace_item_attributes import (
    SUPPORTED_DATASETS,
    OrganizationTraceItemAttributesEndpoint,
    build_sentry_attribute_context,
    build_sentry_convention_context,
    get_column_definitions,
)
from sentry.search.eap.sessions.definitions import SESSIONS_DEFINITIONS
from sentry.search.eap.types import SupportedTraceItemType
from sentry.testutils.cases import APITestCase
from sentry.testutils.helpers.features import with_feature


def test_build_sentry_attribute_context_brief() -> None:
    # `span.description` is a Sentry-defined attribute (not a convention); its
    # context comes from the definition and is marked isConvention=False.
    context = build_sentry_attribute_context(
        "span.description", "string", SupportedTraceItemType.SPANS
    )
    assert context is not None
    assert context["isConvention"] is False
    assert context["brief"] == "Description of the span's operation."
    assert context["isDeprecated"] is False
    assert "examples" not in context


def test_build_sentry_attribute_context_examples() -> None:
    # Enumerated values carried on the definition surface as `examples`.
    context = build_sentry_attribute_context("severity", "string", SupportedTraceItemType.LOGS)
    assert context is not None
    assert context["examples"] == ["error", "warn", "info"]


def test_build_sentry_attribute_context_project_id_string_type() -> None:
    # `project.id`'s EAP column is string-typed; its context must still resolve
    # when requested with attributeType=string. Guards against type drift between
    # the context and the definition's search_type (they share one source now).
    context = build_sentry_attribute_context("project.id", "string", SupportedTraceItemType.SPANS)
    assert context is not None
    assert context["brief"] == "The id of the project."


def test_build_sentry_attribute_context_type_mismatch_returns_none() -> None:
    # A request whose type doesn't match the definition (e.g. a string tag that
    # merely shares the `span.duration` alias) must not be labeled with the
    # definition's context.
    assert (
        build_sentry_attribute_context("span.duration", "string", SupportedTraceItemType.SPANS)
        is None
    )


def test_build_sentry_attribute_context_unknown_returns_none() -> None:
    assert (
        build_sentry_attribute_context(
            "definitely.not.an.attribute", "string", SupportedTraceItemType.SPANS
        )
        is None
    )


def test_build_sentry_convention_context_uses_stored_replacement_under_deprecated_name() -> None:
    context = build_sentry_convention_context("release", "sentry.release", "string")

    assert context is not None
    assert context["isDeprecated"] is False
    assert "replacementAttribute" not in context


def test_build_sentry_convention_context_keeps_deprecation_when_deprecated_name_is_stored() -> None:
    context = build_sentry_convention_context("release", "release", "string")

    assert context is not None
    assert context["isDeprecated"] is True
    assert context["replacementAttribute"] == "sentry.release"


class SessionsDatasetGateTest(APITestCase):
    """The sessions dataset of the attributes endpoints needs organizations:sessions-v2."""

    def setUp(self) -> None:
        super().setUp()
        self.login_as(user=self.user)
        self.request_factory = RequestFactory()

    def has_feature(self, query: str) -> bool:
        request = self.request_factory.get(f"/?{query}")
        request.user = self.user
        return OrganizationTraceItemAttributesEndpoint().has_feature(
            self.organization, Request(request)
        )

    @with_feature("organizations:visibility-explore-view")
    def test_sessions_needs_sessions_v2(self) -> None:
        assert self.has_feature("dataset=spans")
        assert not self.has_feature("dataset=sessions")
        assert not self.has_feature("itemType=sessions")
        with self.feature("organizations:sessions-v2"):
            assert self.has_feature("dataset=sessions")
            assert self.has_feature("itemType=sessions")

    def test_sessions_has_definitions(self) -> None:
        assert get_column_definitions(SupportedTraceItemType.SESSIONS) is SESSIONS_DEFINITIONS
        assert SupportedTraceItemType.SESSIONS.value in SUPPORTED_DATASETS
