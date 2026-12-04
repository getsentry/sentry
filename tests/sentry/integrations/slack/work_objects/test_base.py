from typing import Any

from sentry.integrations.slack.work_objects.base import (
    SlackWorkObjectLinkType,
    create_external_ref,
    get_work_object_from_external_ref,
    get_work_object_from_url,
    slack_users,
)
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.features import with_feature
from sentry.testutils.silo import cell_silo_test

WORK_OBJECTS_FEATURE = "organizations:slack-work-objects"


def test_create_external_ref() -> None:
    assert create_external_ref(
        organization_id=1, link_type=SlackWorkObjectLinkType.INVESTIGATION, object_id="123"
    ).to_dict() == {"id": "1:123", "type": "investigation"}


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

    @with_feature("organizations:investigations-first-class-slack")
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

    @with_feature("organizations:investigations-first-class-slack")
    def test_rejects_org_not_on_this_integration(self) -> None:
        assert (
            get_work_object_from_external_ref(
                external_ref=self.ref(self.other_org.id, self.other_notebook.id),
                integration=self.integration,
            )
            is None
        )

    @with_feature("organizations:investigations-first-class-slack")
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
