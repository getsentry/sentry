from __future__ import annotations

import re
from collections.abc import Iterator
from datetime import timedelta
from typing import Any
from unittest import mock
from urllib.parse import parse_qs, quote, urlparse

import pytest
import responses
import sentry_sdk
from django.conf import settings
from django.contrib.auth.models import AnonymousUser
from django.core.handlers.wsgi import WSGIHandler
from django.core.signals import request_started
from django.db import close_old_connections
from django.test import RequestFactory, override_settings
from django.urls import NoReverseMatch, reverse
from django.utils import timezone
from sentry_sdk.envelope import Envelope
from sentry_sdk.integrations.django import DjangoIntegration
from sentry_sdk.integrations.logging import LoggingIntegration
from sentry_sdk.transport import Transport

from sentry.constants import ObjectStatus
from sentry.integrations.github import client
from sentry.integrations.github.install_session import (
    OUTCOME_UNKNOWN,
    InstallSession,
    InstallSessionStatus,
    InstallSessionStep,
    create_install_session,
    get_install_session,
    transition,
)
from sentry.integrations.github.install_session_views import (
    FEATURE_FLAG,
    MAX_BROWSER_NONCES,
    _link_installation,
    handle_install_session_callback,
)
from sentry.integrations.models.integration import Integration
from sentry.integrations.models.organization_integration import OrganizationIntegration
from sentry.integrations.pipeline import IntegrationPipeline
from sentry.middleware.integrations.integration_control import IntegrationControlMiddleware
from sentry.middleware.integrations.parsers.github import GithubRequestParser
from sentry.models.auditlogentry import AuditLogEntry
from sentry.models.organization import Organization
from sentry.models.organizationmember import OrganizationMember
from sentry.silo.base import SiloMode
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.datetime import freeze_time
from sentry.testutils.outbox import outbox_runner
from sentry.testutils.silo import assume_test_silo_mode, control_silo_test
from sentry.users.models.authenticator import Authenticator
from sentry.utils.sdk import _get_sdk_options

GITHUB_API = "https://api.github.com"
INSTALLATION_ID = "123456"
VIEWS = "sentry.integrations.github.install_session_views"


class InstallSessionBrowserTestCase(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.enterContext(self.feature(FEATURE_FLAG))
        self.owner = self.create_user(email="owner@example.com", name="Olive Owner")
        self.creator = self.create_user(email="creator@example.com", name="Carl Creator")
        self.org = self.create_organization(name="Acme Rockets", slug="acme", owner=self.owner)
        self.create_member(organization=self.org, user=self.creator, role="manager")
        self.login_as(self.owner)
        self.install_session = self.start()

        post_install = mock.patch(
            "sentry.integrations.github.integration.GitHubIntegrationProvider.post_install"
        )
        self.post_install = post_install.start()
        self.addCleanup(post_install.stop)

    @pytest.fixture(autouse=True)
    def stub_github(self) -> Iterator[None]:
        with (
            mock.patch.object(client, "get_jwt", return_value="jwt_token_1"),
            responses.mock,
        ):
            yield

    def start(self, **kwargs: Any) -> InstallSession:
        return create_install_session(
            **{
                "organization_id": self.org.id,
                "creator_id": self.creator.id,
                "created_by_agent": False,
                "github_org": "acme-gh",
                **kwargs,
            }
        )

    def reload(self) -> InstallSession:
        session = get_install_session(self.install_session.id)
        assert session is not None
        return session

    def url(self, action: str | None = None, session_id: str | None = None) -> str:
        name = "sentry-github-install-session" + (f"-{action}" if action else "")
        return reverse(name, kwargs={"session_id": session_id or self.install_session.id})

    def page(self, **kwargs: Any) -> Any:
        return self.client.get(self.url(), **kwargs)

    def decide(self, decision: str = "approve", **kwargs: Any) -> Any:
        return self.client.post(self.url("confirm"), {"decision": decision}, **kwargs)

    def callback(self, **params: str) -> Any:
        return self.client.get(
            reverse("sentry-extension-setup", kwargs={"provider_id": "github"}), params
        )

    def state_of(self, response: Any) -> str:
        assert response.status_code == 302, response.content
        location = urlparse(response["Location"])
        assert location.netloc == "github.com"
        return parse_qs(location.query)["state"][0]

    def approve(self) -> str:
        return self.state_of(self.decide())

    def reach_install(self) -> str:
        """Approve and sign in to GitHub, where the app isn't installed on the account yet."""
        self.stub_oauth(installations=[])
        return self.state_of(self.callback(state=self.approve(), code="oauth-code"))

    def sign_in(self) -> None:
        """Approve and sign in to GitHub, which ends on the page unless an install is needed."""
        self.assert_to_page(self.callback(state=self.approve(), code="oauth-code"))

    def use_another_browser(self, user: Any) -> None:
        self.client = self.client_class()
        self.session.flush()
        self.login_as(user)

    def assert_to_page(self, response: Any) -> None:
        assert response.status_code == 302, response.content
        assert response["Location"] == self.url()

    def assert_hardened(self, response: Any) -> None:
        assert response["X-Frame-Options"] == "DENY"
        assert response["Cache-Control"] == "no-store"
        assert response["Referrer-Policy"] == "same-origin"
        assert response["Content-Security-Policy"] == "frame-ancestors 'none'"

    def assert_ended(self, status: InstallSessionStatus) -> InstallSession:
        session = self.reload()
        assert session.status is status
        assert session.step is InstallSessionStep.DONE
        # GitHub account names may only reach the caller through a completed session.
        assert "acme-gh" not in (session.detail or "")
        assert "octocat" not in (session.detail or "")
        return session

    def assert_nothing_linked(self) -> None:
        assert not OrganizationIntegration.objects.filter(organization_id=self.org.id).exists()

    def change_membership(self, user: Any = None, **changes: Any) -> None:
        with assume_test_silo_mode(SiloMode.CELL), outbox_runner():
            member = OrganizationMember.objects.get(
                organization_id=self.org.id, user_id=(user or self.owner).id
            )
            member.update(**changes)

    def remove_creator(self) -> None:
        with assume_test_silo_mode(SiloMode.CELL), outbox_runner():
            OrganizationMember.objects.get(
                organization_id=self.org.id, user_id=self.creator.id
            ).delete()

    def stub_oauth(
        self,
        *,
        installations: list[tuple[str, str, str]],
        login: str = "octocat",
        memberships: dict[str, tuple[str, str]] | None = None,
        suspended_at: str | None = None,
    ) -> None:
        """Memberships are the role and state in each organization, by default those of an owner."""
        if memberships is None:
            memberships = {
                account: ("admin", "active")
                for _, account, account_type in installations
                if account_type == "Organization"
            }
        responses.add(
            responses.POST,
            "https://github.com/login/oauth/access_token",
            body="access_token=user-token",
        )
        responses.add(responses.GET, f"{GITHUB_API}/user", json={"id": 583231, "login": login})
        responses.add(
            responses.GET,
            f"{GITHUB_API}/user/memberships/orgs",
            json=[
                {"state": state, "role": role, "organization": {"id": 60591805, "login": account}}
                for account, (role, state) in memberships.items()
            ],
        )
        responses.add(
            responses.GET,
            f"{GITHUB_API}/user/installations",
            json={
                "installations": [
                    {
                        "id": int(installation_id),
                        "target_type": account_type,
                        "suspended_at": suspended_at,
                        "account": {"login": account, "avatar_url": "https://example.com/a.png"},
                    }
                    for installation_id, account, account_type in installations
                ]
            },
        )

    def stub_installation(
        self,
        installation_id: str = INSTALLATION_ID,
        *,
        account: str = "acme-gh",
        account_type: str = "Organization",
        role: str = "admin",
        returned_id: str | None = None,
    ) -> None:
        responses.add(
            responses.GET,
            f"{GITHUB_API}/app/installations/{installation_id}",
            json={
                "id": int(returned_id or installation_id),
                "app_id": "app_1",
                "account": {
                    "id": 60591805,
                    "login": account,
                    "avatar_url": "https://example.com/a.png",
                    "html_url": f"https://github.com/{account}",
                    "type": account_type,
                },
            },
        )
        responses.add(
            responses.POST,
            f"{GITHUB_API}/app/installations/{installation_id}/access_tokens",
            json={"token": "members-token", "expires_at": "3000-01-01T00:00:00Z"},
        )
        responses.add(
            responses.GET,
            f"{GITHUB_API}/orgs/{account}/memberships/octocat",
            json={"role": role, "state": "active"},
        )


@control_silo_test
class ConfirmPageTest(InstallSessionBrowserTestCase):
    def test_shows_request_and_changes_nothing(self) -> None:
        self.install_session = self.start(github_org="<b>acme-gh</b>")

        response = self.page()

        assert response.status_code == 200
        self.assert_hardened(response)
        content = response.content.decode()
        assert (
            "Connect the GitHub account &lt;b&gt;acme-gh&lt;/b&gt; "
            "to the Sentry organization Acme Rockets?"
        ) in content
        assert "Acme Rockets (acme)" in content
        for text in ("acme", "Carl Creator", "creator@example.com", self.install_session.user_code):
            assert text in content
        assert "&lt;b&gt;acme-gh&lt;/b&gt;" in content
        assert "<b>acme-gh</b>" not in content
        assert self.reload() == self.install_session

    def connect_elsewhere(self, organization: Organization, account: str = "ACME-GH") -> None:
        self.create_provider_integration(
            provider="github", external_id="654321", name=account
        ).add_organization(organization)

    def test_notice_names_approvers_own_connected_organizations(self) -> None:
        own = self.create_organization(name="Acme Inc", slug="acme-inc", owner=self.owner)
        self.connect_elsewhere(own)

        content = self.page().content.decode()

        assert "is already connected to your Sentry organization" in content
        assert "Acme Inc (acme-inc)" in content
        assert "a different organization, Acme Rockets (acme)" in content

    def test_notice_hides_organizations_of_others(self) -> None:
        self.connect_elsewhere(self.create_organization(name="Rival Inc", slug="rival"))

        content = self.page().content.decode()

        assert "already connected" not in content
        assert "Rival" not in content

    def test_notice_ignores_other_accounts(self) -> None:
        own = self.create_organization(name="Acme Inc", slug="acme-inc", owner=self.owner)
        self.connect_elsewhere(own, account="other-gh")
        assert b"already connected" not in self.page().content

    @override_settings(CSP_REPORT_ONLY=False)
    def test_enforced_csp_keeps_the_rest_of_the_policy(self) -> None:
        policy = self.page()["Content-Security-Policy"]
        assert "frame-ancestors 'none'" in policy
        assert "script-src" in policy

    def test_names_are_escaped(self) -> None:
        self.creator.update(name="<script>alert(1)</script>")
        assert b"<script>alert(1)" not in self.page().content

    def test_unknown_and_malformed_ids(self) -> None:
        for session_id in ("x" * 43, "nope", "%2e%2e"):
            response = self.client.get(self.url(session_id=session_id))
            assert response.status_code == 404
            self.assert_hardened(response)

    def test_signed_out_returns_here_after_login(self) -> None:
        self.client.logout()
        for response in (self.page(), self.decide()):
            assert response.status_code == 302
            assert response["Location"] == reverse("sentry-login")
            self.assert_hardened(response)
            assert self.client.session["_next"] == self.url()

    def assert_generic_refusal(self) -> None:
        for response in (self.page(), self.decide()):
            assert response.status_code == 403
            self.assert_hardened(response)
            for secret in (b"Acme Rockets", b"Carl Creator", b"creator@example.com"):
                assert secret not in response.content
        assert self.reload().step is InstallSessionStep.CONFIRM

    def test_non_member(self) -> None:
        self.login_as(self.create_user())
        self.assert_generic_refusal()

    def test_superuser_who_is_not_a_member(self) -> None:
        self.login_as(self.create_user(is_superuser=True), superuser=True)
        self.assert_generic_refusal()

    def test_member_without_scope(self) -> None:
        user = self.create_user()
        self.create_member(organization=self.org, user=user, role="member")
        self.login_as(user)
        self.assert_generic_refusal()

    def test_superuser_member_without_scope(self) -> None:
        user = self.create_user(is_superuser=True)
        self.create_member(organization=self.org, user=user, role="member")
        self.login_as(user, superuser=True)
        self.assert_generic_refusal()

    def test_does_not_switch_active_organization(self) -> None:
        other_org = self.create_organization(slug="other", owner=self.owner)
        self.session["activeorg"] = other_org.slug
        self.save_session()

        self.page()

        assert self.client.session["activeorg"] == other_org.slug

    def test_requires_2fa(self) -> None:
        with assume_test_silo_mode(SiloMode.CELL):
            organization = Organization.objects.get(id=self.org.id)
            organization.flags.require_2fa = True
            organization.save()

        response = self.decide()
        assert response["Location"] == reverse("sentry-account-settings-security")
        assert self.reload().step is InstallSessionStep.CONFIRM

        Authenticator.objects.create(user=self.owner, type=1, config={})
        self.approve()

    def test_requires_sso(self) -> None:
        provider = self.create_auth_provider(organization_id=self.org.id, provider="dummy")
        self.create_auth_identity(auth_provider=provider, user=self.owner, ident="owner")

        for response in (self.page(), self.decide()):
            location = urlparse(response["Location"])
            assert location.path == reverse("sentry-auth-organization", args=[self.org.slug])
            assert parse_qs(location.query)["next"] == [self.url()]
            assert self.client.session["_next"] == self.url()
        assert self.reload().step is InstallSessionStep.CONFIRM

        with assume_test_silo_mode(SiloMode.CELL), outbox_runner():
            member = OrganizationMember.objects.get(
                organization_id=self.org.id, user_id=self.owner.id
            )
            setattr(member.flags, "sso:linked", True)
            member.save()
        self.login_as(self.owner, organization_id=self.org.id)
        self.approve()

    def test_creator_was_removed(self) -> None:
        self.remove_creator()

        before = self.reload()
        response = self.page()
        assert b"The person who started this request" in response.content
        assert b"Continue to GitHub" not in response.content
        assert self.reload() == before

        self.assert_to_page(self.decide())
        self.assert_ended(InstallSessionStatus.FAILED)
        assert b"The person who started this request" in self.page().content

    def test_creator_lost_scope(self) -> None:
        self.change_membership(self.creator, role="member")
        assert b"Continue to GitHub" not in self.page().content
        self.assert_to_page(self.decide())
        self.assert_ended(InstallSessionStatus.FAILED)

    def test_request_of_removed_creator_can_be_canceled(self) -> None:
        self.remove_creator()
        self.decide("deny")
        self.assert_ended(InstallSessionStatus.DENIED)

    def test_linking(self) -> None:
        self.approve()
        transition(self.reload(), to=InstallSessionStep.LINKING)
        content = self.page().content
        assert b"Connecting GitHub" in content
        assert b"Continue to GitHub" not in content
        self.assert_to_page(self.decide())
        self.assert_to_page(self.decide("deny"))
        assert self.reload().step is InstallSessionStep.LINKING

    def test_expired_while_linking(self) -> None:
        self.approve()
        transition(self.reload(), to=InstallSessionStep.LINKING)
        with freeze_time(timezone.now() + timedelta(minutes=31)):
            self.login_as(self.owner)
            content = self.page().content.decode()
        assert "This request expired" in content
        assert OUTCOME_UNKNOWN in content
        assert "connected. Start again" not in content

    def test_flag_off(self) -> None:
        with self.feature({FEATURE_FLAG: False}):
            assert self.page().status_code == 404
            assert self.decide().status_code == 404
        assert self.reload().step is InstallSessionStep.CONFIRM

    def test_expired(self) -> None:
        with freeze_time(timezone.now() + timedelta(minutes=31)):
            self.login_as(self.owner)
            assert b"This request expired" in self.page().content
            self.assert_to_page(self.decide())

    @override_settings(SENTRY_BASE_HOSTNAME="testserver")
    def test_customer_domain_redirects_to_main_domain(self) -> None:
        response = self.page(HTTP_HOST="other.testserver")
        assert response.status_code == 302
        assert response["Location"] == f"http://testserver{self.url()}"


@control_silo_test
class ConfirmTest(InstallSessionBrowserTestCase):
    def test_approve_redirects_to_github(self) -> None:
        response = self.decide()

        self.assert_hardened(response)
        location = urlparse(response["Location"])
        assert location.path == "/login/oauth/authorize"
        params = parse_qs(location.query)
        assert params["redirect_uri"] == ["http://testserver/extensions/github/setup/"]
        session = self.reload()
        assert session.step is InstallSessionStep.OAUTH
        assert session.approver_id == self.owner.id
        [(nonce, _)] = self.client.session["github_install_sessions"].values()
        assert nonce not in (session.browser_nonce_hash or "")

    def test_deny(self) -> None:
        self.assert_to_page(self.decide("deny"))
        self.assert_ended(InstallSessionStatus.DENIED)
        assert b"Request canceled" in self.page().content

        # A final status never changes.
        self.assert_to_page(self.decide())
        self.assert_ended(InstallSessionStatus.DENIED)

    def test_unknown_decision(self) -> None:
        self.assert_to_page(self.decide("maybe"))
        assert self.reload().step is InstallSessionStep.CONFIRM

    def test_api_credentials_are_refused(self) -> None:
        token = self.create_user_auth_token(self.owner, scope_list=["org:integrations"])
        for authorization in (f"Bearer {token.token}", "Bearer nonsense", "Basic eDp5"):
            for url in (self.url(), self.url("confirm")):
                response = self.client.post(
                    url, {"decision": "approve"}, HTTP_AUTHORIZATION=authorization
                )
                assert response.status_code == 403
                self.assert_hardened(response)
            assert self.page(HTTP_AUTHORIZATION=authorization).status_code == 403
        assert self.reload().step is InstallSessionStep.CONFIRM

    def test_impersonation_is_refused(self) -> None:
        with mock.patch(f"{VIEWS}._is_impersonating", return_value=True):
            assert self.decide().status_code == 403
        assert self.reload().step is InstallSessionStep.CONFIRM

    def test_get_is_not_allowed(self) -> None:
        assert self.client.get(self.url("confirm")).status_code == 405

    def test_there_is_no_choose_page(self) -> None:
        self.approve()
        before = self.reload()
        with pytest.raises(NoReverseMatch):
            self.url("choose")
        # Unknown URLs get the frontend's page.
        response = self.client.post(f"{self.url()}choose/", {"installation_id": INSTALLATION_ID})
        assert response.resolver_match.url_name != "sentry-github-install-session"
        assert self.reload() == before

    def test_csrf(self) -> None:
        cookies = self.client.cookies
        self.client = self.client_class(enforce_csrf_checks=True)
        self.client.cookies = cookies

        response = self.client.post(self.url("confirm"), {"decision": "approve"})
        assert response.status_code == 403
        self.assert_hardened(response)
        assert self.reload().step is InstallSessionStep.CONFIRM

        match = re.search(r'name="csrfmiddlewaretoken" value="(\w+)"', self.page().content.decode())
        assert match is not None
        form = {"decision": "approve", "csrfmiddlewaretoken": match[1]}
        response = self.client.post(self.url("confirm"), form, secure=True, HTTP_ORIGIN="null")
        assert response.status_code == 403
        response = self.client.post(
            self.url("confirm"), form, secure=True, HTTP_ORIGIN="https://testserver"
        )
        assert self.state_of(response)

    def test_second_user_after_approval(self) -> None:
        state = self.approve()
        self.use_another_browser(self.creator)

        assert b"already in progress" in self.page().content
        self.assert_to_page(self.decide())
        self.assert_to_page(self.decide("deny"))
        self.assert_to_page(self.callback(state=state, code="oauth-code"))

        session = self.reload()
        assert session.status is InstallSessionStatus.PENDING
        assert session.step is InstallSessionStep.OAUTH
        assert session.approver_id == self.owner.id
        assert len(responses.calls) == 0

    def test_same_user_in_another_browser(self) -> None:
        state = self.approve()
        self.use_another_browser(self.owner)

        self.assert_to_page(self.callback(state=state, code="oauth-code"))
        self.assert_to_page(self.decide())
        self.assert_to_page(self.decide("deny"))

        session = self.reload()
        assert session.status is InstallSessionStatus.PENDING
        assert session.state_hash is not None
        assert len(responses.calls) == 0

    def test_approver_can_go_back_to_github(self) -> None:
        first_state = self.reach_install()
        content = self.page().content
        assert b"Finish on GitHub" in content
        assert b"acme-gh" in content
        assert self.org.name.encode() in content

        second_state = self.approve()

        session = self.reload()
        assert session.step is InstallSessionStep.OAUTH
        assert session.github_login is None
        self.assert_to_page(
            self.callback(
                state=first_state, setup_action="install", installation_id=INSTALLATION_ID
            )
        )
        assert self.reload() == session
        self.assert_nothing_linked()

        # The second attempt can use a different GitHub account.
        responses.replace(responses.GET, f"{GITHUB_API}/user", json={"id": 1, "login": "hubot"})
        self.state_of(self.callback(state=second_state, code="oauth-code"))
        assert self.reload().github_login == "hubot"

    def test_browser_keeps_few_nonces(self) -> None:
        for _ in range(MAX_BROWSER_NONCES + 2):
            self.install_session = self.start()
            self.approve()
        stored = self.client.session["github_install_sessions"]
        assert len(stored) == MAX_BROWSER_NONCES
        assert self.install_session.id in stored


@control_silo_test
class OAuthCallbackTest(InstallSessionBrowserTestCase):
    def test_without_installations_goes_to_install(self) -> None:
        self.stub_oauth(installations=[])
        oauth_state = self.approve()

        response = self.callback(state=oauth_state, code="oauth-code")

        self.assert_hardened(response)
        assert self.state_of(response) != oauth_state
        assert urlparse(response["Location"]).path.endswith("/installations/new")
        session = self.reload()
        assert session.step is InstallSessionStep.INSTALL
        assert session.github_login == "octocat"

    def get_install_url(self, *, github_org: str, **oauth: Any) -> tuple[str, dict[str, list[str]]]:
        self.install_session = self.start(github_org=github_org)
        responses.reset()
        self.stub_oauth(**oauth)
        response = self.callback(state=self.approve(), code="oauth-code")
        assert self.state_of(response)
        location = urlparse(response["Location"])
        params = parse_qs(location.query)
        params.pop("state")
        return location.path.partition("/installations/")[2], params

    def test_preselects_known_accounts_for_install(self) -> None:
        # Being a member is enough: GitHub then asks an owner to approve the app.
        for role in ("admin", "member"):
            assert self.get_install_url(
                github_org="ACME-gh", installations=[], memberships={"acme-gh": (role, "active")}
            ) == ("new/permissions", {"suggested_target_id": ["60591805"]})

        assert self.get_install_url(github_org="OctoCat", installations=[]) == (
            "new/permissions",
            {"suggested_target_id": ["583231"]},
        )
        assert self.get_install_url(github_org="unknown", installations=[]) == ("new", {})

    def test_installations_on_other_accounts_are_ignored(self) -> None:
        path, _ = self.get_install_url(
            github_org="acme-gh",
            installations=[("7", "octocat", "User"), ("8", "other-gh", "Organization")],
        )
        assert path == "new"
        self.assert_nothing_linked()

    def test_installation_on_account_without_login_is_ignored(self) -> None:
        responses.add(
            responses.GET,
            f"{GITHUB_API}/user/installations",
            json={"installations": [{"id": 9, "account": {"slug": "acme-enterprise"}}]},
        )
        path, _ = self.get_install_url(github_org="unknown", installations=[])
        assert path == "new"

    def test_restart_in_another_tab_survives_failed_exchange(self) -> None:
        first_state = self.approve()
        second_states = []

        def restart(request: Any) -> tuple[int, dict[str, str], str]:
            second_states.append(self.approve())
            return (200, {}, "error=bad_verification_code")

        responses.add_callback(
            responses.POST, "https://github.com/login/oauth/access_token", callback=restart
        )
        self.assert_to_page(self.callback(state=first_state, code="oauth-code"))

        session = self.reload()
        assert session.status is InstallSessionStatus.PENDING
        assert session.step is InstallSessionStep.OAUTH
        assert session.id in self.client.session["github_install_sessions"]

        responses.reset()
        self.stub_oauth(installations=[])
        self.state_of(self.callback(state=second_states[0], code="oauth-code"))
        assert self.reload().step is InstallSessionStep.INSTALL

    def test_denied_on_github(self) -> None:
        self.assert_to_page(self.callback(state=self.approve(), error="access_denied"))
        self.assert_ended(InstallSessionStatus.DENIED)

    def test_github_error(self) -> None:
        self.assert_to_page(
            self.callback(state=self.approve(), error="bad", error_description="raw words")
        )
        session = self.assert_ended(InstallSessionStatus.FAILED)
        assert "raw words" not in (session.detail or "")

    def test_exchange_failures(self) -> None:
        for body, status in (("error=bad_verification_code", 200), ("boom", 500)):
            self.install_session = self.start()
            responses.reset()
            responses.add(
                responses.POST,
                "https://github.com/login/oauth/access_token",
                body=body,
                status=status,
            )
            self.assert_to_page(self.callback(state=self.approve(), code="oauth-code"))
            self.assert_ended(InstallSessionStatus.FAILED)

    def test_user_token_is_not_reported(self) -> None:
        self.stub_oauth(installations=[])
        responses.replace(responses.GET, f"{GITHUB_API}/user", status=500)
        with mock.patch("sentry_sdk.capture_exception") as capture_exception:
            self.callback(state=self.approve(), code="oauth-code")
        self.assert_ended(InstallSessionStatus.FAILED)
        assert capture_exception.call_count == 0

    def test_api_credentials_are_refused(self) -> None:
        state = self.approve()
        response = self.client.get(
            reverse("sentry-extension-setup", kwargs={"provider_id": "github"}),
            {"state": state, "code": "oauth-code"},
            HTTP_AUTHORIZATION="Bearer nonsense",
        )
        assert response.status_code == 403
        self.assert_hardened(response)
        assert self.reload().step is InstallSessionStep.OAUTH

    def test_impersonation_is_refused(self) -> None:
        state = self.approve()
        with mock.patch(f"{VIEWS}._is_impersonating", return_value=True):
            self.assert_to_page(self.callback(state=state, code="oauth-code"))
        assert len(responses.calls) == 0
        assert self.reload().status is InstallSessionStatus.PENDING

    def test_expired_state_shows_result(self) -> None:
        state = self.approve()
        with freeze_time(timezone.now() + timedelta(minutes=31)):
            self.assert_to_page(self.callback(state=state, code="oauth-code"))
            assert b"This request expired" in self.page().content
        assert len(responses.calls) == 0

    def test_concurrent_callback_loses(self) -> None:
        state = self.approve()
        with mock.patch(f"{VIEWS}.transition", return_value=None):
            self.assert_to_page(self.callback(state=state, code="oauth-code"))
        assert len(responses.calls) == 0

    def test_replay_links_nothing(self) -> None:
        self.stub_oauth(installations=[])
        state = self.approve()
        self.callback(state=state, code="oauth-code")
        before = self.reload()
        calls = len(responses.calls)

        response = self.callback(state=state, code="oauth-code")

        self.assert_to_page(response)
        self.assert_hardened(response)
        assert self.reload() == before
        assert len(responses.calls) == calls
        self.assert_nothing_linked()


@control_silo_test
class InstallCallbackTest(InstallSessionBrowserTestCase):
    def install(self, state: str, **params: str) -> Any:
        return self.callback(
            **{
                "state": state,
                "setup_action": "install",
                "installation_id": INSTALLATION_ID,
                **params,
            }
        )

    def test_new_install(self) -> None:
        self.install_session = self.start(created_by_agent=True)
        state = self.reach_install()
        self.stub_installation()

        with outbox_runner():
            response = self.install(state)

        self.assert_to_page(response)
        self.assert_hardened(response)
        integration = Integration.objects.get(provider="github", external_id=INSTALLATION_ID)
        assert integration.name == "acme-gh"
        assert OrganizationIntegration.objects.filter(
            organization_id=self.org.id, integration=integration
        ).exists()
        session = self.assert_ended(InstallSessionStatus.COMPLETED)
        assert session.integration_id == integration.id
        self.post_install.assert_called_once()
        assert self.post_install.call_args.kwargs == {"extra": {"app_id": "app_1"}}

        with assume_test_silo_mode(SiloMode.CONTROL):
            entry = AuditLogEntry.objects.get(organization_id=self.org.id, actor_id=self.owner.id)
        assert entry.data["provider"] == "github"
        assert entry.data["name"] == "acme-gh"
        assert entry.data["creator_id"] == self.creator.id
        assert entry.data["created_by_agent"] is True
        assert len(entry.data["install_session_id"]) == 16
        assert entry.data["install_session_id"] not in session.id

        assert (
            b"The GitHub account acme-gh is now connected to the Sentry organization Acme Rockets."
            in self.page().content
        )
        assert self.install_session.id not in self.client.session["github_install_sessions"]

    def test_update_is_treated_as_install(self) -> None:
        state = self.reach_install()
        self.stub_installation()
        self.install(state, setup_action="update")
        self.assert_ended(InstallSessionStatus.COMPLETED)

    def test_account_matches_regardless_of_case(self) -> None:
        self.install_session = self.start(github_org="ACME-gh")
        state = self.reach_install()
        self.stub_installation()
        self.install(state)
        self.assert_ended(InstallSessionStatus.COMPLETED)

    def test_installed_on_another_account(self) -> None:
        state = self.reach_install()
        self.stub_installation(account="other-gh")
        with mock.patch(f"{VIEWS}.install_integration") as install_integration:
            self.install(state)
        install_integration.assert_not_called()
        self.assert_refused()
        detail = self.reload().detail or ""
        assert "different GitHub account" in detail
        assert "other-gh" not in detail

        content = self.page().content.decode()
        assert "You signed in to GitHub as <strong>octocat</strong>" in content
        assert "Acme Rockets (acme)" in content
        assert "other-gh" not in content

        # Only the approver sees who they are on GitHub.
        self.use_another_browser(self.creator)
        content = self.page().content.decode()
        assert "different GitHub account" in content
        assert "octocat" not in content

    def test_owner_approval_requested(self) -> None:
        state = self.reach_install()
        self.assert_to_page(self.callback(state=state, setup_action="request"))
        self.assert_ended(InstallSessionStatus.NEEDS_OWNER_APPROVAL)
        assert b"Waiting for a GitHub owner" in self.page().content
        self.assert_nothing_linked()

    def assert_refused(self) -> None:
        self.assert_ended(InstallSessionStatus.FAILED)
        self.assert_nothing_linked()
        self.post_install.assert_not_called()

    def test_not_an_admin_of_the_github_org(self) -> None:
        state = self.reach_install()
        self.stub_installation(role="member")
        self.install(state)
        self.assert_refused()

    def test_personal_installation_of_someone_else(self) -> None:
        state = self.reach_install()
        self.stub_installation(account="someone-else", account_type="User")
        self.install(state)
        self.assert_refused()

    def test_id_must_be_canonical(self) -> None:
        with mock.patch(f"{VIEWS}.user_controls_installation", return_value=True) as check:
            for installation_id in (
                f"0{INSTALLATION_ID}",
                "١٢٣",
                f"{INSTALLATION_ID}\n",
                f" {INSTALLATION_ID}",
                "-1",
                "0",
                "",
                "9" * 21,
                "1/../2",
            ):
                self.install_session = self.start()
                responses.reset()
                self.install(self.reach_install(), installation_id=installation_id)
                self.assert_refused()
        check.assert_not_called()

    def test_github_answers_for_another_installation(self) -> None:
        state = self.reach_install()
        self.stub_installation(returned_id="999")
        self.install(state)
        self.assert_refused()

    def test_links_installation_used_by_another_organization(self) -> None:
        integration = self.create_provider_integration(
            provider="github", external_id=INSTALLATION_ID, name="acme-gh"
        )
        integration.add_organization(self.create_organization(name="Rival Inc", slug="rival"))
        state = self.reach_install()
        self.stub_installation()
        self.install(state)

        session = self.assert_ended(InstallSessionStatus.COMPLETED)
        assert session.integration_id == integration.id

    def test_pending_deletion(self) -> None:
        self.create_organization_integration(
            organization_id=self.org.id,
            integration=self.create_provider_integration(
                provider="github", external_id=INSTALLATION_ID
            ),
            status=ObjectStatus.PENDING_DELETION,
        )
        state = self.reach_install()
        self.stub_installation()
        self.install(state)
        session = self.assert_ended(InstallSessionStatus.FAILED)
        assert "still being removed" in (session.detail or "")

    def test_another_installation_pending_deletion(self) -> None:
        self.create_organization_integration(
            organization_id=self.org.id,
            integration=self.create_provider_integration(provider="github", external_id="654321"),
            status=ObjectStatus.PENDING_DELETION,
        )
        state = self.reach_install()
        self.stub_installation()
        self.install(state)
        self.assert_ended(InstallSessionStatus.COMPLETED)

    def test_permission_removed_before_callback(self) -> None:
        state = self.reach_install()
        self.change_membership(role="member")
        calls = len(responses.calls)
        self.install(state)
        self.assert_refused()
        assert len(responses.calls) == calls

    def test_permission_removed_while_asking_github(self) -> None:
        state = self.reach_install()
        self.stub_installation()

        def remove_permission(*args: object) -> bool:
            self.change_membership(role="member")
            return True

        with mock.patch(f"{VIEWS}.user_controls_installation", side_effect=remove_permission):
            self.install(state)
        self.assert_refused()

    def test_flag_turned_off(self) -> None:
        state = self.reach_install()
        with self.feature({FEATURE_FLAG: False}):
            self.install(state)
            self.assert_refused()
            assert self.page().status_code == 200

    def test_flag_turned_off_while_asking_github(self) -> None:
        state = self.reach_install()
        self.stub_installation()
        with mock.patch(f"{VIEWS}._is_available", side_effect=[True, False]):
            self.install(state)
        self.assert_refused()

    def test_github_errors(self) -> None:
        for status in (404, 500):
            self.install_session = self.start()
            responses.reset()
            state = self.reach_install()
            responses.add(
                responses.GET,
                f"{GITHUB_API}/app/installations/{INSTALLATION_ID}",
                body="raw error text",
                status=status,
            )
            with mock.patch(f"{VIEWS}.user_controls_installation", return_value=True):
                self.assert_to_page(self.install(state))
            self.assert_refused()
            assert "raw error text" not in (self.reload().detail or "")

    def test_unexpected_error_is_captured_and_ends_session(self) -> None:
        state = self.reach_install()
        self.stub_installation()
        with (
            mock.patch(f"{VIEWS}.install_integration", side_effect=ValueError("secret")),
            mock.patch("sentry_sdk.capture_exception") as capture_exception,
        ):
            self.install(state)
        self.assert_refused()
        assert "secret" not in (self.reload().detail or "")
        capture_exception.assert_called_once()

    def test_error_after_linking(self) -> None:
        state = self.reach_install()
        self.stub_installation()
        self.post_install.side_effect = ValueError("secret")
        self.install(state)
        session = self.assert_ended(InstallSessionStatus.FAILED)
        assert session.integration_id is not None
        assert "GitHub was connected" in (session.detail or "")
        content = self.page().content.decode()
        assert "GitHub setup didn" in content
        assert "GitHub wasn" not in content

    def test_replay_links_nothing(self) -> None:
        state = self.reach_install()
        self.stub_installation(role="member")
        self.install(state)
        self.assert_refused()

        before = self.reload()
        response = self.install(state)

        self.assert_to_page(response)
        self.assert_hardened(response)
        assert self.reload() == before
        self.assert_refused()

    def test_duplicate_callback_while_linking(self) -> None:
        state = self.reach_install()
        self.stub_installation()
        duplicates = []

        def install_twice(*args: Any) -> None:
            before = self.reload()
            duplicates.append(self.install(state))
            assert self.reload() == before
            _link_installation(*args)

        with mock.patch(f"{VIEWS}._link_installation", side_effect=install_twice):
            self.install(state)

        [duplicate] = duplicates
        self.assert_to_page(duplicate)
        self.assert_hardened(duplicate)
        self.assert_ended(InstallSessionStatus.COMPLETED)
        self.post_install.assert_called_once()

    def test_expires_after_linking(self) -> None:
        state = self.reach_install()
        self.stub_installation()
        with freeze_time(self.reload().expires_at - timedelta(seconds=1)) as clock:
            self.post_install.side_effect = lambda *args, **kwargs: clock.shift(2)
            self.install(state)
            session = self.assert_ended(InstallSessionStatus.COMPLETED)
        org_integration = OrganizationIntegration.objects.get(organization_id=self.org.id)
        assert org_integration.integration_id == session.integration_id

    def test_expires_while_asking_github(self) -> None:
        state = self.reach_install()
        self.stub_installation()
        with freeze_time(self.reload().expires_at - timedelta(seconds=1)) as clock:

            def take_too_long(*args: object) -> bool:
                clock.shift(2)
                return True

            with mock.patch(f"{VIEWS}.user_controls_installation", side_effect=take_too_long):
                self.install(state)
            self.assert_refused()

    def test_creator_removed_before_linking(self) -> None:
        state = self.reach_install()
        self.stub_installation()
        self.remove_creator()
        self.install(state)
        self.assert_refused()
        assert "started this request" in (self.reload().detail or "")


@control_silo_test
class ExistingInstallationTest(InstallSessionBrowserTestCase):
    """The app is already installed on the account, so signing in to GitHub is enough."""

    def stub_existing(self, **oauth: Any) -> None:
        self.stub_oauth(
            **{"installations": [(INSTALLATION_ID, "acme-gh", "Organization")], **oauth}
        )
        self.stub_installation()

    def test_links_right_away(self) -> None:
        self.install_session = self.start(github_org="ACME-gh")
        self.stub_existing(
            installations=[
                ("7", "octocat", "User"),
                (INSTALLATION_ID, "acme-gh", "Organization"),
            ]
        )
        self.sign_in()

        session = self.assert_ended(InstallSessionStatus.COMPLETED)
        org_integration = OrganizationIntegration.objects.get(organization_id=self.org.id)
        assert org_integration.integration_id == session.integration_id
        assert org_integration.integration.external_id == INSTALLATION_ID
        self.post_install.assert_called_once()

    def test_personal_account(self) -> None:
        self.install_session = self.start(github_org="OctoCat")
        self.stub_oauth(installations=[("7", "octocat", "User")])
        self.stub_installation("7", account="octocat", account_type="User")
        self.sign_in()
        self.assert_ended(InstallSessionStatus.COMPLETED)
        assert b"The GitHub account octocat is now connected" in self.page().content

    def assert_not_an_owner(self) -> None:
        self.sign_in()
        session = self.assert_ended(InstallSessionStatus.FAILED)
        assert "An owner of the GitHub account has to approve" in (session.detail or "")
        self.assert_nothing_linked()
        assert b"You signed in to GitHub as <strong>octocat</strong>" in self.page().content
        # It's clear from what the user's own token returned.
        assert not [call for call in responses.calls if "/app/" in (call.request.url or "")]

    def test_organization_of_someone_else(self) -> None:
        for membership in (("member", "active"), ("admin", "pending")):
            self.install_session = self.start()
            responses.reset()
            self.stub_existing(memberships={"acme-gh": membership})
            self.assert_not_an_owner()

    def test_outside_collaborator(self) -> None:
        self.stub_existing(memberships={})
        self.assert_not_an_owner()

    def test_personal_account_of_someone_else(self) -> None:
        self.stub_existing(installations=[(INSTALLATION_ID, "acme-gh", "User")])
        self.assert_not_an_owner()

    def test_suspended(self) -> None:
        self.stub_existing(suspended_at="2000-01-01T00:00:00Z")
        self.sign_in()
        session = self.assert_ended(InstallSessionStatus.FAILED)
        assert "suspended" in (session.detail or "")
        self.assert_nothing_linked()

    def test_checks_control_with_the_app(self) -> None:
        self.stub_existing()
        responses.replace(
            responses.GET,
            f"{GITHUB_API}/orgs/acme-gh/memberships/octocat",
            json={"role": "member", "state": "active"},
        )
        self.sign_in()
        self.assert_ended(InstallSessionStatus.FAILED)
        self.assert_nothing_linked()

    def test_installation_moved_to_another_account(self) -> None:
        """The app's own view of the account counts, not what the user's token returned."""
        self.stub_oauth(installations=[(INSTALLATION_ID, "acme-gh", "Organization")])
        self.stub_installation(account="other-gh")
        self.sign_in()
        session = self.assert_ended(InstallSessionStatus.FAILED)
        assert "different GitHub account" in (session.detail or "")
        self.assert_nothing_linked()

    def test_links_existing_installation_used_by_another_organization(self) -> None:
        integration = self.create_provider_integration(
            provider="github", external_id=INSTALLATION_ID, name="acme-gh"
        )
        integration.add_organization(self.create_organization(name="Rival Inc", slug="rival"))
        self.stub_existing()
        self.sign_in()

        session = self.assert_ended(InstallSessionStatus.COMPLETED)
        assert session.integration_id == integration.id
        assert OrganizationIntegration.objects.filter(
            organization_id=self.org.id, integration=integration
        ).exists()

    def test_already_connected(self) -> None:
        integration = self.create_provider_integration(
            provider="github", external_id=INSTALLATION_ID, name="acme-gh"
        )
        org_integration = integration.add_organization(self.org)
        assert org_integration is not None
        org_integration.update(config={"kept": True})
        self.stub_existing()

        self.sign_in()

        session = self.assert_ended(InstallSessionStatus.COMPLETED)
        assert session.integration_id == integration.id
        current = OrganizationIntegration.objects.get(organization_id=self.org.id)
        assert current.id == org_integration.id
        assert current.config == {"kept": True}

    def test_canceled_while_signing_in(self) -> None:
        self.stub_existing()

        def cancel(request: Any) -> tuple[int, dict[str, str], str]:
            self.decide("deny")
            return (200, {}, "access_token=user-token")

        responses.remove(responses.POST, "https://github.com/login/oauth/access_token")
        responses.add_callback(
            responses.POST, "https://github.com/login/oauth/access_token", callback=cancel
        )
        self.sign_in()
        self.assert_ended(InstallSessionStatus.DENIED)
        self.assert_nothing_linked()


@control_silo_test
class RoutingTest(InstallSessionBrowserTestCase):
    @override_settings(SILO_MODE=SiloMode.CONTROL)
    def test_runs_in_control_silo_through_integration_middleware(self) -> None:
        with mock.patch.object(
            GithubRequestParser,
            "get_response_from_control_silo",
            autospec=True,
            side_effect=GithubRequestParser.get_response_from_control_silo,
        ) as from_control:
            assert self.page().status_code == 200
            assert from_control.call_count == 1
            self.state_of(self.decide())
            assert from_control.call_count == 2

    @override_settings(SILO_MODE=SiloMode.CONTROL)
    def test_middleware_passes_requests_on(self) -> None:
        handler = mock.Mock(return_value=mock.Mock(status_code=200))
        middleware = IntegrationControlMiddleware(handler)
        factory = RequestFactory()
        for request in (
            factory.get(self.url()),
            factory.post(self.url("confirm"), {"decision": "approve"}),
        ):
            handler.reset_mock()
            middleware(request)
            handler.assert_called_once_with(request)


@control_silo_test
class PipelineAdvancerInstallSessionTest(InstallSessionBrowserTestCase):
    def start_ui_pipeline(self) -> Any:
        response = self.client.post(
            reverse(
                "sentry-api-0-organization-pipeline",
                args=[self.org.slug, IntegrationPipeline.pipeline_name],
            ),
            data={"action": "initialize", "provider": "github"},
            content_type="application/json",
        )
        assert response.status_code == 200, response.content
        return parse_qs(urlparse(response.json()["data"]["oauthUrl"]).query)["state"][0]

    def test_ui_pipeline_callback_is_unchanged(self) -> None:
        state = self.start_ui_pipeline()
        response = self.callback(state=state, code="ui-code")
        assert response.status_code == 200
        assert b"window.opener" in response.content
        assert b"ui-code" in response.content

    def test_session_callback_does_not_reach_ui_pipeline(self) -> None:
        self.start_ui_pipeline()
        state = self.approve()
        self.change_membership(role="member")
        self.assert_to_page(self.callback(state=state, code="oauth-code"))
        self.assert_ended(InstallSessionStatus.FAILED)

    def test_replays_with_ui_pipeline_link_nothing(self) -> None:
        self.start_ui_pipeline()
        self.stub_oauth(installations=[])
        oauth_state = self.approve()
        install_state = self.state_of(self.callback(state=oauth_state, code="oauth-code"))
        self.stub_installation(role="member")
        install = {
            "state": install_state,
            "setup_action": "install",
            "installation_id": INSTALLATION_ID,
        }
        self.callback(**install)
        before = self.reload()
        calls = len(responses.calls)

        self.assert_to_page(self.callback(state=oauth_state, code="oauth-code"))
        self.assert_to_page(self.callback(**install))

        assert self.reload() == before
        assert len(responses.calls) == calls
        self.assert_nothing_linked()

    def test_missing_state_is_counted_only_with_an_active_request(self) -> None:
        name = "integrations.github.install_session.callback_without_state"
        with mock.patch(f"{VIEWS}.metrics.incr") as incr:
            self.callback(setup_action="install", installation_id="1")
            assert name not in [call.args[0] for call in incr.call_args_list]
            self.approve()
            response = self.callback(setup_action="install", installation_id="1")
            assert name in [call.args[0] for call in incr.call_args_list]
        assert "/extensions/github/link/" in response["Location"]

    def test_unknown_state_is_left_alone(self) -> None:
        request = self.make_request(user=self.owner, GET={"state": "x" * 43})
        assert handle_install_session_callback(request) is None

    def test_session_store_errors_are_left_to_the_ui_pipeline(self) -> None:
        request = self.make_request(user=self.owner, GET={"state": "x" * 43, "code": "c" * 20})
        with (
            mock.patch(
                "sentry.integrations.github.install_session_views.match_state",
                side_effect=ConnectionError,
            ),
            mock.patch("sentry.integrations.github.install_session_views.metrics.incr") as incr,
        ):
            assert handle_install_session_callback(request) is None
        incr.assert_called_once_with(
            "integrations.github.install_session.match_state_failed", sample_rate=1.0
        )


class RecordingTransport(Transport):
    items: list[tuple[str, str]] = []

    def capture_envelope(self, envelope: Envelope) -> None:
        self.items.extend((str(item.type), item.get_bytes().decode()) for item in envelope.items)


@control_silo_test
class TelemetryTest(InstallSessionBrowserTestCase):
    """What the SDK sends to Sentry, with the options that Sentry runs with."""

    CODE = "oauth/code+with=signs"

    def start_sdk(self) -> None:
        RecordingTransport.items = []
        sdk_options, _ = _get_sdk_options()
        sdk_options["traces_sampler"] = lambda context: 1.0
        sentry_sdk.init(
            dsn="https://key@example.invalid/1",
            transport=RecordingTransport,
            integrations=[DjangoIntegration(), LoggingIntegration(event_level=None)],
            **sdk_options,
        )
        self.addCleanup(sentry_sdk.get_global_scope().set_client, None)

        # A new request closes the database connection, along with the test's transaction.
        request_started.disconnect(close_old_connections)
        self.addCleanup(request_started.connect, close_old_connections)

    def send(self, method: str, path: str, data: dict[str, str]) -> int:
        """
        Sends a request from the browser the way a server does. The SDK doesn't see requests made
        with the test client, so it wouldn't record their URL.
        """
        factory = RequestFactory()
        factory.cookies = self.client.cookies
        factory.cookies[settings.CSRF_COOKIE_NAME] = "c" * 32
        environ = getattr(factory, method)(path, {"csrfmiddlewaretoken": "c" * 32, **data}).environ
        start_response = mock.Mock()
        WSGIHandler()(environ, start_response)
        status: str = start_response.call_args.args[0]
        return int(status.split()[0])

    def send_callback(self, **params: str) -> int:
        return self.send("get", "/extensions/github/setup/", {"code": self.CODE, **params})

    def get_sent(self, *expected_types: str) -> str:
        sentry_sdk.flush()
        assert set(expected_types) <= {item_type for item_type, _ in RecordingTransport.items}
        return "\n".join(body for _, body in RecordingTransport.items)

    def assert_not_sent(self, sent: str, *secrets: str) -> None:
        for secret in secrets:
            assert secret not in sent
            assert quote(secret, safe="") not in sent

    def get_browser_secrets(self) -> tuple[str, str]:
        [(nonce, _)] = self.client.session["github_install_sessions"].values()
        return nonce, self.client.cookies[settings.SESSION_COOKIE_NAME].value

    def test_callback_error(self) -> None:
        state = self.approve()
        self.start_sdk()
        with (
            self.options({"ourlogs.sentry-emit-rollout": 1.0}),
            mock.patch(f"{VIEWS}.transition", side_effect=ConnectionError("redis")),
        ):
            assert self.send_callback(state=state) == 500
        sent = self.get_sent("event", "span", "log")
        # The URL was recorded with the event and with the span of the request.
        assert sent.count("code=%5BFiltered%5D") >= 3
        assert "ConnectionError" in sent
        self.assert_not_sent(sent, state, self.CODE, *self.get_browser_secrets())

    def test_session_store_error_leaves_callback_to_the_ui_pipeline(self) -> None:
        state = self.approve()
        self.start_sdk()
        with mock.patch(
            "sentry.integrations.github.install_session.get_install_session",
            side_effect=ConnectionError("redis"),
        ):
            assert self.send_callback(state=state) == 302
        self.assert_not_sent(self.get_sent("span"), state, self.CODE)

    def test_error_with_used_state(self) -> None:
        state = self.approve()
        transition(self.reload(), to=InstallSessionStep.OAUTH)
        self.start_sdk()
        with mock.patch(f"{VIEWS}._page_path", side_effect=ValueError("x")):
            assert self.send_callback(state=state) == 500
        self.assert_not_sent(self.get_sent("event", "span"), state, self.CODE)

    def test_error_reported_during_the_exchange(self) -> None:
        """Reports include the local variables of every caller, such as the one with the code."""
        state = self.approve()
        self.start_sdk()

        def report(*args: object, **kwargs: object) -> None:
            try:
                raise ValueError("reported")
            except ValueError:
                sentry_sdk.capture_exception()
            raise ConnectionError

        with mock.patch("sentry.integrations.github.integration.safe_urlopen", side_effect=report):
            assert self.send_callback(state=state) == 302
        sent = self.get_sent("event", "span")
        assert "look_up_github_account" in sent
        self.assert_not_sent(sent, state, self.CODE)

    def test_linking_error(self) -> None:
        state = self.reach_install()
        self.stub_installation()
        self.start_sdk()
        with mock.patch(f"{VIEWS}.install_integration", side_effect=ValueError("x")):
            assert self.send_callback(state=state, installation_id=INSTALLATION_ID) == 302
        self.assert_ended(InstallSessionStatus.FAILED)
        sent = self.get_sent("event", "span")
        assert "_link_installation" in sent
        self.assert_not_sent(sent, state, self.CODE, *self.get_browser_secrets())

    def test_approval_error(self) -> None:
        nonce, state = "N" * 43, "S" * 43
        self.start_sdk()
        with (
            mock.patch("secrets.token_urlsafe", side_effect=[nonce, state]),
            mock.patch(
                "sentry.integrations.github.install_session._advance",
                side_effect=ConnectionError("redis"),
            ) as advance,
        ):
            assert self.send("post", self.url("confirm"), {"decision": "approve"}) == 500
        advance.assert_called_once()
        sent = self.get_sent("event", "span")
        assert "_redirect_to_github_oauth" in sent
        self.assert_not_sent(sent, nonce, state)

    def test_callback_removes_query_from_request(self) -> None:
        state = self.approve()
        request = RequestFactory().get(
            "/extensions/github/setup/",
            {"state": state, "code": self.CODE},
            REQUEST_URI=f"/extensions/github/setup/?state={state}",
        )
        request.user = AnonymousUser()
        request.session = self.client.session
        assert handle_install_session_callback(request) is not None
        self.assert_not_sent(f"{request!r} {request.GET!r} {request.META!r}", state, self.CODE)
