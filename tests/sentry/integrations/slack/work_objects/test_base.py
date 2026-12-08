from typing import Any

from sentry.integrations.slack.work_objects.base import (
    WORK_OBJECTS_FEATURE,
    SlackWorkObjectLinkType,
    create_external_ref,
    get_work_object_from_external_ref,
    get_work_object_from_url,
    markdown_field,
    slack_users,
)
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.features import with_feature
from sentry.testutils.silo import assume_test_silo_mode_of, cell_silo_test
from sentry.users.models.identity import IdentityProvider


def test_create_external_ref() -> None:
    assert create_external_ref(
        organization_id=1, link_type=SlackWorkObjectLinkType.INVESTIGATION, object_id="123"
    ).to_dict() == {"id": "1:123", "type": "investigation"}


def test_markdown_field_escapes_mentions_outside_code() -> None:
    field = markdown_field(
        "**Ping** <!here> and <@U123>, see <https://example.com|docs>\n"
        "> a < b in `x <!here>`\n"
        "```\nif a < b: <!channel>\n```"
    )
    assert field.to_dict() == {
        "value": "**Ping** &lt;!here> and &lt;@U123>, see &lt;https://example.com|docs>\n"
        "> a &lt; b in `x <!here>`\n"
        "```\nif a < b: <!channel>\n```",
        "format": "markdown",
    }


@cell_silo_test
@with_feature(WORK_OBJECTS_FEATURE)
class GetWorkObjectFromUrlTest(TestCase):
    def setUp(self) -> None:
        self.integration = self.create_slack_integration(self.organization)
        self.notebook = self.create_notebook(organization=self.organization, title="Spike")
        self.other_org = self.create_organization(owner=self.user)
        self.other_notebook = self.create_notebook(organization=self.other_org, title="Other")

    def expected(self) -> dict[str, Any]:
        return {
            "link_type": SlackWorkObjectLinkType.INVESTIGATION,
            "organization": self.organization,
            "object_id": str(self.notebook.id),
        }

    def test_matches_org_links(self) -> None:
        slug, notebook_id = self.organization.slug, self.notebook.id
        for url in [
            f"https://sentry.io/organizations/{slug}/seer/investigations/{notebook_id}/",
            f"https://sentry.io/organizations/{slug}/seer/investigations/{notebook_id}",
            f"https://sentry.io/organizations/{slug}/seer/investigations/{notebook_id}/?tab=report",
            f"https://{slug}.sentry.io/seer/investigations/{notebook_id}/",
            f"https://{slug}.sentry.io/seer/investigations/{notebook_id}/#details",
        ]:
            assert (
                get_work_object_from_url(url=url, integration=self.integration) == self.expected()
            )

    def test_ignores_other_links(self) -> None:
        slug, notebook_id = self.organization.slug, self.notebook.id
        for url in [
            f"https://sentry.io/organizations/{slug}/seer/investigations/",
            f"https://sentry.io/organizations/{slug}/seer/investigations/{notebook_id}/report/",
            f"https://{slug}.sentry.io/seer/investigations/abc/",
            f"https://{slug}.sentry.io/issues/{notebook_id}/",
        ]:
            assert get_work_object_from_url(url=url, integration=self.integration) is None

    def test_requires_flag(self) -> None:
        url = f"https://{self.organization.slug}.sentry.io/seer/investigations/{self.notebook.id}/"

        with self.feature({WORK_OBJECTS_FEATURE: False}):
            assert get_work_object_from_url(url=url, integration=self.integration) is None

    def test_unknown_org(self) -> None:
        url = f"https://nope.sentry.io/seer/investigations/{self.notebook.id}/"

        assert get_work_object_from_url(url=url, integration=self.integration) is None

    def test_rejects_org_not_on_this_integration(self) -> None:
        url = (
            f"https://{self.other_org.slug}.sentry.io/seer/investigations/{self.other_notebook.id}/"
        )

        assert get_work_object_from_url(url=url, integration=self.integration) is None

    def test_rejects_object_from_another_org(self) -> None:
        url = f"https://{self.organization.slug}.sentry.io/seer/investigations/{self.other_notebook.id}/"

        assert get_work_object_from_url(url=url, integration=self.integration) is None


@cell_silo_test
@with_feature(WORK_OBJECTS_FEATURE)
class GetWorkObjectFromExternalRefTest(TestCase):
    def setUp(self) -> None:
        self.integration = self.create_slack_integration(self.organization)
        self.notebook = self.create_notebook(organization=self.organization, title="Spike")
        self.other_org = self.create_organization(owner=self.user)
        self.other_notebook = self.create_notebook(organization=self.other_org, title="Other")

    def ref(self, organization_id: int, object_id: int) -> dict[str, Any]:
        # Slack sends back the external_ref JSON we gave it.
        return create_external_ref(
            organization_id=organization_id,
            link_type=SlackWorkObjectLinkType.INVESTIGATION,
            object_id=str(object_id),
        ).to_dict()

    def test_round_trips(self) -> None:
        assert get_work_object_from_external_ref(
            external_ref=self.ref(self.organization.id, self.notebook.id),
            integration=self.integration,
        ) == {
            "link_type": SlackWorkObjectLinkType.INVESTIGATION,
            "organization": self.organization,
            "object_id": str(self.notebook.id),
        }

    def test_rejects_foreign_refs(self) -> None:
        org_id, notebook_id = self.organization.id, self.notebook.id
        for external_ref in [
            None,
            f"{org_id}:{notebook_id}",
            {"id": f"{org_id}:{notebook_id}"},
            {"id": f"{org_id}:{notebook_id}", "type": "document"},
            {"id": str(notebook_id), "type": "investigation"},
            {"id": f"acme:{notebook_id}", "type": "investigation"},
            {"id": f"{org_id}:", "type": "investigation"},
        ]:
            assert (
                get_work_object_from_external_ref(
                    external_ref=external_ref, integration=self.integration
                )
                is None
            )

    def test_requires_flag(self) -> None:
        with self.feature({WORK_OBJECTS_FEATURE: False}):
            assert (
                get_work_object_from_external_ref(
                    external_ref=self.ref(self.organization.id, self.notebook.id),
                    integration=self.integration,
                )
                is None
            )

    def test_rejects_org_not_on_this_integration(self) -> None:
        assert (
            get_work_object_from_external_ref(
                external_ref=self.ref(self.other_org.id, self.other_notebook.id),
                integration=self.integration,
            )
            is None
        )

    def test_rejects_object_from_another_org(self) -> None:
        # A forged ref pairing our org with another org's investigation.
        assert (
            get_work_object_from_external_ref(
                external_ref=self.ref(self.organization.id, self.other_notebook.id),
                integration=self.integration,
            )
            is None
        )


@cell_silo_test
class SlackUsersTest(TestCase):
    def test_slack_users(self) -> None:
        integration = self.create_slack_integration(self.organization, user=self.user)
        # Linked to Slack, but not in the org, so it can't be tagged.
        outsider = self.create_user(email="outsider@example.com")
        with assume_test_silo_mode_of(IdentityProvider):
            idp = IdentityProvider.objects.get(type="slack", external_id=integration.external_id)
        self.create_identity(outsider, idp, "UOUTSIDER")

        users = slack_users(
            integration=integration,
            organization_id=self.organization.id,
            people=[
                {"name": "Seer's name for them", "email": self.user.email.upper()},
                {"name": "Outsider", "email": outsider.email},
                {"name": "Helly R."},
                {"name": "Dylan G."},
            ],
            limit=3,
        )

        # Unlinked people show by name, never by email.
        assert [user.to_dict() for user in users] == [
            {"type": "slack#/types/user", "user": {"user_id": "UXXXXXXX1"}},
            {"type": "slack#/types/user", "user": {"text": "Outsider"}},
            {"type": "slack#/types/user", "user": {"text": "Helly R."}},
            {"type": "slack#/types/user", "user": {"text": "+1 more"}},
        ]
