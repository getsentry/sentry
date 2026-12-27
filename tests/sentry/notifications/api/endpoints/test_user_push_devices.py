from typing import Any
from unittest.mock import patch

from django.test import override_settings
from django.urls import reverse
from rest_framework.response import Response

from sentry.models.apitoken import ApiToken
from sentry.notifications.models.pushdevice import PushDevice
from sentry.seer import agent_token
from sentry.testutils.cases import APITestCase
from sentry.testutils.helpers.datetime import freeze_time
from sentry.testutils.silo import control_silo_test
from sentry.users.models.user import User

APNS_TOKEN = "0123456789abcdef" * 4

# The scopes the mobile app requests when it logs a user in.
MOBILE_APP_SCOPES = [
    "org:read",
    "project:read",
    "team:read",
    "member:read",
    "event:read",
    "event:write",
]


def _device_data(**overrides: Any) -> dict[str, Any]:
    return {
        "platform": "ios",
        "token": APNS_TOKEN,
        "bundleId": "io.sentry.mobile.app",
        "environment": "sandbox",
        **overrides,
    }


class PushDeviceTestCase(APITestCase):
    def _create_mobile_app_token(
        self, user: User, scope_list: list[str] = MOBILE_APP_SCOPES
    ) -> ApiToken:
        application = self.create_api_application(owner=self.create_user())
        return self.create_user_auth_token(
            user=user, scope_list=scope_list, application=application
        )

    def _request_with_token(
        self, method: str, url: str, api_token: ApiToken, data: dict[str, Any] | None = None
    ) -> Response:
        return getattr(self.client, method)(
            url, data=data, format="json", HTTP_AUTHORIZATION=f"Bearer {api_token.plaintext_token}"
        )


@control_silo_test
class UserPushDevicesTest(PushDeviceTestCase):
    endpoint = "sentry-api-0-user-push-devices"
    method = "post"

    def _post_with_token(self, token: ApiToken, user_id: int | str = "me") -> Response:
        return self._request_with_token(
            "post", reverse(self.endpoint, args=[user_id]), token, _device_data()
        )

    def test_registers_with_mobile_app_token(self) -> None:
        response = self._post_with_token(self._create_mobile_app_token(self.user))

        assert response.status_code == 201, response.content
        device = PushDevice.objects.get()
        assert response.data == {
            "id": str(device.id),
            "platform": "ios",
            "bundleId": "io.sentry.mobile.app",
            "environment": "sandbox",
        }
        assert device.user_id == self.user.id
        assert device.token == APNS_TOKEN

    def test_token_without_event_write_is_rejected(self) -> None:
        for scopes in (["openid"], ["event:read"], ["bundle:read_only"]):
            response = self._post_with_token(self._create_mobile_app_token(self.user, scopes))
            assert response.status_code == 403
        assert not PushDevice.objects.exists()

    @override_settings(SEER_API_SHARED_SECRET="secret")
    def test_agent_token_is_rejected(self) -> None:
        token, _ = agent_token.encode_agent_token(
            user_id=self.user.id,
            organization_id=self.organization.id,
            session_id="session",
            scopes=["event:write"],
        )
        with self.feature(agent_token.FEATURE_FLAG):
            response = self.client.post(
                reverse(self.endpoint, args=["me"]),
                data=_device_data(),
                format="json",
                HTTP_AUTHORIZATION=f"Bearer {token}",
            )

        assert response.status_code == 403
        assert not PushDevice.objects.exists()

    def test_rejects_anonymous(self) -> None:
        self.get_error_response("me", **_device_data(), status_code=401)

    def test_cannot_register_for_another_user(self) -> None:
        response = self._post_with_token(
            self._create_mobile_app_token(self.user), user_id=self.create_user().id
        )

        assert response.status_code == 403
        assert not PushDevice.objects.exists()

    def test_superuser_cannot_register_for_another_user(self) -> None:
        self.login_as(self.create_user(is_superuser=True), superuser=True)

        self.get_error_response(self.user.id, **_device_data(), status_code=403)

        assert not PushDevice.objects.exists()

    def test_registering_again_updates_the_device(self) -> None:
        self.login_as(self.user)
        with freeze_time("2025-01-01") as frozen_time:
            first = self.get_success_response("me", **_device_data(), status_code=201)
            registered_at = PushDevice.objects.get().date_updated
            frozen_time.shift(60)
            second = self.get_success_response(
                "me", **_device_data(token=APNS_TOKEN.upper()), status_code=200
            )

        device = PushDevice.objects.get()
        assert first.data["id"] == second.data["id"] == str(device.id)
        assert device.date_updated > registered_at

    def test_registers_several_devices(self) -> None:
        self.login_as(self.user)
        self.get_success_response("me", **_device_data(token="aa"), status_code=201)
        self.get_success_response("me", **_device_data(token="bb"), status_code=201)
        self.get_success_response(
            "me", **_device_data(token="bb", environment="production"), status_code=201
        )

        assert PushDevice.objects.filter(user=self.user).count() == 3

    @patch("sentry.notifications.api.endpoints.user_push_devices.MAX_DEVICES_PER_USER", 2)
    def test_removes_the_devices_that_registered_longest_ago(self) -> None:
        other_users_device = self.create_push_device(user=self.create_user())
        self.login_as(self.user)
        with freeze_time("2025-01-01") as frozen_time:
            for token, status_code in [("aa", 201), ("bb", 201), ("aa", 200), ("cc", 201)]:
                self.get_success_response(
                    "me", **_device_data(token=token), status_code=status_code
                )
                frozen_time.shift(60)

        # "aa" was created first, but registered again after "bb".
        tokens = PushDevice.objects.filter(user=self.user).values_list("token", flat=True)
        assert set(tokens) == {"aa", "cc"}
        assert PushDevice.objects.filter(id=other_users_device.id).exists()

    def test_token_moves_to_the_user_who_registered_last(self) -> None:
        previous = self.create_push_device(
            user=self.create_user(),
            token=APNS_TOKEN,
            environment="sandbox",
        )
        self.login_as(self.user)

        self.get_success_response("me", **_device_data(), status_code=200)

        device = PushDevice.objects.get()
        assert device.id == previous.id
        assert device.user_id == self.user.id

    def test_validates(self) -> None:
        self.login_as(self.user)
        for field, value in [
            ("platform", "android"),
            ("token", "../../not-hex"),
            ("token", "a" * 1025),
            ("bundleId", ""),
            ("bundleId", "com.example.app"),
            ("environment", "development"),
        ]:
            response = self.get_error_response(
                "me", **_device_data(**{field: value}), status_code=400
            )
            assert list(response.data) == [field]
        assert not PushDevice.objects.exists()


@control_silo_test
class UserPushDeviceDetailsTest(PushDeviceTestCase):
    endpoint = "sentry-api-0-user-push-device-details"
    method = "delete"

    def test_unregisters_with_mobile_app_token(self) -> None:
        device = self.create_push_device()
        other_device = self.create_push_device()

        response = self._request_with_token(
            "delete",
            reverse(self.endpoint, args=["me", device.id]),
            self._create_mobile_app_token(self.user),
        )

        assert response.status_code == 204, response.content
        assert list(PushDevice.objects.all()) == [other_device]

    def test_cannot_unregister_another_users_device(self) -> None:
        other_user = self.create_user()
        device = self.create_push_device(user=other_user)
        self.login_as(self.user)

        self.get_error_response("me", device.id, status_code=404)
        self.get_error_response(other_user.id, device.id, status_code=403)

        assert PushDevice.objects.filter(id=device.id).exists()

    def test_superuser_cannot_unregister_another_users_device(self) -> None:
        device = self.create_push_device()
        self.login_as(self.create_user(is_superuser=True), superuser=True)

        self.get_error_response(self.user.id, device.id, status_code=403)

        assert PushDevice.objects.filter(id=device.id).exists()

    def test_unknown_device(self) -> None:
        self.login_as(self.user)

        self.get_error_response("me", 123456, status_code=404)
        self.get_error_response("me", "not-an-id", status_code=404)
