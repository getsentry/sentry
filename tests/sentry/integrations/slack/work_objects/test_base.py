import pytest

from sentry.integrations.slack.work_objects.base import (
    SlackWorkObjectLink,
    match_work_object_link,
    parse_external_ref,
    resolve_organization,
    slack_users,
)
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.features import with_feature
from sentry.testutils.silo import cell_silo_test


@pytest.mark.parametrize(
    "url",
    [
        "https://sentry.io/organizations/acme/seer/investigations/123/",
        "https://sentry.io/organizations/acme/seer/investigations/123",
        "https://sentry.io/organizations/acme/seer/investigations/123/?tab=report",
        "https://acme.sentry.io/seer/investigations/123/",
        "https://acme.sentry.io/seer/investigations/123/#details",
    ],
)
def test_matches_org_links(url: str) -> None:
    assert match_work_object_link(url=url) == {
        "link_type": SlackWorkObjectLink.INVESTIGATION,
        "organization_slug": "acme",
        "object_id": "123",
    }


@pytest.mark.parametrize(
    "url",
    [
        "https://sentry.io/organizations/acme/seer/investigations/",
        "https://sentry.io/organizations/acme/seer/investigations/123/report/",
        "https://acme.sentry.io/seer/investigations/abc/",
        "https://acme.sentry.io/issues/123/",
    ],
)
def test_ignores_other_links(url: str) -> None:
    assert match_work_object_link(url=url) is None


def test_create_external_ref() -> None:
    assert create_external_ref(
        organization_id=1, link_type=SlackWorkObjectLink.INVESTIGATION, object_id="123"
    ).to_dict() == {"id": "1:123", "type": "investigation"}


def test_parse_external_ref_round_trips() -> None:
    ref = create_external_ref(
        organization_id=1, link_type=SlackWorkObjectLink.INVESTIGATION, object_id="123"
    )
    assert parse_external_ref(ref) == {
        "link_type": SlackWorkObjectLink.INVESTIGATION,
        "organization_id": 1,
        "object_id": "123",
    }


@pytest.mark.parametrize(
    "external_ref",
    [
        None,
        "1:123",
        {"id": "1:123"},
        {"id": "1:123", "type": "document"},
        {"id": "123", "type": "investigation"},
        {"id": "acme:123", "type": "investigation"},
        {"id": "1:", "type": "investigation"},
    ],
)
def test_parse_external_ref_rejects_foreign_refs(external_ref: object) -> None:
    assert parse_external_ref(external_ref) is None


@cell_silo_test
class ResolveOrganizationTest(TestCase):
    def setUp(self) -> None:
        self.integration = self.create_slack_integration(self.organization)

    @with_feature("organizations:investigations-first-class-slack")
    def test_resolves(self) -> None:
        assert (
            resolve_organization(
                integration=self.integration, organization_slug=self.organization.slug
            )
            == self.organization
        )

    @with_feature("organizations:investigations-first-class-slack")
    def test_resolves_by_id(self) -> None:
        assert (
            resolve_organization(integration=self.integration, organization_id=self.organization.id)
            == self.organization
        )

    def test_requires_flag(self) -> None:
        assert (
            resolve_organization(
                integration=self.integration, organization_slug=self.organization.slug
            )
            is None
        )

    @with_feature("organizations:investigations-first-class-slack")
    def test_unknown_org(self) -> None:
        assert resolve_organization(integration=self.integration, organization_slug="nope") is None

    @with_feature("organizations:investigations-first-class-slack")
    def test_rejects_org_not_on_this_integration(self) -> None:
        other_org = self.create_organization(owner=self.user)
        assert (
            resolve_organization(integration=self.integration, organization_slug=other_org.slug)
            is None
        )


@cell_silo_test
class SlackUsersTest(TestCase):
    def test_slack_users(self) -> None:
        integration = self.create_slack_integration(self.organization, user=self.user)
        named = self.create_user(name="Helly R.")
        nameless = self.create_user(name="", email="nameless@example.com")

        not_shown = self.create_user(name="Dylan G.")

        users = slack_users(
            integration=integration, user_ids=[self.user.id, named.id, nameless.id, not_shown.id]
        )

        # Unlinked users show by name, never by email; a nameless one counts toward "more".
        assert [user.to_dict() for user in users] == [
            {"type": "slack#/types/user", "user": {"user_id": "UXXXXXXX1"}},
            {"type": "slack#/types/user", "user": {"text": "Helly R."}},
            {"type": "slack#/types/user", "user": {"text": "+2 more"}},
        ]
