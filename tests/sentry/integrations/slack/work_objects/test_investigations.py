from datetime import timedelta
from typing import Any

from django.utils import timezone

from sentry.integrations.slack.work_objects.investigations import (
    build_investigation_entity,
    get_status,
)
from sentry.investigations.models.orchestration import InvestigationOrchestrationStatus
from sentry.notebooks.models.action_request import NotebookActionRequestState
from sentry.notebooks.models.notebook import NotebookStatus
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.features import with_feature
from sentry.testutils.silo import cell_silo_test
from sentry.users.models.user import User


@cell_silo_test
@with_feature("organizations:investigations")
class BuildInvestigationEntityTest(TestCase):
    def setUp(self) -> None:
        self.organization.flags.allow_joinleave = True
        self.organization.save()
        self.integration = self.create_slack_integration(self.organization, user=self.user)
        self.investigation = self.create_notebook(
            organization=self.organization,
            title="Checkout latency spike",
            summary="A deploy slowed checkout.",
            summary_description="Long, evidence-backed detail.",
        )

    def build(self, app_unfurl_url: str | None = None) -> dict[str, Any] | None:
        return build_investigation_entity(
            organization=self.organization,
            object_id=str(self.investigation.id),
            integration=self.integration,
            app_unfurl_url=app_unfurl_url or self.investigation.get_absolute_url(),
        )

    def payload(self) -> dict[str, Any]:
        entity = self.build()
        assert entity is not None
        return entity["entity_payload"]

    def view(self, user: User, minutes_ago: int) -> None:
        self.create_notebook_seen(
            self.investigation, user, last_seen=timezone.now() - timedelta(minutes=minutes_ago)
        )

    def test_status_precedence(self) -> None:
        assert get_status(investigation=self.investigation) == "Draft"

        run = self.create_investigation_orchestration_run(investigation=self.investigation)
        self.investigation.refresh_from_db()
        assert get_status(investigation=self.investigation) == "Investigating"

        for status, expected in [
            (InvestigationOrchestrationStatus.PROCESSING, "Investigating"),
            (InvestigationOrchestrationStatus.AWAITING_INPUT, "Needs input"),
            (InvestigationOrchestrationStatus.COMPLETED, "Complete"),
            (InvestigationOrchestrationStatus.FAILED, "Failed"),
            (InvestigationOrchestrationStatus.CANCELLED, "Cancelled"),
        ]:
            run.update(status=status)
            self.investigation.refresh_from_db()
            assert get_status(investigation=self.investigation) == expected

        self.investigation.update(status=NotebookStatus.ARCHIVED)
        assert get_status(investigation=self.investigation) == "Archived"

    def test_entity(self) -> None:
        run = self.create_investigation_orchestration_run(
            investigation=self.investigation, status=InvestigationOrchestrationStatus.COMPLETED
        )
        self.create_notebook_action_request(
            self.investigation, primary=True, title="Filter out synthetic tests"
        )
        self.view(self.user, minutes_ago=1)
        shared_url = f"{self.investigation.get_absolute_url()}?tab=report"

        assert self.build(shared_url) == {
            "app_unfurl_url": shared_url,
            "url": self.investigation.get_absolute_url(),
            "external_ref": {
                "id": f"{self.organization.id}:{self.investigation.id}",
                "type": "investigation",
            },
            "entity_type": "slack#/entities/incident",
            "entity_payload": {
                "attributes": {
                    "title": {"text": "Checkout latency spike"},
                    "display_type": "Investigation",
                    "product_name": "Sentry",
                    "metadata_last_modified": int(
                        max(run.date_updated, self.investigation.date_updated).timestamp()
                    ),
                },
                "fields": {"status": {"value": "Complete"}},
                "custom_fields": [
                    {
                        "key": "summary",
                        "label": "",
                        "type": "string",
                        "long": True,
                        "value": "A deploy slowed checkout.",
                    },
                    {
                        "key": "next_step",
                        "label": "Next step",
                        "type": "string",
                        "long": True,
                        "value": "Filter out synthetic tests",
                    },
                    {
                        "key": "participants",
                        "label": "Participants",
                        "type": "array",
                        "item_type": "slack#/types/user",
                        "value": [{"type": "slack#/types/user", "user": {"user_id": "UXXXXXXX1"}}],
                    },
                ],
                "display_order": ["summary", "next_step", "status", "participants"],
                "actions": {
                    "primary_actions": [
                        {
                            "text": "Open in Sentry",
                            "action_id": "work_object_open_in_sentry",
                            "url": self.investigation.get_absolute_url(),
                        }
                    ]
                },
            },
        }

    def member(self, name: str) -> User:
        user = self.create_user(name=name)
        self.create_member(organization=self.organization, user=user)
        return user

    def test_participants_are_the_latest_member_viewers(self) -> None:
        self.view(self.member("Irving B."), minutes_ago=5)
        self.view(self.member("Helly R."), minutes_ago=1)
        self.view(self.create_user(name="Former employee"), minutes_ago=1)
        self.view(self.member("Dylan G."), minutes_ago=2)
        self.view(self.member("Mark S."), minutes_ago=3)

        participants = self.payload()["custom_fields"][-1]["value"]

        assert [participant["user"] for participant in participants] == [
            {"text": "Helly R."},
            {"text": "Dylan G."},
            {"text": "Mark S."},
            {"text": "+1 more"},
        ]

    def test_ignores_stale_next_step(self) -> None:
        self.create_investigation_orchestration_run(investigation=self.investigation)
        self.create_notebook_action_request(
            self.investigation, primary=True, state=NotebookActionRequestState.SUPERSEDED
        )

        assert "next_step" not in self.payload()["display_order"]

    def test_status_only(self) -> None:
        self.investigation.update(summary=None)
        payload = self.payload()

        assert payload["fields"] == {"status": {"value": "Draft"}}
        assert payload["custom_fields"] == []
        assert payload["display_order"] == ["status"]

    def test_last_modified_follows_the_run(self) -> None:
        run = self.create_investigation_orchestration_run(investigation=self.investigation)
        later = self.investigation.date_updated + timedelta(minutes=5)
        run.update(date_updated=later)

        assert self.payload()["attributes"]["metadata_last_modified"] == int(later.timestamp())

    def test_requires_open_membership(self) -> None:
        self.organization.flags.allow_joinleave = False
        self.organization.save()

        assert self.build() is None

    def test_rejects_investigation_from_another_org(self) -> None:
        other = self.create_notebook(
            organization=self.create_organization(owner=self.user), title="Other"
        )

        assert (
            build_investigation_entity(
                organization=self.organization,
                object_id=str(other.id),
                integration=self.integration,
                app_unfurl_url=other.get_absolute_url(),
            )
            is None
        )


@cell_silo_test
class BuildInvestigationEntityAccessTest(TestCase):
    def test_requires_investigations(self) -> None:
        self.organization.flags.allow_joinleave = True
        self.organization.save()
        investigation = self.create_notebook(organization=self.organization, title="Spike")

        assert (
            build_investigation_entity(
                organization=self.organization,
                object_id=str(investigation.id),
                integration=self.create_slack_integration(self.organization),
                app_unfurl_url=investigation.get_absolute_url(),
            )
            is None
        )
