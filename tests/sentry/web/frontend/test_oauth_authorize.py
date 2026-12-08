from functools import cached_property
from urllib.parse import parse_qs, urlencode, urlparse

from django.http import HttpRequest, HttpResponse
from django.urls import reverse

from sentry.api.helpers.oauth_consent import persist_authorization
from sentry.models.apiapplication import ApiApplication
from sentry.models.apigrant import ApiGrant
from sentry.testutils.cases import TestCase
from sentry.testutils.silo import control_silo_test
from sentry.web.frontend.oauth_authorize import idp_hint_resolvers

IDP_HINT = "example-idp"
IDP_LOGIN_PATH = "/example-idp/login/"


@control_silo_test
class OAuthAuthorizePageTest(TestCase):
    @cached_property
    def path(self) -> str:
        return reverse("sentry-oauth-authorize")

    def setUp(self) -> None:
        super().setUp()
        self.application = ApiApplication.objects.create(
            owner=self.user, redirect_uris="https://example.com"
        )

    def test_stays_on_primary_domain_with_active_organization(self) -> None:
        organization = self.create_organization(owner=self.user)
        self.login_as(self.user)
        session = self.client.session
        session["activeorg"] = organization.slug
        session.save()
        path = f"{self.path}?client_id=example-client&state=example-state"

        with self.feature({"system:multi-region": True}):
            response = self.client.get(path, HTTP_HOST="testserver", follow=True)

        assert response.status_code == 200
        assert response.redirect_chain == []
        self.assertTemplateUsed(response, "sentry/base-react.html")

    def test_customer_domain_redirects_to_primary_domain(self) -> None:
        organization = self.create_organization(owner=self.user)
        self.login_as(self.user)
        session = self.client.session
        session["activeorg"] = organization.slug
        session.save()
        path = f"{self.path}?client_id=example-client&state=example-state"

        with self.feature({"system:multi-region": True}):
            response = self.client.get(
                path, HTTP_HOST=f"{organization.slug}.testserver", follow=True
            )

        assert response.status_code == 200
        assert response.redirect_chain == [(f"http://testserver{path}", 302)]
        self.assertTemplateUsed(response, "sentry/base-react.html")

    def test_authorization_is_public(self) -> None:
        response = self.client.get(self.path, {"client_id": self.application.client_id})
        assert response.status_code == 200
        self.assertTemplateUsed(response, "sentry/base-react.html")

    def test_authorization_does_not_issue_existing_consent_grant(self) -> None:
        self.login_as(self.user)
        persist_authorization(self.application, self.user.id, [], None)
        response = self.client.get(
            self.path,
            {"client_id": self.application.client_id, "response_type": "code"},
        )
        assert response.status_code == 200
        self.assertTemplateUsed(response, "sentry/base-react.html")
        assert not ApiGrant.objects.filter(application=self.application).exists()

    def test_shell_is_not_cacheable(self) -> None:
        response = self.client.get(self.path)

        assert response.status_code == 200
        assert "no-store" in response["Cache-Control"]

    def test_consent_requires_api(self) -> None:
        self.login_as(self.user)
        response = self.client.post(self.path, {"op": "approve"})

        assert response.status_code == 405


@control_silo_test
class OAuthAuthorizeIdpHintTest(TestCase):
    @cached_property
    def path(self) -> str:
        return reverse("sentry-oauth-authorize")

    def setUp(self) -> None:
        super().setUp()
        self.application = ApiApplication.objects.create(
            owner=self.user, redirect_uris="https://example.com/callback"
        )
        self.resolver_path: str | None = IDP_LOGIN_PATH
        idp_hint_resolvers.register(IDP_HINT, self.resolve)
        self.addCleanup(idp_hint_resolvers.unregister, IDP_HINT)

    def resolve(self, request: HttpRequest) -> str | None:
        return self.resolver_path

    def authorize_params(self, **overrides: str) -> list[tuple[str, str]]:
        params = {
            "client_id": self.application.client_id,
            "response_type": "code",
            "redirect_uri": "https://example.com/callback",
            "scope": "org:read project:read",
            "state": "client-state",
            "force_prompt": "1",
            "idp_hint": IDP_HINT,
            **overrides,
        }
        return list(params.items())

    def get(self, params: list[tuple[str, str]]) -> HttpResponse:
        return self.client.get(f"{self.path}?{urlencode(params)}")

    def assert_renders_consent_page(self, response: HttpResponse) -> None:
        assert response.status_code == 200
        self.assertTemplateUsed(response, "sentry/base-react.html")
        assert "_next" not in self.client.session

    def test_redirects_to_identity_provider_login(self) -> None:
        response = self.get(self.authorize_params())

        assert response.status_code == 302
        location = urlparse(response["Location"])
        assert location.path == IDP_LOGIN_PATH
        (next_url,) = parse_qs(location.query)["next"]
        expected_params = [(k, v) for k, v in self.authorize_params() if k != "idp_hint"]
        assert next_url == f"{self.path}?{urlencode(expected_params)}"
        assert self.client.session["_next"] == next_url

    def test_replaces_existing_login_state(self) -> None:
        session = self.client.session
        session["_next"] = "/elsewhere/"
        session["_after_2fa"] = "/elsewhere/"
        session.save()

        response = self.get(self.authorize_params())

        assert response.status_code == 302
        session = self.client.session
        assert session["_next"].startswith(f"{self.path}?")
        assert "_after_2fa" not in session

    def test_authenticated_user_renders_consent_page(self) -> None:
        self.login_as(self.user)

        response = self.get(self.authorize_params())

        assert response.status_code == 200
        self.assertTemplateUsed(response, "sentry/base-react.html")

    def test_without_hint_renders_consent_page(self) -> None:
        params = [(k, v) for k, v in self.authorize_params() if k != "idp_hint"]

        self.assert_renders_consent_page(self.get(params))

    def test_unregistered_hint_renders_consent_page(self) -> None:
        response = self.get(self.authorize_params(idp_hint="other-idp"))

        self.assert_renders_consent_page(response)

    def test_inactive_resolver_renders_consent_page(self) -> None:
        self.resolver_path = None

        self.assert_renders_consent_page(self.get(self.authorize_params()))

    def test_failing_resolver_renders_consent_page(self) -> None:
        def fail(request: HttpRequest) -> str | None:
            raise RuntimeError("resolver failed")

        idp_hint_resolvers.register(IDP_HINT, fail)

        self.assert_renders_consent_page(self.get(self.authorize_params()))

    def test_repeated_hint_renders_consent_page(self) -> None:
        params = [*self.authorize_params(), ("idp_hint", IDP_HINT)]

        self.assert_renders_consent_page(self.get(params))

    def test_unknown_client_renders_consent_page(self) -> None:
        response = self.get(self.authorize_params(client_id="unknown-client"))

        self.assert_renders_consent_page(response)

    def test_unregistered_redirect_uri_renders_consent_page(self) -> None:
        response = self.get(self.authorize_params(redirect_uri="https://attacker.example/cb"))

        self.assert_renders_consent_page(response)

    def test_invalid_scope_renders_consent_page(self) -> None:
        response = self.get(self.authorize_params(scope="not-a-scope"))

        self.assert_renders_consent_page(response)

    def test_invalid_response_type_renders_consent_page(self) -> None:
        response = self.get(self.authorize_params(response_type="id_token"))

        self.assert_renders_consent_page(response)
