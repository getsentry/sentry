from datetime import timedelta
from typing import Any
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

from django.urls import reverse
from django.utils import timezone

from sentry.constants import ObjectStatus
from sentry.integrations.github.install_session import (
    InstallSessionStatus,
    InstallSessionStep,
    finish,
    transition,
)
from sentry.integrations.github.install_session_views import (
    CREATOR_LOST_PERMISSION,
    FEATURE_FLAG,
    GENERIC_FAILURE,
    NOT_AN_OWNER,
)
from sentry.models.organization import Organization, OrganizationStatus
from sentry.models.organizationmember import OrganizationMember
from sentry.silo.base import SiloMode
from sentry.testutils.helpers.datetime import freeze_time
from sentry.testutils.helpers.impersonation import simulate_impersonation
from sentry.testutils.outbox import outbox_runner
from sentry.testutils.silo import assume_test_silo_mode, control_silo_test
from sentry.users.models.authenticator import Authenticator
from sentry.utils.http import absolute_uri
from tests.sentry.integrations.github.test_install_session_views import (
    InstallSessionBrowserTestCase,
)

ORGANIZATION = {"name": "Acme Rockets", "slug": "acme"}


class PageTestCase(InstallSessionBrowserTestCase):
    def page(self, session_id: str | None = None, **kwargs: Any) -> Any:
        url = reverse(
            "sentry-api-0-github-install-session-page",
            kwargs={"session_id": session_id or self.install_session.id},
        )
        return self.client.get(url, **kwargs)

    def page_data(self) -> dict[str, Any]:
        response = self.page()
        assert response.status_code == 200, response.content
        assert "no-store" in response["Cache-Control"]
        return response.data


@control_silo_test
class PageAccessTest(PageTestCase):
    def assert_refused(self, status: int, **kwargs: Any) -> None:
        response = self.page(**kwargs)
        assert response.status_code == status
        assert list(response.data) == ["detail"]
        for secret in (b"Acme Rockets", b"acme", b"Carl Creator", b"creator@example.com"):
            assert secret not in response.content

    def test_signed_out_goes_to_login_and_returns(self) -> None:
        self.client.logout()
        # Doesn't tell whether the session exists.
        for session_id in (self.install_session.id, "x" * 43):
            assert self.page(session_id).data == {
                "stage": "redirect",
                "redirectUrl": absolute_uri(reverse("sentry-login")),
            }
            assert self.client.session["_next"] == self.url(session_id=session_id)

    def test_unknown_session(self) -> None:
        for session_id in ("x" * 43, "nope"):
            self.assert_refused(404, session_id=session_id)

    def test_non_member(self) -> None:
        self.login_as(self.create_user())
        self.assert_refused(403)

    def test_superuser_who_is_not_a_member(self) -> None:
        self.login_as(self.create_user(is_superuser=True), superuser=True)
        self.assert_refused(403)

    def test_member_without_scope(self) -> None:
        user = self.create_user()
        self.create_member(organization=self.org, user=user, role="member")
        self.login_as(user)
        self.assert_refused(403)

    def test_member_without_scope_is_refused_before_anything_else(self) -> None:
        # Signing in with SSO, or setting up 2FA, happens on pages that name the organization.
        self.change_membership(self.creator, role="owner")
        self.require_sso(self.org, self.creator)
        assert self.page_data()["stage"] == "redirect"

        self.change_membership(self.owner, role="member")
        self.assert_refused(403)

        self.set_member_flag("member-limit:restricted")
        self.assert_refused(403)

    def test_demo_user_is_refused(self) -> None:
        with self.options({"demo-mode.enabled": True, "demo-mode.users": [self.owner.id]}):
            self.assert_refused(403)

    def test_api_credentials_are_refused(self) -> None:
        token = self.create_user_auth_token(self.owner, scope_list=["org:integrations"])
        self.assert_refused(403, HTTP_AUTHORIZATION=f"Bearer {token.token}")
        self.client.logout()
        self.assert_refused(403, HTTP_AUTHORIZATION=f"Bearer {token.token}")

    def test_viewer_context_credentials_are_refused(self) -> None:
        with patch(
            "sentry.integrations.github.install_session_views.auth.is_user_from_viewer_context",
            return_value=True,
        ):
            self.assert_refused(403)

    def test_impersonation_is_refused(self) -> None:
        with simulate_impersonation(self.create_user(is_superuser=True)):
            self.assert_refused(403)

    def test_flag_off(self) -> None:
        with self.feature({FEATURE_FLAG: False}):
            self.assert_refused(404)

    def set_member_flag(self, name: str) -> None:
        with assume_test_silo_mode(SiloMode.CELL), outbox_runner():
            member = OrganizationMember.objects.get(
                organization_id=self.org.id, user_id=self.owner.id
            )
            setattr(member.flags, name, True)
            member.save()

    def test_disabled_member(self) -> None:
        self.set_member_flag("member-limit:restricted")
        assert self.page_data() == {
            "stage": "redirect",
            "redirectUrl": absolute_uri(
                reverse("sentry-organization-disabled-member", args=[self.org.slug])
            ),
        }

    def test_requires_sso(self) -> None:
        provider = self.create_auth_provider(organization_id=self.org.id, provider="dummy")
        self.create_auth_identity(auth_provider=provider, user=self.owner, ident="owner")

        page = self.page_data()

        assert page["stage"] == "redirect"
        location = urlparse(page["redirectUrl"])
        assert location.path == reverse("sentry-auth-organization", args=[self.org.slug])
        assert parse_qs(location.query)["next"] == [self.url()]

        self.set_member_flag("sso:linked")
        self.login_as(self.owner, organization_id=self.org.id)
        assert self.page_data()["stage"] == "confirm"

    def test_requires_2fa(self) -> None:
        with assume_test_silo_mode(SiloMode.CELL):
            organization = Organization.objects.get(id=self.org.id)
            organization.flags.require_2fa = True
            organization.save()

        assert self.page_data() == {
            "stage": "redirect",
            "redirectUrl": absolute_uri(reverse("sentry-account-settings-security")),
        }

        Authenticator.objects.create(user=self.owner, type=1, config={})
        assert self.page_data()["stage"] == "confirm"


@control_silo_test
class PageStageTest(PageTestCase):
    def test_confirm(self) -> None:
        assert self.page_data() == {
            "stage": "confirm",
            "githubAccount": "acme-gh",
            "organization": ORGANIZATION,
            "userCode": self.install_session.user_code,
            "creator": {"name": "Carl Creator", "email": "creator@example.com"},
            "createdByAgent": False,
            "connectedOrganizations": [],
        }
        assert self.reload() == self.install_session

    def connect(self, *organizations: Organization, name: str = "Acme-GH", **kwargs: Any) -> None:
        integration = self.create_provider_integration(
            provider="github", name=name, external_id=f"id-of-{name}"
        )
        for organization in organizations:
            self.create_organization_integration(
                organization_id=organization.id, integration_id=integration.id, **kwargs
            )

    def test_lists_the_approvers_own_connected_organizations(self) -> None:
        mine = self.create_organization(name="Mine", slug="mine", owner=self.owner)
        self.connect(mine)

        assert self.page_data()["connectedOrganizations"] == [{"name": "Mine", "slug": "mine"}]

    def test_does_not_reveal_or_repeat_other_connections(self) -> None:
        # Someone else's organization, the requested one, and one that is being deleted.
        theirs = self.create_organization(slug="theirs", owner=self.creator)
        deleted = self.create_organization(slug="deleted", owner=self.owner)
        self.connect(theirs, self.org, deleted)
        with assume_test_silo_mode(SiloMode.CELL), outbox_runner():
            Organization.objects.get(id=deleted.id).update(
                status=OrganizationStatus.PENDING_DELETION
            )

        assert self.page_data()["connectedOrganizations"] == []

    def test_leaves_out_organizations_where_the_approver_cant_add_integrations(self) -> None:
        plain_member = self.create_organization(slug="plain-member", owner=self.creator)
        self.create_member(organization=plain_member, user=self.owner, role="member")
        needs_sso = self.create_organization(slug="needs-sso", owner=self.owner)
        self.require_sso(needs_sso, self.owner)
        needs_2fa = self.create_organization(slug="needs-2fa", owner=self.owner)
        with assume_test_silo_mode(SiloMode.CELL), outbox_runner():
            needs_2fa.flags.require_2fa = True
            needs_2fa.save()
        mine = self.create_organization(name="Mine", slug="mine", owner=self.owner)
        self.connect(plain_member, needs_sso, needs_2fa, mine)

        assert self.page_data()["connectedOrganizations"] == [{"name": "Mine", "slug": "mine"}]

    def test_unverified_email_of_the_creator_is_not_shown(self) -> None:
        self.creator.emails.update(is_verified=False)
        assert self.page_data()["creator"] == {"name": "Carl Creator", "email": None}

    def test_ignores_removed_connections_and_other_accounts(self) -> None:
        mine = self.create_organization(slug="mine", owner=self.owner)
        self.connect(mine, status=ObjectStatus.PENDING_DELETION)
        self.connect(mine, name="acme-gh-2")

        assert self.page_data()["connectedOrganizations"] == []

    def test_creator_lost_permission(self) -> None:
        self.remove_creator()
        response = self.page()
        assert response.status_code == 409
        assert response.data == {"detail": CREATOR_LOST_PERMISSION}

    def test_on_github(self) -> None:
        self.approve()
        assert self.page_data() == {
            "stage": "github",
            "githubAccount": "acme-gh",
            "organization": ORGANIZATION,
        }

    def test_linking(self) -> None:
        self.approve()
        transition(self.reload(), to=InstallSessionStep.LINKING)
        assert self.page_data()["stage"] == "linking"

    def test_approved_in_another_browser(self) -> None:
        self.approve()
        for user in (self.creator, self.owner):
            self.use_another_browser(user)
            assert self.page_data()["stage"] == "elsewhere"

    def test_connected(self) -> None:
        integration = self.create_integration(
            organization=self.org, provider="github", name="Acme-GH", external_id="123456"
        )
        finish(self.install_session, InstallSessionStatus.COMPLETED, integration_id=integration.id)
        assert self.page_data() == {
            "stage": "result",
            "status": "completed",
            "detail": None,
            "githubAccount": "Acme-GH",
            "organization": ORGANIZATION,
            "isConnected": True,
            "githubLogin": None,
        }

    def test_result_is_shown_after_the_flag_is_turned_off(self) -> None:
        finish(self.install_session, InstallSessionStatus.DENIED, detail="Canceled.")
        with self.feature({FEATURE_FLAG: False}):
            page = self.page_data()
        assert (page["status"], page["detail"]) == ("denied", "Canceled.")
        assert page["isConnected"] is False

    def test_failure_without_detail(self) -> None:
        finish(self.install_session, InstallSessionStatus.FAILED)
        assert self.page_data()["detail"] == GENERIC_FAILURE

    def test_expired(self) -> None:
        with freeze_time(timezone.now() + timedelta(minutes=31)):
            self.login_as(self.owner)
            assert self.page_data()["status"] == "expired"

    def test_only_the_approver_sees_their_github_login(self) -> None:
        self.stub_oauth(
            installations=[("123456", "acme-gh", "Organization")],
            memberships={"acme-gh": ("member", "active")},
        )
        self.sign_in()

        page = self.page_data()
        assert (page["status"], page["detail"]) == ("failed", NOT_AN_OWNER)
        assert page["githubLogin"] == "octocat"

        self.use_another_browser(self.creator)
        assert self.page_data()["githubLogin"] is None
