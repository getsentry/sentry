from django.test import override_settings

from sentry.models.apitoken import ApiToken
from sentry.testutils.cases import APITestCase
from sentry.testutils.silo import control_silo_test


@control_silo_test
class ScopeBundlesTest(APITestCase):
    endpoint = "sentry-api-0-scope-bundles"

    def setUp(self) -> None:
        super().setUp()
        self.login_as(self.user)

    @override_settings(
        SENTRY_SCOPE_BUNDLES={"bundle:read_only": frozenset({"team:read", "seer:read"})}
    )
    def test_lists_bundle_permissions(self) -> None:
        response = self.get_success_response()
        assert list(response.data) == ["bundle:read_only"]
        bundle = response.data["bundle:read_only"]
        assert bundle["label"] == "Read-only bundle"
        assert bundle["description"].startswith("Read-only access to")
        assert bundle["permissions"] == [
            {
                "label": "Teams",
                "description": "View teams and their membership.",
                "scopes": ["team:read"],
            },
            {
                "label": "Seer",
                "description": "Read access to Seer-generated work.",
                "scopes": ["seer:read"],
            },
        ]

    def test_describes_every_bundled_scope(self) -> None:
        response = self.get_success_response()
        for bundle in response.data.values():
            assert bundle["permissions"]
            for permission in bundle["permissions"]:
                assert permission["description"], permission["label"]

    def test_rejects_tokens(self) -> None:
        self.client.logout()
        token = ApiToken.objects.create(user=self.user, scope_list=["bundle:read_only"])
        response = self.client.get(
            "/api/0/scope-bundles/", HTTP_AUTHORIZATION=f"Bearer {token.token}"
        )
        assert response.status_code == 403
