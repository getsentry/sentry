from datetime import datetime, timedelta
from typing import Any

from django.db import connections, router
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from sentry.api.serializers import serialize
from sentry.api.serializers.models.groupactionlogentry import get_serialized_activity_items
from sentry.auth.access import Access, ServiceAccountAccess, from_user
from sentry.investigations.models import (
    InvestigationOrchestrationPhase,
    InvestigationOrchestrationStatus,
)
from sentry.issues.action_log.types import GroupActionType, GroupActorType
from sentry.issues.models.groupactionlogentry import GroupActionLogEntry
from sentry.models.commit import Commit
from sentry.models.group import GroupStatus
from sentry.models.pullrequest import PullRequest
from sentry.notebooks.models import Notebook, NotebookActionRequestState, WorkflowEvidenceScope
from sentry.service_accounts.principal import ServiceAccountPrincipal
from sentry.silo.base import SiloMode
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.action_log import action_log_activity_enabled
from sentry.testutils.helpers.features import with_feature
from sentry.testutils.silo import assume_test_silo_mode
from sentry.types.activity import ActivityType
from sentry.utils.action_log.activity_translator import activity_to_action


class GroupActionLogEntrySerializerTestCase(TestCase):
    def test_trigger_autofix_entry_type(self) -> None:
        user = self.create_user()
        group = self.create_group()
        entry = self.create_group_action_log_entry(
            group=group,
            type=GroupActionType.TRIGGER_AUTOFIX,
            actor_type=GroupActorType.USER,
            actor_id=user.id,
            data={"referrer": "slack"},
        )

        result = serialize(entry, user)

        assert result["type"] == "trigger_autofix"
        assert result["id"] == str(entry.id)
        assert result["commentId"] is None
        assert result["data"] == {"referrer": "slack"}

    def test_legacy_mcp_client_family_source_is_renamed(self) -> None:
        user = self.create_user()
        group = self.create_group()
        legacy = self.create_group_action_log_entry(
            group=group, type=GroupActionType.RESOLVE, source="mcp:claude-desktop"
        )
        current = self.create_group_action_log_entry(
            group=group, type=GroupActionType.RESOLVE, source="mcp:claude-code"
        )

        legacy_result, current_result = serialize([legacy, current], user)

        assert legacy_result["source"] == "mcp:claude"
        assert current_result["source"] == "mcp:claude-code"

    def test_impact_assessment_entry(self) -> None:
        entry = self.create_group_action_log_entry(
            type=GroupActionType.IMPACT_ASSESSMENT,
            data={
                "score": 73.5,
                "description": "Users cannot submit an order.",
                "citations": [
                    {
                        "reference": "entire-event:event-id",
                        "claim": "The request failed before order creation.",
                        "source": "event",
                    }
                ],
                "source_event_id": "event-id",
                "run_uuid": "run-uuid",
                "prompt_version": "3",
            },
        )

        result = serialize(entry, self.user)

        assert result["type"] == "impact_assessment"
        assert result["data"] == {
            "score": 73.5,
            "level": "high",
            "description": "Users cannot submit an order.",
            "citations": [
                {
                    "reference": "entire-event:event-id",
                    "claim": "The request failed before order creation.",
                    "source": "event",
                }
            ],
            "sourceEventId": "event-id",
            "runUuid": "run-uuid",
            "promptVersion": "3",
        }

    def test_impact_assessment_is_in_activity(self) -> None:
        self.create_group_action_log_entry(
            type=GroupActionType.IMPACT_ASSESSMENT,
            data={
                "score": 73.5,
                "description": "Users cannot submit an order.",
                "citations": [
                    {
                        "reference": "entire-event:event-id",
                        "claim": "The request failed before order creation.",
                        "source": "event",
                    }
                ],
                "source_event_id": "event-id",
            },
        )

        assert [item["type"] for item in self._activity_items()] == [
            "impact_assessment",
            "first_seen",
        ]

    def _investigation_link(self, notebook_id: int) -> GroupActionLogEntry:
        return self.create_group_action_log_entry(
            type=GroupActionType.INVESTIGATION_LINKED,
            source="seer:investigation",
            data={
                "notebook_id": notebook_id,
                "hypothesis_id": "h-1",
                "hypothesis_statement": "Payment retries exhaust the pool",
                "reason": "Its timeouts start with the deploy.",
            },
        )

    def test_investigation_linked_entry(self) -> None:
        investigation = self.create_notebook(
            organization=self.organization, title="Checkout latency"
        )
        entry = self._investigation_link(investigation.id)

        result = serialize(entry, self.user)

        assert result["type"] == "investigation_linked"
        assert result["user"] is None
        assert result["source"] == "seer:investigation"
        assert result["data"] == {
            "investigation": {
                "id": str(investigation.id),
                "title": "Checkout latency",
                "status": "active",
                "runStatus": None,
                "runPhase": None,
                "summary": None,
                "summaryDescription": None,
                "suggestedActions": [],
            },
            "hypothesisId": "h-1",
            "hypothesisStatement": "Payment retries exhaust the pool",
            "reason": "Its timeouts start with the deploy.",
        }

    def test_investigation_linked_entry_after_deletion(self) -> None:
        investigation = self.create_notebook(organization=self.organization, title="Gone")
        entry = self._investigation_link(investigation.id)
        investigation.delete()

        assert serialize(entry, self.user)["data"]["investigation"] is None

    def test_investigation_linked_entry_from_another_organization(self) -> None:
        investigation = self.create_notebook(
            organization=self.create_organization(), title="Someone else's"
        )
        entry = self._investigation_link(investigation.id)

        assert serialize(entry, self.user)["data"]["investigation"] is None

    @with_feature(["organizations:investigations", "organizations:investigations-issue-links"])
    def test_investigation_links_are_in_activity(self) -> None:
        investigation = self.create_notebook(organization=self.organization, title="Checkout")
        self._investigation_link(investigation.id)

        assert [item["type"] for item in self._activity_items()] == [
            "investigation_linked",
            "first_seen",
        ]

    @with_feature(["organizations:investigations", "organizations:investigations-issue-links"])
    def test_investigation_links_are_hidden_from_tokens_without_an_org_scope(self) -> None:
        self._first_seen()
        investigation = self.create_notebook(organization=self.organization, title="Checkout")
        self._investigation_link(investigation.id)
        event_only = from_user(self.user, self.organization, scopes=["event:read"])

        assert [item["type"] for item in self._activity_items(access=event_only)] == ["first_seen"]

    @with_feature("organizations:investigations")
    def test_investigation_links_are_hidden_without_the_flag(self) -> None:
        self._first_seen()
        investigation = self.create_notebook(organization=self.organization, title="Checkout")
        self._investigation_link(investigation.id)

        assert [item["type"] for item in self._activity_items()] == ["first_seen"]

    @with_feature(["organizations:investigations", "organizations:investigations-issue-links"])
    @action_log_activity_enabled()
    def test_service_account_only_sees_activity_for_accessible_investigations(self) -> None:
        account = self.create_service_account(
            organization=self.organization,
            scope_list=["event:read", "org:read"],
            all_projects=False,
            project_ids=[self.project.id],
        )
        access = ServiceAccountAccess(
            service_account_id=account.id,
            organization_id=self.organization.id,
            scopes=account.scope_list,
            all_projects=account.all_projects,
        )
        principal = ServiceAccountPrincipal(account.id, self.organization.id, account.name)
        visible = self.create_notebook(organization=self.organization, title="Visible")
        self.create_notebook_project(visible, self.project)
        entry = self._investigation_link(visible.id)

        other = self.create_project(organization=self.organization)
        restricted = self.create_notebook(organization=self.organization, title="Multiple projects")
        self.create_notebook_project(restricted, self.project)
        self.create_notebook_project(restricted, other)
        self._investigation_link(restricted.id)

        org_evidence = self.create_notebook(
            organization=self.organization,
            title="Organization-wide evidence",
            workflow_evidence_scope=WorkflowEvidenceScope.ORGANIZATION,
        )
        self.create_notebook_project(org_evidence, self.project)
        self._investigation_start(org_evidence.id)

        items = get_serialized_activity_items(
            self.group, principal, access=access, endpoint="test", limit=1, include_first_seen=False
        )
        assert items is not None
        assert [item["id"] for item in items] == [str(entry.id)]
        assert items[0]["data"]["investigation"]["id"] == str(visible.id)

    def _investigation_start(self, notebook_id: int) -> GroupActionLogEntry:
        return self.create_group_action_log_entry(
            type=GroupActionType.INVESTIGATION_STARTED,
            actor_type=GroupActorType.USER,
            actor_id=self.user.id,
            source="web",
            data={"notebook_id": notebook_id},
        )

    def test_investigation_started_entry(self) -> None:
        investigation = self.create_notebook(organization=self.organization, title="Checkout")
        entry = self._investigation_start(investigation.id)

        initial = serialize(entry, self.user)["data"]["investigation"]
        assert initial["runStatus"] is None
        assert initial["runPhase"] is None
        assert initial["summary"] is None
        assert initial["summaryDescription"] is None
        assert initial["suggestedActions"] == []

        run = self.create_investigation_orchestration_run(
            investigation=investigation,
            status=InvestigationOrchestrationStatus.PROCESSING,
            phase=InvestigationOrchestrationPhase.INVESTIGATING,
        )
        running = serialize(entry, self.user)["data"]["investigation"]
        assert running["runStatus"] == "processing"
        assert running["runPhase"] == "investigating"

        run.update(
            status=InvestigationOrchestrationStatus.COMPLETED,
            phase=InvestigationOrchestrationPhase.COMPLETED,
        )
        investigation.update(
            summary="Retries exhausted the connection pool.",
            summary_description="Checkout requests timed out while waiting for a connection.",
        )
        secondary = self.create_notebook_action_request(
            notebook=investigation,
            key="retry",
            title="Limit retries",
            rationale="Each retry opens another connection.",
        )
        primary = self.create_notebook_action_request(
            notebook=investigation,
            key="logs",
            title="Connect database logs",
            primary=True,
            action_kind="connect_telemetry",
            action_payload={"kind": "connect_telemetry", "provider": "datadog"},
            rationale="Database logs can show which queries held connections.",
            impact="Make slow queries visible during the next investigation.",
        )
        self.create_notebook_action_request(
            notebook=investigation, key="threshold", state=NotebookActionRequestState.APPLIED
        )
        linked = self._investigation_link(investigation.id)
        with CaptureQueriesContext(connections[router.db_for_read(Notebook)]) as queries:
            result, linked_result = serialize([entry, linked], self.user)

        # Both activity types load the notebook, run status and suggestions in one query.
        detail_queries = [
            query["sql"]
            for query in queries
            if "notebooks_notebook" in query["sql"]
            or "investigations_investigationorchestrationrun" in query["sql"]
        ]
        assert len(detail_queries) == 1
        assert linked_result["data"]["investigation"] == result["data"]["investigation"]

        assert result["type"] == "investigation_started"
        assert result["user"]["id"] == str(self.user.id)
        assert result["source"] == "web"
        assert result["data"] == {
            "investigation": {
                "id": str(investigation.id),
                "title": "Checkout",
                "status": "active",
                "runStatus": "completed",
                "runPhase": "completed",
                "summary": "Retries exhausted the connection pool.",
                "summaryDescription": "Checkout requests timed out while waiting for a connection.",
                "suggestedActions": [
                    {
                        "id": str(primary.id),
                        "title": "Connect database logs",
                        "primary": True,
                        "kind": "connect_telemetry",
                        "rationale": "Database logs can show which queries held connections.",
                        "impact": "Make slow queries visible during the next investigation.",
                    },
                    {
                        "id": str(secondary.id),
                        "title": "Limit retries",
                        "primary": False,
                        "kind": None,
                        "rationale": "Each retry opens another connection.",
                        "impact": None,
                    },
                ],
            }
        }

    def test_investigation_started_entry_after_deletion(self) -> None:
        investigation = self.create_notebook(organization=self.organization, title="Gone")
        entry = self._investigation_start(investigation.id)
        investigation.delete()

        assert serialize(entry, self.user)["data"] == {"investigation": None}

    @with_feature(["organizations:investigations", "organizations:investigations-issue-links"])
    def test_investigation_starts_are_in_activity(self) -> None:
        investigation = self.create_notebook(organization=self.organization, title="Checkout")
        self._investigation_start(investigation.id)

        assert [item["type"] for item in self._activity_items()] == [
            "investigation_started",
            "first_seen",
        ]

    @with_feature(["organizations:investigations", "organizations:investigations-issue-links"])
    def test_investigation_starts_are_hidden_from_tokens_without_an_org_scope(self) -> None:
        self._first_seen()
        investigation = self.create_notebook(organization=self.organization, title="Checkout")
        self._investigation_start(investigation.id)
        event_only = from_user(self.user, self.organization, scopes=["event:read"])

        assert [item["type"] for item in self._activity_items(access=event_only)] == ["first_seen"]

    @with_feature("organizations:investigations")
    def test_investigation_starts_are_hidden_without_the_flag(self) -> None:
        self._first_seen()
        investigation = self.create_notebook(organization=self.organization, title="Checkout")
        self._investigation_start(investigation.id)

        assert [item["type"] for item in self._activity_items()] == ["first_seen"]

    def test_pull_request_entry(self) -> None:
        self.org = self.create_organization(name="Rowdy Tiger")
        user = self.create_user()
        group = self.create_group(status=GroupStatus.UNRESOLVED)
        repo = self.create_repo(self.project, name="organization-bar")
        pr = PullRequest.objects.create(
            organization_id=self.org.id,
            repository_id=repo.id,
            key=5,
            title="aaaa",
            message="kartoffel",
        )

        entry = self.create_group_action_log_entry(
            group=group,
            type=GroupActionType.RESOLVED_IN_PULL_REQUEST,
            actor_type=GroupActorType.USER,
            actor_id=user.id,
            data={"pull_request": pr.id},
        )

        result = serialize([entry], user)[0]["data"]
        pull_request = result["pullRequest"]
        assert pull_request["repository"]["name"] == "organization-bar"
        assert pull_request["message"] == "kartoffel"

    def test_pull_request_closed_entry(self) -> None:
        self.org = self.create_organization(name="Rowdy Tiger")
        user = self.create_user()
        group = self.create_group(status=GroupStatus.UNRESOLVED)
        repo = self.create_repo(self.project, name="organization-bar")
        pr = PullRequest.objects.create(
            organization_id=self.org.id,
            repository_id=repo.id,
            key=5,
            title="aaaa",
            message="kartoffel",
        )

        entry = self.create_group_action_log_entry(
            group=group,
            type=GroupActionType.PULL_REQUEST_CLOSED,
            data={"pull_request": pr.id},
        )

        result = serialize([entry], user)[0]
        assert result["type"] == "pull_request_closed"
        pull_request = result["data"]["pullRequest"]
        assert pull_request["repository"]["name"] == "organization-bar"
        assert pull_request["message"] == "kartoffel"

    def test_commit_entry(self) -> None:
        self.org = self.create_organization(name="Rowdy Tiger")
        user = self.create_user()
        group = self.create_group(status=GroupStatus.UNRESOLVED)
        repo = self.create_repo(self.project, name="organization-bar")

        commit = Commit.objects.create(
            organization_id=self.org.id, repository_id=repo.id, key="11111111", message="gemuse"
        )

        for activity_type in (
            ActivityType.SET_RESOLVED_IN_COMMIT,
            ActivityType.SET_RESOLVED_IN_RELEASE,
        ):
            activity = self.create_group_activity(
                group=group, type=activity_type.value, data={"commit": commit.id}
            )
            action = activity_to_action(activity)
            assert action is not None
            entry = self.create_group_action_log_entry(
                group=group,
                type=action.get_type(),
                actor_type=GroupActorType.USER,
                actor_id=user.id,
                data=action.dict(),
            )

            result = serialize([entry], user)[0]["data"]
            commit_data = result["commit"]
            assert commit_data["repository"]["name"] == "organization-bar"
            assert commit_data["message"] == "gemuse"

    def test_referenced_in_commit_entry(self) -> None:
        self.org = self.create_organization(name="Rowdy Tiger")
        user = self.create_user()
        group = self.create_group(status=GroupStatus.UNRESOLVED)
        repo = self.create_repo(self.project, name="organization-bar")

        commit = Commit.objects.create(
            organization_id=self.org.id, repository_id=repo.id, key="11111111", message="gemuse"
        )

        entry = self.create_group_action_log_entry(
            group=group,
            type=GroupActionType.REFERENCED_IN_COMMIT,
            actor_type=GroupActorType.USER,
            actor_id=user.id,
            data={"commit": commit.id},
        )

        result = serialize([entry], user)[0]
        assert result["type"] == "referenced_in_commit"
        commit_data = result["data"]["commit"]
        assert commit_data["repository"]["name"] == "organization-bar"
        assert commit_data["message"] == "gemuse"

    def test_serialize_set_resolve_in_commit_entry_with_release(self) -> None:
        project = self.create_project(name="test_throwaway")
        group = self.create_group(project)
        user = self.create_user()
        release = self.create_release(project=project, user=user)
        release.save()
        commit = Commit.objects.filter(releasecommit__release_id=release.id).get()

        entry = self.create_group_action_log_entry(
            group=group,
            type=GroupActionType.SET_RESOLVED_IN_COMMIT,
            actor_type=GroupActorType.USER,
            actor_id=user.id,
            data={"commit": commit.id},
        )

        serialized = serialize(entry)

        assert len(serialized["data"]["commit"]["releases"]) == 1

    def test_serialize_set_resolve_in_commit_entry_with_no_releases(self) -> None:
        self.org = self.create_organization(name="komal-test")
        project = self.create_project(name="random-proj")
        user = self.create_user()
        repo = self.create_repo(self.project, name="idk-repo")
        group = self.create_group(project)

        commit = Commit.objects.create(organization_id=self.org.id, repository_id=repo.id)

        entry = self.create_group_action_log_entry(
            group=group,
            type=GroupActionType.SET_RESOLVED_IN_COMMIT,
            actor_type=GroupActorType.USER,
            actor_id=user.id,
            data={"commit": commit.id},
        )

        serialized = serialize(entry)

        assert len(serialized["data"]["commit"]["releases"]) == 0
        assert not Commit.objects.filter(releasecommit__id=commit.id).exists()

    def test_serialize_set_resolve_in_commit_entry_with_release_not_deployed(self) -> None:
        project = self.create_project(name="random-test")
        group = self.create_group(project)
        user = self.create_user()
        release = self.create_release(project=project, user=user)
        release.date_released = None
        release.save()
        commit = Commit.objects.filter(releasecommit__release_id=release.id).get()

        entry = self.create_group_action_log_entry(
            group=group,
            type=GroupActionType.SET_RESOLVED_IN_COMMIT,
            actor_type=GroupActorType.USER,
            actor_id=user.id,
            data={"commit": commit.id},
        )

        serialized = serialize(entry)

        assert len(serialized["data"]["commit"]["releases"]) == 1

    def test_sentry_app_entry(self) -> None:
        user = self.create_user()
        group = self.create_group(status=GroupStatus.UNRESOLVED)

        # regular user with no sentry_app
        user_entry = self.create_group_action_log_entry(
            group=group,
            type=GroupActionType.RESOLVE,
            actor_type=GroupActorType.USER,
            actor_id=user.id,
        )
        assert serialize(user_entry, user)["sentry_app"] is None

        sentry_app = self.create_sentry_app(name="test_sentry_app")
        default_avatar = self.create_sentry_app_avatar(sentry_app=sentry_app)
        upload_avatar = self.create_sentry_app_avatar(sentry_app=sentry_app)
        with assume_test_silo_mode(SiloMode.CONTROL):
            upload_avatar.avatar_type = 1  # an upload
            upload_avatar.color = True  # a logo
            upload_avatar.save()

        entry = self.create_group_action_log_entry(
            group=group,
            type=GroupActionType.RESOLVE,
            actor_type=GroupActorType.SENTRY_APP,
            actor_id=sentry_app.id,
        )

        result = serialize(entry, user)
        assert result["sentry_app"]["id"] == str(sentry_app.id)
        assert result["sentry_app"]["name"] == sentry_app.name
        assert result["sentry_app"]["slug"] == sentry_app.slug
        assert {
            "avatarType": "default",
            "avatarUuid": default_avatar.ident,
            "avatarUrl": f"http://testserver/sentry-app-avatar/{default_avatar.ident}/",
            "color": False,
            "photoType": "icon",
        } in result["sentry_app"]["avatars"]
        assert {
            "avatarType": "upload",
            "avatarUuid": upload_avatar.ident,
            "avatarUrl": f"http://testserver/sentry-app-avatar/{upload_avatar.ident}/",
            "color": True,
            "photoType": "logo",
        } in result["sentry_app"]["avatars"]

    def test_archive_entry_translates_keys(self) -> None:
        user = self.create_user()
        group = self.create_group(status=GroupStatus.UNRESOLVED)

        entry = self.create_group_action_log_entry(
            group=group,
            type=GroupActionType.ARCHIVE,
            actor_type=GroupActorType.USER,
            actor_id=user.id,
            data={"ignore_count": 5, "ignore_until_escalating": True},
        )

        result = serialize(entry, user)
        assert result["data"] == {"ignoreCount": 5, "ignoreUntilEscalating": True}

    def test_assign_entry_translates_keys(self) -> None:
        user = self.create_user()
        group = self.create_group(status=GroupStatus.UNRESOLVED)

        entry = self.create_group_action_log_entry(
            group=group,
            type=GroupActionType.ASSIGN,
            actor_type=GroupActorType.USER,
            actor_id=user.id,
            data={
                "assignee": "1",
                "assignee_email": "user@example.com",
                "assignee_type": "user",
                "rule": "codeowners",
            },
        )

        result = serialize(entry, user)
        assert result["data"] == {
            "assignee": "1",
            "assigneeEmail": "user@example.com",
            "assigneeType": "user",
            "rule": "codeowners",
        }

    def test_set_resolved_by_age_entry_translates_keys(self) -> None:
        user = self.create_user()
        group = self.create_group(status=GroupStatus.UNRESOLVED)

        entry = self.create_group_action_log_entry(
            group=group,
            type=GroupActionType.SET_RESOLVED_BY_AGE,
            actor_type=GroupActorType.USER,
            actor_id=user.id,
            data={"auto_resolve_age_threshold": 720},
        )

        result = serialize(entry, user)
        assert result["data"] == {"age": 720}

    def test_reprocess_entry_translates_keys(self) -> None:
        user = self.create_user()
        group = self.create_group(status=GroupStatus.UNRESOLVED)

        entry = self.create_group_action_log_entry(
            group=group,
            type=GroupActionType.REPROCESS,
            actor_type=GroupActorType.USER,
            actor_id=user.id,
            data={"event_count": 3, "old_group_id": 10, "new_group_id": 11},
        )

        result = serialize(entry, user)
        assert result["data"] == {"eventCount": 3, "oldGroupId": 10, "newGroupId": 11}

    def test_merge_entry_reshapes_issues(self) -> None:
        user = self.create_user()
        group = self.create_group(status=GroupStatus.UNRESOLVED)

        entry = self.create_group_action_log_entry(
            group=group,
            type=GroupActionType.MERGE_FROM_OTHER,
            actor_type=GroupActorType.USER,
            actor_id=user.id,
            data={"counterpart_group_ids": [2, 3]},
        )

        result = serialize(entry, user)
        assert result["data"] == {"issues": [{"id": "2"}, {"id": "3"}]}

    def test_unmerge_entries_expand_the_other_issue(self) -> None:
        user = self.create_user()
        source = self.create_group(status=GroupStatus.UNRESOLVED)
        destinations = [self.create_group(status=GroupStatus.UNRESOLVED) for _ in range(2)]
        entries = [
            self.create_group_action_log_entry(
                group=source,
                type=GroupActionType.UNMERGE_SOURCE,
                data={"destination_id": destination.id, "fingerprints": ["a"]},
            )
            for destination in destinations
        ]
        entries.append(
            self.create_group_action_log_entry(
                group=destinations[0],
                type=GroupActionType.UNMERGE_DESTINATION,
                data={"source_id": source.id, "fingerprints": ["a"]},
            )
        )

        with CaptureQueriesContext(connections[router.db_for_read(GroupActionLogEntry)]) as queries:
            result = serialize(entries, user)

        assert [item["data"]["fingerprints"] for item in result] == [["a"], ["a"], ["a"]]
        assert [result[0]["data"]["destination"]["id"], result[1]["data"]["destination"]["id"]] == [
            str(destination.id) for destination in destinations
        ]
        assert result[0]["data"]["destination"]["shortId"] == destinations[0].qualified_short_id
        assert result[2]["data"]["source"]["id"] == str(source.id)
        assert "destination_id" not in result[0]["data"]
        # One query loads all the issues, however many entries refer to them.
        group_queries = [q["sql"] for q in queries if 'FROM "sentry_groupedmessage"' in q["sql"]]
        assert len(group_queries) == 1

    def test_unmerge_entry_with_deleted_issue(self) -> None:
        entry = self.create_group_action_log_entry(
            type=GroupActionType.UNMERGE_SOURCE,
            data={"destination_id": 0, "fingerprints": ["a"]},
        )

        assert serialize(entry, self.user)["data"] == {"fingerprints": ["a"], "destination": None}

    def test_seer_pr_entry_written_with_a_string_pr_number(self) -> None:
        pull_request = {"pr_number": "42", "pr_url": "https://github.com/o/r/pull/42"}
        entry = self.create_group_action_log_entry(
            type=GroupActionType.SEER_PR_CREATED,
            data={
                "run_id": 1,
                "pull_requests": [
                    {"provider": "github", "repo_name": "o/r", "pull_request": pull_request}
                ],
            },
        )

        result = serialize(entry, self.user)

        assert result["data"]["pull_requests"][0]["pull_request"] == {
            "pr_number": 42,
            "pr_url": "https://github.com/o/r/pull/42",
        }

    def test_comment_entry_serializes_its_own_id_and_comment_reference(self) -> None:
        user = self.create_user()
        group = self.create_group(status=GroupStatus.UNRESOLVED)

        entry = self.create_group_action_log_entry(
            id=456,
            group=group,
            type=GroupActionType.COMMENT,
            actor_type=GroupActorType.USER,
            actor_id=user.id,
            data={"comment_id": 123, "text": "hello world"},
        )

        result = serialize(entry, user)
        assert result["id"] == "456"
        assert result["commentId"] == "123"
        assert result["type"] == "note"

    def test_comment_mutations_distinguish_gal_and_comment_references(self) -> None:
        comment = self._comment(123, "original")
        edit = self._comment_mutation(GroupActionType.COMMENT_EDIT, comment, text="edited")
        delete = self._comment_mutation(GroupActionType.COMMENT_DELETE, comment)
        direct_edit = self._comment_mutation(
            GroupActionType.COMMENT_EDIT, comment, comment_id=123, comment_id_kind="comment"
        )
        direct_delete = self._comment_mutation(
            GroupActionType.COMMENT_DELETE, comment, comment_id=123, comment_id_kind="comment"
        )

        entries = [edit, delete, direct_edit, direct_delete]
        results = serialize(entries, self.user)
        assert [result["id"] for result in results] == [str(entry.id) for entry in entries]
        assert [result["commentId"] for result in results] == [None, None, "123", "123"]

    def _comment(self, comment_id: int, text: str) -> GroupActionLogEntry:
        return self.create_group_action_log_entry(
            type=GroupActionType.COMMENT,
            actor_type=GroupActorType.USER,
            actor_id=self.user.id,
            data={"comment_id": comment_id, "text": text},
            idempotency_key=f"activity:{comment_id}",
            source="web",
        )

    def _comment_mutation(
        self, type: GroupActionType, comment: GroupActionLogEntry, **data: object
    ) -> GroupActionLogEntry:
        return self.create_group_action_log_entry(
            type=type,
            actor_type=GroupActorType.USER,
            actor_id=self.user.id,
            data={"comment_id": comment.id, **data},
        )

    def _activity_items(
        self, limit: int = 99, access: Access | None = None
    ) -> list[dict[str, Any]]:
        with action_log_activity_enabled():
            items = get_serialized_activity_items(
                self.group,
                self.user,
                access=access or from_user(self.user, self.organization),
                endpoint="test",
                limit=limit,
            )
        assert items is not None
        return items

    def _first_seen(
        self, group_id: int | None = None, first_seen: datetime | None = None
    ) -> GroupActionLogEntry:
        return self.create_group_action_log_entry(
            type=GroupActionType.FIRST_SEEN,
            source="system",
            data={"first_seen": (first_seen or self.group.first_seen).isoformat()},
            idempotency_key=f"first_seen:{group_id or self.group.id}",
        )

    def test_feed_filters_audit_events_before_limiting(self) -> None:
        first_seen = self._first_seen()
        created = self.create_group_action_log_entry(
            type=GroupActionType.CREATE_ISSUE,
            data={
                "provider": "Example",
                "title": "APP-42",
                "location": "https://example.com/42",
                "new": True,
            },
        )
        merged = self.create_group_action_log_entry(
            type=GroupActionType.MERGE_FROM_OTHER,
            data={"counterpart_group_ids": [42]},
        )
        # Newer non-user-visible rows must neither appear nor consume the page.
        for action_type in (
            GroupActionType.CREATE_EXTERNAL_ISSUE,
            GroupActionType.LINK_EXTERNAL_ISSUE,
            GroupActionType.CREATE_PLATFORM_EXTERNAL_ISSUE,
            GroupActionType.LINK_PLATFORM_EXTERNAL_ISSUE,
            GroupActionType.MERGE_INTO_OTHER,
            GroupActionType.DEPLOY,
            GroupActionType.NEW_PROCESSING_ISSUES,
            GroupActionType.BOOKMARK,
            GroupActionType.SUBSCRIBE,
            GroupActionType.UNSUBSCRIBE,
            GroupActionType.DELETE,
            GroupActionType.AUTOFIX_PR_CREATED,
            GroupActionType.ROOT_CAUSE_IDENTIFIED,
            GroupActionType.AUTOFIX_CODING_COMPLETE,
        ):
            self.create_group_action_log_entry(type=action_type)

        items = self._activity_items(limit=2)

        assert [(item["type"], item["id"]) for item in items] == [
            ("merge", str(merged.id)),
            ("create_issue", str(created.id)),
            ("first_seen", str(first_seen.id)),
        ]

    def test_unlinks_are_served_with_lowercase_types_and_original_data(self) -> None:
        for action_type, type_name, data in (
            (
                GroupActionType.UNLINK_EXTERNAL_ISSUE,
                "unlink_external_issue",
                {"provider": "github", "external_issue_key": "org/repo#42"},
            ),
            (
                GroupActionType.UNLINK_PLATFORM_EXTERNAL_ISSUE,
                "unlink_platform_external_issue",
                {
                    "service_type": "example",
                    "display_name": "APP-42",
                    "web_url": "https://example.com/42",
                },
            ),
        ):
            entry = self.create_group_action_log_entry(type=action_type, data=data)

            items = self._activity_items(limit=1)

            assert items[0]["id"] == str(entry.id)
            assert items[0]["type"] == type_name
            assert items[0]["data"] == data

    @with_feature({"projects:issue-action-log-write-to-db": False})
    def test_first_seen_only_log_serves_notes_without_fallback(self) -> None:
        note = self.create_group_activity(type=ActivityType.NOTE.value, data={"text": "live"})
        self.create_group_activity(type=ActivityType.SET_RESOLVED.value)
        first_seen = self._first_seen()

        items = self._activity_items()

        assert [(item["type"], item["id"]) for item in items] == [
            ("note", str(note.id)),
            ("first_seen", str(first_seen.id)),
        ]

    def test_hidden_only_log_falls_back_to_activity(self) -> None:
        self.create_group_action_log_entry(type=GroupActionType.LINK_EXTERNAL_ISSUE)

        with action_log_activity_enabled():
            items = get_serialized_activity_items(
                self.group,
                self.user,
                access=from_user(self.user, self.organization),
                endpoint="test",
            )

        assert items is None

    def test_logged_first_seen_is_not_duplicated(self) -> None:
        first_seen = self._first_seen()
        resolve = self.create_group_action_log_entry(type=GroupActionType.RESOLVE)

        items = self._activity_items()

        assert [item["type"] for item in items] == ["set_resolved", "first_seen"]
        assert items[0]["id"] == str(resolve.id)
        assert items[1]["id"] == str(first_seen.id)
        assert items[1]["source"] == "system"
        assert items[1]["dateCreated"] == self.group.first_seen

    def test_logged_first_seen_uses_the_entry_first_seen(self) -> None:
        entry_first_seen = self.group.first_seen - timedelta(days=1)
        self._first_seen(first_seen=entry_first_seen)

        items = self._activity_items()

        assert items[-1]["type"] == "first_seen"
        assert items[-1]["dateCreated"] == entry_first_seen

    def test_first_seen_that_is_not_oldest_is_dropped(self) -> None:
        own_first_seen = self._first_seen()
        self.create_group_action_log_entry(type=GroupActionType.RESOLVE)
        # e.g. carried over from a group merged into this one
        self._first_seen(group_id=self.group.id + 1)

        items = self._activity_items()

        assert [item["type"] for item in items] == ["set_resolved", "first_seen"]
        assert items[1]["id"] == str(own_first_seen.id)

    def test_first_seen_is_synthesized_when_not_oldest_in_log(self) -> None:
        resolve = self.create_group_action_log_entry(type=GroupActionType.RESOLVE)
        self._first_seen(group_id=self.group.id + 1)

        items = self._activity_items()

        assert [item["id"] for item in items] == [str(resolve.id), "0"]
        assert items[1]["type"] == "first_seen"

    def test_dropped_first_seen_entries_do_not_shrink_the_page(self) -> None:
        own_first_seen = self._first_seen()
        resolve = self.create_group_action_log_entry(type=GroupActionType.RESOLVE)
        unresolve = self.create_group_action_log_entry(type=GroupActionType.UNRESOLVE)
        # e.g. carried over from groups merged into this one
        for offset in range(1, 4):
            self._first_seen(group_id=self.group.id + offset)

        items = self._activity_items(limit=2)

        assert [item["id"] for item in items] == [
            str(unresolve.id),
            str(resolve.id),
            str(own_first_seen.id),
        ]

    @with_feature({"projects:issue-action-log-write-to-db": False})
    def test_comments_use_current_activity_state(self) -> None:
        note = self.create_group_activity(
            type=ActivityType.NOTE.value, user_id=self.user.id, data={"text": "latest edit"}
        )
        logged = self._comment(note.id, "original")
        self._comment_mutation(GroupActionType.COMMENT_EDIT, logged, text="stale edit")
        missing = self.create_group_activity(
            type=ActivityType.NOTE.value, data={"text": "no creation event"}
        )
        deleted = self.create_group_activity(type=ActivityType.NOTE.value, data={"text": "deleted"})
        self._comment(deleted.id, "deleted")
        deleted.delete()  # No deletion event: Activity alone determines existence.
        self.create_group_action_log_entry(type=GroupActionType.VIEW)
        self.create_group_activity(
            group=self.create_group(), type=ActivityType.NOTE.value, data={"text": "other group"}
        )

        items = self._activity_items()

        assert [item["id"] for item in items] == [str(missing.id), str(note.id), "0"]
        assert items[0]["source"] is None
        assert items[1]["commentId"] == str(note.id)
        assert items[1]["data"] == {"text": "latest edit", "comment_id": note.id}
        assert items[1]["source"] == "web"
        assert items[1]["user"]["id"] == str(self.user.id)
        assert items[1]["dateCreated"] == note.datetime

    @with_feature({"projects:issue-action-log-write-to-db": False})
    def test_mutations_do_not_displace_comments_or_require_refetching(self) -> None:
        note = self.create_group_activity(type=ActivityType.NOTE.value, data={"text": "edited"})
        logged = self._comment(note.id, "original")
        older_action = self.create_group_action_log_entry(
            type=GroupActionType.RESOLVE,
            date_added=note.datetime + timedelta(seconds=1),
        )
        newer_action = self.create_group_action_log_entry(
            type=GroupActionType.UNRESOLVE,
            date_added=note.datetime + timedelta(seconds=2),
        )
        for edit_number in range(30):
            self._comment_mutation(GroupActionType.COMMENT_EDIT, logged, text=f"edit {edit_number}")
        deleted = self._comment(note.id + 1, "deleted")
        self._comment_mutation(GroupActionType.COMMENT_DELETE, deleted)

        with CaptureQueriesContext(connections[router.db_for_read(GroupActionLogEntry)]) as queries:
            items = self._activity_items(limit=3)

        assert [item["id"] for item in items] == [
            str(newer_action.id),
            str(older_action.id),
            str(note.id),
            "0",
        ]
        assert items[2]["data"]["text"] == "edited"
        log_queries = [q["sql"] for q in queries if 'FROM "sentry_groupactionlogentry"' in q["sql"]]
        # One oldest-entry lookup, one limited non-comment query, one source lookup.
        assert len(log_queries) == 3
        assert "LIMIT 3" in log_queries[1]
        assert "NOT" in log_queries[1]

    @with_feature({"projects:issue-action-log-write-to-db": False})
    def test_tied_timestamps_and_overlapping_ids(self) -> None:
        first_seen = self._first_seen()
        timestamp = first_seen.date_added + timedelta(seconds=1)
        for comment_id in (9, 10):
            self.create_group_activity(
                id=comment_id,
                type=ActivityType.NOTE.value,
                data={"text": "comment"},
                datetime=timestamp,
            )
        for action_id in (9, 10):
            self.create_group_action_log_entry(
                id=action_id,
                type=GroupActionType.RESOLVE,
                date_added=timestamp,
            )

        items = self._activity_items(limit=4)

        assert [(item["type"], item["id"]) for item in items] == [
            ("note", "10"),
            ("note", "9"),
            ("set_resolved", "10"),
            ("set_resolved", "9"),
            ("first_seen", str(first_seen.id)),
        ]
        assert [item["commentId"] for item in items] == ["10", "9", None, None, None]

    @with_feature({"projects:issue-action-log-write-to-db": False})
    def test_limit_is_applied_after_merging_both_sources(self) -> None:
        self._first_seen()
        timestamp = timezone.now()
        older_note = self.create_group_activity(
            type=ActivityType.NOTE.value,
            data={"text": "old"},
            datetime=timestamp - timedelta(days=1),
        )
        note = self.create_group_activity(
            type=ActivityType.NOTE.value,
            data={"text": "new"},
            datetime=timestamp + timedelta(seconds=1),
        )
        action = self.create_group_action_log_entry(
            type=GroupActionType.RESOLVE, date_added=timestamp
        )
        newest_action = self.create_group_action_log_entry(
            type=GroupActionType.UNRESOLVE, date_added=timestamp + timedelta(seconds=2)
        )
        with CaptureQueriesContext(connections[router.db_for_read(GroupActionLogEntry)]) as queries:
            items = self._activity_items(limit=2)

        assert [(item["type"], item["id"]) for item in items[:-1]] == [
            ("set_unresolved", str(newest_action.id)),
            ("note", str(note.id)),
        ]
        assert items[-1]["type"] == "first_seen"
        source_queries = [q["sql"] for q in queries if '"idempotency_key" IN' in q["sql"]]
        assert len(source_queries) == 1
        assert f"'activity:{note.id}'" in source_queries[0]
        assert f"'activity:{older_note.id}'" not in source_queries[0]
        assert all(item["id"] != str(action.id) for item in items if item["type"] != "note")

    @with_feature({"projects:issue-action-log-write-to-db": False})
    def test_comment_only_log_does_not_fall_back(self) -> None:
        note = self.create_group_activity(type=ActivityType.NOTE.value, data={"text": "comment"})
        logged = self._comment(note.id, "stale")

        items = self._activity_items()

        assert [item["type"] for item in items] == ["note", "first_seen"]
        assert items[0]["data"]["text"] == "comment"
        note.delete()
        self._comment_mutation(GroupActionType.COMMENT_DELETE, logged)
        assert [item["type"] for item in self._activity_items()] == ["first_seen"]

    @with_feature({"projects:issue-action-log-write-to-db": False})
    def test_hidden_comment_events_do_not_cause_fallback_or_appear_in_feed(self) -> None:
        note = self.create_group_activity(type=ActivityType.NOTE.value, data={"text": "current"})
        self.create_group_action_log_entry(
            type=GroupActionType.COMMENT,
            data={"comment_id": note.id},
            idempotency_key=f"activity:{note.id}",
            source="api",
        )
        self.create_group_action_log_entry(
            type=GroupActionType.COMMENT_EDIT,
            data={"comment_id": note.id, "comment_id_kind": "comment"},
        )
        items = self._activity_items()
        assert [item["type"] for item in items] == ["note", "first_seen"]
        assert items[0]["data"]["text"] == "current"
        assert items[0]["source"] == "api"
        note_id = note.id
        note.delete()
        self.create_group_action_log_entry(
            type=GroupActionType.COMMENT_DELETE,
            data={"comment_id": note_id, "comment_id_kind": "comment"},
        )
        assert [item["type"] for item in self._activity_items()] == ["first_seen"]
