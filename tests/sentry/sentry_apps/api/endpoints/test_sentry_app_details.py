from unittest.mock import MagicMock, patch

import meteorjson as orjson
from django.test import override_settings
from django.urls import reverse
from rest_framework.response import Response

from sentry import audit_log, deletions
from sentry.analytics.events.sentry_app_deleted import SentryAppDeletedEvent
from sentry.analytics.events.sentry_app_schema_validation_error import (
    SentryAppSchemaValidationError,
)
from sentry.constants import ObjectStatus, SentryAppStatus
from sentry.deletions.tasks.scheduled import run_scheduled_deletions_control
from sentry.models.auditlogentry import AuditLogEntry
from sentry.models.organizationmember import OrganizationMember
from sentry.notifications.models.notificationaction import ActionTarget
from sentry.sentry_apps.api.endpoints.sentry_app_details import PARTNERSHIP_RESTRICTED_ERROR_MESSAGE
from sentry.sentry_apps.models.sentry_app import MASKED_VALUE, SentryApp
from sentry.sentry_apps.models.sentry_app_installation import SentryAppInstallation
from sentry.sentry_apps.models.servicehook import ServiceHook
from sentry.silo.base import SiloMode
from sentry.testutils.cases import APITestCase
from sentry.testutils.helpers import with_feature
from sentry.testutils.helpers.analytics import assert_last_analytics_event
from sentry.testutils.helpers.options import override_options
from sentry.testutils.outbox import outbox_runner
from sentry.testutils.silo import assume_test_silo_mode, control_silo_test
from sentry.viewer_context import Actor, ActorType, ViewerContext, encode_viewer_context
from sentry.workflow_engine.models.action import Action


class SentryAppDetailsTest(APITestCase):
    endpoint = "sentry-api-0-sentry-app-details"

    def setUp(self) -> None:
        self.superuser = self.create_user(is_superuser=True)
        self.staff_user = self.create_user(is_staff=True)
        with assume_test_silo_mode(SiloMode.CONTROL):
            self.user.update(is_superuser=False, is_staff=False)
        self.login_as(self.user)

        self.popularity = 27
        self.published_app = self.create_sentry_app(
            name="Test",
            organization=self.organization,
            published=True,
            popularity=self.popularity,
        )
        self.unpublished_app = self.create_sentry_app(
            name="Testin",
            organization=self.organization,
            popularity=self.popularity,
        )
        self.unowned_unpublished_app = self.create_sentry_app(
            name="Nosee",
            organization=self.create_organization(),
            scopes=(),
            webhook_url="https://example.com",
            popularity=self.popularity,
        )
        self.internal_integration = self.create_internal_integration(organization=self.organization)
        application = self.published_app.application
        assert application is not None
        assert application.client_secret is not None
        self.published_application = application
        self.published_client_secret = application.client_secret


@control_silo_test
class GetSentryAppDetailsTest(SentryAppDetailsTest):
    method = "GET"

    @override_options({"staff.ga-rollout": False})
    def test_superuser_sees_all_apps(self) -> None:
        self.login_as(user=self.superuser, superuser=True)

        response = self.get_success_response(self.published_app.slug, status_code=200)
        assert response.data["uuid"] == self.published_app.uuid

        response = self.get_success_response(self.unpublished_app.slug, status_code=200)
        assert response.data["uuid"] == self.unpublished_app.uuid

    @override_options({"staff.ga-rollout": True})
    def test_staff_sees_all_apps(self) -> None:
        self.login_as(user=self.staff_user, staff=True)

        response = self.get_success_response(self.published_app.slug, status_code=200)
        assert response.data["uuid"] == self.published_app.uuid

        response = self.get_success_response(self.unpublished_app.slug, status_code=200)
        assert response.data["uuid"] == self.unpublished_app.uuid

    @override_options({"staff.ga-rollout": True})
    def test_users_see_published_app(self) -> None:
        response = self.get_success_response(self.published_app.slug, status_code=200)
        assert response.data["uuid"] == self.published_app.uuid

    def test_only_published_app_is_readable_without_sso(self) -> None:
        auth_provider = self.create_auth_provider(
            organization_id=self.organization.id, provider="dummy"
        )
        self.create_auth_identity(auth_provider=auth_provider, user=self.user, ident="foo")

        response = self.get_success_response(self.published_app.slug, status_code=200)
        assert response.data["uuid"] == self.published_app.uuid
        assert response.data.keys().isdisjoint({"clientId", "clientSecret", "owner"})

        for app in (self.unpublished_app, self.internal_integration):
            response = self.get_error_response(app.slug, status_code=401)
            assert response.data["detail"]["code"] == "sso-required"

        with assume_test_silo_mode(SiloMode.CELL):
            member = OrganizationMember.objects.get(
                organization_id=self.organization.id, user_id=self.user.id
            )
            setattr(member.flags, "sso:linked", True)
            member.save()
        self.login_as(self.user, organization_id=self.organization.id)

        response = self.get_success_response(self.published_app.slug, status_code=200)
        assert response.data["clientId"] == self.published_application.client_id
        assert response.data["clientSecret"] == self.published_client_secret
        assert response.data["owner"]["id"] == self.organization.id

    @override_options({"staff.ga-rollout": True})
    def test_users_see_unpublished_apps_owned_by_their_org(self) -> None:
        self.get_success_response(self.unpublished_app.slug, status_code=200)

    @override_options({"staff.ga-rollout": True})
    def test_retrieving_internal_integrations_as_org_member(self) -> None:
        self.get_success_response(self.internal_integration.slug, status_code=200)

    @override_options({"staff.ga-rollout": True})
    def test_internal_integrations_are_not_public(self) -> None:
        # User not in Org who owns the Integration
        self.login_as(self.create_user())
        response = self.get_error_response(self.internal_integration.slug, status_code=403)
        assert (
            response.data["detail"]
            == "User must be in the app owner's organization for unpublished apps"
        )
        assert response.data["context"] == {
            "user_organizations": [],
        }

    @override_options({"staff.ga-rollout": True})
    def test_users_do_not_see_unowned_unpublished_apps(self) -> None:
        response = self.get_error_response(self.unowned_unpublished_app.slug, status_code=403)
        assert (
            response.data["detail"]
            == "User must be in the app owner's organization for unpublished apps"
        )
        assert response.data["context"] == {
            "user_organizations": [self.organization.slug],
        }


@control_silo_test
class UpdateSentryAppDetailsTest(SentryAppDetailsTest):
    method = "PUT"

    def _validate_updated_published_app(self, response: Response) -> None:
        data = response.data
        data["featureData"] = sorted(data["featureData"], key=lambda a: a["featureId"])

        assert data == {
            "name": self.published_app.name,
            "author": "A Company",
            "slug": self.published_app.slug,
            "scopes": [],
            "events": set(),
            "webhookEvents": [],
            "status": self.published_app.get_status_display(),
            "uuid": self.published_app.uuid,
            "webhookUrl": "https://newurl.com",
            "redirectUrl": "https://newredirecturl.com",
            "isAlertable": True,
            "isDisabled": False,
            "verifyInstall": self.published_app.verify_install,
            "clientId": self.published_application.client_id,
            "clientSecret": self.published_client_secret,
            "overview": self.published_app.overview,
            "allowedOrigins": [],
            "webhookHeaders": [],
            "schema": {},
            "owner": {"id": self.organization.id, "slug": self.organization.slug},
            "featureData": [
                {
                    "featureId": 1,
                    "featureGate": "integrations-issue-link",
                    "description": "Organizations can **create or link Sentry issues** to another service.",
                },
                {
                    "featureId": 2,
                    "featureGate": "integrations-stacktrace-link",
                    "description": "Organizations can **open a line to Sentry's stack trace** in another service.",
                },
            ],
            "popularity": self.popularity,
            "avatars": [],
            "metadata": {},
        }

    @override_options({"staff.ga-rollout": False})
    def test_superuser_update_published_app(self) -> None:
        self.login_as(user=self.superuser, superuser=True)
        response = self.get_success_response(
            self.published_app.slug,
            name=self.published_app.name,
            author="A Company",
            webhookUrl="https://newurl.com",
            redirectUrl="https://newredirecturl.com",
            isAlertable=True,
            features=[1, 2],
            status_code=200,
        )

        self._validate_updated_published_app(response)

    @override_options({"staff.ga-rollout": True})
    def test_staff_update_published_app(self) -> None:
        self.login_as(user=self.staff_user, staff=True)
        response = self.get_success_response(
            self.published_app.slug,
            name=self.published_app.name,
            author="A Company",
            webhookUrl="https://newurl.com",
            redirectUrl="https://newredirecturl.com",
            isAlertable=True,
            features=[1, 2],
            status_code=200,
        )

        self._validate_updated_published_app(response)

    @override_options({"staff.ga-rollout": True})
    def test_update_unpublished_app(self) -> None:
        response = self.get_success_response(
            self.unpublished_app.slug,
            name="NewName",
            webhookUrl="https://newurl.com",
            scopes=("event:read",),
            events=("issue",),
            features=[1, 2],
            status_code=200,
        )

        assert response.data["name"] == "NewName"
        assert response.data["slug"] == self.unpublished_app.slug
        assert response.data["scopes"] == ["event:read"]
        assert response.data["events"] == {"issue"}
        assert response.data["uuid"] == self.unpublished_app.uuid
        assert response.data["webhookUrl"] == "https://newurl.com"
        assert sorted(response.data["featureData"], key=lambda a: a["featureId"]) == [
            {
                "featureId": 1,
                "featureGate": "integrations-issue-link",
                "description": "Organizations can **create or link Sentry issues** to another service.",
            },
            {
                "featureId": 2,
                "featureGate": "integrations-stacktrace-link",
                "description": "Organizations can **open a line to Sentry's stack trace** in another service.",
            },
        ]
        assert not SentryAppInstallation.objects.filter(sentry_app=self.unpublished_app).exists()
        with assume_test_silo_mode(SiloMode.CELL):
            assert not ServiceHook.objects.filter(
                application_id=self.unpublished_app.application_id
            ).exists()

    @override_settings(SEER_API_SHARED_SECRET="service-account-secret")
    def test_service_account_cannot_update_app(self) -> None:
        service_account = self.create_service_account(
            organization=self.organization,
            scope_list=["org:read", "org:write", "org:integrations"],
            all_projects=True,
        )
        viewer_context = encode_viewer_context(
            ViewerContext(
                actor=Actor(type=ActorType.SERVICE_ACCOUNT, actor_id=service_account.id),
                organization_id=self.organization.id,
            ),
            key="service-account-secret",
        )
        original_webhook_url = self.internal_integration.webhook_url

        response = self.client.put(
            reverse(self.endpoint, args=[self.internal_integration.slug]),
            data={"webhookUrl": "https://example.com/new"},
            format="json",
            HTTP_X_VIEWER_CONTEXT=viewer_context,
        )

        assert response.status_code == 403, response.content
        assert response.data["detail"]["code"] == "user-required"
        self.internal_integration.refresh_from_db()
        assert self.internal_integration.webhook_url == original_webhook_url

    @override_options({"staff.ga-rollout": True})
    def test_update_internal_app(self) -> None:
        with outbox_runner():
            self.get_success_response(
                self.internal_integration.slug,
                webhookUrl="https://newurl.com",
                scopes=("event:read",),
                events=("issue",),
                status_code=200,
            )
        self.internal_integration.refresh_from_db()
        assert self.internal_integration.webhook_url == "https://newurl.com"

        installation = SentryAppInstallation.objects.get(sentry_app=self.internal_integration)
        with assume_test_silo_mode(SiloMode.CELL):
            hook = ServiceHook.objects.get(application_id=self.internal_integration.application_id)

        assert hook.application_id == self.internal_integration.application_id
        assert hook.organization_id == self.internal_integration.owner_id
        assert hook.actor_id == installation.id
        assert hook.url == "https://newurl.com"
        assert set(hook.events) == {
            "issue.assigned",
            "issue.created",
            "issue.ignored",
            "issue.resolved",
            "issue.unresolved",
        }
        assert hook.project_id is None

        # New test to check if the internal integration's webhook URL is updated correctly
        with outbox_runner():
            self.get_success_response(
                self.internal_integration.slug,
                webhookUrl="https://updatedurl.com",
                status_code=200,
            )
        self.internal_integration.refresh_from_db()
        assert self.internal_integration.webhook_url == "https://updatedurl.com"

        # Verify the service hook URL is also updated (re-query since outbox deletes+recreates hooks)
        with assume_test_silo_mode(SiloMode.CELL):
            updated_hook = ServiceHook.objects.get(
                application_id=self.internal_integration.application_id
            )
        assert updated_hook.url == "https://updatedurl.com"

    @override_options({"staff.ga-rollout": True})
    def test_can_update_name_with_non_unique_name(self) -> None:
        sentry_app = self.create_sentry_app(name="Foo Bar", organization=self.organization)
        deletions.exec_sync(sentry_app)
        self.get_success_response(
            self.published_app.slug,
            name=sentry_app.name,
            status_code=200,
        )

    @override_options({"staff.ga-rollout": True})
    def test_cannot_update_events_without_permissions(self) -> None:
        response = self.get_error_response(
            self.unpublished_app.slug,
            name="NewName",
            webhookUrl="https://newurl.com",
            scopes=("project:read",),
            events=("issue",),
            status_code=400,
        )
        assert response.data == {"events": ["issue webhooks require the event:read permission."]}

    @override_options({"staff.ga-rollout": True})
    def test_cannot_update_scopes_published_app(self) -> None:
        response = self.get_error_response(
            self.published_app.slug,
            name="NewName",
            webhookUrl="https://newurl.com",
            scopes=("project:read",),
            status_code=400,
        )
        assert response.data["detail"] == "Cannot update permissions on a published integration."

    @override_options({"staff.ga-rollout": True})
    def test_add_service_hooks_and_update_scope(self) -> None:
        # first install the app on two organizations
        org1 = self.create_organization(name="Org1")
        org2 = self.create_organization(name="Org2")

        installation1 = self.create_sentry_app_installation(
            organization=org1, slug=self.published_app.slug
        )
        installation2 = self.create_sentry_app_installation(
            organization=org2, slug=self.published_app.slug
        )

        assert installation1.organization_id == org1.id
        assert installation2.organization_id == org2.id
        assert installation1.sentry_app == self.published_app
        assert installation2.sentry_app == self.published_app
        self.published_app.scope_list = ("event:write", "event:read")
        self.published_app.save()

        # for published integrations, it runs in a task
        with self.tasks(), outbox_runner():
            self.get_success_response(
                self.published_app.slug,
                webhookUrl="https://newurl.com",
                scopes=("event:read", "event:write"),
                events=("issue",),
                status_code=200,
            )
        self.published_app.refresh_from_db()
        assert set(self.published_app.scope_list) == {"event:write", "event:read"}
        assert self.published_app.webhook_url == "https://newurl.com", (
            f"Unexpected webhook URL: {self.published_app.webhook_url}"
        )
        # Check service hooks for each organization
        with assume_test_silo_mode(SiloMode.CELL):
            service_hooks_org1 = ServiceHook.objects.filter(
                organization_id=org1.id, application_id=self.published_app.application_id
            )
            service_hooks_org2 = ServiceHook.objects.filter(
                organization_id=org2.id, application_id=self.published_app.application_id
            )

        assert len(service_hooks_org1) > 0, f"No service hooks found for Org1 (ID: {org1.id})"
        assert len(service_hooks_org2) > 0, f"No service hooks found for Org2 (ID: {org2.id})"

        for hook in service_hooks_org1:
            assert hook.application_id == self.published_app.application_id
            assert hook.organization_id == org1.id
            assert hook.actor_id == installation1.id
            assert hook.url == "https://newurl.com"
            assert set(hook.events) == {
                "issue.assigned",
                "issue.created",
                "issue.ignored",
                "issue.resolved",
                "issue.unresolved",
            }
            assert hook.project_id is None

        for hook in service_hooks_org2:
            assert hook.application_id == self.published_app.application_id
            assert hook.organization_id == org2.id
            assert hook.actor_id == installation2.id
            assert hook.url == "https://newurl.com"
            assert set(hook.events) == {
                "issue.assigned",
                "issue.created",
                "issue.ignored",
                "issue.resolved",
                "issue.unresolved",
            }
            assert hook.project_id is None

    @override_options({"staff.ga-rollout": True})
    def test_update_existing_published_integration_with_webhooks(self) -> None:
        org1 = self.create_organization()
        org2 = self.create_organization()
        # add the webhooks but no events yet
        published_app = self.create_sentry_app(
            name="TestApp",
            organization=self.organization,
            webhook_url="https://oldurl.com",
            scopes=("event:read", "event:write"),
            published=True,
        )
        installation1 = self.create_sentry_app_installation(
            slug=published_app.slug, organization=org1
        )
        installation2 = self.create_sentry_app_installation(
            slug=published_app.slug, organization=org2
        )
        # Assert initial service hooks are created
        with assume_test_silo_mode(SiloMode.CELL):
            service_hooks_org1 = ServiceHook.objects.filter(
                organization_id=org1.id, application_id=published_app.application_id
            )
            service_hooks_org2 = ServiceHook.objects.filter(
                organization_id=org2.id, application_id=published_app.application_id
            )

        assert len(service_hooks_org1) > 0, "No service hooks found for Org1"
        assert len(service_hooks_org2) > 0, "No service hooks found for Org2"

        for hook in service_hooks_org1:
            assert hook.url == "https://oldurl.com"
            assert set(hook.events) == set()

        for hook in service_hooks_org2:
            assert hook.url == "https://oldurl.com"
            assert set(hook.events) == set()

        # Update the webhook URL and events
        with self.tasks(), outbox_runner():
            self.get_success_response(
                published_app.slug,
                webhookUrl="https://newurl.com",
                events=("issue",),
                status_code=200,
            )

        # Assert the service hooks are updated
        published_app.refresh_from_db()
        assert published_app.webhook_url == "https://newurl.com"

        with assume_test_silo_mode(SiloMode.CELL):
            service_hooks_org1 = ServiceHook.objects.filter(
                organization_id=org1.id, application_id=published_app.application_id
            )
            service_hooks_org2 = ServiceHook.objects.filter(
                organization_id=org2.id, application_id=published_app.application_id
            )

        for hook in service_hooks_org1:
            assert hook.application_id == published_app.application_id
            assert hook.organization_id == org1.id
            assert hook.actor_id == installation1.id
            assert hook.url == "https://newurl.com"
            assert set(hook.events) == {
                "issue.assigned",
                "issue.created",
                "issue.ignored",
                "issue.resolved",
                "issue.unresolved",
            }
            assert hook.project_id is None

        for hook in service_hooks_org2:
            assert hook.application_id == published_app.application_id
            assert hook.organization_id == org2.id
            assert hook.actor_id == installation2.id
            assert hook.url == "https://newurl.com"
            assert set(hook.events) == {
                "issue.assigned",
                "issue.created",
                "issue.ignored",
                "issue.resolved",
                "issue.unresolved",
            }
            assert hook.project_id is None

    @override_options({"staff.ga-rollout": True})
    def test_cannot_update_features_published_app_permissions(self) -> None:
        response = self.get_error_response(
            self.published_app.slug,
            features=[1, 2, 3],
            status_code=400,
        )
        assert response.data["detail"] == "Cannot update features on a published integration."

    @override_options({"staff.ga-rollout": True})
    def test_cannot_update_non_owned_apps(self) -> None:
        app = self.create_sentry_app(name="SampleApp", organization=self.create_organization())
        response = self.get_error_response(
            app.slug,
            name="NewName",
            webhookUrl="https://newurl.com",
            status_code=403,
        )

        assert (
            response.data["detail"]
            == "User must be in the app owner's organization for unpublished apps"
        )
        assert response.data["context"] == {
            "user_organizations": [self.organization.slug],
        }

    @override_options({"staff.ga-rollout": False})
    def test_superuser_can_update_popularity(self) -> None:
        self.login_as(user=self.superuser, superuser=True)
        app = self.create_sentry_app(name="SampleApp", organization=self.organization)
        assert not app.date_published

        popularity = 100
        self.get_success_response(
            app.slug,
            popularity=popularity,
            status_code=200,
        )
        assert SentryApp.objects.get(id=app.id).popularity == popularity

    @override_options({"staff.ga-rollout": True})
    def test_staff_can_update_popularity(self) -> None:
        self.login_as(user=self.staff_user, staff=True)
        app = self.create_sentry_app(name="SampleApp", organization=self.organization)
        assert not app.date_published

        popularity = 100
        self.get_success_response(
            app.slug,
            popularity=popularity,
            status_code=200,
        )
        assert SentryApp.objects.get(id=app.id).popularity == popularity

    @override_options({"staff.ga-rollout": True})
    def test_nonsuperuser_nonstaff_cannot_update_popularity(self) -> None:
        app = self.create_sentry_app(
            name="SampleApp", organization=self.organization, popularity=self.popularity
        )
        self.get_success_response(
            app.slug,
            popularity=100,
            status_code=200,
        )
        assert SentryApp.objects.get(id=app.id).popularity == self.popularity

    @override_options({"staff.ga-rollout": True})
    def test_staff_can_mark_app_sales_only(self) -> None:
        self.published_app.update(metadata={"other": "kept"})
        self.login_as(user=self.staff_user, staff=True)

        self.get_success_response(self.published_app.slug, salesOnly=True, status_code=200)

        self.published_app.refresh_from_db()
        assert self.published_app.is_sales_only
        assert self.published_app.metadata == {"other": "kept", "sales_only": True}

    @override_options({"staff.ga-rollout": True})
    def test_staff_can_clear_sales_only_mark(self) -> None:
        self.published_app.update(metadata={"other": "kept", "sales_only": True})
        self.login_as(user=self.staff_user, staff=True)

        self.get_success_response(self.published_app.slug, salesOnly=False, status_code=200)

        self.published_app.refresh_from_db()
        assert not self.published_app.is_sales_only
        assert self.published_app.metadata == {"other": "kept"}

    @override_options({"staff.ga-rollout": False})
    def test_superuser_can_mark_app_sales_only(self) -> None:
        self.login_as(user=self.superuser, superuser=True)

        self.get_success_response(self.published_app.slug, salesOnly=True, status_code=200)

        self.published_app.refresh_from_db()
        assert self.published_app.is_sales_only

    @override_options({"staff.ga-rollout": True})
    def test_owner_cannot_mark_app_sales_only(self) -> None:
        self.get_success_response(self.unpublished_app.slug, salesOnly=True, status_code=200)

        self.unpublished_app.refresh_from_db()
        assert not self.unpublished_app.is_sales_only

    @override_options({"staff.ga-rollout": True})
    def test_owner_cannot_clear_sales_only_mark(self) -> None:
        self.unpublished_app.update(metadata={"sales_only": True})

        self.get_success_response(self.unpublished_app.slug, salesOnly=False, status_code=200)

        self.unpublished_app.refresh_from_db()
        assert self.unpublished_app.is_sales_only

    def test_update_without_sales_only_keeps_mark(self) -> None:
        self.unpublished_app.update(metadata={"sales_only": True})

        self.get_success_response(self.unpublished_app.slug, name="Renamed", status_code=200)

        self.unpublished_app.refresh_from_db()
        assert self.unpublished_app.is_sales_only

    @override_options({"staff.ga-rollout": False})
    def test_superuser_can_publish_apps(self) -> None:
        self.login_as(user=self.superuser, superuser=True)
        app = self.create_sentry_app(name="SampleApp", organization=self.organization)
        assert not app.date_published

        self.get_success_response(
            app.slug,
            status="published",
            status_code=200,
        )

        app.refresh_from_db()
        assert app.status == SentryAppStatus.PUBLISHED
        assert app.date_published

    @override_options({"staff.ga-rollout": True})
    def test_staff_can_publish_apps(self) -> None:
        self.login_as(user=self.staff_user, staff=True)
        app = self.create_sentry_app(name="SampleApp", organization=self.organization)
        assert not app.date_published

        self.get_success_response(
            app.slug,
            status="published",
            status_code=200,
        )

        app.refresh_from_db()
        assert app.status == SentryAppStatus.PUBLISHED
        assert app.date_published

    @override_options({"staff.ga-rollout": True})
    def test_nonsuperuser_nonstaff_cannot_publish_apps(self) -> None:
        app = self.create_sentry_app(name="SampleApp", organization=self.organization)
        self.get_success_response(
            app.slug,
            status="published",
            status_code=200,
        )

        assert SentryApp.objects.get(id=app.id).status == SentryAppStatus.UNPUBLISHED

    @with_feature({"organizations:integrations-event-hooks": False})
    @override_options({"staff.ga-rollout": True})
    def test_cannot_add_error_created_hook_without_flag(self) -> None:
        app = self.create_sentry_app(name="SampleApp", organization=self.organization)
        self.get_error_response(
            app.slug,
            events=["error"],
            status_code=403,
        )

    @with_feature("organizations:integrations-event-hooks")
    @override_options({"staff.ga-rollout": True})
    def test_can_add_error_created_hook_with_flag(self) -> None:
        app = self.create_sentry_app(name="SampleApp", organization=self.organization)
        self.get_success_response(
            app.slug,
            events=["error"],
            scopes=("event:read",),
            status_code=200,
        )

    @with_feature({"organizations:integrations-event-hooks": False})
    @override_options({"staff.ga-rollout": True})
    def test_cannot_add_granular_error_created_without_flag(self) -> None:
        app = self.create_sentry_app(name="SampleApp", organization=self.organization)
        self.get_error_response(
            app.slug,
            events=["error.created"],
            status_code=403,
        )

    @override_options({"staff.ga-rollout": True})
    def test_can_add_granular_events(self) -> None:
        app = self.create_sentry_app(name="SampleApp", organization=self.organization)
        self.get_success_response(
            app.slug,
            events=["issue.resolved"],
            scopes=("event:read",),
            status_code=200,
        )
        # Stored verbatim, not expanded to the whole issue resource.
        assert SentryApp.objects.get(id=app.id).events == ["issue.resolved"]

    @override_options({"staff.ga-rollout": True})
    def test_staff_can_mutate_scopes(self) -> None:
        self.login_as(user=self.staff_user, staff=True)
        app = self.create_sentry_app(
            name="SampleApp", organization=self.organization, scopes=("event:read",)
        )
        assert SentryApp.objects.get(id=app.id).get_scopes() == ["event:read"]

        # scopes is empty array which should not be treated as none
        self.get_success_response(
            app.slug,
            scopes=(),
            status_code=200,
        )
        assert SentryApp.objects.get(id=app.id).get_scopes() == []

        # update with hierarchy
        self.get_success_response(
            app.slug,
            scopes=("event:write",),
            status_code=200,
        )
        assert SentryApp.objects.get(id=app.id).get_scopes() == ["event:read", "event:write"]

    @override_options({"staff.ga-rollout": True})
    def test_remove_scopes(self) -> None:
        app = self.create_sentry_app(
            name="SampleApp", organization=self.organization, scopes=("event:read",)
        )
        assert SentryApp.objects.get(id=app.id).get_scopes() == ["event:read"]

        # scopes is empty array which should not be treated as none
        self.get_success_response(
            app.slug,
            scopes=(),
            status_code=200,
        )
        assert SentryApp.objects.get(id=app.id).get_scopes() == []

    @override_options({"staff.ga-rollout": True})
    def test_keep_scope_unchanged(self) -> None:
        app = self.create_sentry_app(
            name="SampleApp", organization=self.organization, scopes=("event:read",)
        )

        # scopes is None here
        self.get_success_response(
            app.slug,
            status_code=200,
        )
        assert SentryApp.objects.get(id=app.id).get_scopes() == ["event:read"]

    @override_options({"staff.ga-rollout": True})
    def test_updating_scopes_maintains_scope_hierarchy(self) -> None:
        app = self.create_sentry_app(
            name="SampleApp", organization=self.organization, scopes=["event:read", "event:write"]
        )

        self.get_success_response(
            app.slug,
            scopes=("event:write",),
            status_code=200,
        )
        assert SentryApp.objects.get(id=app.id).get_scopes() == ["event:read", "event:write"]

    @patch("sentry.analytics.record")
    @override_options({"staff.ga-rollout": True})
    def test_bad_schema(self, record: MagicMock) -> None:
        app = self.create_sentry_app(name="SampleApp", organization=self.organization)
        schema = {"bad_key": "bad_value"}

        response = self.get_error_response(
            app.slug,
            schema=schema,
            status_code=400,
        )

        assert response.data == {"schema": ["'elements' is a required property"]}
        assert_last_analytics_event(
            record,
            SentryAppSchemaValidationError(
                user_id=self.user.id,
                organization_id=self.organization.id,
                sentry_app_id=app.id,
                sentry_app_name="SampleApp",
                error_message="'elements' is a required property",
                schema=orjson.dumps(schema).decode(),
            ),
        )

    @override_options({"staff.ga-rollout": True})
    def test_no_webhook_public_integration(self) -> None:
        response = self.get_error_response(
            self.published_app.slug,
            webhookUrl="",
            status_code=400,
        )
        assert response.data == {"webhookUrl": ["webhookUrl required for public integrations"]}

    @override_options({"staff.ga-rollout": True})
    def test_no_webhook_has_events(self) -> None:
        response = self.get_error_response(
            self.internal_integration.slug, webhookUrl="", events=("issue",), status_code=400
        )
        assert response.data == {
            "webhookUrl": ["webhookUrl required if webhook events are enabled"]
        }

    @override_options({"staff.ga-rollout": True})
    def test_no_webhook_has_alerts(self) -> None:
        # make sure we test at least one time with the webhookUrl set to none before the put request
        self.internal_integration.webhook_url = None
        self.internal_integration.save()

        response = self.get_error_response(
            self.internal_integration.slug, isAlertable=True, status_code=400
        )
        assert response.data == {"webhookUrl": ["webhookUrl required if alert action is enabled"]}

    @override_options({"staff.ga-rollout": True})
    def test_set_allowed_origins(self) -> None:
        self.get_success_response(
            self.published_app.slug,
            allowedOrigins=["google.com", "sentry.io"],
            status_code=200,
        )
        published_app = SentryApp.objects.get(id=self.published_app.id)
        application = published_app.application
        assert application is not None
        assert application.get_allowed_origins() == ["google.com", "sentry.io"]

    @override_options({"staff.ga-rollout": True})
    def test_allowed_origins_with_star(self) -> None:
        response = self.get_error_response(
            self.published_app.slug,
            allowedOrigins=["*.google.com"],
            status_code=400,
        )
        assert response.data == {"allowedOrigins": ["'*' not allowed in origin"]}

    @override_options({"staff.ga-rollout": True})
    def test_set_webhook_headers(self) -> None:
        response = self.get_success_response(
            self.published_app.slug,
            webhookHeaders=[
                "Authorization: Bearer token",
                "X-Example: value",
                "X-Custom-Header: another",
            ],
            status_code=200,
        )
        self.published_app.refresh_from_db()
        assert self.published_app.webhook_headers == [
            "Authorization: Bearer token",
            "X-Example: value",
            "X-Custom-Header: another",
        ]
        assert response.data["webhookHeaders"] == [
            f"Authorization: {MASKED_VALUE}",
            f"X-Example: {MASKED_VALUE}",
            f"X-Custom-Header: {MASKED_VALUE}",
        ]

    @override_options({"staff.ga-rollout": True})
    def test_webhook_headers_invalid_format(self) -> None:
        response = self.get_error_response(
            self.published_app.slug,
            webhookHeaders=["no-colon-here"],
            status_code=400,
        )
        assert "webhookHeaders" in response.data

    @override_options({"staff.ga-rollout": True})
    def test_webhook_headers_reserved_header_rejected(self) -> None:
        response = self.get_error_response(
            self.published_app.slug,
            webhookHeaders=["Sentry-Hook-Signature: spoofed"],
            status_code=400,
        )
        assert "webhookHeaders" in response.data

    @override_options({"staff.ga-rollout": True})
    def test_webhook_headers_masked_value_preserved(self) -> None:
        self.published_app.webhook_headers = ["Authorization: Bearer secret-token"]
        self.published_app.save()

        # The serializer masks values on read, so the form resubmits the masked
        # value. Re-saving it must not overwrite the stored secret.
        self.get_success_response(
            self.published_app.slug,
            webhookHeaders=[f"Authorization: {MASKED_VALUE}"],
            status_code=200,
        )
        self.published_app.refresh_from_db()
        assert self.published_app.webhook_headers == ["Authorization: Bearer secret-token"]

    @override_options({"staff.ga-rollout": True})
    def test_webhook_headers_masked_value_preserved_alongside_new_header(self) -> None:
        self.published_app.webhook_headers = ["Authorization: Bearer secret-token"]
        self.published_app.save()

        # The form prefills the existing header as masked and the user adds a new one.
        # Re-pair the masked entry to its stored secret while appending the new header,
        # preserving submission order.
        self.get_success_response(
            self.published_app.slug,
            webhookHeaders=[f"Authorization: {MASKED_VALUE}", "X-New: fresh-value"],
            status_code=200,
        )
        self.published_app.refresh_from_db()
        assert self.published_app.webhook_headers == [
            "Authorization: Bearer secret-token",
            "X-New: fresh-value",
        ]

    @override_options({"staff.ga-rollout": True})
    def test_webhook_headers_masked_values_preserved_when_reordered(self) -> None:
        self.published_app.webhook_headers = [
            "Authorization: Bearer secret-token",
            "X-Token: stored-token",
        ]
        self.published_app.save()

        self.get_success_response(
            self.published_app.slug,
            webhookHeaders=[
                f"X-Token: {MASKED_VALUE}",
                f"Authorization: {MASKED_VALUE}",
            ],
            status_code=200,
        )
        self.published_app.refresh_from_db()
        assert self.published_app.webhook_headers == [
            "X-Token: stored-token",
            "Authorization: Bearer secret-token",
        ]

    @override_options({"staff.ga-rollout": True})
    def test_clear_webhook_headers(self) -> None:
        self.published_app.webhook_headers = ["X-Example: value"]
        self.published_app.save()

        self.get_success_response(
            self.published_app.slug,
            webhookHeaders=[],
            status_code=200,
        )
        self.published_app.refresh_from_db()
        assert self.published_app.webhook_headers == []

    @override_options({"staff.ga-rollout": True})
    def test_webhook_headers_reject_newline_injection(self) -> None:
        # CR/LF in a header would let a caller smuggle extra headers / split the
        # request when these are written to the outgoing webhook. The validator must
        # reject them regardless of which line terminator is used.
        for malicious in [
            "X-Evil: value\r\nInjected: gotcha",
            "X-Evil: value\nInjected: gotcha",
            "X-Evil: value\rInjected: gotcha",
        ]:
            response = self.get_error_response(
                self.published_app.slug,
                webhookHeaders=[malicious],
                status_code=400,
            )
            assert "webhookHeaders" in response.data
            self.published_app.refresh_from_db()
            assert self.published_app.webhook_headers == []

    @override_options({"staff.ga-rollout": True})
    def test_webhook_headers_reserved_check_is_case_insensitive(self) -> None:
        # The reserved-name guard normalizes with .lower(), so non-canonical casing
        # must not slip a reserved X-* header through the X-* allowance.
        for reserved in ["X-FORWARDED-For: 1.2.3.4", "X-Real-IP: 1.2.3.4", "X-SENTRY-foo: x"]:
            response = self.get_error_response(
                self.published_app.slug,
                webhookHeaders=[reserved],
                status_code=400,
            )
            assert "webhookHeaders" in response.data

    @override_options({"staff.ga-rollout": True})
    def test_webhook_headers_disallowed_name_rejected(self) -> None:
        response = self.get_error_response(
            self.published_app.slug,
            webhookHeaders=["Another-Header: thing"],
            status_code=400,
        )
        assert "webhookHeaders" in response.data

    @override_options({"staff.ga-rollout": True})
    def test_webhook_headers_disallowed_x_header_rejected(self) -> None:
        for header in ["X-Forwarded-For: 127.0.0.1", "X-Real-IP: 127.0.0.1", "X-Sentry-Test: x"]:
            response = self.get_error_response(
                self.published_app.slug,
                webhookHeaders=[header],
                status_code=400,
            )
            assert "webhookHeaders" in response.data

    @override_options({"staff.ga-rollout": True})
    def test_webhook_headers_unmatched_masked_entry_dropped(self) -> None:
        # A masked entry whose name matches no stored header can't be re-paired to a
        # real value. It must be dropped rather than persisting the literal mask as a
        # header value (which would then be sent on every outgoing webhook).
        self.published_app.webhook_headers = ["Authorization: Bearer secret-token"]
        self.published_app.save()

        self.get_success_response(
            self.published_app.slug,
            webhookHeaders=[
                f"Authorization: {MASKED_VALUE}",
                f"X-Ghost: {MASKED_VALUE}",
            ],
            status_code=200,
        )
        self.published_app.refresh_from_db()
        assert self.published_app.webhook_headers == ["Authorization: Bearer secret-token"]

    @override_options({"staff.ga-rollout": True})
    def test_webhook_headers_rename_while_masked_drops_entry(self) -> None:
        # Documented limitation: renaming a header while leaving its value masked
        # can't be matched by the new name, so the entry is dropped. This pins that
        # behavior so any future change to it is a deliberate decision.
        self.published_app.webhook_headers = ["Authorization: Bearer secret-token"]
        self.published_app.save()

        self.get_success_response(
            self.published_app.slug,
            webhookHeaders=[f"X-Renamed: {MASKED_VALUE}"],
            status_code=200,
        )
        self.published_app.refresh_from_db()
        assert self.published_app.webhook_headers == []

    @override_options({"staff.ga-rollout": True})
    def test_members_cant_update(self) -> None:
        with assume_test_silo_mode(SiloMode.CELL):
            # create extra owner because we are demoting one
            self.create_member(
                organization=self.organization, user=self.create_user(), role="owner"
            )

            member_om = OrganizationMember.objects.get(
                user_id=self.user.id, organization=self.organization
            )
            member_om.role = "member"
            member_om.save()

        self.get_error_response(
            self.unpublished_app.slug,
            scopes=("member:read",),
            status_code=403,
        )

    @override_options({"staff.ga-rollout": True})
    def test_create_integration_exceeding_scopes(self) -> None:
        with assume_test_silo_mode(SiloMode.CELL):
            # create extra owner because we are demoting one
            self.create_member(
                organization=self.organization, user=self.create_user(), role="owner"
            )

            member_om = OrganizationMember.objects.get(
                user_id=self.user.id, organization=self.organization
            )
            member_om.role = "manager"
            member_om.save()

        response = self.get_error_response(
            self.unpublished_app.slug,
            scopes=("org:read", "org:write", "org:admin"),
            status_code=400,
        )

        assert response.data == {
            "scopes": [
                "Requested permission of org:admin exceeds requester's permission. Please contact an administrator to make the requested change.",
            ]
        }

    @override_options({"staff.ga-rollout": True})
    def test_cannot_update_partner_apps(self) -> None:
        self.published_app.update(metadata={"partnership_restricted": True})
        self.get_error_response(
            self.published_app.slug,
            name="A Company",
            webhookUrl="https://newurl.com",
            redirectUrl="https://newredirecturl.com",
            isAlertable=True,
            status_code=403,
        )

    @override_options({"staff.ga-rollout": True})
    def test_manager_cannot_set_publish_request_inprogress_status(self) -> None:
        """
        Regression test for authorization bypass vulnerability.

        A Manager (with org:write but not org:admin) should NOT be able to set
        status to 'publish_request_inprogress' via PUT. This should only be
        possible via the dedicated publish request endpoint which requires org:admin.
        """
        manager_user = self.create_user("manager@example.com", is_superuser=False)
        with assume_test_silo_mode(SiloMode.CELL):
            self.create_member(
                user=manager_user, organization=self.organization, role="manager", teams=[]
            )
        self.login_as(manager_user)

        # Verify the app starts as unpublished
        assert self.unpublished_app.status == SentryAppStatus.UNPUBLISHED

        # Attempt to set status to publish_request_inprogress via PUT
        # This should be silently ignored (status won't change)
        self.get_success_response(
            self.unpublished_app.slug,
            status="publish_request_inprogress",
            status_code=200,
        )

        # Verify status was NOT changed
        self.unpublished_app.refresh_from_db()
        assert self.unpublished_app.status == SentryAppStatus.UNPUBLISHED

    @override_options({"staff.ga-rollout": True})
    def test_staff_can_set_publish_request_inprogress_status(self) -> None:
        """Verify staff CAN set status to publish_request_inprogress via PUT."""
        self.login_as(user=self.staff_user, staff=True)

        assert self.unpublished_app.status == SentryAppStatus.UNPUBLISHED

        self.get_success_response(
            self.unpublished_app.slug,
            status="publish_request_inprogress",
            status_code=200,
        )

        self.unpublished_app.refresh_from_db()
        assert self.unpublished_app.status == SentryAppStatus.PUBLISH_REQUEST_INPROGRESS


@control_silo_test
class DeleteSentryAppDetailsTest(SentryAppDetailsTest):
    method = "DELETE"

    def setUp(self) -> None:
        super().setUp()
        with assume_test_silo_mode(SiloMode.CELL):
            self.create_member(user=self.staff_user, organization=self.organization, role="owner")
        self.login_as(user=self.staff_user, staff=True)

    @override_options({"staff.ga-rollout": True})
    def test_staff_cannot_delete_unpublished_app(self) -> None:
        staff_user = self.create_user(is_staff=True)
        self.login_as(staff_user, staff=False)
        response = self.get_error_response(
            self.unpublished_app.slug,
            status_code=403,
        )
        assert (
            response.data["detail"]
            == "User must be in the app owner's organization for unpublished apps"
        )
        assert response.data["context"] == {
            "user_organizations": [],
        }

        assert not AuditLogEntry.objects.filter(
            event=audit_log.get_event_id("SENTRY_APP_REMOVE")
        ).exists()

    @override_options({"staff.ga-rollout": True})
    @patch("sentry.analytics.record")
    def test_staff_delete_unpublished_app(self, record: MagicMock) -> None:
        self.get_success_response(
            self.unpublished_app.slug,
            status_code=204,
        )
        with self.tasks():
            run_scheduled_deletions_control()

        assert AuditLogEntry.objects.filter(
            event=audit_log.get_event_id("SENTRY_APP_REMOVE")
        ).exists()
        assert_last_analytics_event(
            record,
            SentryAppDeletedEvent(
                user_id=self.staff_user.id,
                organization_id=self.organization.id,
                sentry_app=self.unpublished_app.slug,
            ),
        )

    @override_options({"staff.ga-rollout": True})
    def test_staff_delete_unpublished_app_with_installs(self) -> None:
        installation = self.create_sentry_app_installation(
            organization=self.organization,
            slug=self.unpublished_app.slug,
            user=self.user,
        )

        self.get_success_response(
            self.unpublished_app.slug,
            status_code=204,
        )
        with self.tasks():
            run_scheduled_deletions_control()

        assert AuditLogEntry.objects.filter(
            event=audit_log.get_event_id("SENTRY_APP_REMOVE")
        ).exists()
        assert not SentryAppInstallation.objects.filter(id=installation.id).exists()

    @override_options({"staff.ga-rollout": True})
    def test_staff_cannot_delete_published_app(self) -> None:
        response = self.get_error_response(self.published_app.slug, status_code=403)
        assert response.data == {"detail": ["Published apps cannot be removed."]}

    @override_options({"staff.ga-rollout": True})
    def test_staff_cannot_delete_partner_apps(self) -> None:
        self.published_app.update(metadata={"partnership_restricted": True})
        response = self.get_error_response(
            self.published_app.slug,
            status_code=403,
        )
        assert response.data["detail"] == PARTNERSHIP_RESTRICTED_ERROR_MESSAGE

    @override_options({"staff.ga-rollout": True})
    def test_cannot_delete_by_manager(self) -> None:
        self.user_manager = self.create_user("manager@example.com", is_superuser=False)
        self.create_member(
            user=self.user_manager, organization=self.organization, role="manager", teams=[]
        )
        self.login_as(self.user_manager)

        self.get_error_response(self.internal_integration.slug, status_code=403)

    @override_options({"staff.ga-rollout": True})
    def test_disables_actions(self) -> None:
        action = self.create_action(
            type=Action.Type.SENTRY_APP,
            config={
                "target_identifier": str(self.internal_integration.id),
                "target_type": ActionTarget.SENTRY_APP,
            },
        )
        webhook_action = self.create_action(
            type=Action.Type.WEBHOOK,
            config={
                "target_identifier": self.internal_integration.slug,
            },
        )

        self.get_success_response(
            self.internal_integration.slug,
            status_code=204,
        )
        with self.tasks(), outbox_runner():
            run_scheduled_deletions_control()

        action.refresh_from_db()
        assert action.status == ObjectStatus.DISABLED

        webhook_action.refresh_from_db()
        assert webhook_action.status == ObjectStatus.DISABLED


@control_silo_test
class SentryAppDetailsGranularScopesTest(SentryAppDetailsTest):
    def request_with_token(self, method: str, scope: str) -> Response:
        self.client.logout()
        token = self.create_user_auth_token(user=self.user, scope_list=[scope])
        url = reverse(self.endpoint, args=[self.unpublished_app.slug])
        return getattr(self.client, method)(url, HTTP_AUTHORIZATION=f"Bearer {token.token}")

    def test_sentry_app_read_token_reads_unpublished_app(self) -> None:
        response = self.request_with_token("get", "sentry_app:read")
        assert response.status_code == 200, response.content
        assert response.data["uuid"] == self.unpublished_app.uuid

    def test_sentry_app_admin_token_deletes_unpublished_app(self) -> None:
        response = self.request_with_token("delete", "sentry_app:admin")
        assert response.status_code == 204, response.content
        assert AuditLogEntry.objects.filter(
            event=audit_log.get_event_id("SENTRY_APP_REMOVE")
        ).exists()

    def test_sentry_app_write_token_cannot_delete(self) -> None:
        response = self.request_with_token("delete", "sentry_app:write")
        assert response.status_code == 403
        assert not AuditLogEntry.objects.filter(
            event=audit_log.get_event_id("SENTRY_APP_REMOVE")
        ).exists()
