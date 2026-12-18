from __future__ import annotations

from abc import ABC
from collections.abc import Sequence
from datetime import datetime, timedelta, timezone
from time import time
from typing import Any
from unittest import mock

import meteorjson as orjson
from django.db import router
from django.test import override_settings
from django.urls import reverse

from sentry import audit_log
from sentry.constants import RESERVED_PROJECT_SLUGS, ObjectStatus
from sentry.db.pending_deletion import build_pending_deletion_key
from sentry.deletions.models.scheduleddeletion import CellScheduledDeletion
from sentry.dynamic_sampling import DEFAULT_BIASES, RuleType
from sentry.dynamic_sampling.rules.base import NEW_MODEL_THRESHOLD_IN_MINUTES
from sentry.issues.highlights import get_highlight_preset_for_project
from sentry.models.apitoken import ApiToken
from sentry.models.auditlogentry import AuditLogEntry
from sentry.models.custominboundfilter import CustomInboundFilter, LegacyFilter
from sentry.models.deletedproject import DeletedProject
from sentry.models.environment import EnvironmentProject
from sentry.models.options.organization_option import OrganizationOption
from sentry.models.organizationmember import OrganizationMember
from sentry.models.project import Project
from sentry.models.projectbookmark import ProjectBookmark
from sentry.models.projectownership import ProjectOwnership
from sentry.models.projectredirect import ProjectRedirect
from sentry.models.projectteam import ProjectTeam
from sentry.models.rule import Rule
from sentry.models.team import Team
from sentry.silo.base import SiloMode
from sentry.silo.safety import unguarded_write
from sentry.testutils.cases import APITestCase
from sentry.testutils.helpers import Feature, with_feature
from sentry.testutils.helpers.datetime import freeze_time
from sentry.testutils.outbox import outbox_runner
from sentry.testutils.silo import assume_test_silo_mode
from sentry.types.activity import ActivityType
from sentry.utils.slug import DEFAULT_SLUG_ERROR_MESSAGE
from sentry.viewer_context import Actor, ActorType, ViewerContext, encode_viewer_context


def first_symbol_source_id(sources_json: bytes | str) -> Any:
    sources = orjson.loads(sources_json)
    return sources[0]["id"]


class ProjectDetailsTest(APITestCase):
    endpoint = "sentry-api-0-project-details"

    def setUp(self) -> None:
        super().setUp()
        self.login_as(user=self.user)

    def test_simple(self) -> None:
        response = self.get_success_response(self.project.organization.slug, self.project.slug)
        assert response.data["id"] == str(self.project.id)
        assert response.data["securityToken"]
        assert response.data["securityToken"] == self.project.get_option("sentry:token")

    def test_security_token_hidden_from_member(self) -> None:
        self.project.update_option("sentry:token", "source-token")
        member = self.create_user()
        self.create_member(user=member, organization=self.organization, teams=[self.team])
        self.login_as(user=member)

        response = self.get_success_response(self.organization.slug, self.project.slug)

        assert response.data["securityToken"] == ""

    def test_security_token_hidden_from_read_only_owner_token(self) -> None:
        self.project.update_option("sentry:token", "source-token")
        token = self.create_user_auth_token(user=self.user, scope_list=["project:read"])

        response = self.get_success_response(
            self.organization.slug,
            self.project.slug,
            extra_headers={"HTTP_AUTHORIZATION": f"Bearer {token.token}"},
        )

        assert response.data["securityToken"] == ""

    def test_superuser_simple(self) -> None:
        superuser = self.create_user(is_superuser=True)
        self.login_as(user=superuser, superuser=True)

        response = self.get_success_response(self.project.organization.slug, self.project.slug)
        assert response.data["id"] == str(self.project.id)

    def test_staff_simple(self) -> None:
        staff_user = self.create_user(is_staff=True)
        self.login_as(user=staff_user, staff=True)

        response = self.get_success_response(self.project.organization.slug, self.project.slug)
        assert response.data["id"] == str(self.project.id)

    def test_numeric_org_slug(self) -> None:
        # Regression test for https://github.com/getsentry/sentry/issues/2236
        project = self.create_project(name="Bar", slug="bar", teams=[self.team])

        # We want to make sure we don't hit the LegacyProjectRedirect view at all.
        url = f"/api/0/projects/{self.organization.slug}/{project.slug}/"
        response = self.client.get(url)
        assert response.status_code == 200
        assert response.data["id"] == str(project.id)

    def test_with_stats(self) -> None:
        self.create_group(project=self.project)

        response = self.get_success_response(
            self.project.organization.slug, self.project.slug, qs_params={"include": "stats"}
        )
        assert response.data["stats"]["unresolved"] == 1

    @freeze_time()
    def test_with_stats_includes_recently_reopened_issues(self) -> None:
        self.project.update_option("sentry:resolve_age", 1)
        now = datetime.now(timezone.utc)
        old = now - timedelta(days=1)
        self.create_group(project=self.project, last_seen=now)
        self.create_group(project=self.project, last_seen=old)
        reopened = self.create_group(project=self.project, last_seen=old)
        self.create_group_activity(reopened, type=ActivityType.SET_UNRESOLVED.value)
        response = self.get_success_response(
            self.organization.slug, self.project.slug, qs_params={"include": "stats"}
        )
        assert response.data["stats"]["unresolved"] == 2

        with freeze_time(now + timedelta(hours=1)):
            response = self.get_success_response(
                self.organization.slug, self.project.slug, qs_params={"include": "stats"}
            )
        assert response.data["stats"]["unresolved"] == 0

    def test_has_alert_integration(self) -> None:
        with assume_test_silo_mode(SiloMode.CONTROL):
            integration = self.create_provider_integration(provider="msteams")
            integration.add_organization(self.organization)

        self.create_group(project=self.project)

        response = self.get_success_response(
            self.project.organization.slug,
            self.project.slug,
            qs_params={"expand": "hasAlertIntegration"},
        )
        assert response.data["hasAlertIntegrationInstalled"]

    def test_disabled_org_alert_integration(self) -> None:
        with assume_test_silo_mode(SiloMode.CONTROL):
            integration = self.create_provider_integration(provider="msteams")
            org_integration = integration.add_organization(self.organization)
            assert org_integration is not None
            org_integration.update(status=ObjectStatus.DISABLED)

        response = self.get_success_response(
            self.project.organization.slug,
            self.project.slug,
            qs_params={"expand": "hasAlertIntegration"},
        )
        assert not response.data["hasAlertIntegrationInstalled"]

    def test_no_alert_integration(self) -> None:
        with assume_test_silo_mode(SiloMode.CONTROL):
            integration = self.create_provider_integration(provider="jira")
            integration.add_organization(self.organization)

        self.create_group(project=self.project)

        response = self.get_success_response(
            self.project.organization.slug,
            self.project.slug,
            qs_params={"expand": "hasAlertIntegration"},
        )
        assert not response.data["hasAlertIntegrationInstalled"]

    def test_collapse_organization(self) -> None:
        response = self.get_success_response(
            self.project.organization.slug,
            self.project.slug,
            qs_params={"collapse": ["organization"]},
        )
        assert response.data["organization"] == {
            "id": str(self.project.organization.id),
            "slug": self.project.organization.slug,
        }

    def test_project_renamed_302(self) -> None:
        # Rename the project
        self.get_success_response(
            self.project.organization.slug, self.project.slug, method="put", slug="foobar"
        )

        with outbox_runner():
            response = self.get_success_response(
                self.project.organization.slug, self.project.slug, status_code=302
            )
        with assume_test_silo_mode(SiloMode.CONTROL):
            assert (
                AuditLogEntry.objects.get(
                    organization_id=self.project.organization_id,
                    event=audit_log.get_event_id("PROJECT_EDIT"),
                ).data.get("old_slug")
                == self.project.slug
            )
            assert (
                AuditLogEntry.objects.get(
                    organization_id=self.project.organization_id,
                    event=audit_log.get_event_id("PROJECT_EDIT"),
                ).data.get("new_slug")
                == "foobar"
            )
        assert response.data["slug"] == "foobar"
        assert (
            response.data["detail"]["extra"]["url"]
            == f"/api/0/projects/{self.project.organization.slug}/foobar/"
        )
        redirect_path = f"/api/0/projects/{self.project.organization.slug}/foobar/"
        # XXX: AttributeError: 'Response' object has no attribute 'url'
        # (this is with self.assertRedirects(response, ...))
        assert response["Location"] == redirect_path

    def test_non_org_rename_403(self) -> None:
        org = self.create_organization()
        team = self.create_team(organization=org, name="foo", slug="foo")
        user = self.create_user(is_superuser=False)
        self.create_member(user=user, organization=org, role="member", teams=[team])

        other_org = self.create_organization()
        other_project = self.create_project(organization=other_org)
        ProjectRedirect.record(other_project, "old_slug")
        self.login_as(user=user)

        self.get_error_response(other_org.slug, "old_slug", status_code=403)

    def test_highlight_preset(self) -> None:
        assert self.project.get_option("sentry:highlight_context") is None
        assert self.project.get_option("sentry:highlight_tags") is None
        resp = self.get_success_response(self.project.organization.slug, self.project.slug)
        expected_preset = get_highlight_preset_for_project(self.project)
        assert resp.data["highlightPreset"] == expected_preset
        assert resp.data["highlightContext"] == expected_preset["context"]
        assert resp.data["highlightTags"] == expected_preset["tags"]

    def test_is_dynamically_sampled_pan_rate(self) -> None:
        # test with feature flags disabled
        with self.feature("organizations:dynamic-sampling"):
            with mock.patch(
                "sentry.dynamic_sampling.rules.base.quotas.backend.get_blended_sample_rate",
                return_value=0.5,
            ):
                resp = self.get_success_response(self.project.organization.slug, self.project.slug)
                assert resp.data["isDynamicallySampled"]

            with mock.patch(
                "sentry.dynamic_sampling.rules.base.quotas.backend.get_blended_sample_rate",
                return_value=1.0,
            ):
                resp = self.get_success_response(self.project.organization.slug, self.project.slug)
                assert not resp.data["isDynamicallySampled"]

            with mock.patch(
                "sentry.dynamic_sampling.rules.base.quotas.backend.get_blended_sample_rate",
                return_value=None,
            ):
                resp = self.get_success_response(self.project.organization.slug, self.project.slug)
                assert not resp.data["isDynamicallySampled"]

    def test_filter_options(self) -> None:
        self.project.update_option("sentry:releases", ["1.*", "2.1.*"])
        self.project.update_option(
            "sentry:error_messages", ["TypeError*", "*: integer division by modulo or zero"]
        )
        self.project.update_option("sentry:log_messages", ["Updated*", "*.sentry.io"])
        self.project.update_option("sentry:trace_metric_names", ["counter.*", "*.duration"])

        resp = self.get_success_response(self.project.organization.slug, self.project.slug)

        assert resp.data["options"]["filters:releases"] == "1.*\n2.1.*"
        assert (
            resp.data["options"]["filters:error_messages"]
            == "TypeError*\n*: integer division by modulo or zero"
        )
        assert resp.data["options"]["filters:log_messages"] == "Updated*\n*.sentry.io"
        assert resp.data["options"]["filters:trace_metric_names"] == "counter.*\n*.duration"

    def test_preprod_size_pr_comments_defaults(self) -> None:
        resp = self.get_success_response(self.project.organization.slug, self.project.slug)
        assert resp.data["options"]["sentry:preprod_size_pr_comments_enabled"] is False
        assert resp.data["options"]["sentry:preprod_size_pr_comments_rules"] is None


class ProjectUpdateTestTokenAuthenticated(APITestCase):
    endpoint = "sentry-api-0-project-details"
    method = "put"

    def setUp(self) -> None:
        super().setUp()
        self.project = self.create_project(platform="javascript")
        self.user = self.create_user("bar@example.com")
        self.url = reverse(
            "sentry-api-0-project-details",
            kwargs={
                "organization_id_or_slug": self.project.organization.slug,
                "project_id_or_slug": self.project.slug,
            },
        )

        self.platforms = ["rust", "java"]

    def test_member_can_update_limited_project_details(self) -> None:
        self.project.update_option("sentry:token", "source-token")
        self.create_member(
            user=self.user,
            organization=self.project.organization,
            teams=[self.team],
            role="member",
        )
        token = self.create_user_auth_token(user=self.user, scope_list=["project:read"])

        response = self.client.put(
            self.url,
            format="json",
            HTTP_AUTHORIZATION=f"Bearer {token.token}",
            data={"isBookmarked": True},
        )
        assert response.status_code == 200
        assert response.data["isBookmarked"] is True
        assert response.data["securityToken"] == ""

    @override_settings(SEER_API_SHARED_SECRET="service-account-secret")
    def test_service_account_has_access_to_linked_project(self) -> None:
        self.project.organization.flags.allow_joinleave = False
        self.project.organization.save()
        service_account = self.create_service_account(
            organization=self.project.organization,
            scope_list=["project:write"],
            project_ids=[self.project.id],
        )
        viewer_context = encode_viewer_context(
            ViewerContext(
                actor=Actor(type=ActorType.SERVICE_ACCOUNT, actor_id=service_account.id),
                organization_id=self.project.organization.id,
            ),
            key="service-account-secret",
        )

        get_response = self.client.get(self.url, HTTP_X_VIEWER_CONTEXT=viewer_context)
        put_response = self.client.put(
            self.url,
            format="json",
            HTTP_X_VIEWER_CONTEXT=viewer_context,
            data={"platform": "rust"},
        )

        assert get_response.status_code == 200, get_response.content
        assert get_response.data["hasAccess"] is True
        assert put_response.status_code == 200, put_response.content
        assert put_response.data["hasAccess"] is True

    @override_settings(SEER_API_SHARED_SECRET="service-account-secret")
    def test_service_account_update_skips_bookmark(self) -> None:
        service_account = self.create_service_account(
            organization=self.project.organization,
            scope_list=["project:write"],
            project_ids=[self.project.id],
        )
        viewer_context = encode_viewer_context(
            ViewerContext(
                actor=Actor(type=ActorType.SERVICE_ACCOUNT, actor_id=service_account.id),
                organization_id=self.project.organization.id,
            ),
            key="service-account-secret",
        )

        response = self.client.put(
            self.url,
            format="json",
            HTTP_X_VIEWER_CONTEXT=viewer_context,
            data={"platform": "rust", "isBookmarked": True},
        )

        assert response.status_code == 200, response.content
        self.project.refresh_from_db()
        assert self.project.platform == "rust"
        assert not ProjectBookmark.objects.filter(project_id=self.project.id).exists()

    def test_admin_update_allowed_with_correct_token_scope(self) -> None:
        self.create_member(
            user=self.user,
            organization=self.project.organization,
            teams=[self.team],
            role="admin",
        )

        for i, scope in enumerate(["project:write", "project:admin"]):
            token = self.create_user_auth_token(user=self.user, scope_list=[scope])
            platform = self.platforms[i]

            response = self.client.put(
                self.url,
                format="json",
                HTTP_AUTHORIZATION=f"Bearer {token.token}",
                data={"platform": platform},
            )
            assert response.status_code == 200
            assert response.data["platform"] == platform
            assert response.data["securityToken"] == self.project.get_security_token()

    @with_feature("organizations:team-roles")
    def test_team_admin_update_allowed_with_correct_token_scope(self) -> None:
        self.create_member(
            user=self.user,
            organization=self.project.organization,
            role="member",
        )
        self.create_team_membership(user=self.user, team=self.team, role="admin")

        for i, scope in enumerate(["project:write", "project:admin"]):
            token = self.create_user_auth_token(user=self.user, scope_list=[scope])
            platform = self.platforms[i]

            response = self.client.put(
                self.url,
                format="json",
                HTTP_AUTHORIZATION=f"Bearer {token.token}",
                data={"platform": platform},
            )
            assert response.status_code == 200
            assert response.data["platform"] == platform
            assert response.data["securityToken"] == self.project.get_security_token()

    def test_manager_update_allowed_with_correct_token_scope(self) -> None:
        self.create_member(
            user=self.user,
            organization=self.project.organization,
            teams=[self.team],
            role="manager",
        )

        for i, scope in enumerate(["project:write", "project:admin"]):
            token = self.create_user_auth_token(user=self.user, scope_list=[scope])
            platform = self.platforms[i]

            response = self.client.put(
                self.url,
                format="json",
                HTTP_AUTHORIZATION=f"Bearer {token.token}",
                data={"platform": platform},
            )
            assert response.status_code == 200
            assert response.data["platform"] == platform

    def test_owner_update_allowed_with_correct_token_scope(self) -> None:
        self.create_member(
            user=self.user,
            organization=self.project.organization,
            teams=[self.team],
            role="owner",
        )

        for i, scope in enumerate(["project:write", "project:admin"]):
            token = self.create_user_auth_token(user=self.user, scope_list=[scope])
            platform = self.platforms[i]

            response = self.client.put(
                self.url,
                format="json",
                HTTP_AUTHORIZATION=f"Bearer {token.token}",
                data={"platform": platform},
            )
            assert response.status_code == 200
            assert response.data["platform"] == platform

    def test_member_update_denied_with_token(self) -> None:
        self.create_member(
            user=self.user,
            organization=self.project.organization,
            teams=[self.team],
            role="member",
        )
        # members are only allowed to update 'isBookmarked' fields
        token = self.create_user_auth_token(user=self.user, scope_list=["project:read"])

        response = self.client.put(
            self.url,
            format="json",
            HTTP_AUTHORIZATION=f"Bearer {token.token}",
            data={"platform": "rust"},
        )
        assert response.status_code == 403
        assert response.data["detail"] == "You do not have permission to perform this action."

    def test_admin_update_denied_with_token(self) -> None:
        self.create_member(
            user=self.user,
            organization=self.project.organization,
            teams=[self.team],
            role="admin",
        )
        # even though the user has the 'admin' role, they've issued a token with only a project:read scope
        token = self.create_user_auth_token(user=self.user, scope_list=["project:read"])

        response = self.client.put(
            self.url,
            format="json",
            HTTP_AUTHORIZATION=f"Bearer {token.token}",
            data={"platform": "rust"},
        )
        assert response.status_code == 403
        assert response.data["detail"] == "You do not have permission to perform this action."

    def test_empty_token_scopes_denied(self) -> None:
        self.create_member(
            user=self.user,
            organization=self.project.organization,
            teams=[self.team],
            role="member",
        )
        token = self.create_user_auth_token(user=self.user, scope_list=[""])

        response = self.client.put(
            self.url,
            format="json",
            HTTP_AUTHORIZATION=f"Bearer {token.token}",
            data={"platform": "rust"},
        )
        assert response.status_code == 403
        assert response.data["detail"] == "You do not have permission to perform this action."


class ProjectUpdateTest(APITestCase):
    endpoint = "sentry-api-0-project-details"
    method = "put"

    def setUp(self) -> None:
        super().setUp()
        self.org_slug = self.project.organization.slug
        self.proj_slug = self.project.slug
        self.login_as(user=self.user)

    def test_superuser_simple(self) -> None:
        superuser = self.create_user(is_superuser=True)
        self.login_as(user=superuser, superuser=True)

        self.get_success_response(self.org_slug, self.proj_slug, platform="native")
        project = Project.objects.get(id=self.project.id)
        assert project.platform == "native"

    def test_staff_simple(self) -> None:
        superuser = self.create_user(is_superuser=True)
        self.login_as(user=superuser, superuser=True)

        self.get_success_response(self.org_slug, self.proj_slug, platform="native")
        project = Project.objects.get(id=self.project.id)
        assert project.platform == "native"

    def test_blank_subject_prefix(self) -> None:
        project = Project.objects.get(id=self.project.id)
        options = {"mail:subject_prefix": "[Sentry]"}

        self.get_success_response(self.org_slug, self.proj_slug, options=options)
        assert project.get_option("mail:subject_prefix") == "[Sentry]"

        options["mail:subject_prefix"] = ""
        self.get_success_response(self.org_slug, self.proj_slug, options=options)
        assert project.get_option("mail:subject_prefix") == ""

    def test_simple_member_restriction(self) -> None:
        project = self.create_project()
        user = self.create_user("bar@example.com")
        self.create_member(
            user=user,
            organization=project.organization,
            teams=[project.teams.first()],
            role="member",
        )
        self.login_as(user)

        self.get_error_response(
            self.org_slug,
            self.proj_slug,
            slug="zzz",
            isBookmarked="true",
            status_code=403,
        )
        assert not ProjectBookmark.objects.filter(
            user_id=user.id, project_id=self.project.id
        ).exists()

    def test_member_changes_permission_denied(self) -> None:
        project = self.create_project()
        user = self.create_user("bar@example.com")
        self.create_member(
            user=user,
            organization=project.organization,
            teams=[project.teams.first()],
            role="member",
        )
        self.login_as(user=user)

        self.get_error_response(
            self.org_slug,
            self.proj_slug,
            slug="zzz",
            isBookmarked="true",
            status_code=403,
        )

        assert Project.objects.get(id=project.id).slug != "zzz"
        assert not ProjectBookmark.objects.filter(user_id=user.id, project_id=project.id).exists()

    @with_feature("organizations:team-roles")
    def test_member_with_team_role(self) -> None:
        user = self.create_user("bar@example.com")
        self.create_member(
            user=user,
            organization=self.organization,
            role="member",
        )

        team = self.create_team(organization=self.organization)
        project = self.create_project(teams=[team])
        self.create_team_membership(user=user, team=team, role="admin")

        self.login_as(user=user)

        self.get_success_response(
            self.organization.slug,
            project.slug,
            slug="zzz",
            isBookmarked="true",
        )

        assert Project.objects.get(id=project.id).slug == "zzz"
        assert ProjectBookmark.objects.filter(user_id=user.id, project_id=project.id).exists()

    def test_name(self) -> None:
        self.get_success_response(self.org_slug, self.proj_slug, name="hello world")
        project = Project.objects.get(id=self.project.id)
        assert project.name == "hello world"

    def test_slug(self) -> None:
        with outbox_runner():
            self.get_success_response(self.org_slug, self.proj_slug, slug="foobar")
        project = Project.objects.get(id=self.project.id)
        assert project.slug == "foobar"
        assert ProjectRedirect.objects.filter(project=self.project, redirect_slug=self.proj_slug)
        with assume_test_silo_mode(SiloMode.CONTROL):
            assert AuditLogEntry.objects.filter(
                organization_id=project.organization_id,
                event=audit_log.get_event_id("PROJECT_EDIT"),
            ).exists()

    def test_invalid_slug(self) -> None:
        new_project = self.create_project()
        self.get_error_response(
            self.org_slug,
            self.proj_slug,
            slug=new_project.slug,
            status_code=400,
        )
        project = Project.objects.get(id=self.project.id)
        assert project.slug != new_project.slug

    def test_invalid_numeric_slug(self) -> None:
        response = self.get_error_response(
            self.org_slug,
            self.proj_slug,
            slug="1234",
            status_code=400,
        )
        assert response.data["slug"][0] == DEFAULT_SLUG_ERROR_MESSAGE

    def test_reserved_slug(self) -> None:
        self.get_error_response(
            self.org_slug,
            self.proj_slug,
            slug=list(RESERVED_PROJECT_SLUGS)[0],
            status_code=400,
        )

    def test_platform(self) -> None:
        self.get_success_response(self.org_slug, self.proj_slug, platform="python")
        project = Project.objects.get(id=self.project.id)
        assert project.platform == "python"

    def test_platform_invalid(self) -> None:
        self.get_error_response(self.org_slug, self.proj_slug, platform="lol", status_code=400)

    def test_filter_list_writes_its_row_and_reads_back_unchanged(self) -> None:
        options = {
            "filters:error_messages": "TypeError*\n# old\nValueError*",
            "filters:releases": "1.*",
        }
        with self.feature("projects:custom-inbound-filters"):
            self.get_success_response(self.org_slug, self.proj_slug, options=options)

        project = Project.objects.get(id=self.project.id)
        lines = ["TypeError*", "# old", "ValueError*"]
        assert project.get_option("sentry:error_messages") == lines
        assert project.get_option("sentry:releases") == ["1.*"]
        rows = CustomInboundFilter.objects.filter(project_id=project.id).order_by("legacy_filter")
        assert [(row.legacy_filter, row.data_type, row.conditions) for row in rows] == [
            (
                "error-message",
                "error",
                [{"type": "error_message", "operator": "glob", "value": lines}],
            ),
            ("release-version", "all", [{"type": "release", "operator": "glob", "value": ["1.*"]}]),
        ]

        with self.feature("projects:custom-inbound-filters"):
            response = self.get_success_response(self.org_slug, self.proj_slug, method="get")
        assert response.data["options"]["filters:error_messages"] == "\n".join(lines)
        assert response.data["options"]["filters:releases"] == "1.*"

    @with_feature("organizations:inbound-filters-v2")
    def test_filter_list_at_v2_reads_its_row_and_writes_it_with_the_option(self) -> None:
        self.create_project_custom_inbound_filter(
            project=self.project,
            data_type="error",
            conditions=[{"type": "error_message", "value": ["Stored*"]}],
            legacy_filter=LegacyFilter.ERROR_MESSAGE,
        )
        self.project.update_option("sentry:error_messages", ["stale"])

        with self.feature("projects:custom-inbound-filters"):
            response = self.get_success_response(self.org_slug, self.proj_slug, method="get")
        assert response.data["options"]["filters:error_messages"] == "Stored*"

        with self.feature("projects:custom-inbound-filters"):
            self.get_success_response(
                self.org_slug,
                self.proj_slug,
                options={"filters:error_messages": "TypeError*\n# old"},
            )

        project = Project.objects.get(id=self.project.id)
        assert project.get_option("sentry:error_messages") == ["TypeError*", "# old"]
        row = CustomInboundFilter.objects.get(project_id=project.id, legacy_filter="error-message")
        assert row.conditions == [
            {"type": "error_message", "operator": "glob", "value": ["TypeError*", "# old"]}
        ]

    def test_options(self) -> None:
        options: dict[str, Any] = {
            "sentry:resolve_age": 1,
            "sentry:scrub_data": False,
            "sentry:scrub_defaults": False,
            "sentry:sensitive_fields": ["foo", "bar"],
            "sentry:safe_fields": ["token"],
            "sentry:store_crash_reports": 0,
            "sentry:relay_pii_config": '{"applications": {"freeform": []}}',
            "sentry:csp_ignored_sources_defaults": False,
            "sentry:csp_ignored_sources": "foo\nbar",
            "sentry:grouping_config": "some-config",
            "filters:blacklisted_ips": "127.0.0.1\n198.51.100.0",
            "filters:releases": "1.*\n2.1.*",
            "filters:error_messages": "TypeError*\n*: integer division by modulo or zero",
            "filters:log_messages": "Updated*\n*.sentry.io",
            "filters:trace_metric_names": "counter.*\n*.duration",
            "mail:subject_prefix": "[Sentry]",
            "sentry:scrub_ip_address": False,
            "sentry:origins": "*",
            "sentry:scrape_javascript": False,
            "sentry:token": "*",
            "sentry:token_header": "*",
            "sentry:verify_ssl": False,
            "sentry:replay_hydration_error_issues": True,
            "sentry:toolbar_allowed_origins": "*.sentry.io\nexample.net  \nnugettrends.com",
            "sentry:replay_rage_click_issues": True,
            "sentry:relay_automatic_json_expansion": True,
            "sentry:feedback_user_report_notifications": True,
            "sentry:feedback_ai_spam_detection": True,
            "feedback:branding": False,
            "filters:react-hydration-errors": True,
            "filters:chunk-load-error": True,
        }
        with (
            self.feature(
                [
                    "projects:custom-inbound-filters",
                    "organizations:ourlogs-ingestion",
                    "organizations:tracemetrics-ingestion",
                ]
            ),
            outbox_runner(),
        ):
            self.get_success_response(self.org_slug, self.proj_slug, options=options)

        project = Project.objects.get(id=self.project.id)
        assert project.get_option("sentry:origins", []) == options["sentry:origins"].split("\n")
        assert project.get_option("sentry:resolve_age", 0) == options["sentry:resolve_age"]
        assert project.get_option("sentry:scrub_data", True) == options["sentry:scrub_data"]
        with assume_test_silo_mode(SiloMode.CONTROL):
            assert AuditLogEntry.objects.filter(
                organization_id=project.organization_id,
                event=audit_log.get_event_id("PROJECT_EDIT"),
            ).exists()
        assert project.get_option("sentry:scrub_defaults", True) == options["sentry:scrub_defaults"]
        with assume_test_silo_mode(SiloMode.CONTROL):
            assert AuditLogEntry.objects.filter(
                organization_id=project.organization_id,
                event=audit_log.get_event_id("PROJECT_EDIT"),
            ).exists()
        assert (
            project.get_option("sentry:sensitive_fields", []) == options["sentry:sensitive_fields"]
        )
        with assume_test_silo_mode(SiloMode.CONTROL):
            assert AuditLogEntry.objects.filter(
                organization_id=project.organization_id,
                event=audit_log.get_event_id("PROJECT_EDIT"),
            ).exists()
        assert project.get_option("sentry:safe_fields", []) == options["sentry:safe_fields"]
        assert (
            project.get_option("sentry:store_crash_reports")
            == options["sentry:store_crash_reports"]
        )

        assert (
            project.get_option("sentry:relay_pii_config", "") == options["sentry:relay_pii_config"]
        )
        assert project.get_option("sentry:grouping_config", "") == options["sentry:grouping_config"]
        with assume_test_silo_mode(SiloMode.CONTROL):
            assert AuditLogEntry.objects.filter(
                organization_id=project.organization_id,
                event=audit_log.get_event_id("PROJECT_EDIT"),
            ).exists()
        assert (
            project.get_option("sentry:csp_ignored_sources_defaults", True)
            == options["sentry:csp_ignored_sources_defaults"]
        )
        assert project.get_option("sentry:csp_ignored_sources", []) == options[
            "sentry:csp_ignored_sources"
        ].split("\n")
        assert project.get_option("sentry:blacklisted_ips") == ["127.0.0.1", "198.51.100.0"]
        assert project.get_option("sentry:releases") == ["1.*", "2.1.*"]
        assert project.get_option("sentry:error_messages") == [
            "TypeError*",
            "*: integer division by modulo or zero",
        ]
        assert project.get_option("sentry:log_messages") == [
            "Updated*",
            "*.sentry.io",
        ]
        assert project.get_option("sentry:trace_metric_names") == [
            "counter.*",
            "*.duration",
        ]
        assert project.get_option("mail:subject_prefix", "[Sentry]")
        with assume_test_silo_mode(SiloMode.CONTROL):
            assert AuditLogEntry.objects.filter(
                organization_id=project.organization_id,
                event=audit_log.get_event_id("PROJECT_EDIT"),
            ).exists()
        assert project.get_option("sentry:resolve_age", 1)
        with assume_test_silo_mode(SiloMode.CONTROL):
            assert AuditLogEntry.objects.filter(
                organization_id=project.organization_id,
                event=audit_log.get_event_id("PROJECT_EDIT"),
            ).exists()
        assert (
            project.get_option("sentry:scrub_ip_address", True)
            == options["sentry:scrub_ip_address"]
        )
        with assume_test_silo_mode(SiloMode.CONTROL):
            assert AuditLogEntry.objects.filter(
                organization_id=project.organization_id,
                event=audit_log.get_event_id("PROJECT_EDIT"),
            ).exists()
        assert project.get_option("sentry:origins", "*")
        with assume_test_silo_mode(SiloMode.CONTROL):
            assert AuditLogEntry.objects.filter(
                organization_id=project.organization_id,
                event=audit_log.get_event_id("PROJECT_EDIT"),
            ).exists()
        assert (
            project.get_option("sentry:scrape_javascript", False)
            == options["sentry:scrape_javascript"]
        )
        with assume_test_silo_mode(SiloMode.CONTROL):
            assert AuditLogEntry.objects.filter(
                organization_id=project.organization_id,
                event=audit_log.get_event_id("PROJECT_EDIT"),
            ).exists()
        assert project.get_option("sentry:token", "*")
        with assume_test_silo_mode(SiloMode.CONTROL):
            assert AuditLogEntry.objects.filter(
                organization_id=project.organization_id,
                event=audit_log.get_event_id("PROJECT_EDIT"),
            ).exists()
        assert project.get_option("sentry:token_header", "*")
        with assume_test_silo_mode(SiloMode.CONTROL):
            assert AuditLogEntry.objects.filter(
                organization_id=project.organization_id,
                event=audit_log.get_event_id("PROJECT_EDIT"),
            ).exists()
        assert project.get_option("sentry:verify_ssl", False) == options["sentry:verify_ssl"]
        with assume_test_silo_mode(SiloMode.CONTROL):
            assert AuditLogEntry.objects.filter(
                organization_id=project.organization_id,
                event=audit_log.get_event_id("PROJECT_EDIT"),
            ).exists()
        assert project.get_option("feedback:branding") == "0"
        assert project.get_option("sentry:replay_hydration_error_issues") is True
        assert project.get_option("sentry:toolbar_allowed_origins") == [
            "*.sentry.io",
            "example.net",
            "nugettrends.com",
        ]
        assert project.get_option("sentry:replay_rage_click_issues") is True
        assert project.get_option("sentry:relay_automatic_json_expansion") is True
        assert project.get_option("sentry:feedback_user_report_notifications") is True
        assert project.get_option("sentry:feedback_ai_spam_detection") is True

        with assume_test_silo_mode(SiloMode.CONTROL):
            assert AuditLogEntry.objects.filter(
                organization_id=project.organization_id,
                event=audit_log.get_event_id("PROJECT_EDIT"),
            ).exists()
        assert project.get_option("filters:react-hydration-errors", "1")
        assert project.get_option("filters:chunk-load-error", "1")

    def test_preprod_snapshot_pr_comments_option(self) -> None:
        self.get_success_response(
            self.org_slug, self.proj_slug, preprodSnapshotPrCommentsEnabled=False
        )
        project = Project.objects.get(id=self.project.id)
        assert project.get_option("sentry:preprod_snapshot_pr_comments_enabled") is False

    def test_preprod_snapshot_pr_comments_post_on_added_option(self) -> None:
        self.get_success_response(
            self.org_slug, self.proj_slug, preprodSnapshotPrCommentsPostOnAdded=True
        )
        project = Project.objects.get(id=self.project.id)
        assert project.get_option("sentry:preprod_snapshot_pr_comments_post_on_added") is True

    def test_preprod_snapshot_pr_comments_post_on_removed_option(self) -> None:
        self.get_success_response(
            self.org_slug, self.proj_slug, preprodSnapshotPrCommentsPostOnRemoved=False
        )
        project = Project.objects.get(id=self.project.id)
        assert project.get_option("sentry:preprod_snapshot_pr_comments_post_on_removed") is False

    def test_preprod_snapshot_pr_comments_post_on_changed_option(self) -> None:
        self.get_success_response(
            self.org_slug, self.proj_slug, preprodSnapshotPrCommentsPostOnChanged=False
        )
        project = Project.objects.get(id=self.project.id)
        assert project.get_option("sentry:preprod_snapshot_pr_comments_post_on_changed") is False

    def test_preprod_snapshot_pr_comments_post_on_renamed_option(self) -> None:
        self.get_success_response(
            self.org_slug, self.proj_slug, preprodSnapshotPrCommentsPostOnRenamed=True
        )
        project = Project.objects.get(id=self.project.id)
        assert project.get_option("sentry:preprod_snapshot_pr_comments_post_on_renamed") is True

    def test_preprod_size_pr_comments_enabled_option(self) -> None:
        self.get_success_response(self.org_slug, self.proj_slug, preprodSizePrCommentsEnabled=True)
        project = Project.objects.get(id=self.project.id)
        assert project.get_option("sentry:preprod_size_pr_comments_enabled") is True

    def test_preprod_size_pr_comments_rules_option(self) -> None:
        rules = [
            {
                "id": "r1",
                "metric": "install_size",
                "measurement": "absolute",
                "value": 1000000,
                "artifactType": "main_artifact",
                "filterQuery": "",
            }
        ]
        self.get_success_response(self.org_slug, self.proj_slug, preprodSizePrCommentsRules=rules)
        project = Project.objects.get(id=self.project.id)
        assert project.get_option("sentry:preprod_size_pr_comments_rules") == rules

    def test_bookmarks(self) -> None:
        self.get_success_response(self.org_slug, self.proj_slug, isBookmarked="false")
        assert not ProjectBookmark.objects.filter(
            project_id=self.project.id, user_id=self.user.id
        ).exists()

    def test_security_token(self) -> None:
        with outbox_runner():
            resp = self.get_success_response(
                self.org_slug, self.proj_slug, securityToken="fizzbuzz"
            )
        assert self.project.get_security_token() == "fizzbuzz"
        assert resp.data["securityToken"] == "fizzbuzz"
        with assume_test_silo_mode(SiloMode.CONTROL):
            entry = AuditLogEntry.objects.get(
                organization_id=self.organization.id,
                event=audit_log.get_event_id("PROJECT_EDIT"),
            )
            assert entry.data["sentry:token"] == "[Filtered]"

        # can delete
        resp = self.get_success_response(self.org_slug, self.proj_slug, securityToken="")
        assert self.project.get_security_token() == ""
        assert resp.data["securityToken"] == ""
        resp = self.client.get(reverse(self.endpoint, args=[self.org_slug, self.proj_slug]))
        assert resp.status_code == 200
        assert resp.data["securityToken"] == ""
        assert self.project.get_option("sentry:token") == ""

    def test_security_token_header(self) -> None:
        value = "X-Hello-World"
        resp = self.get_success_response(self.org_slug, self.proj_slug, securityTokenHeader=value)
        assert self.project.get_option("sentry:token_header") == "X-Hello-World"
        assert resp.data["securityTokenHeader"] == "X-Hello-World"

        # can delete
        resp = self.get_success_response(self.org_slug, self.proj_slug, securityTokenHeader="")
        assert self.project.get_option("sentry:token_header") == ""
        assert resp.data["securityTokenHeader"] == ""

    def test_security_token_header_max_length(self) -> None:
        # exactly 64 characters should succeed
        value = "X-" + "A" * 62
        assert len(value) == 64
        resp = self.get_success_response(self.org_slug, self.proj_slug, securityTokenHeader=value)
        assert self.project.get_option("sentry:token_header") == value
        assert resp.data["securityTokenHeader"] == value

        # 65 characters should fail
        resp = self.get_error_response(
            self.org_slug, self.proj_slug, securityTokenHeader="X-" + "A" * 63, status_code=400
        )
        assert b"securityTokenHeader" in resp.content

    def test_verify_ssl(self) -> None:
        resp = self.get_success_response(self.org_slug, self.proj_slug, verifySSL=False)
        assert self.project.get_option("sentry:verify_ssl") is False
        assert resp.data["verifySSL"] is False

    def test_scrub_ip_address(self) -> None:
        resp = self.get_success_response(self.org_slug, self.proj_slug, scrubIPAddresses=True)
        assert self.project.get_option("sentry:scrub_ip_address") is True
        assert resp.data["scrubIPAddresses"] is True

        resp = self.get_success_response(self.org_slug, self.proj_slug, scrubIPAddresses=False)
        assert self.project.get_option("sentry:scrub_ip_address") is False
        assert resp.data["scrubIPAddresses"] is False

    def test_enable_native_source_server_mapping(self) -> None:
        resp = self.get_success_response(self.org_slug, self.proj_slug)
        assert resp.data["enableNativeSourceServerMapping"] is False

        resp = self.get_success_response(
            self.org_slug, self.proj_slug, enableNativeSourceServerMapping=True
        )
        assert self.project.get_option("sentry:enable_native_source_server_mapping") is True
        assert resp.data["enableNativeSourceServerMapping"] is True

        resp = self.get_success_response(
            self.org_slug, self.proj_slug, enableNativeSourceServerMapping=False
        )
        assert self.project.get_option("sentry:enable_native_source_server_mapping") is False
        assert resp.data["enableNativeSourceServerMapping"] is False

    def test_scrape_javascript(self) -> None:
        resp = self.get_success_response(self.org_slug, self.proj_slug, scrapeJavaScript=False)
        assert self.project.get_option("sentry:scrape_javascript") is False
        assert resp.data["scrapeJavaScript"] is False

    def test_enable_auto_release_creation(self) -> None:
        resp = self.get_success_response(
            self.org_slug, self.proj_slug, enableAutoReleaseCreation=False
        )
        assert self.project.get_option("sentry:enable_auto_release_creation") is False
        assert resp.data["enableAutoReleaseCreation"] is False

        resp = self.get_success_response(
            self.org_slug, self.proj_slug, enableAutoReleaseCreation=True
        )
        assert self.project.get_option("sentry:enable_auto_release_creation") is True
        assert resp.data["enableAutoReleaseCreation"] is True

    def test_default_environment(self) -> None:
        resp = self.get_success_response(self.org_slug, self.proj_slug, defaultEnvironment="dev")
        assert self.project.get_option("sentry:default_environment") == "dev"
        assert resp.data["defaultEnvironment"] == "dev"

        resp = self.get_success_response(self.org_slug, self.proj_slug, defaultEnvironment="")
        assert self.project.get_option("sentry:default_environment") == ""
        assert resp.data["defaultEnvironment"] == ""

    def test_resolve_age(self) -> None:
        resp = self.get_success_response(self.org_slug, self.proj_slug, resolveAge=5)
        assert self.project.get_option("sentry:resolve_age") == 5
        assert resp.data["resolveAge"] == 5

        # can set to 0 or delete
        resp = self.get_success_response(self.org_slug, self.proj_slug, resolveAge="")
        assert self.project.get_option("sentry:resolve_age") == 0
        assert resp.data["resolveAge"] == 0

    def test_allowed_domains(self) -> None:
        value = ["foobar.com", "https://example.com"]
        resp = self.get_success_response(self.org_slug, self.proj_slug, allowedDomains=value)
        assert self.project.get_option("sentry:origins") == ["foobar.com", "https://example.com"]
        assert resp.data["allowedDomains"] == ["foobar.com", "https://example.com"]

        # cannot be empty
        resp = self.get_error_response(
            self.org_slug, self.proj_slug, allowedDomains="", status_code=400
        )
        assert self.project.get_option("sentry:origins") == ["foobar.com", "https://example.com"]
        assert resp.data["allowedDomains"] == [
            "Empty value will block all requests, use * to accept from all domains"
        ]

        resp = self.get_success_response(
            self.org_slug,
            self.proj_slug,
            allowedDomains=["*", ""],
        )
        assert self.project.get_option("sentry:origins") == ["*"]
        assert resp.data["allowedDomains"] == ["*"]

    def test_safe_fields(self) -> None:
        value = ["foobar", "extra.fields.**"]
        resp = self.get_success_response(self.org_slug, self.proj_slug, safeFields=value)
        assert self.project.get_option("sentry:safe_fields") == [
            "foobar",
            "extra.fields.**",
        ]
        assert resp.data["safeFields"] == ["foobar", "extra.fields.**"]

        value = ["er ror", "double.**.wildcard.**"]
        resp = self.get_error_response(self.org_slug, self.proj_slug, safeFields=value)
        assert resp.data["safeFields"] == [
            'Invalid syntax near "er ror" (line 1),\nDeep wildcard used more than once (line 2)',
        ]

    def test_highlight_tags(self) -> None:
        # Unrelated change returns presets
        resp = self.get_success_response(self.org_slug, self.proj_slug)
        assert self.project.get_option("sentry:highlight_tags") is None
        preset = get_highlight_preset_for_project(self.project)
        assert resp.data["highlightTags"] == preset["tags"]
        assert resp.data["highlightPreset"] == preset

        # Set to custom
        highlight_tags = ["bears", "beets", "battlestar_galactica", "blue bugs"]
        resp = self.get_success_response(
            self.org_slug,
            self.proj_slug,
            highlightTags=highlight_tags,
        )
        assert self.project.get_option("sentry:highlight_tags") == highlight_tags
        assert resp.data["highlightTags"] == highlight_tags

        # Set to empty
        resp = self.get_success_response(
            self.org_slug,
            self.proj_slug,
            highlightTags=[],
        )
        assert self.project.get_option("sentry:highlight_tags") == []
        assert resp.data["highlightTags"] == []
        assert resp.data["highlightPreset"] == preset

    def test_highlight_context(self) -> None:
        # Unrelated change returns presets
        resp = self.get_success_response(self.org_slug, self.proj_slug)
        preset = get_highlight_preset_for_project(self.project)
        assert self.project.get_option("sentry:highlight_context") is None
        assert resp.data["highlightContext"] == preset["context"]
        assert resp.data["highlightPreset"] == preset

        # Set to custom with different separators
        highlight_context_types = ["birdwords", "bird-words", "bird words"]
        for highlight_context_type in highlight_context_types:
            highlight_context_value = [
                "red",
                "robin",
                "blue",
                "jay",
                "red",
                "blue",
                "canadian goose",
            ]
            highlight_context = {highlight_context_type: highlight_context_value}
            resp = self.get_success_response(
                self.org_slug,
                self.proj_slug,
                highlightContext=highlight_context,
            )
            option_result = self.project.get_option("sentry:highlight_context")
            resp_result = resp.data["highlightContext"]
            for highlight_context_key in highlight_context[highlight_context_type]:
                assert highlight_context_key in option_result[highlight_context_type]
                assert highlight_context_key in resp_result[highlight_context_type]

            # Filters duplicates
            assert (
                len(option_result[highlight_context_type])
                == len(resp_result[highlight_context_type])
                == 5
            )

        # Set to empty
        resp = self.get_success_response(
            self.org_slug,
            self.proj_slug,
            highlightContext={},
        )
        assert self.project.get_option("sentry:highlight_context") == {}
        assert resp.data["highlightContext"] == {}
        assert resp.data["highlightPreset"] == preset

        # Checking validation
        resp = self.get_error_response(
            self.org_slug,
            self.proj_slug,
            highlightContext=["bird-words", ["red", "blue"]],
        )
        assert "Expected a dictionary" in resp.data["highlightContext"][0]
        resp = self.get_error_response(
            self.org_slug,
            self.proj_slug,
            highlightContext={"": ["empty", "context", "type"]},
        )
        assert "Key '' is invalid" in resp.data["highlightContext"][0]
        resp = self.get_error_response(
            self.org_slug,
            self.proj_slug,
            highlightContext={"! {} #$%$?": ["empty", "context", "type"]},
        )
        assert "Key '! {} #$%$?' is invalid" in resp.data["highlightContext"][0]
        resp = self.get_error_response(
            self.org_slug,
            self.proj_slug,
            highlightContext={"bird \n words": ["empty", "context", "type"]},
        )
        assert "Key 'bird \n words' is invalid" in resp.data["highlightContext"][0]
        resp = self.get_error_response(
            self.org_slug,
            self.proj_slug,
            highlightContext={"bird-words": ["invalid", 123, "integer"]},
        )
        assert "must be a list of strings" in resp.data["highlightContext"][0]

    @with_feature("organizations:investigations-first-class-slack")
    @mock.patch(
        "sentry.integrations.slack.default_channel.get_slack_entity_info",
        return_value={"channel": {"name": "backend"}},
    )
    def test_default_slack_channel_can_be_set_and_cleared(self, mock_info: mock.MagicMock) -> None:
        integration = self.create_integration(
            organization=self.organization, provider="slack", external_id="TSLACK"
        )
        org_channel = {"integration_id": integration.id, "channel_id": "C1", "channel_name": "a"}
        self.organization.update_option("sentry:default_channel:slack", org_channel)

        with outbox_runner():
            response = self.get_success_response(
                self.org_slug,
                self.proj_slug,
                defaultSlackChannel={"integrationId": integration.id, "channelId": "C123"},
            )

        assert response.data["defaultSlackChannel"] == {
            "integrationId": str(integration.id),
            "channelId": "C123",
            "channelName": "backend",
        }
        assert self.project.get_option("sentry:default_channel:slack") == {
            "integration_id": integration.id,
            "channel_id": "C123",
            "channel_name": "backend",
        }

        response = self.get_success_response(
            self.org_slug, self.proj_slug, defaultSlackChannel=None
        )

        # The project falls back to the organization's channel, which isn't its own.
        assert response.data["defaultSlackChannel"] is None
        assert self.project.get_option("sentry:default_channel:slack") is None

    @with_feature("organizations:investigations-first-class-slack")
    def test_default_slack_channel_must_be_a_slack_install(self) -> None:
        github = self.create_integration(
            organization=self.organization, provider="github", external_id="github"
        )

        self.get_error_response(
            self.org_slug,
            self.proj_slug,
            status_code=400,
            defaultSlackChannel={"integrationId": github.id, "channelId": "C123"},
        )

    @with_feature("organizations:investigations-first-class-slack")
    @mock.patch(
        "sentry.integrations.slack.default_channel.get_slack_entity_info",
        return_value={"channel": {"name": "backend"}},
    )
    def test_default_slack_channel_must_use_the_workspace_with_the_defaults(
        self, mock_info: mock.MagicMock
    ) -> None:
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

        self.get_error_response(
            self.org_slug,
            self.proj_slug,
            status_code=400,
            defaultSlackChannel={"integrationId": slack.id, "channelId": "C123"},
        )
        self.get_success_response(
            self.org_slug,
            self.proj_slug,
            defaultSlackChannel={"integrationId": other.id, "channelId": "C123"},
        )

    def test_default_slack_channel_needs_the_feature(self) -> None:
        channel = {"integration_id": 1, "channel_id": "C123", "channel_name": "backend"}
        self.project.update_option("sentry:default_channel:slack", channel)

        for value in ({"integrationId": 1, "channelId": "C456"}, None):
            self.get_error_response(
                self.org_slug, self.proj_slug, status_code=400, defaultSlackChannel=value
            )
        response = self.get_success_response(self.org_slug, self.proj_slug, platform="native")

        assert "defaultSlackChannel" not in response.data
        assert self.project.get_option("sentry:default_channel:slack") == channel

    @with_feature("organizations:seer-impact-assessment")
    def test_impact_assessment_project_context(self) -> None:
        context = "Customers use this project to complete purchases."
        project_edit = audit_log.get_event_id("PROJECT_EDIT")

        with outbox_runner():
            response = self.get_success_response(
                self.org_slug,
                self.proj_slug,
                impactAssessmentProjectContext=context,
            )

        assert response.data["impactAssessmentProjectContext"] == context
        assert self.project.get_option("sentry:impact_assessment_project_context") == context
        with assume_test_silo_mode(SiloMode.CONTROL):
            audit_entry = AuditLogEntry.objects.get(
                organization_id=self.organization.id, event=project_edit
            )
            assert audit_entry.data["old_impact_assessment_project_context"] is None
            assert audit_entry.data["new_impact_assessment_project_context"] == context

        with outbox_runner():
            response = self.get_success_response(
                self.org_slug,
                self.proj_slug,
                impactAssessmentProjectContext="",
            )

        assert response.data["impactAssessmentProjectContext"] is None
        assert self.project.get_option("sentry:impact_assessment_project_context") is None
        with assume_test_silo_mode(SiloMode.CONTROL):
            audit_entry = AuditLogEntry.objects.filter(
                organization_id=self.organization.id, event=project_edit
            ).latest("datetime")
            assert audit_entry.data["old_impact_assessment_project_context"] == context
            assert audit_entry.data["new_impact_assessment_project_context"] is None

    @with_feature("organizations:seer-impact-assessment")
    def test_impact_assessment_project_context_empty_when_unset_is_not_a_change(self) -> None:
        with outbox_runner():
            self.get_success_response(
                self.org_slug,
                self.proj_slug,
                impactAssessmentProjectContext="",
            )

        assert self.project.get_option("sentry:impact_assessment_project_context") is None
        with assume_test_silo_mode(SiloMode.CONTROL):
            audit_entry = AuditLogEntry.objects.get(
                organization_id=self.organization.id,
                event=audit_log.get_event_id("PROJECT_EDIT"),
            )
            assert "old_impact_assessment_project_context" not in audit_entry.data
            assert "new_impact_assessment_project_context" not in audit_entry.data

    @with_feature("organizations:seer-impact-assessment")
    def test_impact_assessment_project_context_max_length(self) -> None:
        response = self.get_error_response(
            self.org_slug,
            self.proj_slug,
            impactAssessmentProjectContext="a" * 4_001,
        )

        assert (
            "Ensure this field has no more than 4000 characters"
            in response.data["impactAssessmentProjectContext"][0]
        )

    def test_impact_assessment_project_context_requires_feature(self) -> None:
        response = self.get_error_response(
            self.org_slug,
            self.proj_slug,
            impactAssessmentProjectContext="Customers use this project to complete purchases.",
            status_code=400,
        )

        assert (
            "Organization does not have the impact assessment feature enabled."
            in response.data["impactAssessmentProjectContext"][0]
        )
        assert self.project.get_option("sentry:impact_assessment_project_context") is None

    def test_store_crash_reports(self) -> None:
        resp = self.get_success_response(self.org_slug, self.proj_slug, storeCrashReports=10)
        assert self.project.get_option("sentry:store_crash_reports") == 10
        assert resp.data["storeCrashReports"] == 10

    def test_store_crash_reports_exceeded(self) -> None:
        # NB: Align with test_organization_details.py
        data = {"storeCrashReports": 101}

        resp = self.get_error_response(self.org_slug, self.proj_slug, status_code=400, **data)
        assert self.project.get_option("sentry:store_crash_reports") is None
        assert b"storeCrashReports" in resp.content

    def test_store_crash_reports_inherit_organization_settings(self) -> None:
        resp = self.get_success_response(self.org_slug, self.proj_slug, storeCrashReports=None)
        assert self.project.get_option("sentry:store_crash_reports") is None
        assert resp.data["storeCrashReports"] is None

    def test_debug_files_role(self) -> None:
        # Test setting a valid role
        resp = self.get_success_response(self.org_slug, self.proj_slug, debugFilesRole="admin")
        assert self.project.get_option("sentry:debug_files_role") == "admin"
        assert resp.data["debugFilesRole"] == "admin"

        # Test setting another valid role
        resp = self.get_success_response(self.org_slug, self.proj_slug, debugFilesRole="member")
        assert self.project.get_option("sentry:debug_files_role") == "member"
        assert resp.data["debugFilesRole"] == "member"

        # Test setting to None (inherit from organization)
        resp = self.get_success_response(self.org_slug, self.proj_slug, debugFilesRole=None)
        assert self.project.get_option("sentry:debug_files_role") is None
        assert resp.data["debugFilesRole"] is None

    def test_debug_files_role_invalid(self) -> None:
        # Test with invalid role
        self.get_error_response(
            self.org_slug, self.proj_slug, debugFilesRole="invalid_role", status_code=400
        )
        assert self.project.get_option("sentry:debug_files_role") is None

    def test_react_hydration_errors(self) -> None:
        options = {"filters:react-hydration-errors": False}
        resp = self.get_success_response(self.org_slug, self.proj_slug, options=options)
        assert self.project.get_option("filters:react-hydration-errors") == "0"
        assert resp.data["options"]["filters:react-hydration-errors"] is False

        options = {"filters:react-hydration-errors": True}
        resp = self.get_success_response(self.org_slug, self.proj_slug, options=options)
        assert self.project.get_option("filters:react-hydration-errors") == "1"
        assert resp.data["options"]["filters:react-hydration-errors"] is True

    def test_chunk_load_error(self) -> None:
        options = {"filters:chunk-load-error": False}
        resp = self.get_success_response(self.org_slug, self.proj_slug, options=options)
        assert self.project.get_option("filters:chunk-load-error") == "0"
        assert resp.data["options"]["filters:chunk-load-error"] is False

        options = {"filters:chunk-load-error": True}
        resp = self.get_success_response(self.org_slug, self.proj_slug, options=options)
        assert self.project.get_option("filters:chunk-load-error") == "1"
        assert resp.data["options"]["filters:chunk-load-error"] is True

    def test_relay_pii_config(self) -> None:
        value = '{"applications": {"freeform": []}}'
        resp = self.get_success_response(self.org_slug, self.proj_slug, relayPiiConfig=value)
        assert self.project.get_option("sentry:relay_pii_config") == value
        assert resp.data["relayPiiConfig"] == value

    def test_options_invalid_relay_pii_config(self) -> None:
        bare_string_redaction = orjson.dumps(
            {
                "rules": {
                    "0": {
                        "type": "anything",
                        "redaction": "remove",
                        "attributes": ["$user.geo.**"],
                    }
                }
            }
        ).decode()
        invalid_values: list[object] = [
            "not json",
            bare_string_redaction,
            {"applications": {}},
            None,
        ]
        for value in invalid_values:
            resp = self.get_error_response(
                self.org_slug,
                self.proj_slug,
                options={"sentry:relay_pii_config": value},
                status_code=400,
            )
            assert "sentry:relay_pii_config" in resp.data["options"]
        assert self.project.get_option("sentry:relay_pii_config") is None

    def test_options_invalid_safe_fields(self) -> None:
        resp = self.get_error_response(
            self.org_slug,
            self.proj_slug,
            options={"sentry:safe_fields": ["er ror"]},
            status_code=400,
        )
        assert "sentry:safe_fields" in resp.data["options"]
        assert self.project.get_option("sentry:safe_fields") is None

    def test_options_invalid_sensitive_fields(self) -> None:
        for value in (["foo", " "], "foo", ["x" * 4001]):
            resp = self.get_error_response(
                self.org_slug,
                self.proj_slug,
                options={"sentry:sensitive_fields": value},
                status_code=400,
            )
            assert "sentry:sensitive_fields" in resp.data["options"]
        assert self.project.get_option("sentry:sensitive_fields") is None

    def test_sensitive_fields(self) -> None:
        value = ["foobar.com", "https://example.com"]
        resp = self.get_success_response(self.org_slug, self.proj_slug, sensitiveFields=value)
        assert self.project.get_option("sentry:sensitive_fields") == [
            "foobar.com",
            "https://example.com",
        ]
        assert resp.data["sensitiveFields"] == ["foobar.com", "https://example.com"]

    def test_sensitive_fields_too_long(self) -> None:
        value = 1000 * ["0123456789"] + ["1"]
        resp = self.get_response(self.org_slug, self.proj_slug, sensitiveFields=value)
        assert resp.status_code == 400

    def test_data_scrubber(self) -> None:
        resp = self.get_success_response(self.org_slug, self.proj_slug, dataScrubber=False)
        assert self.project.get_option("sentry:scrub_data") is False
        assert resp.data["dataScrubber"] is False

    def test_data_scrubber_defaults(self) -> None:
        resp = self.get_success_response(self.org_slug, self.proj_slug, dataScrubberDefaults=False)
        assert self.project.get_option("sentry:scrub_defaults") is False
        assert resp.data["dataScrubberDefaults"] is False

    def test_digests_delay(self) -> None:
        self.get_success_response(self.org_slug, self.proj_slug, digestsMinDelay=1000)
        assert self.project.get_option("digests:mail:minimum_delay") == 1000

        self.get_success_response(self.org_slug, self.proj_slug, digestsMaxDelay=1200)
        assert self.project.get_option("digests:mail:maximum_delay") == 1200

        self.get_success_response(
            self.org_slug, self.proj_slug, digestsMinDelay=300, digestsMaxDelay=600
        )
        assert self.project.get_option("digests:mail:minimum_delay") == 300
        assert self.project.get_option("digests:mail:maximum_delay") == 600

    def test_digests_min_without_max(self) -> None:
        self.get_success_response(self.org_slug, self.proj_slug, digestsMinDelay=1200)
        assert self.project.get_option("digests:mail:minimum_delay") == 1200

    def test_digests_max_without_min(self) -> None:
        self.get_success_response(self.org_slug, self.proj_slug, digestsMaxDelay=1200)
        assert self.project.get_option("digests:mail:maximum_delay") == 1200

    def test_invalid_digests_min_delay(self) -> None:
        min_delay = 120

        self.project.update_option("digests:mail:minimum_delay", min_delay)

        self.get_error_response(self.org_slug, self.proj_slug, digestsMinDelay=59, status_code=400)
        self.get_error_response(
            self.org_slug, self.proj_slug, digestsMinDelay=3601, status_code=400
        )

        assert self.project.get_option("digests:mail:minimum_delay") == min_delay

    def test_invalid_digests_max_delay(self) -> None:
        min_delay = 120
        max_delay = 360

        self.project.update_option("digests:mail:minimum_delay", min_delay)
        self.project.update_option("digests:mail:maximum_delay", max_delay)

        self.get_error_response(self.org_slug, self.proj_slug, digestsMaxDelay=59, status_code=400)
        self.get_error_response(
            self.org_slug, self.proj_slug, digestsMaxDelay=3601, status_code=400
        )

        assert self.project.get_option("digests:mail:maximum_delay") == max_delay

        # test sending only max
        self.get_error_response(self.org_slug, self.proj_slug, digestsMaxDelay=100, status_code=400)
        assert self.project.get_option("digests:mail:maximum_delay") == max_delay

        # test sending min + invalid max
        self.get_error_response(
            self.org_slug, self.proj_slug, digestsMinDelay=120, digestsMaxDelay=100, status_code=400
        )
        assert self.project.get_option("digests:mail:minimum_delay") == min_delay
        assert self.project.get_option("digests:mail:maximum_delay") == max_delay

    @mock.patch("sentry.api.base.create_audit_entry")
    def test_redacted_symbol_source_secrets(self, create_audit_entry: mock.MagicMock) -> None:
        with Feature({"organizations:custom-symbol-sources": True}):
            config = {
                "id": "honk",
                "name": "honk source",
                "layout": {
                    "type": "native",
                },
                "filters": {"filetypes": ["pe"]},
                "type": "http",
                "url": "http://honk.beep",
                "username": "honkhonk",
                "password": "beepbeep",
            }
            self.get_success_response(
                self.org_slug, self.proj_slug, symbolSources=orjson.dumps([config]).decode()
            )
            config["id"] = first_symbol_source_id(self.project.get_option("sentry:symbol_sources"))

            assert (
                self.project.get_option("sentry:symbol_sources") == orjson.dumps([config]).decode()
            )

            # redact password
            redacted_source = config.copy()
            redacted_source["password"] = {"hidden-secret": True}

            # check that audit entry was created with redacted password
            assert create_audit_entry.called

            ((_, kwargs),) = create_audit_entry.call_args_list
            assert kwargs["data"] == {
                "sentry:symbol_sources": [redacted_source],
                "id": self.project.id,
                "slug": self.project.slug,
                "name": self.project.name,
                "status": self.project.status,
                "public": self.project.public,
            }

            self.get_success_response(
                self.org_slug,
                self.proj_slug,
                symbolSources=orjson.dumps([redacted_source]).decode(),
            )
            # on save the magic object should be replaced with the previously set password
            assert (
                self.project.get_option("sentry:symbol_sources") == orjson.dumps([config]).decode()
            )

    @mock.patch("sentry.api.base.create_audit_entry")
    def test_redacted_symbol_source_secrets_unknown_secret(
        self, create_audit_entry: mock.MagicMock
    ) -> None:
        with Feature({"organizations:custom-symbol-sources": True}):
            config = {
                "id": "honk",
                "name": "honk source",
                "layout": {
                    "type": "native",
                },
                "filters": {"filetypes": ["pe"]},
                "type": "http",
                "url": "http://honk.beep",
                "username": "honkhonk",
                "password": "beepbeep",
            }
            self.get_success_response(
                self.org_slug, self.proj_slug, symbolSources=orjson.dumps([config]).decode()
            )
            config["id"] = first_symbol_source_id(self.project.get_option("sentry:symbol_sources"))

            assert (
                self.project.get_option("sentry:symbol_sources") == orjson.dumps([config]).decode()
            )

            # prepare new call, this secret is not known
            new_source = config.copy()
            new_source["password"] = {"hidden-secret": True}
            new_source["id"] = "oops"
            response = self.get_response(
                self.org_slug, self.proj_slug, symbolSources=orjson.dumps([new_source]).decode()
            )
            assert response.status_code == 400
            assert orjson.loads(response.content) == {
                "symbolSources": ["Hidden symbol source secret is missing a value"]
            }

    def test_redacted_symbol_source_secrets_destination_changed(self) -> None:
        with Feature({"organizations:custom-symbol-sources": True}):
            config = {
                "id": "honk",
                "name": "honk source",
                "layout": {
                    "type": "native",
                },
                "filters": {"filetypes": ["pe"]},
                "type": "http",
                "url": "http://honk.beep",
                "username": "honkhonk",
                "password": "beepbeep",
            }
            self.get_success_response(
                self.org_slug, self.proj_slug, symbolSources=orjson.dumps([config]).decode()
            )
            config["id"] = first_symbol_source_id(self.project.get_option("sentry:symbol_sources"))
            stored = self.project.get_option("sentry:symbol_sources")

            # Pointing the source elsewhere while keeping the redacted password must not send
            # the stored password to the new destination.
            redirected = config.copy()
            redirected["url"] = "http://attacker.example"
            redirected["password"] = {"hidden-secret": True}
            response = self.get_response(
                self.org_slug, self.proj_slug, symbolSources=orjson.dumps([redirected]).decode()
            )
            assert response.status_code == 400
            assert orjson.loads(response.content) == {
                "symbolSources": [
                    "Hidden symbol source secret must be provided again when changing `url`"
                ]
            }
            assert self.project.get_option("sentry:symbol_sources") == stored

            # Changing fields that don't affect the destination still keeps the password.
            renamed = config.copy()
            renamed["name"] = "renamed source"
            renamed["password"] = {"hidden-secret": True}
            self.get_success_response(
                self.org_slug, self.proj_slug, symbolSources=orjson.dumps([renamed]).decode()
            )
            (saved,) = orjson.loads(self.project.get_option("sentry:symbol_sources"))
            assert saved["name"] == "renamed source"
            assert saved["password"] == "beepbeep"

    def symbol_sources(self) -> list[dict[str, Any]]:
        project = Project.objects.get(id=self.project.id)
        source1 = {
            "id": "honk",
            "name": "honk source",
            "layout": {
                "type": "native",
            },
            "filters": {"filetypes": ["pe"]},
            "type": "http",
            "url": "http://honk.beep",
            "username": "honkhonk",
            "password": "beepbeep",
        }

        source2 = {
            "id": "bloop",
            "name": "bloop source",
            "layout": {
                "type": "native",
            },
            "filters": {"filetypes": ["pe"]},
            "type": "http",
            "url": "http://honk.beep",
            "username": "honkhonk",
            "password": "beepbeep",
        }

        project.update_option("sentry:symbol_sources", orjson.dumps([source1, source2]).decode())
        return [source1, source2]

    def test_symbol_sources_no_modification(self) -> None:
        source1, source2 = self.symbol_sources()
        project = Project.objects.get(id=self.project.id)
        with Feature({"organizations:custom-symbol-sources": False}):
            resp = self.get_response(
                self.org_slug,
                self.proj_slug,
                symbolSources=orjson.dumps([source1, source2]).decode(),
            )

            assert resp.status_code == 200
            assert project.get_option(
                "sentry:symbol_sources", orjson.dumps([source1, source2]).decode()
            )

    def test_symbol_sources_deletion(self) -> None:
        source1, source2 = self.symbol_sources()
        project = Project.objects.get(id=self.project.id)
        with Feature({"organizations:custom-symbol-sources": False}):
            resp = self.get_response(
                self.org_slug, self.proj_slug, symbolSources=orjson.dumps([source1]).decode()
            )

            assert resp.status_code == 200
            assert project.get_option("sentry:symbol_sources", orjson.dumps([source1]).decode())

    def test_no_setting_grouping_configs(self) -> None:
        response = self.get_error_response(
            self.org_slug, self.proj_slug, groupingConfig="some config", status_code=400
        )
        assert "Grouping config cannot be manually set" in response.text

        response = self.get_error_response(
            self.org_slug, self.proj_slug, secondaryGroupingConfig="another config", status_code=400
        )
        assert "Secondary grouping config cannot be manually set" in response.text

        response = self.get_error_response(
            self.org_slug, self.proj_slug, secondaryGroupingExpiry=12311121, status_code=400
        )
        assert "Secondary grouping expiry cannot be manually set" in response.text


class CopyProjectSettingsTest(APITestCase):
    endpoint = "sentry-api-0-project-details"
    method = "put"

    def setUp(self) -> None:
        super().setUp()
        self.login_as(user=self.user)

        self.options_dict = {
            "sentry:resolve_age": 1,
            "sentry:scrub_data": False,
            "sentry:scrub_defaults": False,
        }
        self.other_project = self.create_project()
        for key, value in self.options_dict.items():
            self.other_project.update_option(key=key, value=value)

        self.teams = [self.create_team(), self.create_team(), self.create_team()]

        for team in self.teams:
            ProjectTeam.objects.create(team=team, project=self.other_project)

        self.environments = [
            self.create_environment(project=self.other_project),
            self.create_environment(project=self.other_project),
        ]

        self.ownership = ProjectOwnership.objects.create(
            project=self.other_project, raw='{"hello":"hello"}', schema={"hello": "hello"}
        )

        self.create_project_rule(project=self.other_project, name="rule1")
        self.create_project_rule(project=self.other_project, name="rule2")
        self.create_project_rule(project=self.other_project, name="rule3")
        self.rules = Rule.objects.filter(project_id=self.other_project.id).order_by("label")

    def assert_other_project_settings_not_changed(self) -> None:
        # other_project should not have changed. This should check that.
        self.assert_settings_copied(self.other_project)

    def assert_settings_copied(self, project: Project) -> None:
        for key, value in self.options_dict.items():
            assert project.get_option(key) == value

        project_teams = ProjectTeam.objects.filter(project_id=project.id, team__in=self.teams)
        assert len(project_teams) == len(self.teams)

        project_env = EnvironmentProject.objects.filter(
            project_id=project.id, environment__in=self.environments
        )
        assert len(project_env) == len(self.environments)

        ownership = ProjectOwnership.objects.get(project_id=project.id)
        assert ownership.raw == self.ownership.raw
        assert ownership.schema == self.ownership.schema

        rules = Rule.objects.filter(project_id=project.id).order_by("label")
        for rule, other_rule in zip(rules, self.rules):
            assert rule.label == other_rule.label

    def assert_settings_not_copied(self, project: Project, teams: Sequence[Team] = ()) -> None:
        for key in self.options_dict.keys():
            assert project.get_option(key) is None

        project_teams = ProjectTeam.objects.filter(project_id=project.id, team__in=teams)
        assert len(project_teams) == len(teams)

        project_envs = EnvironmentProject.objects.filter(project_id=project.id)
        assert len(project_envs) == 0

        assert not ProjectOwnership.objects.filter(project_id=project.id).exists()

        # project creation creates a default workflow, not a rule
        assert not Rule.objects.filter(project_id=project.id).exists()

    def test_simple(self) -> None:
        project = self.create_project()
        self.get_success_response(
            project.organization.slug, project.slug, copy_from_project=self.other_project.id
        )
        self.assert_settings_copied(project)
        self.assert_other_project_settings_not_changed()

    def test_additional_params_in_payload(self) -> None:
        # Right now these are overwritten with the copied project's settings
        project = self.create_project()
        data = {
            "copy_from_project": self.other_project.id,
            "sentry:resolve_age": 2,
            "sentry:scrub_data": True,
            "sentry:scrub_defaults": True,
        }
        self.get_success_response(project.organization.slug, project.slug, **data)
        self.assert_settings_copied(project)
        self.assert_other_project_settings_not_changed()

    def test_project_from_another_org(self) -> None:
        project = self.create_project(fire_project_created=True)
        other_project = self.create_project(
            organization=self.create_organization(), fire_project_created=True
        )
        resp = self.get_error_response(
            project.organization.slug,
            project.slug,
            copy_from_project=other_project.id,
            status_code=400,
        )
        assert resp.data == {"copy_from_project": ["Project to copy settings from not found."]}
        self.assert_settings_not_copied(project)
        self.assert_settings_not_copied(other_project)

    def test_project_does_not_exist(self) -> None:
        project = self.create_project(fire_project_created=True)
        resp = self.get_error_response(
            project.organization.slug, project.slug, copy_from_project=1234567890, status_code=400
        )
        assert resp.data == {"copy_from_project": ["Project to copy settings from not found."]}
        self.assert_settings_not_copied(project)

    def test_user_does_not_have_access_to_copy_from_project(self) -> None:
        user = self.create_user()
        self.login_as(user=user)
        team = self.create_team(members=[user])
        project = self.create_project(teams=[team], fire_project_created=True)

        with unguarded_write(using=router.db_for_write(OrganizationMember)):
            OrganizationMember.objects.filter(
                user_id=user.id, organization=self.organization
            ).update(role="admin")

        self.organization.flags.allow_joinleave = False
        self.organization.save()
        resp = self.get_error_response(
            project.organization.slug,
            project.slug,
            copy_from_project=self.other_project.id,
            status_code=400,
        )
        assert resp.data == {
            "copy_from_project": [
                "Project settings cannot be copied from a project you do not have access to."
            ]
        }
        self.assert_other_project_settings_not_changed()
        self.assert_settings_not_copied(project, teams=[team])

    def test_project_coping_from_has_team_user_lacks_write_access(self) -> None:
        user = self.create_user()
        self.login_as(user=user)
        team = self.create_team(members=[user])
        project = self.create_project(teams=[team], fire_project_created=True)

        with unguarded_write(using=router.db_for_write(OrganizationMember)):
            OrganizationMember.objects.filter(
                user_id=user.id, organization=self.organization
            ).update(role="admin")

        self.other_project.add_team(team)

        # adding team user lacks write access to
        self.other_project.add_team(self.create_team())

        self.organization.flags.allow_joinleave = False
        self.organization.save()

        resp = self.get_error_response(
            project.organization.slug,
            project.slug,
            copy_from_project=self.other_project.id,
            status_code=400,
        )

        assert resp.data == {
            "copy_from_project": [
                "Project settings cannot be copied from a project with a team you do not have write access to."
            ]
        }
        self.assert_other_project_settings_not_changed()
        self.assert_settings_not_copied(project, teams=[team])

    @mock.patch("sentry.models.project.Project.copy_settings_from")
    def test_copy_project_settings_fails(self, mock_copy_settings_from: mock.MagicMock) -> None:
        mock_copy_settings_from.return_value = False
        project = self.create_project(fire_project_created=True)
        resp = self.get_error_response(
            project.organization.slug,
            project.slug,
            copy_from_project=self.other_project.id,
            status_code=409,
        )
        assert resp.data["detail"] == "Copy project settings failed."
        self.assert_settings_not_copied(project)
        self.assert_other_project_settings_not_changed()


class FilterListUpdatedByTest(APITestCase):
    """Saving a legacy filter list, or copying one from another project, records who did it
    on the list's custom inbound filter row, as the custom inbound filters API returns it."""

    endpoint = "sentry-api-0-project-details"
    method = "put"
    features = [
        "organizations:inbound-filters-v2",
        "projects:custom-inbound-filters",
        "organizations:inbound-filters-updated-by",
        "organizations:ourlogs-ingestion",
        "organizations:tracemetrics-ingestion",
    ]

    def setUp(self) -> None:
        super().setUp()
        self.login_as(user=self.user)

    def save_options(self, project: Project, options: dict[str, str]) -> None:
        with self.feature(self.features):
            self.get_success_response(project.organization.slug, project.slug, options=options)

    def editors_by_legacy_filter(self, project: Project) -> dict[str, Any]:
        url = reverse(
            "sentry-api-0-project-custom-inbound-filters",
            args=[project.organization.slug, project.slug],
        )
        with self.feature(self.features):
            response = self.client.get(url, format="json")
        assert response.status_code == 200, response.content
        return {f["legacyFilter"]: f["updatedBy"] for f in response.data if f["legacyFilter"]}

    def assert_user_editor(self, updated_by: dict[str, Any] | None) -> None:
        assert updated_by is not None
        assert updated_by["type"] == "user"
        assert updated_by["id"] == str(self.user.id)

    def test_saving_each_filter_list_records_the_acting_user(self) -> None:
        self.save_options(
            self.project,
            {
                "filters:releases": "1.*",
                "filters:error_messages": "TypeError*",
                "filters:log_messages": "Updated*",
                "filters:trace_metric_names": "counter.*",
            },
        )

        editors = self.editors_by_legacy_filter(self.project)
        assert set(editors) == {
            "release-version",
            "error-message",
            "log-message",
            "trace-metric-name",
        }
        for updated_by in editors.values():
            self.assert_user_editor(updated_by)

    def test_saving_a_filter_list_replaces_the_previous_editor(self) -> None:
        other_user = self.create_user()
        self.create_project_custom_inbound_filter(
            project=self.project,
            data_type="error",
            conditions=[{"type": "error_message", "operator": "glob", "value": ["Old*"]}],
            legacy_filter=LegacyFilter.ERROR_MESSAGE,
            updated_by_id=other_user.id,
        )
        assert self.editors_by_legacy_filter(self.project)["error-message"]["id"] == str(
            other_user.id
        )

        self.save_options(self.project, {"filters:error_messages": "TypeError*"})

        self.assert_user_editor(self.editors_by_legacy_filter(self.project)["error-message"])

    def test_saving_a_filter_list_without_the_updated_by_flag_records_the_acting_user(
        self,
    ) -> None:
        # The flag only hides `updatedBy` in responses; the editor is recorded either way.
        without_flag = [f for f in self.features if f != "organizations:inbound-filters-updated-by"]
        with self.feature(without_flag):
            self.get_success_response(
                self.organization.slug,
                self.project.slug,
                options={"filters:error_messages": "TypeError*"},
            )

        self.assert_user_editor(self.editors_by_legacy_filter(self.project)["error-message"])

    def test_copying_from_a_project_records_the_requesting_user(self) -> None:
        source = self.create_project(organization=self.organization)
        other_user = self.create_user()
        for project, lines in ((source, ["1.*"]), (self.project, ["0.*"])):
            self.create_project_custom_inbound_filter(
                project=project,
                data_type="all",
                conditions=[{"type": "release", "operator": "glob", "value": lines}],
                legacy_filter=LegacyFilter.RELEASE_VERSION,
                updated_by_id=other_user.id,
            )
        self.create_project_custom_inbound_filter(
            project=source,
            data_type="error",
            conditions=[{"type": "error_message", "operator": "glob", "value": ["TypeError*"]}],
            legacy_filter=LegacyFilter.ERROR_MESSAGE,
            updated_by_id=other_user.id,
        )

        with self.feature(self.features):
            self.get_success_response(
                self.organization.slug, self.project.slug, copy_from_project=source.id
            )

        editors = self.editors_by_legacy_filter(self.project)
        assert set(editors) == {"release-version", "error-message"}
        for updated_by in editors.values():
            self.assert_user_editor(updated_by)
        # The source project keeps its own editor.
        source_editors = self.editors_by_legacy_filter(source)
        assert {e["id"] for e in source_editors.values()} == {str(other_user.id)}


class ProjectDeleteTest(APITestCase):
    endpoint = "sentry-api-0-project-details"
    method = "delete"

    def setUp(self) -> None:
        super().setUp()
        self.login_as(user=self.user)

    @mock.patch("sentry.db.pending_deletion.uuid4")
    def _delete_project_and_assert_deleted(self, mock_uuid4_mixin: mock.MagicMock) -> None:
        mock_uuid4_mixin.return_value = self.get_mock_uuid()

        with self.settings(SENTRY_PROJECT=0):
            self.get_success_response(
                self.project.organization.slug, self.project.slug, status_code=204
            )

        deletion = CellScheduledDeletion.objects.get(
            model_name="Project", object_id=self.project.id
        )
        assert deletion.actor_id is not None

        project = Project.objects.get(id=self.project.id)
        assert project.status == ObjectStatus.PENDING_DELETION
        assert project.slug == "abc123"
        assert OrganizationOption.objects.filter(
            organization_id=project.organization_id,
            key=build_pending_deletion_key(project),
        ).exists()
        deleted_project = DeletedProject.objects.get(slug=self.project.slug)
        self.assert_valid_deleted_log(deleted_project, self.project)

    def test_simple(self) -> None:
        self._delete_project_and_assert_deleted()

    def test_superuser(self) -> None:
        superuser = self.create_user(is_superuser=True)
        self.login_as(user=superuser, superuser=True)

        self._delete_project_and_assert_deleted()

    def test_staff(self) -> None:
        staff_user = self.create_user(is_staff=True)
        self.login_as(user=staff_user, staff=True)

        self._delete_project_and_assert_deleted()

    def test_internal_project(self) -> None:
        with self.settings(SENTRY_PROJECT=self.project.id):
            self.get_error_response(
                self.project.organization.slug, self.project.slug, status_code=403
            )

        assert not CellScheduledDeletion.objects.filter(
            model_name="Project", object_id=self.project.id
        ).exists()

    @mock.patch(
        "sentry.tasks.seer.delete_seer_grouping_records.call_seer_delete_project_grouping_records.apply_async"
    )
    def test_delete_project_and_delete_grouping_records(
        self, mock_call_seer_delete_project_grouping_records: mock.MagicMock
    ) -> None:
        self.project.update_option("sentry:similarity_backfill_completed", int(time()))
        self._delete_project_and_assert_deleted()
        mock_call_seer_delete_project_grouping_records.assert_called_with(args=[self.project.id])

    def test_delete_without_events_does_not_require_sudo(self) -> None:
        # Ensure project has no recorded events
        self.project.update(first_event=None)

        # By default, tests run with has_sudo_privileges=True so we need to disable that
        with mock.patch(
            "sentry.testutils.middleware.SudoMiddleware.has_sudo_privileges", return_value=False
        ):
            with self.settings(SENTRY_PROJECT=0):
                self.get_success_response(
                    self.project.organization.slug, self.project.slug, status_code=204
                )

        # Should go ahead with deletion
        assert CellScheduledDeletion.objects.filter(
            model_name="Project", object_id=self.project.id
        ).exists()

    def test_delete_with_events_requires_sudo(self) -> None:
        # Simulate a project that has received events
        self.project.update(first_event=datetime.now(tz=timezone.utc))

        # By default, tests run with has_sudo_privileges=True so we need to disable that
        with mock.patch(
            "sentry.testutils.middleware.SudoMiddleware.has_sudo_privileges", return_value=False
        ):
            with self.settings(SENTRY_PROJECT=0):
                resp = self.get_error_response(
                    self.project.organization.slug, self.project.slug, status_code=401
                )

        # Should raise sudo-required and not schedule deletion
        assert resp.data["detail"]["code"] == "sudo-required"
        assert not CellScheduledDeletion.objects.filter(
            model_name="Project", object_id=self.project.id
        ).exists()


class TestProjectDetailsBase(APITestCase, ABC):
    endpoint = "sentry-api-0-project-details"
    method = "put"

    def setUp(self) -> None:
        self.org_slug = self.project.organization.slug
        self.proj_slug = self.project.slug
        self.login_as(user=self.user)
        self._apply_old_date_to_project_and_org()

    def _apply_old_date_to_project_and_org(self) -> None:
        # We have to create the project and organization in the past, since we boost new orgs and projects to 100%
        # automatically.
        old_date = datetime.now(tz=timezone.utc) - timedelta(
            minutes=NEW_MODEL_THRESHOLD_IN_MINUTES + 1
        )
        # We have to actually update the underneath db models because they are re-fetched, otherwise just the in-memory
        # copy is mutated.
        self.project.organization.update(date_added=old_date)
        self.project.update(date_added=old_date)


class TestProjectDetailsDynamicSamplingBiases(TestProjectDetailsBase):
    endpoint = "sentry-api-0-project-details"

    def setUp(self) -> None:
        super().setUp()
        self.new_ds_flag = "organizations:dynamic-sampling"
        self.url = reverse(
            "sentry-api-0-project-details",
            kwargs={
                "organization_id_or_slug": self.project.organization.slug,
                "project_id_or_slug": self.project.slug,
            },
        )
        self.login_as(user=self.user)
        with assume_test_silo_mode(SiloMode.CONTROL):
            token = ApiToken.objects.create(user=self.user, scope_list=["project:write"])
        self.authorization = f"Bearer {token.token}"

    def test_get_dynamic_sampling_default_biases(self) -> None:
        """
        Tests the case when organization on AM2 plan, but haven't manipulated the bias toggles
        yet, so they get the default biases.
        """
        with Feature(
            {
                self.new_ds_flag: True,
            }
        ):
            response = self.get_success_response(
                self.organization.slug, self.project.slug, method="get"
            )
            assert response.data["dynamicSamplingBiases"] == DEFAULT_BIASES

    def test_get_dynamic_sampling_biases_manually_set_biases(self) -> None:
        """
        Tests the case when an organization on AM2 plan, and have manipulated the bias toggles,
        so they should get their actual bias preferences.
        """

        new_biases = [{"id": RuleType.BOOST_ENVIRONMENTS_RULE.value, "active": False}]
        self.project.update_option("sentry:dynamic_sampling_biases", new_biases)
        with Feature(
            {
                self.new_ds_flag: True,
            }
        ):
            response = self.get_success_response(
                self.organization.slug, self.project.slug, method="get"
            )
            assert response.data["dynamicSamplingBiases"] == [
                {"id": RuleType.BOOST_ENVIRONMENTS_RULE.value, "active": False},
                {"id": RuleType.BOOST_LATEST_RELEASES_RULE.value, "active": True},
                {"id": RuleType.IGNORE_HEALTH_CHECKS_RULE.value, "active": True},
                {"id": RuleType.BOOST_KEY_TRANSACTIONS_RULE.value, "active": True},
                {"id": RuleType.BOOST_LOW_VOLUME_TRANSACTIONS_RULE.value, "active": True},
                {"id": RuleType.BOOST_REPLAY_ID_RULE.value, "active": True},
                {"id": RuleType.RECALIBRATION_RULE.value, "active": True},
                {"id": RuleType.MINIMUM_SAMPLE_RATE_RULE.value, "active": False},
            ]

    def test_get_dynamic_sampling_biases_with_previously_assigned_biases(self) -> None:
        self.project.update_option(
            "sentry:dynamic_sampling_biases",
            [{"id": RuleType.BOOST_ENVIRONMENTS_RULE.value, "active": False}],
        )

        with Feature(
            {
                self.new_ds_flag: True,
            }
        ):
            response = self.get_success_response(
                self.organization.slug, self.project.slug, method="get"
            )
            assert response.data["dynamicSamplingBiases"] == [
                {"id": RuleType.BOOST_ENVIRONMENTS_RULE.value, "active": False},
                {"id": RuleType.BOOST_LATEST_RELEASES_RULE.value, "active": True},
                {"id": RuleType.IGNORE_HEALTH_CHECKS_RULE.value, "active": True},
                {"id": RuleType.BOOST_KEY_TRANSACTIONS_RULE.value, "active": True},
                {"id": RuleType.BOOST_LOW_VOLUME_TRANSACTIONS_RULE.value, "active": True},
                {"id": RuleType.BOOST_REPLAY_ID_RULE.value, "active": True},
                {"id": RuleType.RECALIBRATION_RULE.value, "active": True},
                {"id": RuleType.MINIMUM_SAMPLE_RATE_RULE.value, "active": False},
            ]

    def test_dynamic_sampling_bias_activation(self) -> None:
        """
        Tests that when sending a request to enable a dynamic sampling bias,
        the bias will be successfully enabled and the audit log 'SAMPLING_BIAS_ENABLED' will be triggered
        """
        self.project.update_option(
            "sentry:dynamic_sampling_biases",
            [
                {"id": RuleType.BOOST_ENVIRONMENTS_RULE.value, "active": False},
                {"id": RuleType.BOOST_REPLAY_ID_RULE.value, "active": False},
            ],
        )
        self.login_as(self.user)

        with assume_test_silo_mode(SiloMode.CONTROL):
            token = ApiToken.objects.create(user=self.user, scope_list=["project:write"])
        authorization = f"Bearer {token.token}"

        url = reverse(
            "sentry-api-0-project-details",
            kwargs={
                "organization_id_or_slug": self.project.organization.slug,
                "project_id_or_slug": self.project.slug,
            },
        )

        with Feature({self.new_ds_flag: True}), outbox_runner():
            self.client.put(
                url,
                format="json",
                HTTP_AUTHORIZATION=authorization,
                data={
                    "dynamicSamplingBiases": [
                        {"id": RuleType.BOOST_ENVIRONMENTS_RULE.value, "active": True},
                    ]
                },
            )

        with assume_test_silo_mode(SiloMode.CONTROL):
            assert AuditLogEntry.objects.filter(
                organization_id=self.project.organization_id,
                event=audit_log.get_event_id("SAMPLING_BIAS_ENABLED"),
            ).exists()

    def test_dynamic_sampling_bias_deactivation(self) -> None:
        """
        Tests that when sending a request to disable a dynamic sampling bias,
        the bias will be successfully disabled and the audit log 'SAMPLING_BIAS_DISABLED' will be triggered
        """
        self.project.update_option(
            "sentry:dynamic_sampling_biases",
            [
                {"id": RuleType.BOOST_ENVIRONMENTS_RULE.value, "active": True},
                {"id": RuleType.BOOST_REPLAY_ID_RULE.value, "active": False},
            ],
        )
        self.login_as(self.user)

        with assume_test_silo_mode(SiloMode.CONTROL):
            token = ApiToken.objects.create(user=self.user, scope_list=["project:write"])
        authorization = f"Bearer {token.token}"

        url = reverse(
            "sentry-api-0-project-details",
            kwargs={
                "organization_id_or_slug": self.project.organization.slug,
                "project_id_or_slug": self.project.slug,
            },
        )

        with Feature({self.new_ds_flag: True}), outbox_runner():
            self.client.put(
                url,
                format="json",
                HTTP_AUTHORIZATION=authorization,
                data={
                    "dynamicSamplingBiases": [
                        {"id": RuleType.BOOST_ENVIRONMENTS_RULE.value, "active": False},
                        {"id": RuleType.BOOST_REPLAY_ID_RULE.value, "active": False},
                    ]
                },
            )

        with assume_test_silo_mode(SiloMode.CONTROL):
            assert AuditLogEntry.objects.filter(
                organization_id=self.project.organization_id,
                event=audit_log.get_event_id("SAMPLING_BIAS_DISABLED"),
            ).exists()

    def test_put_dynamic_sampling_after_migrating_to_new_plan_default_biases_with_missing_flags(
        self,
    ) -> None:
        """
        Test for case when a user is an old plan but tries to update dynamic sampling biases that is a
        feature of new plans
        """

        response = self.client.put(
            self.url,
            format="json",
            HTTP_AUTHORIZATION=self.authorization,
            data={"dynamicSamplingBiases": DEFAULT_BIASES},
        )
        assert response.status_code == 403
        assert response.data["detail"] == "dynamicSamplingBiases is not a valid field"

    def test_put_new_dynamic_sampling_rules_with_correct_flags(self) -> None:
        """
        Test when user is on a new plan and is trying to update dynamic sampling features of a new plan
        """
        new_biases = [
            {"id": RuleType.BOOST_ENVIRONMENTS_RULE.value, "active": False},
            {"id": RuleType.BOOST_LATEST_RELEASES_RULE.value, "active": False},
            {"id": RuleType.IGNORE_HEALTH_CHECKS_RULE.value, "active": False},
            {"id": RuleType.BOOST_KEY_TRANSACTIONS_RULE.value, "active": False},
            {"id": RuleType.BOOST_LOW_VOLUME_TRANSACTIONS_RULE.value, "active": False},
            {"id": RuleType.BOOST_REPLAY_ID_RULE.value, "active": False},
            {"id": RuleType.RECALIBRATION_RULE.value, "active": False},
            {"id": RuleType.MINIMUM_SAMPLE_RATE_RULE.value, "active": False},
        ]
        with Feature(
            {
                self.new_ds_flag: True,
            }
        ):
            response = self.client.put(
                self.url,
                format="json",
                HTTP_AUTHORIZATION=self.authorization,
                data={"dynamicSamplingBiases": new_biases},
            )
            assert response.status_code == 200
            assert response.data["dynamicSamplingBiases"] == new_biases

            assert self.project.get_option("sentry:dynamic_sampling_biases") == new_biases

            # Test Get response after dynamic sampling biases are updated
            get_response = self.get_success_response(
                self.organization.slug, self.project.slug, method="get"
            )
            assert get_response.data["dynamicSamplingBiases"] == new_biases

    def test_put_attempt_new_dynamic_sampling_without_biases_with_correct_flags(self) -> None:
        """
        Test when user is on a new plan and is trying to update dynamic sampling features of a new plan with no biases
        """
        with Feature({self.new_ds_flag: True}):
            response = self.client.put(
                self.url,
                format="json",
                HTTP_AUTHORIZATION=self.authorization,
                data={"dynamicSamplingBiases": []},
            )
            assert response.status_code == 200
            assert response.data["dynamicSamplingBiases"] == DEFAULT_BIASES

            assert self.project.get_option("sentry:dynamic_sampling_biases") == DEFAULT_BIASES

            # Test Get response after dynamic sampling biases are updated
            get_response = self.get_success_response(
                self.organization.slug, self.project.slug, method="get"
            )
            assert get_response.data["dynamicSamplingBiases"] == DEFAULT_BIASES

    def test_put_new_dynamic_sampling_incorrect_rules_with_correct_flags(self) -> None:
        new_biases = [
            {"id": "foo", "active": False},
        ]
        with Feature(
            {
                self.new_ds_flag: True,
            }
        ):
            response = self.client.put(
                self.url,
                format="json",
                HTTP_AUTHORIZATION=self.authorization,
                data={"dynamicSamplingBiases": new_biases},
            )
            assert response.status_code == 400
            assert response.json()["dynamicSamplingBiases"][0]["id"] == [
                '"foo" is not a valid choice.'
            ]

            new_biases = [
                {"whatever": "foo", "bla": False},
            ]
            response = self.client.put(
                self.url,
                format="json",
                HTTP_AUTHORIZATION=self.authorization,
                data={"dynamicSamplingBiases": new_biases},
            )
            assert response.status_code == 400
            assert response.json()["dynamicSamplingBiases"][0]["non_field_errors"] == [
                "Error: Only 'id' and 'active' fields are allowed for bias."
            ]

    def test_dynamic_sampling_bias_enable_audit_log(self) -> None:
        """Test that enabling a dynamic sampling bias creates the correct audit log entry."""
        with self.feature("organizations:dynamic-sampling"):
            # Start with default biases
            with outbox_runner():
                self.get_success_response(
                    self.org_slug, self.proj_slug, dynamicSamplingBiases=DEFAULT_BIASES
                )

                # Enable a specific bias
                updated_biases = [
                    {"id": RuleType.MINIMUM_SAMPLE_RATE_RULE.value, "active": True},
                ]
                self.get_success_response(
                    self.org_slug, self.proj_slug, dynamicSamplingBiases=updated_biases
                )

            # Check audit log entry was created
            with assume_test_silo_mode(SiloMode.CONTROL):
                audit_entry = AuditLogEntry.objects.get(
                    organization_id=self.organization.id,
                    event=audit_log.get_event_id("SAMPLING_BIAS_ENABLED"),
                    target_object=self.project.id,
                )
                assert audit_entry is not None
                assert audit_entry.data["name"] == RuleType.MINIMUM_SAMPLE_RATE_RULE.value

    def test_dynamic_sampling_bias_disable_audit_log(self) -> None:
        """Test that disabling a dynamic sampling bias creates the correct audit log entry."""
        with self.feature("organizations:dynamic-sampling"):
            # Start with a bias enabled
            with outbox_runner():
                initial_biases = [{"id": RuleType.BOOST_ENVIRONMENTS_RULE.value, "active": True}]
                self.get_success_response(
                    self.org_slug, self.proj_slug, dynamicSamplingBiases=initial_biases
                )

                # Disable the bias
                disabled_biases = [{"id": RuleType.BOOST_ENVIRONMENTS_RULE.value, "active": False}]
                self.get_success_response(
                    self.org_slug, self.proj_slug, dynamicSamplingBiases=disabled_biases
                )

            # Check audit log entry was created
            with assume_test_silo_mode(SiloMode.CONTROL):
                audit_entry = AuditLogEntry.objects.get(
                    organization_id=self.organization.id,
                    event=audit_log.get_event_id("SAMPLING_BIAS_DISABLED"),
                    target_object=self.project.id,
                )
                assert audit_entry is not None
                assert audit_entry.data["name"] == RuleType.BOOST_ENVIRONMENTS_RULE.value

    def test_dynamic_sampling_bias_add_new_bias_audit_log(self) -> None:
        """Test that adding a new bias to existing biases creates the correct audit log entry."""
        with self.feature("organizations:dynamic-sampling"):
            # Start with some initial biases
            initial_biases = [
                {"id": RuleType.BOOST_ENVIRONMENTS_RULE.value, "active": False},
                {"id": RuleType.BOOST_LATEST_RELEASES_RULE.value, "active": False},
            ]
            with outbox_runner():
                self.get_success_response(
                    self.org_slug, self.proj_slug, dynamicSamplingBiases=initial_biases
                )

                # Add a new bias that's enabled
                expanded_biases = [
                    {"id": RuleType.BOOST_ENVIRONMENTS_RULE.value, "active": False},
                    {"id": RuleType.BOOST_LATEST_RELEASES_RULE.value, "active": False},
                    {"id": RuleType.MINIMUM_SAMPLE_RATE_RULE.value, "active": True},
                ]
                self.get_success_response(
                    self.org_slug, self.proj_slug, dynamicSamplingBiases=expanded_biases
                )

            # Check audit log entry was created for the newly enabled bias
            with assume_test_silo_mode(SiloMode.CONTROL):
                audit_entry = AuditLogEntry.objects.get(
                    organization_id=self.organization.id,
                    event=audit_log.get_event_id("SAMPLING_BIAS_ENABLED"),
                    target_object=self.project.id,
                )
                assert audit_entry is not None
                assert audit_entry.data["name"] == RuleType.MINIMUM_SAMPLE_RATE_RULE.value

    def test_dynamic_sampling_bias_add_new_inactive_bias_no_audit_log(self) -> None:
        """Test that adding a new bias as inactive does not create an audit log entry."""
        with self.feature("organizations:dynamic-sampling"):
            # Start with some initial biases
            initial_biases = [
                {"id": RuleType.BOOST_ENVIRONMENTS_RULE.value, "active": False},
                {"id": RuleType.BOOST_LATEST_RELEASES_RULE.value, "active": False},
            ]
            with outbox_runner():
                self.get_success_response(
                    self.org_slug, self.proj_slug, dynamicSamplingBiases=initial_biases
                )

                # Add a new bias that's inactive
                expanded_biases = [
                    {"id": RuleType.BOOST_ENVIRONMENTS_RULE.value, "active": False},
                    {"id": RuleType.BOOST_LATEST_RELEASES_RULE.value, "active": False},
                    {"id": RuleType.MINIMUM_SAMPLE_RATE_RULE.value, "active": False},
                ]
                self.get_success_response(
                    self.org_slug, self.proj_slug, dynamicSamplingBiases=expanded_biases
                )

            # Check that no audit log entry was created for the inactive bias
            with assume_test_silo_mode(SiloMode.CONTROL):
                audit_entries = AuditLogEntry.objects.filter(
                    organization_id=self.organization.id,
                    event=audit_log.get_event_id("SAMPLING_BIAS_ENABLED"),
                    target_object=self.project.id,
                )
                assert audit_entries.count() == 0


class TestTempestProjectDetails(TestProjectDetailsBase):
    endpoint = "sentry-api-0-project-details"

    def setUp(self) -> None:
        super().setUp()
        self.url = reverse(
            "sentry-api-0-project-details",
            kwargs={
                "organization_id_or_slug": self.project.organization.slug,
                "project_id_or_slug": self.project.slug,
            },
        )
        self.login_as(user=self.user)
        with assume_test_silo_mode(SiloMode.CONTROL):
            token = ApiToken.objects.create(user=self.user, scope_list=["project:write"])
        self.authorization = f"Bearer {token.token}"

    def test_put_tempest_fetch_screenshots(self) -> None:
        self.organization.update_option("sentry:enabled_console_platforms", ["playstation"])
        assert self.project.get_option("sentry:tempest_fetch_screenshots") is False
        response = self.get_success_response(
            self.organization.slug, self.project.slug, method="put", tempestFetchScreenshots=True
        )
        assert response.data["tempestFetchScreenshots"] is True
        assert self.project.get_option("sentry:tempest_fetch_screenshots") is True

    def test_put_tempest_fetch_screenshots_without_feature_flag(self) -> None:
        self.get_error_response(
            self.organization.slug, self.project.slug, method="put", tempestFetchScreenshots=True
        )

    def test_get_tempest_fetch_screenshots_options(self) -> None:
        self.organization.update_option("sentry:enabled_console_platforms", ["playstation"])
        response = self.get_success_response(
            self.organization.slug, self.project.slug, method="get"
        )
        assert "tempestFetchScreenshots" in response.data
        assert response.data["tempestFetchScreenshots"] is False

    def test_get_tempest_fetch_screenshots_options_without_feature_flag(self) -> None:
        response = self.get_success_response(
            self.organization.slug, self.project.slug, method="get"
        )
        assert "tempestFetchScreenshots" not in response.data


class TestSeerProjectDetails(TestProjectDetailsBase):
    endpoint = "sentry-api-0-project-details"

    def setUp(self) -> None:
        super().setUp()
        self.url = reverse(
            "sentry-api-0-project-details",
            kwargs={
                "organization_id_or_slug": self.project.organization.slug,
                "project_id_or_slug": self.project.slug,
            },
        )
        self.login_as(user=self.user)
        with assume_test_silo_mode(SiloMode.CONTROL):
            token = ApiToken.objects.create(user=self.user, scope_list=["project:write"])
        self.authorization = f"Bearer {token.token}"

    def test_autofix_automation_tuning(self) -> None:
        # Test with invalid value - should fail
        resp = self.get_error_response(
            self.org_slug, self.proj_slug, autofixAutomationTuning="invalid", status_code=400
        )
        assert '"invalid" is not a valid choice.' in resp.data["autofixAutomationTuning"][0]
        assert self.project.get_option("sentry:autofix_automation_tuning") == "off"  # default

        # Test with valid value - should succeed
        resp = self.get_success_response(
            self.org_slug, self.proj_slug, autofixAutomationTuning="medium"
        )
        assert self.project.get_option("sentry:autofix_automation_tuning") == "medium"
        assert resp.data["autofixAutomationTuning"] == "medium"

        # Test setting back to off
        resp = self.get_success_response(
            self.org_slug, self.proj_slug, autofixAutomationTuning="off"
        )
        assert self.project.get_option("sentry:autofix_automation_tuning") == "off"
        assert resp.data["autofixAutomationTuning"] == "off"

    def test_seer_scanner_automation(self) -> None:
        # Test with invalid value - should fail
        resp = self.get_error_response(
            self.org_slug, self.proj_slug, seerScannerAutomation="invalid", status_code=400
        )
        assert "Must be a valid boolean." in resp.data["seerScannerAutomation"][0]
        assert self.project.get_option("sentry:seer_scanner_automation") is True  # default

        # Test with valid value - should succeed
        resp = self.get_success_response(self.org_slug, self.proj_slug, seerScannerAutomation=False)
        assert self.project.get_option("sentry:seer_scanner_automation") is False
        assert resp.data["seerScannerAutomation"] is False

        # Test setting back to on
        resp = self.get_success_response(self.org_slug, self.proj_slug, seerScannerAutomation=True)
        assert self.project.get_option("sentry:seer_scanner_automation") is True
        assert resp.data["seerScannerAutomation"] is True
