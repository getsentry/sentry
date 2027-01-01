from __future__ import annotations

import re
from base64 import b64encode
from datetime import UTC, datetime, timedelta
from typing import Any, cast
from unittest.mock import MagicMock, patch

import meteorjson as orjson
import pytest
from django.core import mail
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.mail import EmailMessage
from django.db import router
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework import status

from sentry import audit_log
from sentry.api.serializers.models.organization import TrustedRelaySerializer
from sentry.api.utils import generate_locality_url
from sentry.auth.authenticators.recovery_code import RecoveryCodeInterface
from sentry.auth.authenticators.totp import TotpInterface
from sentry.constants import (
    RESERVED_ORGANIZATION_SLUGS,
    SEER_AUTOMATED_RUN_STOPPING_POINT_DEFAULT,
    SEER_DEFAULT_CODING_AGENT_DEFAULT,
    ObjectStatus,
)
from sentry.core.endpoints.organization_details import (
    ERR_NO_2FA,
    ERR_RELAY_DSN_ENDPOINT_INVALID,
    ERR_SSO_ENABLED,
)
from sentry.deletions.models.scheduleddeletion import CellScheduledDeletion
from sentry.hybridcloud.models.outbox import CellOutbox
from sentry.hybridcloud.outbox.category import OutboxCategory, OutboxScope
from sentry.models.auditlogentry import AuditLogEntry
from sentry.models.authprovider import AuthProvider
from sentry.models.avatars.organization_avatar import OrganizationAvatar
from sentry.models.deletedorganization import DeletedOrganization
from sentry.models.options.organization_option import OrganizationOption
from sentry.models.organization import Organization, OrganizationStatus
from sentry.models.organizationmapping import OrganizationMapping
from sentry.models.organizationslugreservation import OrganizationSlugReservation
from sentry.replays.models import OrganizationMemberReplayAccess
from sentry.seer.agent.model_selection import (
    ORG_DEFAULT_CHAT_MODEL_SELECTION_OPTION,
    get_org_default_chat_model_selection,
)
from sentry.signals import project_created
from sentry.silo.safety import unguarded_write
from sentry.testutils.cases import APITestCase, TwoFactorAPITestCase
from sentry.testutils.helpers.features import with_feature
from sentry.testutils.helpers.options import override_options
from sentry.testutils.helpers.seer_chat_models import (
    CHAT_MODEL_OPTIONS,
    DEFAULT_CHAT_MODEL_SELECTION,
)
from sentry.testutils.outbox import outbox_runner
from sentry.testutils.silo import assume_test_silo_mode_of, cell_silo_test, create_test_cells
from sentry.testutils.skips import requires_snuba
from sentry.users.models.authenticator import Authenticator
from sentry.users.models.user import User
from sentry.viewer_context import Actor, ActorType, ViewerContext, encode_viewer_context

pytestmark = [requires_snuba]

# some relay keys
_VALID_RELAY_KEYS = [
    "IbXZDWy8DcGLVoT_Z6-ODALEnsyhKiC_i-0r3azaztQ",
    "CZa3eDblYqBVoxK3O_4fr5WBbUmUVwc6FrRXbOQTPfk",
    "gyKnK-__yfEOweJ95sB1JoqAh6VlS4c_uIwsrrQ4G7E",
    "kSdr7ozq2T3gLg7FehJro2PH_NnNMJrrCslleKGZQd8",
]


def get_trusted_relay_value(organization: Any) -> Any:
    return list(
        OrganizationOption.objects.filter(
            organization=organization,
            key="sentry:trusted-relays",
        )
    )[0].value


class OrganizationDetailsTestBase(APITestCase):
    endpoint = "sentry-api-0-organization-details"

    def setUp(self) -> None:
        super().setUp()
        self.login_as(self.user)


class MockAccess:
    def has_scope(self, scope: str) -> bool:
        # For the "test_as_no_org_read_user" we need a set of scopes that allows GET on the
        # OrganizationDetailsEndpoint to allow high-level access, but without "org:read" scope
        # to cover that branch with test. The scope "org:write" is a good candidate for this.
        if scope == "org:write":
            return True
        return False


cells = create_test_cells("us", "de")


@cell_silo_test(cells=cells, include_monolith_run=True)
class OrganizationDetailsTest(OrganizationDetailsTestBase):
    @property
    def now(self) -> datetime:
        return datetime.now().replace(microsecond=0)

    def test_simple(self) -> None:
        response = self.get_success_response(
            self.organization.slug, qs_params={"include_feature_flags": 1}
        )

        assert response.data["slug"] == self.organization.slug
        assert response.data["links"] == {
            "organizationUrl": f"http://{self.organization.slug}.testserver",
            "regionUrl": generate_locality_url(),
        }
        assert response.data["id"] == str(self.organization.id)
        assert response.data["role"] == "owner"
        assert response.data["orgRole"] == "owner"
        assert len(response.data["teams"]) == 0
        assert len(response.data["projects"]) == 0

    def test_include_feature_flag_query_param(self) -> None:
        response = self.get_success_response(
            self.organization.slug, qs_params={"include_feature_flags": 1}
        )
        assert "features" in response.data

        response = self.get_success_response(self.organization.slug)
        assert "features" not in response.data

    def test_simple_customer_domain(self) -> None:
        HTTP_HOST = f"{self.organization.slug}.testserver"
        response = self.get_success_response(
            self.organization.slug,
            extra_headers={"HTTP_HOST": HTTP_HOST},
            qs_params={"include_feature_flags": 1},
        )

        assert response.data["slug"] == self.organization.slug
        assert response.data["links"] == {
            "organizationUrl": f"http://{self.organization.slug}.testserver",
            "regionUrl": generate_locality_url(),
        }
        assert response.data["id"] == str(self.organization.id)
        assert response.data["role"] == "owner"
        assert response.data["orgRole"] == "owner"
        assert len(response.data["teams"]) == 0
        assert len(response.data["projects"]) == 0

        with self.feature({"system:multi-region": False}):
            HTTP_HOST = f"{self.organization.slug}.testserver"
            response = self.get_success_response(
                self.organization.slug,
                extra_headers={"HTTP_HOST": HTTP_HOST},
                qs_params={"include_feature_flags": 1},
            )

    def test_org_mismatch_customer_domain(self) -> None:
        HTTP_HOST = f"{self.organization.slug}-apples.testserver"
        self.get_error_response(
            self.organization.slug, status_code=404, extra_headers={"HTTP_HOST": HTTP_HOST}
        )

    def test_with_projects(self) -> None:
        # Create non-member team to test response shape
        self.create_team(name="no-member", organization=self.organization)

        # Ensure deleted teams don't come back.
        self.create_team(
            name="deleted",
            organization=self.organization,
            members=[self.user],
            status=ObjectStatus.PENDING_DELETION,
        )

        # Some projects with membership and some without.
        for i in range(2):
            self.create_project(organization=self.organization, teams=[self.team])
        for i in range(2):
            self.create_project(organization=self.organization)

        # Should not show up.
        self.create_project(
            slug="deleted",
            organization=self.organization,
            teams=[self.team],
            status=ObjectStatus.PENDING_DELETION,
        )

        # TODO(dcramer): We need to pare this down. Lots of duplicate queries for membership data.
        # TODO(hybrid-cloud): put this back in
        # expected_queries = 59 if SiloMode.get_current_mode() == SiloMode.MONOLITH else 62

        # with self.assertNumQueries(expected_queries, using="default"):
        response = self.get_success_response(self.organization.slug)

        project_slugs = [p["slug"] for p in response.data["projects"]]
        assert len(project_slugs) == 4
        assert "deleted" not in project_slugs

        team_slugs = [t["slug"] for t in response.data["teams"]]
        assert len(team_slugs) == 2
        assert "deleted" not in team_slugs

    def test_details_no_projects_or_teams(self) -> None:
        # Create non-member team to test response shape
        self.create_team(name="no-member", organization=self.organization)

        for i in range(2):
            self.create_project(organization=self.organization, teams=[self.team])

        response = self.get_success_response(self.organization.slug, qs_params={"detailed": 0})

        assert "projects" not in response.data
        assert "teams" not in response.data

    def test_as_no_org_read_user(self) -> None:
        with patch("sentry.auth.access.Access.has_scope", MockAccess().has_scope):
            response = self.get_success_response(self.organization.slug)

            assert "access" in response.data
            assert "projects" not in response.data
            assert "teams" not in response.data
            assert "orgRoleList" not in response.data

    def test_as_superuser(self) -> None:
        self.superuser = self.create_user(is_superuser=True)
        team = self.create_team(name="appy", organization=self.organization)

        self.login_as(user=self.superuser, superuser=True)
        for i in range(5):
            self.create_project(organization=self.organization, teams=[team])

        response = self.get_success_response(self.organization.slug)
        assert len(response.data["projects"]) == 5
        assert len(response.data["teams"]) == 1

    def get_onboard_tasks(
        self, tasks: list[dict[str, Any]], task_type: str
    ) -> list[dict[str, Any]]:
        return [task for task in tasks if task["task"] == task_type]

    def test_onboarding_tasks(self) -> None:
        response = self.get_success_response(self.organization.slug)
        assert not self.get_onboard_tasks(response.data["onboardingTasks"], "create_project")
        assert response.data["id"] == str(self.organization.id)

        project = self.create_project(organization=self.organization)
        project_created.send(project=project, user=self.user, sender=type(project))

        response = self.get_success_response(self.organization.slug)
        assert self.get_onboard_tasks(response.data["onboardingTasks"], "create_project")

    def test_trusted_relays_info(self) -> None:
        with assume_test_silo_mode_of(AuditLogEntry):
            AuditLogEntry.objects.filter(organization_id=self.organization.id).delete()

        trusted_relays = [
            {
                "publicKey": _VALID_RELAY_KEYS[0],
                "name": "name1",
                "description": "description1",
            },
            {
                "publicKey": _VALID_RELAY_KEYS[1],
                "name": "name2",
                "description": "description2",
            },
        ]

        data = {"trustedRelays": trusted_relays}

        start_time = timezone.now()
        self.get_success_response(self.organization.slug, method="put", **data)
        end_time = timezone.now()
        response = self.get_success_response(self.organization.slug)

        response_data = response.data.get("trustedRelays")

        assert response_data is not None
        assert len(response_data) == len(trusted_relays)

        for i in range(len(trusted_relays)):
            assert response_data[i]["publicKey"] == trusted_relays[i]["publicKey"]
            assert response_data[i]["name"] == trusted_relays[i]["name"]
            assert response_data[i]["description"] == trusted_relays[i]["description"]
            # check that last_modified is in the correct range
            last_modified = datetime.fromisoformat(response_data[i]["lastModified"])
            assert start_time < last_modified < end_time
            # check that created is in the correct range
            created = datetime.fromisoformat(response_data[i]["created"])
            assert start_time < created < end_time

    def test_has_auth_provider(self) -> None:
        response = self.get_success_response(self.organization.slug)
        assert response.data["hasAuthProvider"] is False

        with assume_test_silo_mode_of(AuthProvider):
            AuthProvider.objects.create(organization_id=self.organization.id, provider="dummy")

        response = self.get_success_response(self.organization.slug)
        assert response.data["hasAuthProvider"] is True

    def test_is_dynamically_sampled(self) -> None:
        with self.feature({"organizations:dynamic-sampling": True}):
            with patch(
                "sentry.dynamic_sampling.rules.base.quotas.backend.get_blended_sample_rate",
                return_value=0.5,
            ):
                response = self.get_success_response(self.organization.slug)
                assert response.data["isDynamicallySampled"]
                assert response.data["planSampleRate"] == 0.5

        with self.feature({"organizations:dynamic-sampling": True}):
            with patch(
                "sentry.dynamic_sampling.rules.base.quotas.backend.get_blended_sample_rate",
                return_value=1.0,
            ):
                response = self.get_success_response(self.organization.slug)
                assert not response.data["isDynamicallySampled"]
                assert response.data["planSampleRate"] == 1.0

        with self.feature({"organizations:dynamic-sampling": True}):
            with patch(
                "sentry.dynamic_sampling.rules.base.quotas.backend.get_blended_sample_rate",
                return_value=None,
            ):
                response = self.get_success_response(self.organization.slug)
                assert not response.data["isDynamicallySampled"]
                assert "planSampleRate" not in response.data

        with self.feature({"organizations:dynamic-sampling": False}):
            with patch(
                "sentry.dynamic_sampling.rules.base.quotas.backend.get_blended_sample_rate",
                return_value=None,
            ):
                response = self.get_success_response(self.organization.slug)
                assert not response.data["isDynamicallySampled"]
                assert "planSampleRate" not in response.data

    def test_sensitive_fields_too_long(self) -> None:
        value = 1000 * ["0123456789"] + ["1"]
        resp = self.get_response(self.organization.slug, method="put", sensitiveFields=value)
        assert resp.status_code == 400

    def test_with_avatar_image(self) -> None:
        organization = self.organization
        OrganizationAvatar.objects.create(
            organization_id=organization.id,
            avatar_type=1,  # upload
            file_id=1,
            ident="9fac2ceed9344f2bbfdd1fdacb0ed9b1",
        )
        resp = self.get_response(organization.slug)
        assert resp.status_code == 200
        assert "avatar" in resp.data
        assert resp.data["avatar"]["avatarType"] == "upload"
        assert resp.data["avatar"]["avatarUuid"] == "9fac2ceed9344f2bbfdd1fdacb0ed9b1"
        assert (
            resp.data["avatar"]["avatarUrl"]
            == generate_locality_url()
            + f"/organization-avatar/{organization.slug}/9fac2ceed9344f2bbfdd1fdacb0ed9b1/"
        )

    def test_old_orgs_with_options_do_not_get_onboarding_feature_flag(self) -> None:
        with self.feature("organizations:onboarding"):
            old_date = datetime(2023, 12, 31, tzinfo=UTC)
            old_org = self.create_organization(name="old-org", date_added=old_date, owner=self.user)
            self.login_as(user=self.user)

            OrganizationOption.objects.create(organization_id=old_org.id, key="foo:bar", value=True)

            response = self.get_success_response(
                old_org.slug, qs_params={"include_feature_flags": 1}
            )
            assert "onboarding" not in response.data["features"]

    def test_new_orgs_with_options_get_onboarding_feature_flag(self) -> None:
        with self.feature("organizations:onboarding"):
            newer_date = datetime(2024, 12, 31, tzinfo=UTC)
            new_org = self.create_organization(date_added=newer_date, owner=self.user)
            self.login_as(user=self.user)

            OrganizationOption.objects.create(organization_id=new_org.id, key="foo:bar", value=True)

            response = self.get_success_response(
                new_org.slug, qs_params={"include_feature_flags": 1}
            )
            assert "onboarding" in response.data["features"]

    def test_new_orgs_with_options_do_not_get_onboarding_feature_flag(self) -> None:
        with self.feature("organizations:onboarding"):
            newer_date = datetime(2024, 12, 31, tzinfo=UTC)
            new_org = self.create_organization(date_added=newer_date, owner=self.user)
            self.login_as(user=self.user)

            OrganizationOption.objects.create(
                organization_id=new_org.id, key="onboarding:complete", value=True
            )

            response = self.get_success_response(
                new_org.slug, qs_params={"include_feature_flags": 1}
            )
            assert "onboarding" not in response.data["features"]

    @with_feature("organizations:token-billed-seer-enabled")
    @override_options(CHAT_MODEL_OPTIONS)
    def test_default_seer_chat_model_selection_is_null_until_set(self) -> None:
        response = self.get_success_response(self.organization.slug)
        assert response.data["defaultSeerChatModelSelection"] is None

    @with_feature("organizations:token-billed-seer-enabled")
    def test_default_seer_chat_model_selection_is_null_without_models(self) -> None:
        self.organization.update_option(
            ORG_DEFAULT_CHAT_MODEL_SELECTION_OPTION,
            {"model": "opus-5.5", "reasoning_effort": "high"},
        )
        response = self.get_success_response(self.organization.slug)
        assert response.data["defaultSeerChatModelSelection"] is None

    def test_default_seer_chat_model_selection_hidden_without_token_billing(self) -> None:
        response = self.get_success_response(self.organization.slug)
        assert "defaultSeerChatModelSelection" not in response.data

    @with_feature("organizations:token-billed-seer-enabled")
    @override_options(CHAT_MODEL_OPTIONS)
    def test_stored_chat_model_chat_no_longer_offers_is_null(self) -> None:
        self.organization.update_option(
            ORG_DEFAULT_CHAT_MODEL_SELECTION_OPTION,
            {"model": "sonnet-4.6", "reasoning_effort": "medium"},
        )
        response = self.get_success_response(self.organization.slug)
        assert response.data["defaultSeerChatModelSelection"] is None

    def test_invalid_stored_stopping_point_falls_back_to_default(self) -> None:
        self.organization.update_option("sentry:default_automated_run_stopping_point", "foo-bar")
        response = self.get_success_response(self.organization.slug)
        assert (
            response.data["defaultAutomatedRunStoppingPoint"]
            == SEER_AUTOMATED_RUN_STOPPING_POINT_DEFAULT
        )

    @override_settings(SEER_API_SHARED_SECRET="service-account-secret")
    def test_service_account_has_access_only_to_linked_projects(self) -> None:
        self.organization.flags.allow_joinleave = True
        self.organization.save()
        linked = self.create_project(organization=self.organization, teams=[self.team])
        unlinked = self.create_project(organization=self.organization, teams=[self.team])
        service_account = self.create_service_account(
            organization=self.organization,
            scope_list=["org:read", "project:read"],
            project_ids=[linked.id],
        )
        viewer_context = encode_viewer_context(
            ViewerContext(
                actor=Actor(type=ActorType.SERVICE_ACCOUNT, actor_id=service_account.id),
                organization_id=self.organization.id,
            ),
            key="service-account-secret",
        )

        response = self.client.get(
            reverse(self.endpoint, args=[self.organization.slug]),
            HTTP_X_VIEWER_CONTEXT=viewer_context,
        )

        assert response.status_code == 200, response.content
        projects = {int(project["id"]): project for project in response.data["projects"]}
        assert projects[linked.id]["hasAccess"] is True
        assert projects[linked.id]["isMember"] is False
        assert projects[linked.id]["access"] == ["org:read", "project:read"]
        assert projects[unlinked.id]["hasAccess"] is False
        assert projects[unlinked.id]["access"] == []
        assert [team["hasAccess"] for team in response.data["teams"]] == [False]
        assert response.data["teams"][0]["access"] == []


@cell_silo_test(cells=cells)
class OrganizationUpdateTest(OrganizationDetailsTestBase):
    method = "put"

    def test_simple(self) -> None:
        self.get_success_response(self.organization.slug, name="hello world", slug="foobar")

        org = Organization.objects.get(id=self.organization.id)
        assert org.name == "hello world"
        assert org.slug == "foobar"

    def test_include_feature_flag_query_param(self) -> None:
        response = self.get_success_response(
            self.organization.slug, qs_params={"include_feature_flags": 1}
        )
        assert "features" in response.data

        response = self.get_success_response(self.organization.slug)
        assert "features" not in response.data

    def test_dupe_slug(self) -> None:
        org = self.create_organization(owner=self.user, slug="duplicate")

        self.get_error_response(self.organization.slug, slug=org.slug, status_code=400)

    def test_short_slug(self) -> None:
        self.get_error_response(self.organization.slug, slug="a", status_code=400)

    def test_reserved_slug(self) -> None:
        illegal_slug = list(RESERVED_ORGANIZATION_SLUGS)[0]
        self.get_error_response(self.organization.slug, slug=illegal_slug, status_code=400)

    def test_agent_handoff_slug_is_reserved(self) -> None:
        self.get_error_response(self.organization.slug, slug="agent-handoff", status_code=400)

    def test_valid_slugs(self) -> None:
        valid_slugs = ["santry", "downtown-canada", "1234-foo"]
        for slug in valid_slugs:
            self.organization.refresh_from_db()
            self.get_success_response(self.organization.slug, slug=slug)

    def test_invalid_slugs(self) -> None:
        self.get_error_response(self.organization.slug, slug=" i have whitespace ", status_code=400)
        self.get_error_response(self.organization.slug, slug="foo-bar ", status_code=400)
        self.get_error_response(self.organization.slug, slug="bird-company!", status_code=400)
        self.get_error_response(self.organization.slug, slug="downtown_canada", status_code=400)
        self.get_error_response(self.organization.slug, slug="canada-", status_code=400)
        self.get_error_response(self.organization.slug, slug="-canada", status_code=400)
        self.get_error_response(self.organization.slug, slug="----", status_code=400)
        self.get_error_response(self.organization.slug, slug="1234", status_code=400)
        self.get_error_response(self.organization.slug, slug="I-contain-UPPERCASE", status_code=400)

    def test_upload_avatar(self) -> None:
        data = {
            "avatarType": "upload",
            "avatar": b64encode(self.load_fixture("avatar.jpg")),
        }
        self.get_success_response(self.organization.slug, **data)

        avatar = OrganizationAvatar.objects.get(organization=self.organization)
        assert avatar.get_avatar_type_display() == "upload"
        assert avatar.file_id

    def test_various_options(self) -> None:
        initial = self.organization.get_audit_log_data()
        with assume_test_silo_mode_of(AuditLogEntry):
            AuditLogEntry.objects.filter(organization_id=self.organization.id).delete()

        data = {
            "openMembership": False,
            "isEarlyAdopter": True,
            "allowSuperuserAccess": False,
            "allowMemberInvite": False,
            "hideAiFeatures": True,
            "allowSharedIssues": False,
            "enhancedPrivacy": True,
            "dataScrubber": True,
            "dataScrubberDefaults": True,
            "sensitiveFields": ["password"],
            "eventsMemberAdmin": False,
            "alertsMemberWrite": False,
            "safeFields": ["email"],
            "storeCrashReports": 10,
            "scrubIPAddresses": True,
            "scrapeJavaScript": False,
            "defaultRole": "owner",
            "require2FA": True,
            "allowJoinRequests": False,
            "issueAlertsThreadFlag": False,
            "metricAlertsThreadFlag": False,
            "rollbackEnabled": True,
            "streamlineOnly": None,
        }

        # needed to set require2FA
        interface = TotpInterface()
        with assume_test_silo_mode_of(Authenticator):
            interface.enroll(self.user)
            assert self.user.has_2fa()

        with outbox_runner():
            self.get_success_response(self.organization.slug, **data)

        org = Organization.objects.get(id=self.organization.id)
        assert initial != org.get_audit_log_data()

        assert org.flags.early_adopter
        assert org.flags.prevent_superuser_access
        assert org.flags.disable_member_invite
        assert not org.flags.allow_joinleave
        assert org.flags.disable_shared_issues
        assert org.flags.enhanced_privacy
        assert org.flags.require_2fa
        assert org.default_role == "owner"

        options = {o.key: o.value for o in OrganizationOption.objects.filter(organization=org)}

        assert options.get("sentry:require_scrub_defaults")
        assert options.get("sentry:require_scrub_data")
        assert options.get("sentry:require_scrub_ip_address")
        assert options.get("sentry:sensitive_fields") == ["password"]
        assert options.get("sentry:safe_fields") == ["email"]
        assert options.get("sentry:store_crash_reports") == 10
        assert options.get("sentry:scrape_javascript") is False
        assert options.get("sentry:join_requests") is False
        assert options.get("sentry:events_member_admin") is False

        assert options.get("sentry:rollback_enabled") is True
        assert options.get("sentry:hide_ai_features") is True

        # log created
        with assume_test_silo_mode_of(AuditLogEntry):
            log = AuditLogEntry.objects.get(organization_id=org.id)
        assert audit_log.get(log.event).api_name == "org.edit"
        # org fields & flags
        assert "to {}".format(data["defaultRole"]) in log.data["default_role"]
        assert "to {}".format(data["openMembership"]) in log.data["allow_joinleave"]
        assert "to {}".format(data["isEarlyAdopter"]) in log.data["early_adopter"]
        assert (
            "to {}".format(not data["allowSuperuserAccess"]) in log.data["prevent_superuser_access"]
        )
        assert "to {}".format(not data["allowMemberInvite"]) in log.data["disable_member_invite"]
        assert "to {}".format(data["enhancedPrivacy"]) in log.data["enhanced_privacy"]
        assert "to {}".format(not data["allowSharedIssues"]) in log.data["disable_shared_issues"]
        assert "to {}".format(data["require2FA"]) in log.data["require_2fa"]
        # org options
        assert "to {}".format(data["dataScrubber"]) in log.data["dataScrubber"]
        assert "to {}".format(data["dataScrubberDefaults"]) in log.data["dataScrubberDefaults"]
        assert "to {}".format(data["sensitiveFields"]) in log.data["sensitiveFields"]
        assert "to {}".format(data["safeFields"]) in log.data["safeFields"]
        assert "to {}".format(data["storeCrashReports"]) in log.data["storeCrashReports"]
        assert "to {}".format(data["scrubIPAddresses"]) in log.data["scrubIPAddresses"]
        assert "to {}".format(data["scrapeJavaScript"]) in log.data["scrapeJavaScript"]
        assert "to {}".format(data["allowJoinRequests"]) in log.data["allowJoinRequests"]
        assert "to {}".format(data["eventsMemberAdmin"]) in log.data["eventsMemberAdmin"]
        assert "to {}".format(data["alertsMemberWrite"]) in log.data["alertsMemberWrite"]
        assert "to {}".format(data["hideAiFeatures"]) in log.data["hideAiFeatures"]
        assert "to {}".format(data["issueAlertsThreadFlag"]) in log.data["issueAlertsThreadFlag"]
        assert "to {}".format(data["metricAlertsThreadFlag"]) in log.data["metricAlertsThreadFlag"]

    def test_scm_option_writes_are_silently_ignored(self) -> None:
        """PUT with githubPRBot et al. must not raise; the fields are dropped."""
        OrganizationOption.objects.set_value(
            organization=self.organization, key="sentry:github_pr_bot", value=False
        )

        self.get_success_response(
            self.organization.slug,
            githubPRBot=True,
            githubNudgeInvite=True,
            gitlabPRBot=True,
        )

        options = {
            o.key: o.value
            for o in OrganizationOption.objects.filter(organization=self.organization)
        }
        assert options.get("sentry:github_pr_bot") is False
        assert "sentry:github_nudge_invite" not in options
        assert "sentry:gitlab_pr_bot" not in options

    def test_setting_duplicate_trusted_keys(self) -> None:
        """
        Test that you cannot set duplicated keys

        Try to put the same key twice and check we get an error
        """
        with assume_test_silo_mode_of(AuditLogEntry):
            AuditLogEntry.objects.filter(organization_id=self.organization.id).delete()

        trusted_relays = [
            {
                "publicKey": _VALID_RELAY_KEYS[0],
                "name": "name1",
                "description": "description1",
            },
            {
                "publicKey": _VALID_RELAY_KEYS[1],
                "name": "name2",
                "description": "description2",
            },
            {
                "publicKey": _VALID_RELAY_KEYS[0],
                "name": "name1 2",
                "description": "description1 2",
            },
        ]

        data = {"trustedRelays": trusted_relays}

        response = self.get_error_response(self.organization.slug, status_code=400, **data)

        response_data = response.data.get("trustedRelays")
        assert response_data is not None
        resp_str = orjson.dumps(response_data).decode()
        # check that we have the duplicate key specified somewhere in the error message
        assert resp_str.find(_VALID_RELAY_KEYS[0]) >= 0

    def test_creating_trusted_relays(self) -> None:
        with assume_test_silo_mode_of(AuditLogEntry):
            AuditLogEntry.objects.filter(organization_id=self.organization.id).delete()

        trusted_relays = [
            {
                "publicKey": _VALID_RELAY_KEYS[0],
                "name": "name1",
                "description": "description1",
            },
            {
                "publicKey": _VALID_RELAY_KEYS[1],
                "name": "name2",
                "description": "description2",
            },
        ]

        data = {"trustedRelays": trusted_relays}

        with outbox_runner():
            start_time = timezone.now()
            response = self.get_success_response(self.organization.slug, **data)
            end_time = timezone.now()
            response_data = response.data.get("trustedRelays")

        actual = get_trusted_relay_value(self.organization)
        assert len(actual) == len(trusted_relays)
        assert len(response_data) == len(trusted_relays)

        for i in range(len(actual)):
            assert actual[i]["public_key"] == trusted_relays[i]["publicKey"]
            assert actual[i]["name"] == trusted_relays[i]["name"]
            assert actual[i]["description"] == trusted_relays[i]["description"]
            assert response_data[i]["publicKey"] == trusted_relays[i]["publicKey"]
            assert response_data[i]["name"] == trusted_relays[i]["name"]
            assert response_data[i]["description"] == trusted_relays[i]["description"]
            # check that last_modified is in the correct range
            last_modified = datetime.fromisoformat(actual[i]["last_modified"])
            assert start_time < last_modified < end_time
            assert response_data[i]["lastModified"] == actual[i]["last_modified"]
            # check that created is in the correct range
            created = datetime.fromisoformat(actual[i]["created"])
            assert start_time < created < end_time
            assert response_data[i]["created"] == actual[i]["created"]

        with assume_test_silo_mode_of(AuditLogEntry):
            log = AuditLogEntry.objects.get(organization_id=self.organization.id)
        trusted_relay_log = log.data["trustedRelays"]

        assert trusted_relay_log is not None
        # check that we log a new trusted-relays entry
        assert trusted_relay_log.startswith("to ")
        # check that we have the public keys somewhere in the log message
        assert trusted_relays[0]["publicKey"] in trusted_relay_log
        assert trusted_relays[1]["publicKey"] in trusted_relay_log

    def test_modifying_trusted_relays(self) -> None:
        with assume_test_silo_mode_of(AuditLogEntry):
            AuditLogEntry.objects.filter(organization_id=self.organization.id).delete()

        initial_trusted_relays = [
            {
                "publicKey": _VALID_RELAY_KEYS[0],
                "name": "name1",
                "description": "description1",
            },
            {
                "publicKey": _VALID_RELAY_KEYS[1],
                "name": "name2",
                "description": "description2",
            },
            {
                "publicKey": _VALID_RELAY_KEYS[2],
                "name": "name3",
                "description": "description3",
            },
        ]

        modified_trusted_relays = [
            # key1 was removed
            # key2 is not modified
            {
                "publicKey": _VALID_RELAY_KEYS[1],
                "name": "name2",
                "description": "description2",
            },
            # key3 modified name & desc
            {
                "publicKey": _VALID_RELAY_KEYS[2],
                "name": "name3 modified",
                "description": "description3 modified",
            },
            # key4 is new
            {
                "publicKey": _VALID_RELAY_KEYS[3],
                "name": "name4",
                "description": "description4",
            },
        ]

        initial_settings = {"trustedRelays": initial_trusted_relays}
        changed_settings = {"trustedRelays": modified_trusted_relays}

        with outbox_runner():
            start_time = timezone.now()
            self.get_success_response(self.organization.slug, **initial_settings)
            after_initial = timezone.now()
            self.get_success_response(self.organization.slug, **changed_settings)
            after_final = timezone.now()

        actual = get_trusted_relay_value(self.organization)
        assert len(actual) == len(modified_trusted_relays)

        for i in range(len(actual)):
            assert actual[i]["public_key"] == modified_trusted_relays[i]["publicKey"]
            assert actual[i]["name"] == modified_trusted_relays[i]["name"]
            assert actual[i]["description"] == modified_trusted_relays[i]["description"]

            last_modified = datetime.fromisoformat(actual[i]["last_modified"])
            created = datetime.fromisoformat(actual[i]["created"])
            key = modified_trusted_relays[i]["publicKey"]

            if key == _VALID_RELAY_KEYS[1]:
                # key2 should have not been modified
                assert start_time < created < after_initial
                assert start_time < last_modified < after_initial
            elif key == _VALID_RELAY_KEYS[2]:
                # key3 should have been updated
                assert start_time < created < after_initial
                assert after_initial < last_modified < after_final
            elif key == _VALID_RELAY_KEYS[3]:
                # key4 is new
                assert after_initial < created < after_final
                assert after_initial < last_modified < after_final

        # we should have 2 log messages from the two calls
        with assume_test_silo_mode_of(AuditLogEntry):
            (first_log, second_log) = AuditLogEntry.objects.filter(
                organization_id=self.organization.id
            )
        log_str_1 = first_log.data["trustedRelays"]
        log_str_2 = second_log.data["trustedRelays"]

        assert log_str_1 is not None
        assert log_str_2 is not None

        if log_str_1.startswith("to "):
            modif_log = log_str_2
        else:
            modif_log = log_str_1

        assert modif_log.startswith("from ")
        # check that we have the new public keys somewhere in the modify operation log message
        for i in range(len(modified_trusted_relays)):
            assert modified_trusted_relays[i]["publicKey"] in modif_log

    def test_deleting_trusted_relays(self) -> None:
        with assume_test_silo_mode_of(AuditLogEntry):
            AuditLogEntry.objects.filter(organization_id=self.organization.id).delete()

        initial_trusted_relays = [
            {
                "publicKey": _VALID_RELAY_KEYS[0],
                "name": "name1",
                "description": "description1",
            },
        ]

        initial_settings = {"trustedRelays": initial_trusted_relays}
        changed_settings: dict[str, Any] = {"trustedRelays": []}

        self.get_success_response(self.organization.slug, **initial_settings)
        response = self.get_success_response(self.organization.slug, **changed_settings)

        response_data = response.data.get("trustedRelays")

        actual = get_trusted_relay_value(self.organization)
        assert len(actual) == 0
        assert len(response_data) == 0

    def test_safe_fields_as_string_regression(self) -> None:
        data = {"safeFields": "email"}
        self.get_error_response(self.organization.slug, status_code=400, **data)
        org = Organization.objects.get(id=self.organization.id)

        options = {o.key: o.value for o in OrganizationOption.objects.filter(organization=org)}

        assert not options.get("sentry:safe_fields")

    def test_manager_cannot_set_default_role(self) -> None:
        org = self.create_organization(owner=self.user)
        user = self.create_user("baz@example.com")
        self.create_member(organization=org, user=user, role="manager")
        self.login_as(user=user)

        self.get_success_response(org.slug, **{"defaultRole": "owner"})
        org = Organization.objects.get(id=org.id)

        assert org.default_role == "member"

    def test_empty_string_in_array_safe_fields(self) -> None:
        self.get_error_response(self.organization.slug, status_code=400, **{"safeFields": [""]})
        org = Organization.objects.get(id=self.organization.id)

        options = {o.key: o.value for o in OrganizationOption.objects.filter(organization=org)}

        assert not options.get("sentry:safe_fields")

    def test_empty_string_in_array_sensitive_fields(self) -> None:
        OrganizationOption.objects.set_value(
            self.organization, "sentry:sensitive_fields", ["foobar"]
        )

        self.get_error_response(
            self.organization.slug, status_code=400, **{"sensitiveFields": [""]}
        )
        org = Organization.objects.get(id=self.organization.id)

        options = {o.key: o.value for o in OrganizationOption.objects.filter(organization=org)}

        assert options.get("sentry:sensitive_fields") == ["foobar"]

    def test_empty_sensitive_fields(self) -> None:
        OrganizationOption.objects.set_value(
            self.organization, "sentry:sensitive_fields", ["foobar"]
        )

        self.get_success_response(self.organization.slug, **{"sensitiveFields": []})
        org = Organization.objects.get(id=self.organization.id)

        options = {o.key: o.value for o in OrganizationOption.objects.filter(organization=org)}

        assert not options.get("sentry:sensitive_fields")

    def test_cancel_delete(self) -> None:
        org = self.create_organization(owner=self.user, status=OrganizationStatus.PENDING_DELETION)
        CellScheduledDeletion.schedule(org, days=1)

        self.get_success_response(org.slug, **{"cancelDeletion": True})

        org = Organization.objects.get(id=org.id)
        assert org.status == OrganizationStatus.ACTIVE
        assert not CellScheduledDeletion.objects.filter(
            model_name="Organization", object_id=org.id
        ).exists()

    def test_relay_pii_config(self) -> None:
        value = '{"applications": {"freeform": []}}'
        response = self.get_success_response(self.organization.slug, **{"relayPiiConfig": value})

        assert self.organization.get_option("sentry:relay_pii_config") == value
        assert response.data["relayPiiConfig"] == value

    def test_store_crash_reports_exceeded(self) -> None:
        # Uses a hard-coded number of MAX + 1 for regression testing.
        #
        # DO NOT INCREASE this number without checking the logic in event
        # manager's ``get_stored_crashreports`` function. Increasing this number
        # causes more load on postgres during ingestion.
        data = {"storeCrashReports": 101}

        resp = self.get_error_response(self.organization.slug, status_code=400, **data)
        assert self.organization.get_option("sentry:store_crash_reports") is None
        assert b"storeCrashReports" in resp.content

    def test_rejects_markup_in_organization_name(self) -> None:
        response = self.get_error_response(
            self.organization.slug, name="<b>Example</b>", status_code=400
        )

        assert response.data["name"] == ["Organization name cannot contain a URL or HTML."]

    def test_update_name_with_mapping_and_slug_reservation(self) -> None:
        response = self.get_success_response(self.organization.slug, name="SaNtRy")

        organization_id = response.data["id"]
        org = Organization.objects.get(id=organization_id)
        assert org.name == "SaNtRy"

        with assume_test_silo_mode_of(OrganizationMapping):
            assert OrganizationMapping.objects.filter(
                organization_id=organization_id, name="SaNtRy"
            ).exists()

    def test_update_slug(self) -> None:
        with outbox_runner():
            pass

        with assume_test_silo_mode_of(OrganizationMapping, OrganizationSlugReservation):
            organization_mapping = OrganizationMapping.objects.get(
                organization_id=self.organization.id,
            )
            org_slug_res = OrganizationSlugReservation.objects.get(
                organization_id=self.organization.id, slug=self.organization.slug
            )

        assert organization_mapping.slug == self.organization.slug

        desired_slug = "new-santry"
        self.get_success_response(self.organization.slug, slug=desired_slug)
        self.organization.refresh_from_db()
        assert self.organization.slug == desired_slug

        organization_mapping.refresh_from_db()
        assert organization_mapping.slug == desired_slug
        org_slug_res.refresh_from_db()
        assert org_slug_res.slug == desired_slug

    def test_org_mapping_already_taken(self) -> None:
        self.create_organization(slug="taken")
        res = self.get_error_response(self.organization.slug, slug="taken", status_code=400)
        assert orjson.loads(res.content)["slug"] == ['The slug "taken" is already in use.']

    def test_org_mapping_already_taken_org_in_other_cell(self) -> None:
        de_cell = cells[1]
        assert de_cell.name == "de"

        # Create an org, mapping, and slug reservation. For us to reach the RPC conflict,
        # we need to not have the org record in our database.
        conflict = self.create_organization(slug="taken", cell=de_cell)
        Organization.objects.filter(id=conflict.id).delete()

        res = self.get_error_response(self.organization.slug, slug="taken", status_code=400)
        assert orjson.loads(res.content)["slug"] == [
            'The slug "taken" is in use by another organization.'
        ]

    def test_ingest_through_trusted_relays_only_option(self) -> None:
        # by default option is not set
        assert self.organization.get_option("sentry:ingest-through-trusted-relays-only") is None

        data = {"ingestThroughTrustedRelaysOnly": "enabled"}
        self.get_success_response(self.organization.slug, **data)
        assert (
            self.organization.get_option("sentry:ingest-through-trusted-relays-only") == "enabled"
        )

        data = {"ingestThroughTrustedRelaysOnly": "invalid"}
        self.get_error_response(self.organization.slug, status_code=400, **data)

    def test_get_ingest_through_trusted_relays_only_option(self) -> None:
        response = self.get_success_response(self.organization.slug)
        assert response.data["ingestThroughTrustedRelaysOnly"] == "disabled"

    def test_relay_dsn_endpoint_returned_when_set(self) -> None:
        self.organization.update_option(
            "sentry:relay_dsn_endpoint", "https://relay.example.com/ingest"
        )

        response = self.get_success_response(self.organization.slug)

        assert response.data["relayDsnEndpoint"] == "https://relay.example.com/ingest"

    def test_relay_dsn_endpoint_accepts_valid_write(self) -> None:
        response = self.get_success_response(
            self.organization.slug,
            relayDsnEndpoint="https://relay.example.com/ingest/",
        )

        assert self.organization.get_option("sentry:relay_dsn_endpoint") == (
            "https://relay.example.com/ingest"
        )
        assert response.data["relayDsnEndpoint"] == "https://relay.example.com/ingest"

    def test_relay_dsn_endpoint_blank_clears_value(self) -> None:
        self.organization.update_option(
            "sentry:relay_dsn_endpoint", "https://relay.example.com/ingest"
        )

        response = self.get_success_response(self.organization.slug, relayDsnEndpoint="")

        assert self.organization.get_option("sentry:relay_dsn_endpoint") is None
        assert response.data["relayDsnEndpoint"] is None

    def test_relay_dsn_endpoint_null_clears_value(self) -> None:
        self.organization.update_option(
            "sentry:relay_dsn_endpoint", "https://relay.example.com/ingest"
        )

        response = self.get_success_response(self.organization.slug, relayDsnEndpoint=None)

        assert self.organization.get_option("sentry:relay_dsn_endpoint") is None
        assert response.data["relayDsnEndpoint"] is None

    def test_relay_dsn_endpoint_rejects_invalid_url(self) -> None:
        relay_dsn_endpoints = [
            "relay.example.com",
            "https:///relay",
            "ftp://relay.example.com",
            "https://user:password@relay.example.com",
            "https://relay.example.com?foo=bar",
            "https://relay.example.com#fragment",
        ]

        for relay_dsn_endpoint in relay_dsn_endpoints:
            with self.subTest(relay_dsn_endpoint=relay_dsn_endpoint):
                response = self.get_error_response(
                    self.organization.slug,
                    status_code=400,
                    relayDsnEndpoint=relay_dsn_endpoint,
                )

                assert response.data["relayDsnEndpoint"] == [ERR_RELAY_DSN_ENDPOINT_INVALID]

    def test_default_autofix_automation_tuning(self) -> None:
        data = {"defaultAutofixAutomationTuning": "high"}
        self.get_success_response(self.organization.slug, **data)
        assert self.organization.get_option("sentry:default_autofix_automation_tuning") == "high"

    def test_default_seer_scanner_automation(self) -> None:
        data = {"defaultSeerScannerAutomation": True}
        self.get_success_response(self.organization.slug, **data)
        assert self.organization.get_option("sentry:default_seer_scanner_automation") is True

    def test_enabled_console_platforms_present_in_response(self) -> None:
        response = self.get_success_response(self.organization.slug)
        assert "enabledConsolePlatforms" in response.data
        assert response.data["enabledConsolePlatforms"] == []

    def test_enabled_console_platforms_no_staff_member(self) -> None:
        data = {"enabledConsolePlatforms": ["playstation", "xbox"]}
        response = self.get_error_response(self.organization.slug, status_code=400, **data)
        assert response.data["enabledConsolePlatforms"] == [
            "Only staff members can toggle console platforms."
        ]

    def test_enabled_console_platforms_multiple_platforms_parameter(self) -> None:
        staff_user = self.create_user(is_staff=True)
        self.create_member(organization=self.organization, user=staff_user, role="owner")
        self.login_as(user=staff_user, staff=True)

        data = {"enabledConsolePlatforms": ["playstation", "xbox"]}
        self.get_success_response(self.organization.slug, **data)
        enabled_platforms = self.organization.get_option("sentry:enabled_console_platforms")
        assert len(enabled_platforms) == 2 and set(enabled_platforms) == {"playstation", "xbox"}

        with outbox_runner():
            pass

        with assume_test_silo_mode_of(AuditLogEntry):
            audit_entry = AuditLogEntry.objects.get(
                event=audit_log.get_event_id("ORG_CONSOLE_PLATFORM_EDIT")
            )
            audit_log_event = audit_log.get(audit_entry.event)
            assert audit_log_event.render(audit_entry) == "Enabled platforms: PlayStation, Xbox"

            # Verify console platforms are NOT in the main ORG_EDIT audit log
            # (Since this test only changes console platforms, there should be no ORG_EDIT log)
            org_edit_logs = AuditLogEntry.objects.filter(
                organization_id=self.organization.id, event=audit_log.get_event_id("ORG_EDIT")
            )
            assert org_edit_logs.count() == 0

    def test_enabled_console_platforms_empty_platforms_parameter(self) -> None:
        staff_user = self.create_user(is_staff=True)
        self.create_member(organization=self.organization, user=staff_user, role="owner")
        self.login_as(user=staff_user, staff=True)

        self.organization.update_option(
            "sentry:enabled_console_platforms", ["playstation", "nintendo-switch"]
        )

        data: dict[str, list[str]] = {"enabledConsolePlatforms": []}
        self.get_success_response(self.organization.slug, **data)
        enabled_platforms = self.organization.get_option("sentry:enabled_console_platforms")
        assert enabled_platforms == []

        with outbox_runner():
            pass

        with assume_test_silo_mode_of(AuditLogEntry):
            audit_entry = AuditLogEntry.objects.get(
                event=audit_log.get_event_id("ORG_CONSOLE_PLATFORM_EDIT")
            )
            audit_log_event = audit_log.get(audit_entry.event)
            assert (
                audit_log_event.render(audit_entry)
                == "Disabled platforms: Nintendo Switch, PlayStation"
            )

    def test_enabled_console_platforms_duplicate_platform_parameter(self) -> None:
        staff_user = self.create_user(is_staff=True)
        self.create_member(organization=self.organization, user=staff_user, role="owner")
        self.login_as(user=staff_user, staff=True)

        data = {"enabledConsolePlatforms": ["playstation", "playstation"]}
        self.get_success_response(self.organization.slug, **data)
        enabled_platforms = self.organization.get_option("sentry:enabled_console_platforms")
        assert enabled_platforms == ["playstation"]

        with outbox_runner():
            pass

        with assume_test_silo_mode_of(AuditLogEntry):
            audit_entry = AuditLogEntry.objects.get(
                event=audit_log.get_event_id("ORG_CONSOLE_PLATFORM_EDIT")
            )
            audit_log_event = audit_log.get(audit_entry.event)
            assert audit_log_event.render(audit_entry) == "Enabled platforms: PlayStation"

    def test_enabled_and_disabled_console_platforms(self) -> None:
        staff_user = self.create_user(is_staff=True)
        self.create_member(organization=self.organization, user=staff_user, role="owner")
        self.login_as(user=staff_user, staff=True)

        self.organization.update_option("sentry:enabled_console_platforms", ["nintendo-switch"])

        data = {"enabledConsolePlatforms": ["playstation", "xbox"]}
        self.get_success_response(self.organization.slug, **data)
        enabled_platforms = self.organization.get_option("sentry:enabled_console_platforms")
        assert set(enabled_platforms) == {"playstation", "xbox"}

        with outbox_runner():
            pass

        with assume_test_silo_mode_of(AuditLogEntry):
            audit_entry = AuditLogEntry.objects.get(
                event=audit_log.get_event_id("ORG_CONSOLE_PLATFORM_EDIT")
            )
            audit_log_event = audit_log.get(audit_entry.event)
            assert (
                audit_log_event.render(audit_entry)
                == "Enabled platforms: PlayStation, Xbox; Disabled platforms: Nintendo Switch"
            )

    @patch(
        "sentry.tasks.console_platform_cleanup.remove_inaccessible_console_platform_sources.delay"
    )
    def test_console_platform_revocation_dispatches_cleanup_task(
        self, mock_cleanup_task: MagicMock
    ) -> None:
        """Revoking console platforms dispatches the cleanup task with remaining platforms"""
        staff_user = self.create_user(is_staff=True)
        self.create_member(organization=self.organization, user=staff_user, role="owner")
        self.login_as(user=staff_user, staff=True)

        self.organization.update_option(
            "sentry:enabled_console_platforms", ["playstation", "nintendo-switch"]
        )

        data = {"enabledConsolePlatforms": ["playstation"]}
        self.get_success_response(self.organization.slug, **data)

        mock_cleanup_task.assert_called_once_with(self.organization.id, ["playstation"])

    @patch(
        "sentry.tasks.console_platform_cleanup.remove_inaccessible_console_platform_sources.delay"
    )
    def test_console_platform_addition_does_not_dispatch_cleanup_task(
        self, mock_cleanup_task: MagicMock
    ) -> None:
        """Adding console platforms without revoking any does not dispatch the cleanup task"""
        staff_user = self.create_user(is_staff=True)
        self.create_member(organization=self.organization, user=staff_user, role="owner")
        self.login_as(user=staff_user, staff=True)

        data = {"enabledConsolePlatforms": ["playstation", "xbox"]}
        self.get_success_response(self.organization.slug, **data)

        mock_cleanup_task.assert_not_called()

    @patch(
        "sentry.tasks.console_platform_cleanup.remove_inaccessible_console_platform_sources.delay"
    )
    def test_console_platform_revoke_all_dispatches_cleanup_task(
        self, mock_cleanup_task: MagicMock
    ) -> None:
        """Revoking all console platforms dispatches the cleanup task with empty list"""
        staff_user = self.create_user(is_staff=True)
        self.create_member(organization=self.organization, user=staff_user, role="owner")
        self.login_as(user=staff_user, staff=True)

        self.organization.update_option(
            "sentry:enabled_console_platforms", ["playstation", "nintendo-switch"]
        )

        data: dict[str, list[str]] = {"enabledConsolePlatforms": []}
        self.get_success_response(self.organization.slug, **data)

        mock_cleanup_task.assert_called_once_with(self.organization.id, [])

    def test_agentic_triage_cohort_default_none(self) -> None:
        response = self.get_success_response(self.organization.slug)
        assert response.data["storedAgenticTriageCohort"] is None

    def test_agentic_triage_cohort_no_staff_member(self) -> None:
        response = self.get_error_response(
            self.organization.slug, status_code=400, storedAgenticTriageCohort="free"
        )
        assert response.data["storedAgenticTriageCohort"] == [
            "Only staff members can change the agentic triage cohort."
        ]
        assert self.organization.get_option("sentry:agentic-triage-cohort") is None

    def test_agentic_triage_cohort_staff_can_set_and_clear(self) -> None:
        staff_user = self.create_user(is_staff=True)
        self.create_member(organization=self.organization, user=staff_user, role="owner")
        self.login_as(user=staff_user, staff=True)

        response = self.get_success_response(
            self.organization.slug, storedAgenticTriageCohort="seat"
        )
        assert response.data["storedAgenticTriageCohort"] == "seat"
        assert self.organization.get_option("sentry:agentic-triage-cohort") == "seat"

        response = self.get_success_response(self.organization.slug, storedAgenticTriageCohort=None)
        assert response.data["storedAgenticTriageCohort"] is None
        assert self.organization.get_option("sentry:agentic-triage-cohort") is None

    def test_agentic_triage_cohort_invalid_value(self) -> None:
        staff_user = self.create_user(is_staff=True)
        self.create_member(organization=self.organization, user=staff_user, role="owner")
        self.login_as(user=staff_user, staff=True)

        self.get_error_response(
            self.organization.slug, status_code=400, storedAgenticTriageCohort="enterprise"
        )

    def test_enable_seer_coding_default_true(self) -> None:
        response = self.get_success_response(self.organization.slug)
        assert response.data["enableSeerCoding"] is True

    def test_enable_seer_coding_can_be_disabled(self) -> None:
        data = {"enableSeerCoding": False}
        self.get_success_response(self.organization.slug, **data)

        assert self.organization.get_option("sentry:enable_seer_coding") is False

    def test_enable_seer_coding_can_be_enabled(self) -> None:
        # First disable it
        self.organization.update_option("sentry:enable_seer_coding", False)

        data = {"enableSeerCoding": True}
        self.get_success_response(self.organization.slug, **data)

        assert self.organization.get_option("sentry:enable_seer_coding") is True

    def test_default_coding_agent_default(self) -> None:
        response = self.get_success_response(self.organization.slug)
        assert response.data["defaultCodingAgent"] == SEER_DEFAULT_CODING_AGENT_DEFAULT

    def test_default_coding_agent_can_be_set_to_seer(self) -> None:
        data = {"defaultCodingAgent": "seer"}
        response = self.get_success_response(self.organization.slug, **data)
        assert self.organization.get_option("sentry:seer_default_coding_agent") == "seer"
        assert response.data["defaultCodingAgent"] == "seer"

    def test_default_coding_agent_can_be_set_to_cursor(self) -> None:
        for value in ("cursor", "cursor_background_agent"):
            data = {"defaultCodingAgent": value}
            response = self.get_success_response(self.organization.slug, **data)
            assert (
                self.organization.get_option("sentry:seer_default_coding_agent")
                == "cursor_background_agent"
            )
            assert response.data["defaultCodingAgent"] == "cursor_background_agent"

    def test_default_coding_agent_can_be_set_to_claude(self) -> None:
        for value in ("claude_code", "claude_code_agent"):
            data = {"defaultCodingAgent": value}
            response = self.get_success_response(self.organization.slug, **data)
            assert (
                self.organization.get_option("sentry:seer_default_coding_agent")
                == "claude_code_agent"
            )
            assert response.data["defaultCodingAgent"] == "claude_code_agent"

    def test_default_coding_agent_none_casts_to_seer(self) -> None:
        data = {"defaultCodingAgent": None}
        response = self.get_success_response(self.organization.slug, **data)
        assert self.organization.get_option("sentry:seer_default_coding_agent") == "seer"
        assert response.data["defaultCodingAgent"] == "seer"

    def test_default_coding_agent_none_resets_to_seer(self) -> None:
        self.organization.update_option(
            "sentry:seer_default_coding_agent", "cursor_background_agent"
        )
        data = {"defaultCodingAgent": None}
        response = self.get_success_response(self.organization.slug, **data)
        assert self.organization.get_option("sentry:seer_default_coding_agent") == "seer"
        assert response.data["defaultCodingAgent"] == "seer"

    def test_default_coding_agent_rejects_invalid_choice(self) -> None:
        data = {"defaultCodingAgent": "invalid_agent"}
        self.get_error_response(self.organization.slug, status_code=400, **data)

    def test_default_coding_agent_writing_default_value_stores_but_skips_audit_log(
        self,
    ) -> None:
        # Sending the default value does not produce an audit log entry (by design:
        # the ORG_OPTIONS loop only audits writes that differ from the default).
        with assume_test_silo_mode_of(AuditLogEntry):
            AuditLogEntry.objects.filter(organization_id=self.organization.id).delete()

        data = {"defaultCodingAgent": SEER_DEFAULT_CODING_AGENT_DEFAULT}
        self.get_success_response(self.organization.slug, **data)

        assert (
            self.organization.get_option("sentry:seer_default_coding_agent")
            == SEER_DEFAULT_CODING_AGENT_DEFAULT
        )
        with assume_test_silo_mode_of(AuditLogEntry):
            assert not AuditLogEntry.objects.filter(organization_id=self.organization.id).exists()

    def test_default_coding_agent_integration_id_default_none(self) -> None:
        response = self.get_success_response(self.organization.slug)
        assert response.data["defaultCodingAgentIntegrationId"] is None

    def test_default_coding_agent_integration_id_can_be_set(self) -> None:
        integration = self.create_integration(
            organization=self.organization, provider="github", external_id="test-ext-id"
        )
        data = {"defaultCodingAgentIntegrationId": integration.id}
        response = self.get_success_response(self.organization.slug, **data)
        assert (
            self.organization.get_option("sentry:seer_default_coding_agent_integration_id")
            == integration.id
        )
        assert response.data["defaultCodingAgentIntegrationId"] == str(integration.id)

    def test_default_coding_agent_integration_id_rejects_foreign_org(self) -> None:
        other_org = self.create_organization()
        integration = self.create_integration(
            organization=other_org, provider="github", external_id="other-ext-id"
        )
        data = {"defaultCodingAgentIntegrationId": integration.id}
        self.get_error_response(self.organization.slug, status_code=400, **data)

    def test_default_coding_agent_integration_id_rejects_nonexistent_id(self) -> None:
        data = {"defaultCodingAgentIntegrationId": 99999999}
        self.get_error_response(self.organization.slug, status_code=400, **data)

    def test_default_coding_agent_integration_id_coerces_string_input(self) -> None:
        integration = self.create_integration(
            organization=self.organization, provider="github", external_id="test-ext-id-str"
        )
        data = {"defaultCodingAgentIntegrationId": str(integration.id)}
        response = self.get_success_response(self.organization.slug, **data)
        assert (
            self.organization.get_option("sentry:seer_default_coding_agent_integration_id")
            == integration.id
        )
        assert response.data["defaultCodingAgentIntegrationId"] == str(integration.id)

    def test_default_coding_agent_integration_id_null_on_first_write_create_path(self) -> None:
        # Tests the create path (no OrganizationOption row exists yet): sending null
        # must store null rather than crashing via int(None).
        data = {"defaultCodingAgentIntegrationId": None}
        response = self.get_success_response(self.organization.slug, **data)
        assert (
            self.organization.get_option("sentry:seer_default_coding_agent_integration_id") is None
        )
        assert response.data["defaultCodingAgentIntegrationId"] is None

    def test_default_automated_run_stopping_point_default(self) -> None:
        response = self.get_success_response(self.organization.slug)
        assert (
            response.data["defaultAutomatedRunStoppingPoint"]
            == SEER_AUTOMATED_RUN_STOPPING_POINT_DEFAULT
        )

    def test_default_automated_run_stopping_point_can_be_set(self) -> None:
        for choice in ("code_changes", "open_pr", "root_cause"):
            with self.subTest(choice=choice):
                data = {"defaultAutomatedRunStoppingPoint": choice}
                response = self.get_success_response(self.organization.slug, **data)
                assert response.data["defaultAutomatedRunStoppingPoint"] == choice

    @patch("sentry.seer.autofix.utils.is_seer_seat_based_tier_enabled", return_value=True)
    def test_default_automated_run_stopping_point_rejects_invalid(
        self, mock_seat_based: MagicMock
    ) -> None:
        for invalid in ("solution", "invalid_point"):
            with self.subTest(value=invalid):
                data = {"defaultAutomatedRunStoppingPoint": invalid}
                self.get_error_response(self.organization.slug, status_code=400, **data)

    @with_feature("organizations:token-billed-seer-enabled")
    @override_options(CHAT_MODEL_OPTIONS)
    def test_default_seer_chat_model_selection_can_be_set(self) -> None:
        pick = {"model": "opus-5.5", "reasoning_effort": "xhigh"}
        response = self.get_success_response(
            self.organization.slug, defaultSeerChatModelSelection=pick
        )
        assert response.data["defaultSeerChatModelSelection"] == pick
        assert self.organization.get_option(ORG_DEFAULT_CHAT_MODEL_SELECTION_OPTION) == pick

        # A second write updates the stored option rather than creating it.
        pick = {"model": "haiku-5.5", "reasoning_effort": "low"}
        response = self.get_success_response(
            self.organization.slug, defaultSeerChatModelSelection=pick
        )
        assert response.data["defaultSeerChatModelSelection"] == pick
        assert self.organization.get_option(ORG_DEFAULT_CHAT_MODEL_SELECTION_OPTION) == pick

    @with_feature("organizations:token-billed-seer-enabled")
    @override_options(CHAT_MODEL_OPTIONS)
    def test_default_seer_chat_model_selection_can_be_cleared(self) -> None:
        self.get_success_response(
            self.organization.slug,
            defaultSeerChatModelSelection={"model": "haiku-5.5", "reasoning_effort": "low"},
        )

        response = self.get_success_response(
            self.organization.slug, defaultSeerChatModelSelection=None
        )

        assert response.data["defaultSeerChatModelSelection"] is None
        assert self.organization.get_option(ORG_DEFAULT_CHAT_MODEL_SELECTION_OPTION) is None
        assert (
            get_org_default_chat_model_selection(self.organization) == DEFAULT_CHAT_MODEL_SELECTION
        )

    @with_feature("organizations:token-billed-seer-enabled")
    @override_options(CHAT_MODEL_OPTIONS)
    def test_first_default_seer_chat_model_selection_is_audited(self) -> None:
        with assume_test_silo_mode_of(AuditLogEntry):
            AuditLogEntry.objects.filter(organization_id=self.organization.id).delete()

        with outbox_runner():
            self.get_success_response(
                self.organization.slug, defaultSeerChatModelSelection=DEFAULT_CHAT_MODEL_SELECTION
            )

        with assume_test_silo_mode_of(AuditLogEntry):
            log = AuditLogEntry.objects.get(organization_id=self.organization.id)
        assert "defaultSeerChatModelSelection" in log.data

    @override_options(CHAT_MODEL_OPTIONS)
    def test_default_seer_chat_model_selection_requires_token_billing(self) -> None:
        response = self.get_error_response(
            self.organization.slug,
            status_code=400,
            defaultSeerChatModelSelection={"model": "opus-5.5", "reasoning_effort": "max"},
        )
        assert "defaultSeerChatModelSelection" in response.data
        assert self.organization.get_option(ORG_DEFAULT_CHAT_MODEL_SELECTION_OPTION) is None

    @with_feature("organizations:token-billed-seer-enabled")
    @override_options(CHAT_MODEL_OPTIONS)
    def test_default_seer_chat_model_selection_rejects_model_chat_does_not_offer(self) -> None:
        response = self.get_error_response(
            self.organization.slug,
            status_code=400,
            defaultSeerChatModelSelection={"model": "gpt-6", "reasoning_effort": "low"},
        )
        assert "model" in response.data["defaultSeerChatModelSelection"]
        assert self.organization.get_option(ORG_DEFAULT_CHAT_MODEL_SELECTION_OPTION) is None

    @with_feature("organizations:token-billed-seer-enabled")
    @override_options(
        {
            "seer.chat.models": [
                {"alias": "tiny-1", "label": "Tiny 1", "efforts": ["low"], "default_effort": "low"}
            ]
        }
    )
    def test_default_seer_chat_model_selection_rejects_effort_model_lacks(self) -> None:
        response = self.get_error_response(
            self.organization.slug,
            status_code=400,
            defaultSeerChatModelSelection={"model": "tiny-1", "reasoning_effort": "max"},
        )
        assert "reasoning_effort" in response.data["defaultSeerChatModelSelection"]
        assert self.organization.get_option(ORG_DEFAULT_CHAT_MODEL_SELECTION_OPTION) is None

    @with_feature("organizations:token-billed-seer-enabled")
    @override_options(CHAT_MODEL_OPTIONS)
    def test_default_seer_chat_model_selection_rejects_missing_effort(self) -> None:
        response = self.get_error_response(
            self.organization.slug,
            status_code=400,
            defaultSeerChatModelSelection={"model": "opus-5.5"},
        )
        assert "reasoning_effort" in response.data["defaultSeerChatModelSelection"]
        assert self.organization.get_option(ORG_DEFAULT_CHAT_MODEL_SELECTION_OPTION) is None

    @with_feature("organizations:token-billed-seer-enabled")
    @override_options(CHAT_MODEL_OPTIONS)
    def test_default_seer_chat_model_selection_rejects_empty_selection(self) -> None:
        response = self.get_error_response(
            self.organization.slug, status_code=400, defaultSeerChatModelSelection={}
        )
        assert "model" in response.data["defaultSeerChatModelSelection"]
        assert self.organization.get_option(ORG_DEFAULT_CHAT_MODEL_SELECTION_OPTION) is None

    def test_default_coding_agent_integration_id_can_be_cleared(self) -> None:
        self.organization.update_option("sentry:seer_default_coding_agent_integration_id", 123)
        data = {"defaultCodingAgentIntegrationId": None}
        response = self.get_success_response(self.organization.slug, **data)
        assert (
            self.organization.get_option("sentry:seer_default_coding_agent_integration_id") is None
        )
        assert response.data["defaultCodingAgentIntegrationId"] is None

    @with_feature("organizations:investigations-first-class-slack")
    def test_seer_investigation_slack_channel_id_can_be_set_and_cleared(self) -> None:
        response = self.get_success_response(
            self.organization.slug, seerInvestigationSlackChannelId="C123"
        )

        assert response.data["seerInvestigationSlackChannelId"] == "C123"
        assert self.organization.get_option("sentry:first_class_slack_seer_channel") == "C123"

        response = self.get_success_response(
            self.organization.slug, seerInvestigationSlackChannelId=None
        )

        assert response.data["seerInvestigationSlackChannelId"] is None

    def test_seer_investigation_slack_channel_id_needs_the_feature_but_can_always_be_cleared(
        self,
    ) -> None:
        self.organization.update_option("sentry:first_class_slack_seer_channel", "C123")

        self.get_error_response(
            self.organization.slug, status_code=400, seerInvestigationSlackChannelId="C456"
        )
        response = self.get_success_response(
            self.organization.slug, seerInvestigationSlackChannelId=None
        )

        assert response.data["seerInvestigationSlackChannelId"] is None

    @with_feature("organizations:investigations-first-class-slack")
    @patch(
        "sentry.integrations.slack.default_channel.get_slack_entity_info",
        return_value={"channel": {"name": "alerts"}},
    )
    def test_default_slack_channel_can_be_set_and_cleared(self, mock_info: MagicMock) -> None:
        integration = self.create_integration(
            organization=self.organization, provider="slack", external_id="TSLACK"
        )

        response = self.get_success_response(
            self.organization.slug,
            defaultSlackChannel={"integrationId": integration.id, "channelId": "C123"},
        )

        channel = {
            "integrationId": str(integration.id),
            "channelId": "C123",
            "channelName": "alerts",
        }
        assert response.data["defaultSlackChannel"] == channel
        assert self.organization.get_option("sentry:default_channel:slack") == {
            "integration_id": integration.id,
            "channel_id": "C123",
            "channel_name": "alerts",
        }
        mock_info.assert_called_once_with(integration_id=integration.id, input_id="C123")

        response = self.get_success_response(self.organization.slug, defaultSlackChannel=None)

        assert response.data["defaultSlackChannel"] is None
        assert self.organization.get_option("sentry:default_channel:slack") is None

    @with_feature("organizations:investigations-first-class-slack")
    @patch("sentry.integrations.slack.default_channel.get_slack_entity_info")
    def test_default_slack_channel_must_be_a_channel_of_a_slack_install(
        self, mock_info: MagicMock
    ) -> None:
        slack = self.create_integration(
            organization=self.organization, provider="slack", external_id="TSLACK"
        )
        github = self.create_integration(
            organization=self.organization, provider="github", external_id="github"
        )
        other_org_slack = self.create_integration(
            organization=self.create_organization(), provider="slack", external_id="TOTHER"
        )

        for integration_id in (github.id, other_org_slack.id, 0):
            response = self.get_error_response(
                self.organization.slug,
                status_code=400,
                defaultSlackChannel={"integrationId": integration_id, "channelId": "C123"},
            )
            assert response.data["defaultSlackChannel"]["integrationId"] == (
                "Slack integration not found."
            )
        response = self.get_error_response(
            self.organization.slug,
            status_code=400,
            defaultSlackChannel={"integrationId": slack.id, "channelId": "U123"},
        )
        assert response.data["defaultSlackChannel"]["channelId"] == "Choose a channel, not a user."
        self.get_error_response(
            self.organization.slug, status_code=400, defaultSlackChannel={"channelId": "C123"}
        )
        mock_info.assert_not_called()

        mock_info.side_effect = DjangoValidationError("Channel not found. Invalid ID provided.")
        response = self.get_error_response(
            self.organization.slug,
            status_code=400,
            defaultSlackChannel={"integrationId": slack.id, "channelId": "C404"},
        )
        assert response.data["defaultSlackChannel"]["channelId"] == (
            "Channel not found. Invalid ID provided."
        )
        assert self.organization.get_option("sentry:default_channel:slack") is None

    @with_feature("organizations:investigations-first-class-slack")
    @patch(
        "sentry.integrations.slack.default_channel.get_slack_entity_info",
        return_value={"channel": {"name": "alerts"}},
    )
    def test_default_slack_channels_stay_in_one_workspace(self, mock_info: MagicMock) -> None:
        slack = self.create_integration(
            organization=self.organization, provider="slack", external_id="TSLACK"
        )
        other = self.create_integration(
            organization=self.organization, provider="slack", external_id="TOTHER"
        )
        self.organization.update_option(
            "sentry:default_channel:slack",
            {"integration_id": other.id, "channel_id": "C1", "channel_name": "a"},
        )

        # Replacing the organization's own channel moves it to this workspace.
        self.get_success_response(
            self.organization.slug,
            defaultSlackChannel={"integrationId": slack.id, "channelId": "C123"},
        )

        self.project.update_option(
            "sentry:default_channel:slack",
            {"integration_id": other.id, "channel_id": "C2", "channel_name": "b"},
        )
        response = self.get_error_response(
            self.organization.slug,
            status_code=400,
            defaultSlackChannel={"integrationId": slack.id, "channelId": "C456"},
        )
        assert "Another Slack workspace" in response.data["defaultSlackChannel"]["integrationId"]

    def test_default_slack_channel_needs_the_feature(self) -> None:
        channel = {"integration_id": 1, "channel_id": "C123", "channel_name": "alerts"}
        self.organization.update_option("sentry:default_channel:slack", channel)

        for value in ({"integrationId": 1, "channelId": "C456"}, None):
            self.get_error_response(
                self.organization.slug, status_code=400, defaultSlackChannel=value
            )
        response = self.get_success_response(self.organization.slug, name="New name")

        assert "defaultSlackChannel" not in response.data
        assert self.organization.get_option("sentry:default_channel:slack") == channel

    def test_granular_replay_permissions_flag_set(self) -> None:
        with assume_test_silo_mode_of(AuditLogEntry):
            AuditLogEntry.objects.filter(organization_id=self.organization.id).delete()

        data = {"hasGranularReplayPermissions": True}
        with outbox_runner():
            self.get_success_response(self.organization.slug, **data)

        option_value = OrganizationOption.objects.get(
            organization=self.organization, key="sentry:granular-replay-permissions"
        )
        assert option_value.value is True

        with assume_test_silo_mode_of(AuditLogEntry):
            log = AuditLogEntry.objects.get(organization_id=self.organization.id)
        assert "to True" in log.data["hasGranularReplayPermissions"]

    def test_granular_replay_permissions_flag_unset(self) -> None:
        self.organization.update_option("sentry:granular-replay-permissions", True)
        with assume_test_silo_mode_of(AuditLogEntry):
            AuditLogEntry.objects.filter(organization_id=self.organization.id).delete()

        data = {"hasGranularReplayPermissions": False}
        with outbox_runner():
            self.get_success_response(self.organization.slug, **data)

        option_value = OrganizationOption.objects.get(
            organization=self.organization, key="sentry:granular-replay-permissions"
        )
        assert option_value.value is False

        with assume_test_silo_mode_of(AuditLogEntry):
            log = AuditLogEntry.objects.get(organization_id=self.organization.id)

        assert "to False" in log.data["hasGranularReplayPermissions"]

    def test_granular_replay_permissions_no_spurious_audit_log(self) -> None:
        self.organization.update_option("sentry:granular-replay-permissions", True)
        with assume_test_silo_mode_of(AuditLogEntry):
            AuditLogEntry.objects.filter(organization_id=self.organization.id).delete()

        data = {"hasGranularReplayPermissions": True}
        with outbox_runner():
            self.get_success_response(self.organization.slug, **data)

        with assume_test_silo_mode_of(AuditLogEntry):
            audit_logs = AuditLogEntry.objects.filter(organization_id=self.organization.id)
            assert audit_logs.count() == 0

    def test_granular_replay_permissions_change_logs_old_value(self) -> None:
        self.organization.update_option("sentry:granular-replay-permissions", False)
        with assume_test_silo_mode_of(AuditLogEntry):
            AuditLogEntry.objects.filter(organization_id=self.organization.id).delete()

        data = {"hasGranularReplayPermissions": True}
        with outbox_runner():
            self.get_success_response(self.organization.slug, **data)

        option_value = OrganizationOption.objects.get(
            organization=self.organization, key="sentry:granular-replay-permissions"
        )
        assert option_value.value is True

        with assume_test_silo_mode_of(AuditLogEntry):
            log = AuditLogEntry.objects.get(organization_id=self.organization.id)
        assert log.data["hasGranularReplayPermissions"] == "from False to True"

    def test_granular_replay_permissions_flag_requires_admin_scope(self) -> None:
        member_user = self.create_user()
        self.create_member(
            organization=self.organization, user=member_user, role="member", teams=[]
        )
        self.login_as(member_user)

        data = {"hasGranularReplayPermissions": True}
        response = self.get_error_response(self.organization.slug, **data, status_code=403)
        assert response.status_code == 403

    def test_replay_access_members_add(self) -> None:
        member1 = self.create_member(
            organization=self.organization, user=self.create_user(), role="member"
        )
        member2 = self.create_member(
            organization=self.organization, user=self.create_user(), role="member"
        )
        with assume_test_silo_mode_of(AuditLogEntry):
            AuditLogEntry.objects.filter(organization_id=self.organization.id).delete()

        data = {"replayAccessMembers": [member1.user_id, member2.user_id]}
        with outbox_runner():
            self.get_success_response(self.organization.slug, **data)

        access_members = list(
            OrganizationMemberReplayAccess.objects.filter(
                organizationmember__organization=self.organization
            ).values_list("organizationmember_id", flat=True)
        )
        assert set(access_members) == {member1.id, member2.id}

        with assume_test_silo_mode_of(AuditLogEntry):
            log = AuditLogEntry.objects.get(organization_id=self.organization.id)
        assert "added 2 user(s)" in log.data["replayAccessMembers"]
        assert "total: 2 user(s)" in log.data["replayAccessMembers"]

    def test_replay_access_members_remove(self) -> None:
        member1 = self.create_member(
            organization=self.organization, user=self.create_user(), role="member"
        )
        member2 = self.create_member(
            organization=self.organization, user=self.create_user(), role="member"
        )
        OrganizationMemberReplayAccess.objects.create(organizationmember=member1)
        OrganizationMemberReplayAccess.objects.create(organizationmember=member2)
        with assume_test_silo_mode_of(AuditLogEntry):
            AuditLogEntry.objects.filter(organization_id=self.organization.id).delete()

        data = {"replayAccessMembers": [member1.user_id]}
        with outbox_runner():
            self.get_success_response(self.organization.slug, **data)

        access_members = list(
            OrganizationMemberReplayAccess.objects.filter(
                organizationmember__organization=self.organization
            ).values_list("organizationmember_id", flat=True)
        )
        assert access_members == [member1.id]

        with assume_test_silo_mode_of(AuditLogEntry):
            log = AuditLogEntry.objects.get(organization_id=self.organization.id)
        assert "removed 1 user(s)" in log.data["replayAccessMembers"]
        assert "total: 1 user(s)" in log.data["replayAccessMembers"]

    def test_replay_access_members_add_and_remove(self) -> None:
        member1 = self.create_member(
            organization=self.organization, user=self.create_user(), role="member"
        )
        member2 = self.create_member(
            organization=self.organization, user=self.create_user(), role="member"
        )
        member3 = self.create_member(
            organization=self.organization, user=self.create_user(), role="member"
        )
        OrganizationMemberReplayAccess.objects.create(organizationmember=member1)
        with assume_test_silo_mode_of(AuditLogEntry):
            AuditLogEntry.objects.filter(organization_id=self.organization.id).delete()

        data = {"replayAccessMembers": [member2.user_id, member3.user_id]}
        with outbox_runner():
            self.get_success_response(self.organization.slug, **data)

        access_members = set(
            OrganizationMemberReplayAccess.objects.filter(
                organizationmember__organization=self.organization
            ).values_list("organizationmember_id", flat=True)
        )
        assert access_members == {member2.id, member3.id}

        with assume_test_silo_mode_of(AuditLogEntry):
            log = AuditLogEntry.objects.get(organization_id=self.organization.id)
        assert "added 2 user(s)" in log.data["replayAccessMembers"]
        assert "removed 1 user(s)" in log.data["replayAccessMembers"]
        assert "total: 2 user(s)" in log.data["replayAccessMembers"]

    def test_replay_access_members_clear_all(self) -> None:
        member1 = self.create_member(
            organization=self.organization, user=self.create_user(), role="member"
        )
        OrganizationMemberReplayAccess.objects.create(organizationmember=member1)
        with assume_test_silo_mode_of(AuditLogEntry):
            AuditLogEntry.objects.filter(organization_id=self.organization.id).delete()

        data: dict[str, Any] = {"replayAccessMembers": []}
        with outbox_runner():
            self.get_success_response(self.organization.slug, **data)

        access_count = OrganizationMemberReplayAccess.objects.filter(
            organizationmember__organization=self.organization
        ).count()
        assert access_count == 0

        with assume_test_silo_mode_of(AuditLogEntry):
            log = AuditLogEntry.objects.get(organization_id=self.organization.id)
        assert "removed 1 user(s)" in log.data["replayAccessMembers"]
        assert "total: 0 user(s)" in log.data["replayAccessMembers"]

    def test_replay_access_members_requires_admin_scope(self) -> None:
        member_user = self.create_user()
        self.create_member(
            organization=self.organization, user=member_user, role="member", teams=[]
        )
        self.login_as(member_user)

        other_member = self.create_member(
            organization=self.organization, user=self.create_user(), role="member"
        )
        data = {"replayAccessMembers": [other_member.user_id]}
        self.get_error_response(self.organization.slug, **data, status_code=403)

    def test_replay_access_members_invalid_user_ids(self) -> None:
        nonexistent_id = 999999999
        data = {"replayAccessMembers": [nonexistent_id]}
        response = self.get_error_response(self.organization.slug, **data, status_code=400)
        assert "replayAccessMembers" in response.data
        assert str(nonexistent_id) in response.data["replayAccessMembers"]

    def test_replay_access_members_from_other_organization(self) -> None:
        other_org = self.create_organization(owner=self.create_user())
        other_org_member = self.create_member(
            organization=other_org, user=self.create_user(), role="member"
        )
        data = {"replayAccessMembers": [other_org_member.user_id]}
        response = self.get_error_response(self.organization.slug, **data, status_code=400)
        assert "replayAccessMembers" in response.data
        assert str(other_org_member.user_id) in response.data["replayAccessMembers"]

    def test_replay_access_members_mixed_valid_and_invalid(self) -> None:
        valid_member = self.create_member(
            organization=self.organization, user=self.create_user(), role="member"
        )
        nonexistent_id = 999999999
        data = {"replayAccessMembers": [valid_member.user_id, nonexistent_id]}
        response = self.get_error_response(self.organization.slug, **data, status_code=400)
        assert "replayAccessMembers" in response.data
        assert str(nonexistent_id) in response.data["replayAccessMembers"]
        assert str(valid_member.user_id) not in response.data["replayAccessMembers"]

        access_count = OrganizationMemberReplayAccess.objects.filter(
            organizationmember__organization=self.organization
        ).count()
        assert access_count == 0

    def test_granular_replay_permissions_owner_can_edit(self) -> None:
        owner = self.create_user()
        org = self.create_organization(owner=owner)
        member = self.create_member(organization=org, user=self.create_user(), role="member")
        self.login_as(owner)

        response = self.get_success_response(
            org.slug, hasGranularReplayPermissions=True, replayAccessMembers=[member.user_id]
        )

        assert response.data["hasGranularReplayPermissions"] is True
        assert member.user_id in response.data["replayAccessMembers"]

    def test_granular_replay_permissions_manager_can_edit(self) -> None:
        owner = self.create_user()
        org = self.create_organization(owner=owner)
        manager = self.create_user()
        self.create_member(organization=org, user=manager, role="manager")
        member = self.create_member(organization=org, user=self.create_user(), role="member")
        self.login_as(manager)

        response = self.get_success_response(
            org.slug, hasGranularReplayPermissions=True, replayAccessMembers=[member.user_id]
        )

        assert response.data["hasGranularReplayPermissions"] is True
        assert member.user_id in response.data["replayAccessMembers"]

    def test_granular_replay_permissions_admin_cannot_edit(self) -> None:
        owner = self.create_user()
        org = self.create_organization(owner=owner)
        admin = self.create_user()
        self.create_member(organization=org, user=admin, role="admin")
        member = self.create_member(organization=org, user=self.create_user(), role="member")
        self.login_as(admin)

        self.get_error_response(
            org.slug, hasGranularReplayPermissions=True, replayAccessMembers=[member.user_id]
        )

    def test_granular_replay_permissions_member_cannot_edit_boolean(self) -> None:
        owner = self.create_user()
        org = self.create_organization(owner=owner)
        member_user = self.create_user()
        self.create_member(organization=org, user=member_user, role="member")
        self.login_as(member_user)

        self.get_error_response(org.slug, hasGranularReplayPermissions=True, status_code=403)

    def test_granular_replay_permissions_member_cannot_edit_list(self) -> None:
        owner = self.create_user()
        org = self.create_organization(owner=owner)
        member_user = self.create_user()
        self.create_member(organization=org, user=member_user, role="member")
        other_member = self.create_member(organization=org, user=self.create_user(), role="member")
        self.login_as(member_user)

        self.get_error_response(
            org.slug, replayAccessMembers=[other_member.user_id], status_code=403
        )

    def test_granular_replay_permissions_retrieve_as_owner(self) -> None:
        owner = self.create_user()
        org = self.create_organization(owner=owner)
        member = self.create_member(organization=org, user=self.create_user(), role="member")
        org.update_option("sentry:granular-replay-permissions", True)
        OrganizationMemberReplayAccess.objects.create(organizationmember=member)
        self.login_as(owner)

        response = self.get_success_response(org.slug, method="get")

        assert "hasGranularReplayPermissions" in response.data
        assert response.data["hasGranularReplayPermissions"] is True
        assert "replayAccessMembers" in response.data
        assert member.user_id in response.data["replayAccessMembers"]

    def test_granular_replay_permissions_retrieve_as_manager(self) -> None:
        owner = self.create_user()
        org = self.create_organization(owner=owner)
        manager = self.create_user()
        self.create_member(organization=org, user=manager, role="manager")
        member = self.create_member(organization=org, user=self.create_user(), role="member")
        org.update_option("sentry:granular-replay-permissions", True)
        OrganizationMemberReplayAccess.objects.create(organizationmember=member)
        self.login_as(manager)

        response = self.get_success_response(org.slug, method="get")

        assert "hasGranularReplayPermissions" in response.data
        assert response.data["hasGranularReplayPermissions"] is True
        assert "replayAccessMembers" in response.data
        assert member.user_id in response.data["replayAccessMembers"]

    def test_granular_replay_permissions_retrieve_as_admin(self) -> None:
        owner = self.create_user()
        org = self.create_organization(owner=owner)
        admin = self.create_user()
        self.create_member(organization=org, user=admin, role="admin")
        member = self.create_member(organization=org, user=self.create_user(), role="member")
        org.update_option("sentry:granular-replay-permissions", True)
        OrganizationMemberReplayAccess.objects.create(organizationmember=member)
        self.login_as(admin)

        response = self.get_success_response(org.slug, method="get")

        assert "hasGranularReplayPermissions" in response.data
        assert response.data["hasGranularReplayPermissions"] is True
        assert "replayAccessMembers" in response.data
        assert member.user_id in response.data["replayAccessMembers"]

    def test_granular_replay_permissions_retrieve_as_member(self) -> None:
        owner = self.create_user()
        org = self.create_organization(owner=owner)
        member_user = self.create_user()
        self.create_member(organization=org, user=member_user, role="member")
        other_member = self.create_member(organization=org, user=self.create_user(), role="member")
        org.update_option("sentry:granular-replay-permissions", True)
        OrganizationMemberReplayAccess.objects.create(organizationmember=other_member)
        self.login_as(member_user)

        response = self.get_success_response(org.slug, method="get")

        assert "hasGranularReplayPermissions" in response.data
        assert response.data["hasGranularReplayPermissions"] is True
        assert "replayAccessMembers" in response.data
        assert other_member.user_id in response.data["replayAccessMembers"]

    def test_granular_replay_permissions_retrieve_without_option(self) -> None:
        owner = self.create_user()
        org = self.create_organization(owner=owner)
        self.login_as(owner)

        response = self.get_success_response(org.slug, method="get")

        assert response.data["hasGranularReplayPermissions"] is False
        assert response.data["replayAccessMembers"] == []

    @override_settings(SEER_API_SHARED_SECRET="service-account-secret")
    def test_service_account_cannot_update(self) -> None:
        project = self.create_project(organization=self.organization)
        service_account = self.create_service_account(
            organization=self.organization,
            scope_list=["org:read", "org:write", "org:admin"],
            project_ids=[project.id],
        )
        viewer_context = encode_viewer_context(
            ViewerContext(
                actor=Actor(type=ActorType.SERVICE_ACCOUNT, actor_id=service_account.id),
                organization_id=self.organization.id,
            ),
            key="service-account-secret",
        )
        url = reverse(self.endpoint, args=[self.organization.slug])

        response = self.client.put(
            url,
            data={
                "trustedRelays": [
                    {"name": "relay", "publicKey": _VALID_RELAY_KEYS[0], "description": ""}
                ]
            },
            format="json",
            HTTP_X_VIEWER_CONTEXT=viewer_context,
        )

        assert response.status_code == 403, response.content
        assert response.data["detail"]["code"] == "user-required"
        assert self.organization.get_option("sentry:trusted-relays") is None

        response = self.client.get(url, HTTP_X_VIEWER_CONTEXT=viewer_context)
        assert response.status_code == 200, response.content


class OrganizationUpdateAsyncReplicationTest(OrganizationDetailsTestBase):
    method = "put"

    def _put(self, **data: object) -> bool:
        """Saves the org and returns whether its outbox row is still pending."""
        with self.captureOnCommitCallbacks(execute=True):
            self.get_success_response(self.organization.slug, **data)
        return CellOutbox.objects.filter(
            shard_scope=OutboxScope.ORGANIZATION_SCOPE,
            shard_identifier=self.organization.id,
            category=OutboxCategory.ORGANIZATION_UPDATE,
            object_identifier=self.organization.id,
        ).exists()

    @override_options({"hybridcloud.outbox.organization_async_replication.enabled": True})
    def test_only_require_2fa_changes_drain(self) -> None:
        with assume_test_silo_mode_of(Authenticator):
            TotpInterface().enroll(self.user)

        assert self._put(name="hello world")
        assert not self._put(require2FA=True)
        assert self._put(name="hello again")
        assert not self._put(require2FA=False)

    @override_options({"hybridcloud.outbox.organization_async_replication.enabled": True})
    def test_only_renames_enqueue_a_drain(self) -> None:
        with self.tasks():
            assert self._put(isEarlyAdopter=True)
            assert not self._put(name="hello world")

        with assume_test_silo_mode_of(OrganizationMapping):
            mapping = OrganizationMapping.objects.get(organization_id=self.organization.id)
        assert mapping.name == "hello world"


class OrganizationDeleteTest(OrganizationDetailsTestBase):
    method = "delete"

    @override_settings(SEER_API_SHARED_SECRET="service-account-secret")
    def test_service_account_cannot_remove(self) -> None:
        service_account = self.create_service_account(
            organization=self.organization, scope_list=["org:admin"]
        )
        viewer_context = encode_viewer_context(
            ViewerContext(
                actor=Actor(type=ActorType.SERVICE_ACCOUNT, actor_id=service_account.id),
                organization_id=self.organization.id,
            ),
            key="service-account-secret",
        )

        response = self.client.delete(
            reverse(self.endpoint, args=[self.organization.slug]),
            HTTP_X_VIEWER_CONTEXT=viewer_context,
        )

        assert response.status_code == 403, response.content
        assert response.data["detail"]["code"] == "user-required"
        assert Organization.objects.get(id=self.organization.id).status == OrganizationStatus.ACTIVE
        assert not CellScheduledDeletion.objects.filter(object_id=self.organization.id).exists()

    def test_can_remove_as_owner(self) -> None:
        owners = self.organization.get_owners()
        assert len(owners) > 0

        with self.tasks():
            self.get_success_response(self.organization.slug, status_code=status.HTTP_202_ACCEPTED)

        org = Organization.objects.get(id=self.organization.id)

        assert org.status == OrganizationStatus.PENDING_DELETION

        deleted_org = DeletedOrganization.objects.get(slug=org.slug)
        self.assert_valid_deleted_log(deleted_org, org)

        schedule = CellScheduledDeletion.objects.get(object_id=org.id, model_name="Organization")
        assert schedule.actor_id == self.user.id
        # Delay is 24 hours but to avoid wobbling microseconds we compare with 23 hours.
        assert schedule.date_scheduled >= timezone.now() + timedelta(hours=23)

        # Make sure we've emailed all owners
        assert len(mail.outbox) == len(owners)
        owner_emails = {o.email for o in owners}
        for msg in mail.outbox:
            assert "Deletion" in msg.subject
            assert self.user.username in msg.body
            # Test that the IP address is correctly rendered in the email
            assert "IP: 127.0.0.1" in msg.body
            assert len(msg.to) == 1
            owner_emails.remove(msg.to[0])
        # No owners should be remaining
        assert len(owner_emails) == 0

        with outbox_runner():
            pass

        with assume_test_silo_mode_of(AuditLogEntry):
            assert AuditLogEntry.objects.filter(
                organization_id=self.organization.id, actor=self.user.id
            ).exists()

    def test_cannot_remove_as_admin(self) -> None:
        org = self.create_organization(owner=self.user)
        user = self.create_user(email="foo@example.com", is_superuser=False)
        self.create_member(organization=org, user=user, role="admin")

        self.login_as(user)

        self.get_error_response(org.slug, status_code=403)

    def test_delete_relocation_pending(self) -> None:
        org = self.create_organization(
            owner=self.user, status=OrganizationStatus.RELOCATION_PENDING_APPROVAL
        )
        with self.tasks():
            self.get_success_response(org.slug, status_code=status.HTTP_202_ACCEPTED)

        org = Organization.objects.get(id=org.id)
        assert org.status == OrganizationStatus.PENDING_DELETION

        deleted_org = DeletedOrganization.objects.get(slug=org.slug)
        self.assert_valid_deleted_log(deleted_org, org)

        schedule = CellScheduledDeletion.objects.get(object_id=org.id, model_name="Organization")
        assert schedule.date_scheduled >= timezone.now() + timedelta(hours=23)

    def test_cannot_remove_default(self) -> None:
        with unguarded_write(using=router.db_for_write(Organization)):
            Organization.objects.all().delete()
        org = self.create_organization(owner=self.user)

        with self.settings(SENTRY_SINGLE_ORGANIZATION=True):
            self.get_error_response(org.slug, status_code=400)

    def test_redo_deletion(self) -> None:
        # Orgs can delete, undelete, delete within a day
        org = self.create_organization(owner=self.user, status=OrganizationStatus.PENDING_DELETION)
        CellScheduledDeletion.schedule(org, days=1)

        self.get_success_response(org.slug, status_code=status.HTTP_202_ACCEPTED)

        org = Organization.objects.get(id=org.id)
        assert org.status == OrganizationStatus.PENDING_DELETION

        scheduled_deletions = CellScheduledDeletion.objects.filter(
            object_id=org.id, model_name="Organization"
        )
        assert scheduled_deletions.exists()
        assert scheduled_deletions.count() == 1

    def test_update_org_mapping_on_deletion(self) -> None:
        with assume_test_silo_mode_of(OrganizationMapping):
            org_mapping = OrganizationMapping.objects.get(organization_id=self.organization.id)
        assert org_mapping.status == OrganizationStatus.ACTIVE
        with self.tasks(), outbox_runner():
            self.get_success_response(self.organization.slug, status_code=status.HTTP_202_ACCEPTED)

        org = Organization.objects.get(id=self.organization.id)
        assert org.status == OrganizationStatus.PENDING_DELETION

        deleted_org = DeletedOrganization.objects.get(slug=org.slug)
        self.assert_valid_deleted_log(deleted_org, org)

        org_mapping.refresh_from_db()
        assert org_mapping.status == OrganizationStatus.PENDING_DELETION

    def test_organization_does_not_exist(self) -> None:
        with unguarded_write(using=router.db_for_write(Organization)):
            Organization.objects.all().delete()

        self.get_error_response("nonexistent-slug", status_code=404)

    def test_published_sentry_app(self) -> None:
        """Test that we do not allow an organization who has a published sentry app to be deleted"""
        org = self.create_organization(name="test", owner=self.user)
        self.create_sentry_app(
            organization=org,
            scopes=["project:write"],
            published=True,
        )
        self.login_as(self.user)
        self.get_error_response(org.slug, status_code=400)


class OrganizationSettings2FATest(TwoFactorAPITestCase):
    endpoint = "sentry-api-0-organization-details"

    def setUp(self) -> None:
        # 2FA enforced org
        self.org_2fa = self.create_organization(owner=self.create_user())
        self.enable_org_2fa(self.org_2fa)
        self.no_2fa_user = self.create_user()
        self.create_member(organization=self.org_2fa, user=self.no_2fa_user, role="member")

        # 2FA not enforced org
        self.owner = self.create_user()
        self.organization = self.create_organization(owner=self.owner)
        self.manager = self.create_user()
        self.create_member(organization=self.organization, user=self.manager, role="manager")
        self.org_user = self.create_user()
        self.create_member(organization=self.organization, user=self.org_user, role="member")

        # 2FA enrolled user
        self.has_2fa = self.create_user()
        with assume_test_silo_mode_of(Authenticator):
            TotpInterface().enroll(self.has_2fa)
        self.create_member(organization=self.organization, user=self.has_2fa, role="manager")

        with assume_test_silo_mode_of(Authenticator):
            assert self.has_2fa.has_2fa()

    def assert_2fa_email_equal(self, outbox: list[EmailMessage], expected: list[str]) -> None:
        invite_url_regex = re.compile(r"http://.*/accept/[^/]+/[0-9]+/[a-f0-9]+/")
        assert len(outbox) == len(expected)
        assert sorted(email.to[0] for email in outbox) == sorted(expected)
        for email in outbox:
            assert invite_url_regex.search(cast(str, email.body)), (
                f"No invite URL found in 2FA invite email body to: {email.to}"
            )

    def assert_has_correct_audit_log(
        self, acting_user: User, target_user: User, organization: Organization
    ) -> None:
        with outbox_runner():
            pass

        with assume_test_silo_mode_of(AuditLogEntry):
            audit_log_entry_query = AuditLogEntry.objects.filter(
                actor_id=acting_user.id,
                organization_id=organization.id,
                event=audit_log.get_event_id("MEMBER_PENDING"),
                target_user_id=target_user.id,
            )

        assert audit_log_entry_query.exists(), (
            f"No matching audit log entry found for actor: {acting_user}, target_user: {target_user}"
        )

        assert len(audit_log_entry_query) == 1, (
            f"More than 1 matching audit log entry found for actor: {acting_user}, target_user: {target_user}"
        )

        audit_log_entry = audit_log_entry_query[0]
        assert audit_log_entry.target_object == organization.id
        assert audit_log_entry.data
        assert audit_log_entry.ip_address == "127.0.0.1"

    def test_cannot_enforce_2fa_without_2fa_enabled(self) -> None:
        with assume_test_silo_mode_of(Authenticator):
            assert not self.owner.has_2fa()
        self.assert_cannot_enable_org_2fa(self.organization, self.owner, 400, ERR_NO_2FA)

        # having recovery codes only (backup method) should not allow to enforce org 2FA
        with assume_test_silo_mode_of(Authenticator):
            RecoveryCodeInterface().enroll(self.owner)
            assert not self.owner.has_2fa()
        self.assert_cannot_enable_org_2fa(self.organization, self.owner, 400, ERR_NO_2FA)

    def test_cannot_enforce_2fa_with_sso_enabled(self) -> None:
        with assume_test_silo_mode_of(AuthProvider):
            auth_provider = AuthProvider.objects.create(
                provider="github", organization_id=self.organization.id
            )
        # bypass SSO login
        auth_provider.flags.allow_unlinked = True
        with assume_test_silo_mode_of(AuthProvider):
            auth_provider.save()

        self.assert_cannot_enable_org_2fa(self.organization, self.has_2fa, 400, ERR_SSO_ENABLED)

    def test_cannot_enforce_2fa_with_saml_enabled(self) -> None:
        with assume_test_silo_mode_of(AuthProvider):
            auth_provider = AuthProvider.objects.create(
                provider="saml2", organization_id=self.organization.id
            )
        # bypass SSO login
        auth_provider.flags.allow_unlinked = True
        with assume_test_silo_mode_of(AuthProvider):
            auth_provider.save()

        self.assert_cannot_enable_org_2fa(self.organization, self.has_2fa, 400, ERR_SSO_ENABLED)

    def test_owner_can_set_2fa_single_member(self) -> None:
        org = self.create_organization(owner=self.owner)
        with assume_test_silo_mode_of(Authenticator):
            TotpInterface().enroll(self.owner)
        with self.options({"system.url-prefix": "http://example.com"}), self.tasks():
            self.assert_can_enable_org_2fa(org, self.owner)
        assert len(mail.outbox) == 0

    def test_manager_can_set_2fa(self) -> None:
        org = self.create_organization(owner=self.owner)
        self.create_member(organization=org, user=self.manager, role="manager")

        self.assert_cannot_enable_org_2fa(org, self.manager, 400)
        with assume_test_silo_mode_of(Authenticator):
            TotpInterface().enroll(self.manager)
        with self.options({"system.url-prefix": "http://example.com"}), self.tasks():
            self.assert_can_enable_org_2fa(org, self.manager)

        self.assert_2fa_email_equal(mail.outbox, [self.owner.email])
        self.assert_has_correct_audit_log(
            acting_user=self.manager, target_user=self.owner, organization=org
        )

    def test_members_cannot_set_2fa(self) -> None:
        self.assert_cannot_enable_org_2fa(self.organization, self.org_user, 403)
        with assume_test_silo_mode_of(Authenticator):
            TotpInterface().enroll(self.org_user)
        self.assert_cannot_enable_org_2fa(self.organization, self.org_user, 403)

    def test_owner_can_set_org_2fa(self) -> None:
        org = self.create_organization(owner=self.owner)
        with assume_test_silo_mode_of(Authenticator):
            TotpInterface().enroll(self.owner)
            user_emails_without_2fa = self.add_2fa_users_to_org(org)

        with self.options({"system.url-prefix": "http://example.com"}), self.tasks():
            self.assert_can_enable_org_2fa(org, self.owner)
        self.assert_2fa_email_equal(mail.outbox, user_emails_without_2fa)

        for user_email in user_emails_without_2fa:
            with assume_test_silo_mode_of(User):
                user = User.objects.get(username=user_email)

            self.assert_has_correct_audit_log(
                acting_user=self.owner, target_user=user, organization=org
            )

        mail.outbox = []
        with self.options({"system.url-prefix": "http://example.com"}), self.tasks():
            response = self.api_disable_org_2fa(org, self.owner)

        assert response.status_code == 200
        assert not Organization.objects.get(id=org.id).flags.require_2fa
        assert len(mail.outbox) == 0

    def test_preexisting_members_must_enable_2fa(self) -> None:
        self.login_as(self.no_2fa_user)
        self.get_error_response(self.org_2fa.slug, status_code=401)

        with assume_test_silo_mode_of(Authenticator):
            TotpInterface().enroll(self.no_2fa_user)
        self.get_success_response(self.org_2fa.slug)

    def test_new_member_must_enable_2fa(self) -> None:
        new_user = self.create_user()
        self.create_member(organization=self.org_2fa, user=new_user, role="member")
        self.login_as(new_user)
        self.get_error_response(self.org_2fa.slug, status_code=401)

        with assume_test_silo_mode_of(Authenticator):
            TotpInterface().enroll(new_user)
        self.get_success_response(self.org_2fa.slug)

    def test_member_disable_all_2fa_blocked(self) -> None:
        with assume_test_silo_mode_of(Authenticator):
            TotpInterface().enroll(self.no_2fa_user)
        self.login_as(self.no_2fa_user)

        self.get_success_response(self.org_2fa.slug)

        with assume_test_silo_mode_of(Authenticator):
            Authenticator.objects.get(user=self.no_2fa_user).delete()
        self.get_error_response(self.org_2fa.slug, status_code=401)

    def test_superuser_can_access_org_details(self) -> None:
        superuser = self.create_user(is_superuser=True)
        self.login_as(superuser, superuser=True)
        self.get_success_response(self.org_2fa.slug)


def test_trusted_relays_option_serialization() -> None:
    # incoming raw data
    data = {
        "publicKey": _VALID_RELAY_KEYS[0],
        "name": "Relay1",
        "description": "the description",
        "lastModified": "2020-05-20T20:21:22",
        "created": "2020-01-17T11:12:13",
    }
    serializer = TrustedRelaySerializer(data=data)
    assert serializer.is_valid()

    expected_incoming = {
        "public_key": _VALID_RELAY_KEYS[0],
        "name": "Relay1",
        "description": "the description",
    }

    # check incoming deserialization (data will be further completed with date info the by server)
    assert serializer.validated_data == expected_incoming


invalid_payloads = [
    {
        "publicKey": _VALID_RELAY_KEYS[0],
        # no name
        "description": "the description",
    },
    {
        "publicKey": _VALID_RELAY_KEYS[0],
        "name": "  ",  # empty name
        "description": "the description",
    },
    {
        "publicKey": _VALID_RELAY_KEYS[0],
        "name": None,  # null name
        "description": "the description",
    },
    {"publicKey": "Bad Key", "name": "name", "description": "the description"},  # invalid key
    {
        # missing key
        "name": "name",
        "description": "the description",
    },
    {"publicKey": None, "name": "name", "description": "the description"},  # null key
    "Bad input",  # not an object
]


@pytest.mark.parametrize("invalid_data", invalid_payloads)
def test_trusted_relay_serializer_validation(invalid_data: Any) -> None:
    """
    Tests that the public key is validated
    """
    # incoming raw data
    serializer = TrustedRelaySerializer(data=invalid_data)
    assert not serializer.is_valid()


def test_trusted_relays_option_deserialization() -> None:
    # internal data
    instance = {
        "public_key": "key1",
        "name": "Relay1",
        "description": "the description",
        "last_modified": "2020-05-20T20:21:22Z",
        "created": "2020-01-17T11:12:13Z",
    }
    serializer = TrustedRelaySerializer(instance)

    expected_outgoing = {
        "publicKey": "key1",
        "name": "Relay1",
        "description": "the description",
        "lastModified": "2020-05-20T20:21:22Z",
        "created": "2020-01-17T11:12:13Z",
    }
    # check outgoing deserialization (all info in camelCase)
    assert serializer.data == expected_outgoing
