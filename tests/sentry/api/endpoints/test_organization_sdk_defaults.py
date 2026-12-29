from unittest.mock import patch

from sentry.testutils.cases import APITestCase


class OrganizationSdkDefaultsTest(APITestCase):
    endpoint = "sentry-api-0-organization-sdk-defaults"

    def setUp(self) -> None:
        super().setUp()
        self.login_as(user=self.user)

    def test_returns_default_replay_sample_rates(self) -> None:
        response = self.get_success_response(self.organization.slug)

        assert response.data == {
            "replaysSessionSampleRate": 0.1,
            "replaysOnErrorSampleRate": 1.0,
        }

    def test_returns_quota_replay_sample_rates(self) -> None:
        with patch(
            "sentry.quotas.backend.get_replay_sample_rate_defaults", return_value=(0.0, 1.0)
        ) as get_defaults:
            response = self.get_success_response(self.organization.slug)

        get_defaults.assert_called_once_with(self.organization.id)
        assert response.data == {
            "replaysSessionSampleRate": 0.0,
            "replaysOnErrorSampleRate": 1.0,
        }

    def test_member_can_read(self) -> None:
        member = self.create_user()
        self.create_member(user=member, organization=self.organization, role="member")
        self.login_as(user=member)

        self.get_success_response(self.organization.slug)

    def test_non_member_cannot_read(self) -> None:
        self.login_as(user=self.create_user())

        self.get_error_response(self.organization.slug, status_code=403)
