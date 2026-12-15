import datetime
from typing import cast
from unittest import mock

from django.conf import settings
from django.utils import timezone

from sentry import features, killswitches, options
from sentry.api.serializers import (
    OnboardingTasksSerializer,
    OrganizationSerializer,
    OrganizationWithProjectsAndTeamsSerializer,
    serialize,
)
from sentry.api.serializers.models.organization import (
    OrganizationSerializerResponse,
    OrganizationWithProjectsAndTeamsSerializerResponse,
)
from sentry.auth import access
from sentry.features.base import OrganizationFeature
from sentry.models.deploy import Deploy
from sentry.models.environment import Environment
from sentry.models.options.organization_option import OrganizationOption
from sentry.models.organization import Organization
from sentry.models.organizationonboardingtask import (
    OnboardingTask,
    OnboardingTaskStatus,
    OrganizationOnboardingTask,
)
from sentry.models.releaseprojectenvironment import ReleaseProjectEnvironment
from sentry.replays.models import OrganizationMemberReplayAccess
from sentry.seer.autofix.utils import AGENTIC_TRIAGE_COHORT_OPTION
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers import with_feature
from sentry.testutils.skips import requires_snuba
from sentry.users.models.user import User

pytestmark = [requires_snuba]


def _serialize_organization(
    organization: Organization,
    user: User,
    serializer: OrganizationSerializer,
    access: access.Access,
) -> OrganizationSerializerResponse:
    return cast(
        OrganizationSerializerResponse, serialize(organization, user, serializer, access=access)
    )


def _serialize_organization_with_projects_and_teams(
    organization: Organization,
    user: User,
    serializer: OrganizationWithProjectsAndTeamsSerializer,
    access: access.Access,
) -> OrganizationWithProjectsAndTeamsSerializerResponse:
    return cast(
        OrganizationWithProjectsAndTeamsSerializerResponse,
        serialize(organization, user, serializer, access=access),
    )


granular_scopes = [
    "dashboard:read",
    "dashboard:write",
    "saved_query:read",
    "saved_query:write",
]
# Accepted by endpoints, but no role grants them yet.
ungranted_scopes = [
    "membership:read",
    "membership:write",
    "membership:invite",
    "membership:admin",
]
non_default_owner_scopes = [
    "org:ci",
    "org:tokens",
    "openid",
    "email",
    "profile",
    "project:distribution",
    *ungranted_scopes,
    # Roles grant the scopes in a bundle, not the bundle itself.
    *settings.SENTRY_SCOPE_BUNDLES,
]
default_owner_scopes = frozenset(
    filter(lambda scope: scope not in non_default_owner_scopes, settings.SENTRY_SCOPES)
)


class OrganizationSummarySerializerTest(TestCase):
    def test_simple(self) -> None:
        user = self.create_user()
        organization = self.create_organization(owner=user)

        result = serialize(organization, user)

        assert result["id"] == str(organization.id)
        assert result["features"] == [
            "advanced-search",
            "change-alerts",
            "crash-rate-alerts",
            "custom-symbol-sources",
            "data-forwarding",
            "discover-basic",
            "discover-query",
            "event-attachments",
            "insight-modules",
            "integrations-alert-rule",
            "integrations-chat-unfurl",
            "integrations-codeowners",
            "integrations-enterprise-alert-rule",
            "integrations-enterprise-incident-management",
            "integrations-event-hooks",
            "integrations-incident-management",
            "integrations-issue-basic",
            "integrations-issue-sync",
            "integrations-scm-multi-org",
            "integrations-stacktrace-link",
            "integrations-ticket-rules",
            "integrations-vercel",
            "invite-members",
            "open-membership",
            "relay",
            "session-replay-ui",
            "shared-issues",
            "sso-basic",
            "sso-saml2",
            "team-insights",
            "team-roles",
            "uptime",
        ]

    @with_feature("organizations:flamegraph-attachments")
    def test_flamegraph_feature_is_exposed(self) -> None:
        result = serialize(self.organization, self.user)
        assert "flamegraph-attachments" in result["features"]

    @mock.patch("sentry.features.batch_has")
    def test_organization_batch_has(self, mock_batch: mock.MagicMock) -> None:
        user = self.create_user()
        organization = self.create_organization(owner=user)

        features.add("organizations:test-feature", OrganizationFeature, api_expose=True)
        features.add("organizations:disabled-feature", OrganizationFeature, api_expose=True)
        mock_batch.return_value = {
            f"organization:{organization.id}": {
                "organizations:test-feature": True,
                "organizations:disabled-feature": False,
            }
        }

        result = serialize(organization, user)
        assert "test-feature" in result["features"]
        assert "disabled-feature" not in result["features"]


class OrganizationSerializerTest(TestCase):
    def test_detailed(self) -> None:
        user = self.create_user()
        organization = self.create_organization(owner=user)
        acc = access.from_user(user, organization)

        serializer = OrganizationSerializer()
        result = _serialize_organization(organization, user, serializer, acc)

        assert result["id"] == str(organization.id)
        assert result["role"] == "owner"
        assert result["access"] == sorted(default_owner_scopes)
        assert result["relayPiiConfig"] is None
        assert isinstance(result["orgRoleList"], list)
        assert isinstance(result["teamRoleList"], list)
        assert result["requiresSso"] == acc.requires_sso

    @with_feature("organizations:granular-permission-scopes")
    def test_detailed_with_granular_permission_scopes(self) -> None:
        user = self.create_user()
        organization = self.create_organization(owner=user)
        acc = access.from_user(user, organization)

        serializer = OrganizationSerializer()
        result = _serialize_organization(organization, user, serializer, acc)

        assert result["access"] == sorted(default_owner_scopes | set(granular_scopes))
        for role in result["orgRoleList"]:
            assert set(granular_scopes) <= role["scopes"]

    def test_granular_replay_permissions_without_option(self) -> None:
        user = self.create_user()
        organization = self.create_organization(owner=user)
        acc = access.from_user(user, organization)

        serializer = OrganizationSerializer()
        result = _serialize_organization(organization, user, serializer, acc)

        assert result["hasGranularReplayPermissions"] is False
        assert result["replayAccessMembers"] == []

    def test_granular_replay_permissions_with_option(self) -> None:
        user = self.create_user()
        organization = self.create_organization(owner=user)
        acc = access.from_user(user, organization)

        OrganizationOption.objects.set_value(
            organization=organization,
            key="sentry:granular-replay-permissions",
            value=True,
        )

        serializer = OrganizationSerializer()
        result = _serialize_organization(organization, user, serializer, acc)
        assert result["hasGranularReplayPermissions"] is True
        assert result["replayAccessMembers"] == []

    def test_replay_access_members_not_serialized_without_option(self) -> None:
        user = self.create_user()
        organization = self.create_organization(owner=user)
        member1 = self.create_member(
            organization=organization, user=self.create_user(), role="member"
        )
        member2 = self.create_member(
            organization=organization, user=self.create_user(), role="member"
        )
        OrganizationMemberReplayAccess.objects.create(organizationmember=member1)
        OrganizationMemberReplayAccess.objects.create(organizationmember=member2)
        acc = access.from_user(user, organization)

        serializer = OrganizationSerializer()
        result = _serialize_organization(organization, user, serializer, acc)
        assert set(result["replayAccessMembers"]) == set()

    def test_replay_access_members_serialized_with_option_enabled(self) -> None:
        user = self.create_user()
        organization = self.create_organization(owner=user)
        member1 = self.create_member(
            organization=organization, user=self.create_user(), role="member"
        )
        member2 = self.create_member(
            organization=organization, user=self.create_user(), role="member"
        )
        OrganizationMemberReplayAccess.objects.create(organizationmember=member1)
        OrganizationMemberReplayAccess.objects.create(organizationmember=member2)
        acc = access.from_user(user, organization)

        OrganizationOption.objects.set_value(
            organization=organization,
            key="sentry:granular-replay-permissions",
            value=True,
        )

        serializer = OrganizationSerializer()
        result = _serialize_organization(organization, user, serializer, acc)
        assert result["hasGranularReplayPermissions"] is True
        assert set(result["replayAccessMembers"]) == {member1.user_id, member2.user_id}

    def test_replay_access_members_empty_when_none_set(self) -> None:
        user = self.create_user()
        organization = self.create_organization(owner=user)
        acc = access.from_user(user, organization)

        serializer = OrganizationSerializer()
        result = _serialize_organization(organization, user, serializer, acc)

        assert result["replayAccessMembers"] == []

    def test_experiments_field_defaults_to_empty_dict(self) -> None:
        user = self.create_user()
        organization = self.create_organization(owner=user)
        acc = access.from_user(user, organization)

        serializer = OrganizationSerializer()
        result = _serialize_organization(organization, user, serializer, acc)

        assert result["experiments"] == {}

    def test_org_is_test(self) -> None:
        user = self.create_user()
        organization = self.create_organization(owner=user, is_test=True)
        acc = access.from_user(user, organization)

        serializer = OrganizationSerializer()
        result = _serialize_organization(organization, user, serializer, acc)

        assert result["isTest"] is True

    def test_experiments_field_populated_from_entity_handler(self) -> None:
        user = self.create_user()
        organization = self.create_organization(owner=user)
        acc = access.from_user(user, organization)

        handler = mock.Mock(spec=features.FeatureHandler)
        handler.get_experiment_assignments.return_value = {"experiment-test": "active"}
        handler.batch_has.return_value = None
        handler.has.return_value = None

        features.default_manager.add_entity_handler(handler)
        try:
            serializer = OrganizationSerializer()
            result = _serialize_organization(organization, user, serializer, acc)

            assert result["experiments"] == {"experiment-test": "active"}
        finally:
            features.default_manager._entity_handler = None


class OrganizationSerializerAgenticTriageCohortTest(TestCase):
    def setUp(self) -> None:
        self.user = self.create_user()
        self.organization = self.create_organization(owner=self.user)

    def _cohort(self) -> object:
        acc = access.from_user(self.user, self.organization)
        result = _serialize_organization(
            self.organization, self.user, OrganizationSerializer(), acc
        )
        return result["agenticTriageCohort"]

    def _set_cohort(self, cohort: str) -> None:
        self.organization.update_option(AGENTIC_TRIAGE_COHORT_OPTION, cohort)

    def test_null_without_cohort(self) -> None:
        assert self._cohort() is None

    def test_free_cohort(self) -> None:
        self._set_cohort("free")
        assert self._cohort() == "free"


class OrganizationWithProjectsAndTeamsSerializerTest(TestCase):
    def test_detailed_org_projs_teams(self) -> None:
        # access the test fixtures so they're initialized
        self.team
        self.project
        acc = access.from_user(self.user, self.organization)
        serializer = OrganizationWithProjectsAndTeamsSerializer()
        result = _serialize_organization_with_projects_and_teams(
            self.organization, self.user, serializer, acc
        )

        assert result["id"] == str(self.organization.id)
        assert result["role"] == "owner"
        assert result["access"] == sorted(default_owner_scopes)
        assert result["relayPiiConfig"] is None
        assert len(result["teams"]) == 1
        assert len(result["projects"]) == 1

    def test_disable_last_deploys_killswitch(self) -> None:
        self.team
        self.project
        self.release = self.create_release(self.project)
        self.date = datetime.datetime(2018, 1, 12, 3, 8, 25, tzinfo=datetime.UTC)
        self.environment_1 = Environment.objects.create(
            organization_id=self.organization.id, name="production"
        )
        self.environment_1.add_project(self.project)
        self.environment_1.save()
        deploy = Deploy.objects.create(
            environment_id=self.environment_1.id,
            organization_id=self.organization.id,
            release=self.release,
            date_finished=self.date,
        )
        ReleaseProjectEnvironment.objects.create(
            project_id=self.project.id,
            release_id=self.release.id,
            environment_id=self.environment_1.id,
            last_deploy_id=deploy.id,
        )
        acc = access.from_user(self.user, self.organization)
        serializer = OrganizationWithProjectsAndTeamsSerializer()
        result = _serialize_organization_with_projects_and_teams(
            self.organization, self.user, serializer, acc
        )

        assert result["projects"][0]["latestDeploys"]

        opt_val = killswitches.validate_user_input(
            "api.organization.disable-last-deploys", [{"organization_id": self.organization.id}]
        )
        options.set("api.organization.disable-last-deploys", opt_val)

        result = _serialize_organization_with_projects_and_teams(
            self.organization, self.user, serializer, acc
        )
        assert not result["projects"][0].get("latestDeploys")

        opt_val = killswitches.validate_user_input("api.organization.disable-last-deploys", [])
        options.set("api.organization.disable-last-deploys", opt_val)


class OnboardingTasksSerializerTest(TestCase):
    def test_onboarding_tasks_serializer(self) -> None:
        completion_seen = timezone.now()
        serializer = OnboardingTasksSerializer()
        task = OrganizationOnboardingTask.objects.create(
            organization_id=self.organization.id,
            task=OnboardingTask.FIRST_PROJECT,
            status=OnboardingTaskStatus.COMPLETE,
            user_id=self.user.id,
            completion_seen=completion_seen,
        )

        result = serialize(task, self.user, serializer)
        assert result["task"] == "create_project"
        assert result["status"] == "complete"
        assert result["completionSeen"] == completion_seen
        assert result["data"] == {}


class TrustedRelaySerializer(TestCase):
    def test_trusted_relay_serializer(self) -> None:
        completion_seen = timezone.now()
        serializer = OnboardingTasksSerializer()
        task = OrganizationOnboardingTask.objects.create(
            organization_id=self.organization.id,
            task=OnboardingTask.FIRST_PROJECT,
            status=OnboardingTaskStatus.COMPLETE,
            user_id=self.user.id,
            completion_seen=completion_seen,
        )

        result = serialize(task, self.user, serializer)
        assert result["task"] == "create_project"
        assert result["status"] == "complete"
        assert result["completionSeen"] == completion_seen
        assert result["data"] == {}
