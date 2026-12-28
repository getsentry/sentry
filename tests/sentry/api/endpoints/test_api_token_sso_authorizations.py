from django.urls import reverse
from rest_framework.response import Response

from sentry.api.helpers.token_sso import TOKEN_REPLACEMENT_FLOW, TokenSsoStatus
from sentry.models.apiapplication import ApiApplication
from sentry.models.apiauthorization import ApiAuthorization
from sentry.models.apitoken import ApiToken
from sentry.models.organization import Organization
from sentry.testutils.helpers.impersonation import simulate_impersonation
from sentry.testutils.helpers.options import override_options
from sentry.testutils.silo import control_silo_test
from sentry.users.models.user import User
from tests.sentry.api.helpers.test_token_sso import assert_token_replacement_required
from tests.sentry.api.helpers.test_token_sso_authorization import (
    TokenAuthorizationTestCase,
    require_authorization_after,
)


@control_silo_test
class ApiTokenSsoAuthorizationsTest(TokenAuthorizationTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.token = self.create_token()

    def authorize(self, organization: Organization, token: ApiToken | None = None) -> Response:
        url = reverse("sentry-api-0-api-token-sso-authorizations", args=[(token or self.token).id])
        return self.client.post(url, {"organizationId": str(organization.id)}, format="json")

    def log_in(self, *organizations: Organization, user: User | None = None) -> None:
        """Log in and complete SSO for the given organizations."""
        self.login_as(user or self.member, organization_ids=[org.id for org in organizations])

    def test_authorizes_one_organization_at_a_time(self) -> None:
        self.log_in(self.sso_organization, self.other_sso_organization)

        with require_authorization_after(0):
            assert self.authorize(self.sso_organization).status_code == 204
            self.assert_reaches(self.token, self.sso_organization, self.organization_without_sso)

            assert self.authorize(self.other_sso_organization).status_code == 204
            assert self.authorize(self.other_sso_organization).status_code == 204
            self.assert_reaches(
                self.token,
                self.sso_organization,
                self.other_sso_organization,
                self.organization_without_sso,
            )

        self.token.refresh_from_db()
        assert self.token.sso_identity_ids == [
            self.get_identity_id(self.sso_organization),
            self.get_identity_id(self.other_sso_organization),
        ]

    def test_requires_sso_for_that_organization(self) -> None:
        self.log_in(self.sso_organization)

        response = self.authorize(self.other_sso_organization)

        assert response.status_code == 401
        assert response.data["detail"]["code"] == "sso-required"
        assert response.data["detail"]["extra"]["loginUrl"] == (
            f"/auth/login/{self.other_sso_organization.slug}/"
        )
        self.token.refresh_from_db()
        assert self.token.sso_identity_ids == []

    def test_asks_unlinked_owner_to_link(self) -> None:
        self.owner = self.create_user()
        organization = self.create_sso_organization(linked=[])
        token = self.create_token(user=self.owner)
        self.log_in(organization, user=self.owner)

        response = self.authorize(organization, token)

        assert response.status_code == 401
        assert response.data["detail"]["extra"]["loginUrl"] == (
            f"/auth/login/{organization.slug}/?link=1"
        )

    def test_rejects_organization_without_sso(self) -> None:
        self.log_in()

        assert self.authorize(self.organization_without_sso).status_code == 404

    def test_rejects_organization_of_other_user(self) -> None:
        self.log_in()
        self.owner = self.create_user()
        organization = self.create_sso_organization(linked=[self.owner])

        assert self.authorize(organization).status_code == 404

    def test_rejects_token_of_other_user(self) -> None:
        self.log_in(self.sso_organization)
        token = self.create_token(user=self.owner)

        assert self.authorize(self.sso_organization, token).status_code == 404

    def test_rejects_application_token(self) -> None:
        self.log_in(self.sso_organization)
        application = ApiApplication.objects.create(name="app", redirect_uris="")
        token = self.create_token(application=application)

        assert self.authorize(self.sso_organization, token).status_code == 404

    def test_rejects_token_that_needs_replacement(self) -> None:
        self.log_in(self.sso_organization)

        with override_options(
            {
                "auth.token-sso.enforced-flows": [TOKEN_REPLACEMENT_FLOW],
                "auth.token-sso.replace-min-id": self.token.id,
                "auth.token-sso.replace-max-id": self.token.id,
            }
        ):
            response = self.authorize(self.sso_organization)

        assert response.status_code == 403
        assert_token_replacement_required(response, self.sso_organization)

    def test_rejects_token_authentication(self) -> None:
        response = self.client.post(
            reverse("sentry-api-0-api-token-sso-authorizations", args=[self.token.id]),
            {"organizationId": str(self.sso_organization.id)},
            format="json",
            HTTP_AUTHORIZATION=f"Bearer {self.token.token}",
        )

        assert response.status_code in (401, 403)

    def test_rejects_impersonation(self) -> None:
        self.log_in(self.sso_organization)

        with simulate_impersonation(self.create_user(is_superuser=True)):
            assert self.authorize(self.sso_organization).status_code == 403


@control_silo_test
class ApiTokensSsoOrganizationsTest(TokenAuthorizationTestCase):
    def get_statuses(self) -> dict[int, dict[str, str]]:
        response = self.client.get(reverse("sentry-api-0-api-tokens"))
        assert response.status_code == 200
        return {
            int(token["id"]): {org["slug"]: org["status"] for org in token["ssoOrganizations"]}
            for token in response.data
        }

    def test_lists_status_for_each_organization_requiring_sso(self) -> None:
        legacy = self.create_token()
        token = self.create_token(self.sso_organization)
        self.login_as(self.member)

        with require_authorization_after(legacy.id):
            assert self.get_statuses() == {
                legacy.id: {
                    self.sso_organization.slug: TokenSsoStatus.LEGACY,
                    self.other_sso_organization.slug: TokenSsoStatus.LEGACY,
                },
                token.id: {
                    self.sso_organization.slug: TokenSsoStatus.AUTHORIZED,
                    self.other_sso_organization.slug: TokenSsoStatus.UNAUTHORIZED,
                },
            }

    def test_lists_tokens_before_authorization_is_enforced(self) -> None:
        token = self.create_token(self.sso_organization)
        self.login_as(self.member)

        with override_options({"auth.token-sso.legacy-max-id": 0}):
            assert self.get_statuses() == {
                token.id: {
                    self.sso_organization.slug: TokenSsoStatus.AUTHORIZED,
                    self.other_sso_organization.slug: TokenSsoStatus.LEGACY,
                },
            }

    def test_lists_tokens_that_need_replacement(self) -> None:
        token = self.create_token(self.sso_organization)
        self.login_as(self.member)

        with override_options(
            {
                "auth.token-sso.enforced-flows": [TOKEN_REPLACEMENT_FLOW],
                "auth.token-sso.replace-min-id": token.id,
                "auth.token-sso.replace-max-id": token.id,
            }
        ):
            assert set(self.get_statuses()[token.id].values()) == {TokenSsoStatus.REPLACE}

    def test_lists_no_organizations_by_default(self) -> None:
        token = self.create_token()
        self.login_as(self.member)

        assert self.get_statuses() == {token.id: {}}


@control_silo_test
class ApiAuthorizationsSsoOrganizationsTest(TokenAuthorizationTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.application = ApiApplication.objects.create(name="app", redirect_uris="")
        self.login_as(self.member)

    def get_statuses(self) -> dict[str, str]:
        response = self.client.get(reverse("sentry-api-0-api-authorizations"))
        assert response.status_code == 200
        [authorization] = response.data
        return {org["slug"]: org["status"] for org in authorization["ssoOrganizations"]}

    def test_lists_access_of_any_token(self) -> None:
        ApiAuthorization.objects.create(application=self.application, user=self.member)
        self.create_token(application=self.application)
        self.create_token(self.sso_organization, application=self.application)
        self.create_token(self.other_sso_organization)

        assert self.get_statuses() == {}
        with require_authorization_after(0):
            assert self.get_statuses() == {
                self.sso_organization.slug: TokenSsoStatus.AUTHORIZED,
                self.other_sso_organization.slug: TokenSsoStatus.UNAUTHORIZED,
            }

    def test_lists_only_selected_organization(self) -> None:
        ApiAuthorization.objects.create(
            application=self.application,
            user=self.member,
            organization_id=self.sso_organization.id,
        )
        self.create_token(self.sso_organization, application=self.application).update(
            scoping_organization_id=self.sso_organization.id
        )

        with require_authorization_after(0):
            assert self.get_statuses() == {self.sso_organization.slug: TokenSsoStatus.AUTHORIZED}

    def test_lists_nothing_without_tokens(self) -> None:
        ApiAuthorization.objects.create(application=self.application, user=self.member)

        with require_authorization_after(0):
            assert self.get_statuses() == {}
