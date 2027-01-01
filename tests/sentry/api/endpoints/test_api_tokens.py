from collections.abc import Generator
from unittest.mock import MagicMock, patch

from django.db import IntegrityError
from django.test import override_settings
from django.urls import reverse
from pytest import fixture
from rest_framework import status

from sentry.hybridcloud.models import ApiTokenReplica
from sentry.hybridcloud.models.outbox import ControlOutbox
from sentry.hybridcloud.outbox.category import OutboxCategory
from sentry.models.apitoken import ApiToken
from sentry.silo.base import SiloMode
from sentry.testutils.cases import APITestCase
from sentry.testutils.helpers.datetime import freeze_time
from sentry.testutils.helpers.features import with_feature
from sentry.testutils.helpers.impersonation import simulate_impersonation
from sentry.testutils.helpers.options import override_options
from sentry.testutils.outbox import outbox_runner
from sentry.testutils.silo import assume_test_silo_mode, control_silo_test
from sentry.users.models.user import User
from sentry.viewer_context import Actor, ActorType, ViewerContext, encode_viewer_context


@control_silo_test
class ApiTokensListTest(APITestCase):
    def setUp(self) -> None:
        super().setUp()
        for _ in range(2):
            ApiToken.objects.create(user=self.user)

    def test_simple(self) -> None:
        self.login_as(self.user)

        url = reverse("sentry-api-0-api-tokens")
        response = self.client.get(url)

        assert response.status_code == 200, response.content
        assert len(response.data) == 2

    def test_never_cache(self) -> None:
        self.login_as(self.user)

        url = reverse("sentry-api-0-api-tokens")
        response = self.client.get(url)

        assert response.status_code == 200, response.content
        assert (
            response.get("cache-control")
            == "max-age=0, no-cache, no-store, must-revalidate, private"
        )

    @override_settings(SEER_API_SHARED_SECRET="secret")
    def test_deny_viewer_context_access(self) -> None:
        viewer_context = encode_viewer_context(
            ViewerContext(actor=Actor(type=ActorType.USER, actor_id=self.user.id)), key="secret"
        )

        response = self.client.get(
            reverse("sentry-api-0-api-tokens"), HTTP_X_VIEWER_CONTEXT=viewer_context
        )

        assert response.status_code == 403
        assert response.data["detail"] == "This endpoint requires a browser session."

    def test_deny_token_access(self) -> None:
        token = ApiToken.objects.create(user=self.user, scope_list=[])

        url = reverse("sentry-api-0-api-tokens")
        response = self.client.get(url, format="json", HTTP_AUTHORIZATION=f"Bearer {token.token}")
        assert response.status_code == 403, response.content


@control_silo_test
class ApiTokensCreateTest(APITestCase):
    def test_no_scopes(self) -> None:
        self.login_as(self.user)
        url = reverse("sentry-api-0-api-tokens")
        response = self.client.post(url)
        assert response.status_code == 400

    def test_simple(self) -> None:
        self.login_as(self.user)
        url = reverse("sentry-api-0-api-tokens")
        response = self.client.post(url, data={"scopes": ["event:read"]})
        assert response.status_code == 201
        token = ApiToken.objects.get(user=self.user)
        assert not token.expires_at
        assert not token.refresh_token
        assert token.get_scopes() == ["event:read"]

    @patch("sentry.testutils.middleware.SudoMiddleware.has_sudo_privileges", return_value=False)
    def test_requires_sudo(self, has_sudo_privileges: MagicMock) -> None:
        self.login_as(self.user)
        url = reverse("sentry-api-0-api-tokens")
        response = self.client.post(url, data={"scopes": ["event:read"]})

        assert response.status_code == 401
        assert response.data["detail"]["code"] == "sudo-required"
        assert not ApiToken.objects.filter(user=self.user).exists()

    def test_token_only_scopes_are_stripped(self) -> None:
        self.login_as(self.user)
        url = reverse("sentry-api-0-api-tokens")
        response = self.client.post(url, data={"scopes": ["org:ci"]})

        assert response.status_code == 201
        token = ApiToken.objects.get(user=self.user)
        assert response.data["scopes"] == []
        assert token.get_scopes() == []

    def test_never_cache(self) -> None:
        self.login_as(self.user)
        url = reverse("sentry-api-0-api-tokens")
        response = self.client.post(url, data={"scopes": ["event:read"]})
        assert response.status_code == 201
        assert (
            response.get("cache-control")
            == "max-age=0, no-cache, no-store, must-revalidate, private"
        )

    def test_invalid_choice(self) -> None:
        self.login_as(self.user)
        url = reverse("sentry-api-0-api-tokens")
        response = self.client.post(
            url,
            data={
                "scopes": [
                    "Lorem ipsum dolor sit amet, consectetur adipiscing elit, sed do eiusmod tempor incididunt ut labore et dolore magna aliqua."
                ]
            },
        )
        assert response.status_code == 400
        assert not ApiToken.objects.filter(user=self.user).exists()

    def test_scope_bundles_require_flag(self) -> None:
        self.create_organization(owner=self.user)
        self.login_as(self.user)
        url = reverse("sentry-api-0-api-tokens")
        response = self.client.post(url, data={"scopes": ["bundle:read_only", "event:read"]})
        assert response.status_code == 400
        assert response.data == {"scopes": ["Scope bundles are not available: bundle:read_only"]}
        assert not ApiToken.objects.filter(user=self.user).exists()

    @with_feature("organizations:permission-bundles")
    def test_scope_bundles_with_flag(self) -> None:
        self.create_organization(owner=self.user)
        self.login_as(self.user)
        url = reverse("sentry-api-0-api-tokens")
        response = self.client.post(url, data={"scopes": ["bundle:read_only"]})
        assert response.status_code == 201
        token = ApiToken.objects.get(user=self.user)
        assert token.get_scopes() == ["bundle:read_only"]

    @with_feature("organizations:permission-bundles")
    def test_scope_bundles_without_organization(self) -> None:
        self.login_as(self.user)
        url = reverse("sentry-api-0-api-tokens")
        response = self.client.post(url, data={"scopes": ["bundle:read_only"]})
        assert response.status_code == 400
        assert not ApiToken.objects.filter(user=self.user).exists()

    def test_with_name(self) -> None:
        self.login_as(self.user)
        url = reverse("sentry-api-0-api-tokens")
        response = self.client.post(
            url,
            data={"name": "testname1", "scopes": ["event:read"]},
        )
        assert response.status_code == 201

        token = ApiToken.objects.get(user=self.user)
        assert token.name == "testname1"

        response = self.client.get(url)
        assert response.status_code == 200, response.content
        assert len(response.data) == 1

        assert response.data[0]["name"] == "testname1"

    def test_without_name(self) -> None:
        self.login_as(self.user)
        url = reverse("sentry-api-0-api-tokens")
        response = self.client.post(
            url,
            data={"scopes": ["event:read"]},
        )
        assert response.status_code == 201

        token = ApiToken.objects.get(user=self.user)
        assert token.name is None

        response = self.client.get(url)
        assert response.status_code == 200, response.content
        assert len(response.data) == 1

        assert response.data[0]["name"] is None

    def test_outbox_flush_failure_returns_token(self) -> None:
        self.login_as(self.user)
        url = reverse("sentry-api-0-api-tokens")

        with patch.object(
            ApiToken, "handle_async_replication", side_effect=Exception("replication failed")
        ) as mock_replication:
            response = self.client.post(url, data={"scopes": ["event:read"]})

        mock_replication.assert_called()
        assert response.status_code == 201, response.content
        token = ApiToken.objects.get(user=self.user)
        assert response.data["token"] == token.token
        assert ControlOutbox.objects.filter(
            category=OutboxCategory.API_TOKEN_UPDATE, object_identifier=token.id
        ).exists()

        # At this point, the token change has been committed, but the outbox
        # has not been processed, so there should be no replica.
        with assume_test_silo_mode(SiloMode.CELL):
            assert not ApiTokenReplica.objects.filter(apitoken_id=token.id).exists()

        with outbox_runner():
            pass

        with assume_test_silo_mode(SiloMode.CELL):
            assert ApiTokenReplica.objects.filter(apitoken_id=token.id).exists()

    def test_non_outbox_failure_still_raises(self) -> None:
        self.login_as(self.user)
        url = reverse("sentry-api-0-api-tokens")

        with patch.object(ApiToken.objects, "create", side_effect=IntegrityError("conflict")):
            response = self.client.post(url, data={"scopes": ["event:read"]})

        assert response.status_code == 500


@control_silo_test
@freeze_time("2025-01-01 12:00:00")
class ApiTokensCreateRateLimitTest(APITestCase):
    def setUp(self) -> None:
        super().setUp()
        limit = override_options({"api.rate-limit.personal-token-create": 2})
        limit.__enter__()
        self.addCleanup(limit.__exit__, None, None, None)

    def create_token(self, user: User, ip_address: str, scope: str = "event:read") -> int:
        self.login_as(user)
        response = self.client.post(
            reverse("sentry-api-0-api-tokens"), data={"scopes": [scope]}, REMOTE_ADDR=ip_address
        )
        return response.status_code

    def test_limit_is_per_ip(self) -> None:
        user = self.create_user()
        assert self.create_token(self.create_user(), "192.0.2.1") == 201
        assert self.create_token(user, "192.0.2.1") == 201
        assert self.create_token(user, "192.0.2.1") == 429
        assert ApiToken.objects.filter(user=user).count() == 1

        assert self.create_token(user, "192.0.2.2") == 201

    def test_limit_resets_each_day(self) -> None:
        user = self.create_user()
        for _ in range(2):
            assert self.create_token(user, "192.0.2.1") == 201

        with freeze_time("2025-01-01 23:59:00"):
            assert self.create_token(user, "192.0.2.1") == 429
        with freeze_time("2025-01-02 00:00:00"):
            assert self.create_token(user, "192.0.2.1") == 201

    def test_invalid_request_is_not_counted(self) -> None:
        user = self.create_user()
        for _ in range(3):
            assert self.create_token(user, "192.0.2.1", scope="invalid") == 400

        assert self.create_token(user, "192.0.2.1") == 201

    def test_zero_turns_limit_off(self) -> None:
        user = self.create_user()
        with override_options({"api.rate-limit.personal-token-create": 0}):
            for _ in range(3):
                assert self.create_token(user, "192.0.2.1") == 201

    def test_exceeded_limit_is_logged(self) -> None:
        user = self.create_user()
        for _ in range(2):
            assert self.create_token(user, "192.0.2.1") == 201

        with self.assertLogs("sentry.security", level="INFO") as logs:
            assert self.create_token(user, "192.0.2.1") == 429

        (record,) = logs.records
        assert record.getMessage() == "user.api-token-rate-limited"
        assert record.__dict__["user_id"] == user.id
        assert record.__dict__["ip_address"] == "192.0.2.1"


@control_silo_test
class ApiTokensDeleteTest(APITestCase):
    def test_simple(self) -> None:
        token = ApiToken.objects.create(user=self.user)
        self.login_as(self.user)
        url = reverse("sentry-api-0-api-tokens")
        response = self.client.delete(url, data={"tokenId": token.id})
        assert response.status_code == 204
        assert not ApiToken.objects.filter(id=token.id).exists()

    def test_never_cache(self) -> None:
        token = ApiToken.objects.create(user=self.user)
        self.login_as(self.user)
        url = reverse("sentry-api-0-api-tokens")
        response = self.client.delete(url, data={"tokenId": token.id})
        assert response.status_code == 204
        assert (
            response.get("cache-control")
            == "max-age=0, no-cache, no-store, must-revalidate, private"
        )

    def test_returns_400_when_no_token_param_is_sent(self) -> None:
        token = ApiToken.objects.create(user=self.user)
        self.login_as(self.user)
        url = reverse("sentry-api-0-api-tokens")
        response = self.client.delete(url, data={})
        assert response.status_code == 400
        assert ApiToken.objects.filter(id=token.id).exists()


# TODO(schew2381): Delete this testcase after staff is released
@control_silo_test
class ApiTokensSuperuserTest(APITestCase):
    url = reverse("sentry-api-0-api-tokens")

    def setUp(self) -> None:
        self.superuser = self.create_user(is_superuser=True)
        self.superuser_token = self.create_user_auth_token(self.superuser)
        self.user_token = ApiToken.objects.create(user=self.user)

    def test_get_as_su(self) -> None:
        self.login_as(self.superuser, superuser=True)

        response = self.client.get(self.url, {"userId": self.user.id})
        assert response.status_code == status.HTTP_200_OK
        assert len(response.data) == 1
        assert response.data[0]["id"] == str(self.user_token.id)

    def test_get_as_su_implicit_userid(self) -> None:
        self.login_as(self.superuser, superuser=True)

        response = self.client.get(self.url)
        assert response.status_code == status.HTTP_200_OK
        assert len(response.data) == 1
        assert response.data[0]["id"] != str(self.user_token.id)
        assert response.data[0]["id"] == str(self.superuser_token.id)

    def test_get_as_user(self) -> None:
        self.login_as(self.superuser)

        # Ignores trying to fetch the user's token, since we're not an active superuser
        response = self.client.get(self.url, {"userId": self.user.id})
        assert response.status_code == status.HTTP_200_OK
        assert len(response.data) == 1
        assert response.data[0]["id"] == str(self.superuser_token.id)

    def test_delete_as_su(self) -> None:
        self.login_as(self.superuser, superuser=True)

        response = self.client.delete(
            self.url, {"userId": self.user.id, "tokenId": self.user_token.id}
        )
        assert response.status_code == status.HTTP_204_NO_CONTENT
        assert not ApiToken.objects.filter(id=self.user_token.id).exists()

    def test_delete_as_su_implicit_userid(self) -> None:
        self.login_as(self.superuser, superuser=True)

        response = self.client.delete(self.url, {"tokenId": self.user_token.id})
        # The superusers' id will be used since no override is sent, and because it does not exist, it is a bad request
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert ApiToken.objects.filter(id=self.user_token.id).exists()
        assert ApiToken.objects.filter(id=self.superuser_token.id).exists()

        response = self.client.delete(self.url, {"tokenId": self.superuser_token.id})
        assert response.status_code == status.HTTP_204_NO_CONTENT
        assert ApiToken.objects.filter(id=self.user_token.id).exists()
        assert not ApiToken.objects.filter(id=self.superuser_token.id).exists()

    def test_delete_as_user(self) -> None:
        self.login_as(self.superuser)

        # Fails trying to delete the user's token, since we're not an active superuser
        response = self.client.delete(
            self.url, {"userId": self.user.id, "tokenId": self.user_token.id}
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert ApiToken.objects.filter(id=self.user_token.id).exists()
        assert ApiToken.objects.filter(id=self.superuser_token.id).exists()


@control_silo_test
class ApiTokensStaffTest(APITestCase):
    url = reverse("sentry-api-0-api-tokens")

    @fixture(autouse=True)
    def _set_staff_option(self) -> Generator[None]:
        with override_options({"staff.ga-rollout": True}):
            yield

    def setUp(self) -> None:
        self.staff_user = self.create_user(is_staff=True)
        self.staff_token = self.create_user_auth_token(self.staff_user)
        self.user_token = ApiToken.objects.create(user=self.user)

    def test_get_as_staff(self) -> None:
        self.login_as(self.staff_user, staff=True)

        response = self.client.get(self.url, {"userId": self.user.id})
        assert response.status_code == status.HTTP_200_OK
        assert len(response.data) == 1
        assert response.data[0]["id"] == str(self.user_token.id)

    def test_get_as_staff_implicit_userid(self) -> None:
        self.login_as(self.staff_user, staff=True)

        response = self.client.get(self.url)
        assert response.status_code == status.HTTP_200_OK
        assert len(response.data) == 1
        assert response.data[0]["id"] != str(self.user_token.id)
        assert response.data[0]["id"] == str(self.staff_token.id)

    def test_get_as_user(self) -> None:
        self.login_as(self.staff_user)

        # Ignores trying to fetch the user's token, since we're not an active superuser
        response = self.client.get(self.url, {"userId": self.user.id})
        assert response.status_code == status.HTTP_200_OK
        assert len(response.data) == 1
        assert response.data[0]["id"] == str(self.staff_token.id)

    def test_get_as_invalid_user(self) -> None:
        self.login_as(self.staff_user, staff=True)

        response = self.client.get(self.url, {"userId": "abc"})
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_delete_as_staff(self) -> None:
        self.login_as(self.staff_user, staff=True)

        response = self.client.delete(
            self.url, {"userId": self.user.id, "tokenId": self.user_token.id}
        )
        assert response.status_code == status.HTTP_204_NO_CONTENT
        assert not ApiToken.objects.filter(id=self.user_token.id).exists()

    def test_delete_as_staff_implicit_userid(self) -> None:
        self.login_as(self.staff_user, staff=True)

        response = self.client.delete(self.url, {"tokenId": self.user_token.id})
        # The staff' id will be used since no override is sent, and because it does not exist, it is a bad request
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert ApiToken.objects.filter(id=self.user_token.id).exists()
        assert ApiToken.objects.filter(id=self.staff_token.id).exists()

        response = self.client.delete(self.url, {"tokenId": self.staff_token.id})
        assert response.status_code == status.HTTP_204_NO_CONTENT
        assert ApiToken.objects.filter(id=self.user_token.id).exists()
        assert not ApiToken.objects.filter(id=self.staff_token.id).exists()

    def test_delete_as_user(self) -> None:
        self.login_as(self.staff_user)

        # Fails trying to delete the user's token, since we're not an active superuser
        response = self.client.delete(
            self.url, {"userId": self.user.id, "tokenId": self.user_token.id}
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert ApiToken.objects.filter(id=self.user_token.id).exists()
        assert ApiToken.objects.filter(id=self.staff_token.id).exists()

    def test_delete_as_invalid_user(self) -> None:
        self.login_as(self.staff_user, staff=True)

        response = self.client.delete(self.url, {"userId": "abc", "tokenId": self.user_token.id})
        assert response.status_code == status.HTTP_404_NOT_FOUND
        assert ApiToken.objects.filter(id=self.user_token.id).exists()
        assert ApiToken.objects.filter(id=self.staff_token.id).exists()


@control_silo_test
class ApiTokensImpersonationTest(APITestCase):
    url = reverse("sentry-api-0-api-tokens")

    def setUp(self) -> None:
        self.impersonator = self.create_user(is_superuser=True)
        self.target_user = self.create_user()

    def test_impersonated_post_blocked(self) -> None:
        self.login_as(self.target_user)
        with simulate_impersonation(self.impersonator):
            response = self.client.post(self.url, data={"scopes": ["event:read"]})
        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert not ApiToken.objects.filter(user=self.target_user).exists()

    def test_impersonated_delete_blocked(self) -> None:
        token = ApiToken.objects.create(user=self.target_user)
        self.login_as(self.target_user)
        with simulate_impersonation(self.impersonator):
            response = self.client.delete(self.url, data={"tokenId": token.id})
        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert ApiToken.objects.filter(id=token.id).exists()

    def test_impersonated_get_allowed(self) -> None:
        ApiToken.objects.create(user=self.target_user)
        self.login_as(self.target_user)
        with simulate_impersonation(self.impersonator):
            response = self.client.get(self.url)
        assert response.status_code == status.HTTP_200_OK

    def test_non_impersonated_post_allowed(self) -> None:
        self.login_as(self.target_user)
        response = self.client.post(self.url, data={"scopes": ["event:read"]})
        assert response.status_code == status.HTTP_201_CREATED
