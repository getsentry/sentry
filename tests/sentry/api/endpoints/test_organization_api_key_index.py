from unittest.mock import patch

from django.test import override_settings
from django.urls import reverse

from sentry.hybridcloud.models import ApiKeyReplica
from sentry.hybridcloud.models.outbox import ControlOutbox
from sentry.hybridcloud.outbox.category import OutboxCategory
from sentry.models.apikey import ApiKey
from sentry.models.apitoken import ApiToken
from sentry.silo.base import SiloMode
from sentry.testutils.cases import APITestCase
from sentry.testutils.outbox import outbox_runner
from sentry.testutils.silo import assume_test_silo_mode, control_silo_test
from sentry.viewer_context import Actor, ActorType, ViewerContext, encode_viewer_context


@control_silo_test
class OrganizationApiKeyIndex(APITestCase):
    endpoint = "sentry-api-0-organization-api-key-index"

    def setUp(self) -> None:
        super().setUp()
        self.login_as(self.user)

    def test_org_admin_can_access(self) -> None:
        self.get_success_response(self.organization.slug)

    @override_settings(SEER_API_SHARED_SECRET="service-account-secret")
    def test_service_account_cannot_list_keys(self) -> None:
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

        response = self.client.get(
            reverse(self.endpoint, args=[self.organization.slug]),
            HTTP_X_VIEWER_CONTEXT=viewer_context,
        )

        # Managing org API keys is limited to a browser session, so a non-session caller
        # (a service account here) is refused at the authentication layer.
        assert response.status_code == 403, response.content

    def test_member_no_access(self) -> None:
        user = self.create_user("bar@example.com")
        self.create_member(organization=self.organization, user=user, role="member")

        self.login_as(user)
        self.get_error_response(self.organization.slug, status_code=403)

    def test_superuser_can_access(self) -> None:
        admin_user = self.create_user("admin@example.com", is_superuser=True)
        self.create_member(organization=self.organization, user=admin_user, role="admin")

        self.login_as(admin_user, superuser=True)
        self.get_success_response(self.organization.slug)

    def test_user_token_cannot_list_keys(self) -> None:
        # Org API keys are managed only from a browser session. A bearer token, even one
        # holding org:admin, cannot read these keys or their secrets.
        token = ApiToken.objects.create(user=self.user, scope_list=["org:admin", "org:read"])
        self.get_error_response(
            self.organization.slug,
            status_code=403,
            extra_headers={"HTTP_AUTHORIZATION": f"Bearer {token.token}"},
        )

    def test_user_token_cannot_create_key(self) -> None:
        # A bearer token, even one holding org:admin, cannot mint an org API key.
        token = ApiToken.objects.create(user=self.user, scope_list=["org:admin", "org:read"])
        self.get_error_response(
            self.organization.slug,
            method="post",
            status_code=403,
            extra_headers={"HTTP_AUTHORIZATION": f"Bearer {token.token}"},
        )
        assert not ApiKey.objects.filter(organization_id=self.organization.id).exists()

    @override_settings(SEER_API_SHARED_SECRET="viewer-secret")
    def test_user_viewer_context_cannot_list_keys(self) -> None:
        # A viewer context acting for a user (e.g. a Seer agent) is signed in as a session,
        # but it is not a browser session, so it cannot read these keys or their secrets.
        viewer_context = encode_viewer_context(
            ViewerContext(
                actor=Actor(type=ActorType.USER, actor_id=self.user.id),
                organization_id=self.organization.id,
            ),
            key="viewer-secret",
        )
        response = self.client.get(
            reverse(self.endpoint, args=[self.organization.slug]),
            HTTP_X_VIEWER_CONTEXT=viewer_context,
        )
        assert response.status_code == 403, response.content

    def test_outbox_flush_failure_returns_key(self) -> None:
        with patch.object(
            ApiKey, "handle_async_replication", side_effect=Exception("replication failed")
        ) as mock_replication:
            response = self.get_success_response(
                self.organization.slug, method="post", status_code=201
            )

        mock_replication.assert_called()
        key = ApiKey.objects.get(organization_id=self.organization.id)
        assert response.data["id"] == str(key.id)
        assert ControlOutbox.objects.filter(
            category=OutboxCategory.API_KEY_UPDATE, object_identifier=key.id
        ).exists()

        # At this point, the key change has been committed, but the outbox
        # has not been processed, so there should be no replica.
        with assume_test_silo_mode(SiloMode.CELL):
            assert not ApiKeyReplica.objects.filter(apikey_id=key.id).exists()

        with outbox_runner():
            pass

        with assume_test_silo_mode(SiloMode.CELL):
            assert ApiKeyReplica.objects.filter(apikey_id=key.id).exists()
