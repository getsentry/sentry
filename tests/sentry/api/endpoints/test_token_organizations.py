import time
from collections.abc import Callable
from functools import partial
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from django.core import mail
from django.db import close_old_connections, router, transaction
from django.utils import timezone

from sentry.api.helpers.token_organization_selection import (
    OrganizationSelection,
    check_organization_selection,
    lock_added_memberships,
    save_token_organizations,
)
from sentry.hybridcloud.models import ApiTokenReplica
from sentry.hybridcloud.models.outbox import ControlOutbox, OutboxDatabaseError, outbox_context
from sentry.hybridcloud.services.organizationmember_mapping import (
    organizationmember_mapping_service,
)
from sentry.models.apiapplication import ApiApplication
from sentry.models.apiauthorization import ApiAuthorization
from sentry.models.apiauthorizationorganization import ApiAuthorizationOrganization
from sentry.models.apitoken import ApiToken
from sentry.models.apitokenorganization import ApiTokenOrganization
from sentry.models.authidentity import AuthIdentity
from sentry.models.authprovider import AuthProvider
from sentry.models.organization import Organization
from sentry.models.organizationmember import OrganizationMember
from sentry.models.organizationmembermapping import OrganizationMemberMapping
from sentry.organizations.services.organization import organization_service
from sentry.silo.base import SiloMode
from sentry.testutils.cases import APITestCase, TransactionTestCase
from sentry.testutils.helpers.options import override_options
from sentry.testutils.outbox import outbox_runner
from sentry.testutils.silo import assume_test_silo_mode, control_silo_test
from sentry.types.token import AuthTokenType
from sentry.utils.auth import AUTH_TIME_SESSION_KEY
from sentry.utils.concurrent import ContextPropagatingThreadPoolExecutor


class TokenOrganizationsTestCase(APITestCase):
    def setUp(self) -> None:
        super().setUp()
        enabled = override_options({"api.token-organizations.enabled": True})
        enabled.__enter__()
        self.addCleanup(enabled.__exit__, None, None, None)
        self.member = self.create_user()
        self.first = self.create_organization(name="First", owner=self.member)
        self.second = self.create_organization(name="Second", owner=self.member)
        self.login_as(self.member)

    def require_sso(self, organization: Organization) -> None:
        """Require SSO, and link the member to it."""
        with outbox_runner():
            provider = AuthProvider.objects.create(
                organization_id=organization.id, provider="dummy"
            )
            AuthIdentity.objects.create(
                auth_provider=provider,
                user=self.member,
                ident=organization.slug,
                last_verified=timezone.now(),
            )
        with assume_test_silo_mode(SiloMode.CELL), outbox_runner():
            member = OrganizationMember.objects.get(
                organization_id=organization.id, user_id=self.member.id
            )
            setattr(member.flags, "sso:linked", True)
            member.save()

    def create_token(self, *organizations: Organization) -> ApiToken:
        token = ApiToken.objects.create(
            user=self.member,
            name="my token",
            token_type=AuthTokenType.USER,
            scope_list=["org:read"],
            all_organizations=False,
        )
        for organization in organizations:
            ApiTokenOrganization.objects.create(api_token=token, organization_id=organization.id)
        return token

    def without_sudo(self) -> MagicMock:
        mock = patch(
            "sentry.testutils.middleware.SudoMiddleware.has_sudo_privileges", return_value=False
        )
        self.addCleanup(mock.stop)
        return mock.start()

    def assert_organizations(self, token: ApiToken, *organizations: Organization) -> None:
        expected = {organization.id for organization in organizations}
        token.refresh_from_db()
        assert token.all_organizations is False
        rows = ApiTokenOrganization.objects.filter(api_token=token)
        assert {row.organization_id for row in rows} == expected
        with assume_test_silo_mode(SiloMode.CELL):
            replica = ApiTokenReplica.objects.get(apitoken_id=token.id)
        assert replica.organization_ids is not None
        assert set(replica.organization_ids) == expected


@control_silo_test(include_monolith_run=True)
class ExpandSsoLoginUrlTest(TokenOrganizationsTestCase):
    endpoint = "sentry-api-0-organizations"

    def get_login_urls(self, **headers: str) -> dict[str, str | None]:
        response = self.get_success_response(
            qs_params={"expand": "ssoLoginUrl"}, extra_headers=headers
        )
        return {org["slug"]: org["ssoLoginUrl"] for org in response.data}

    def test_lists_the_same_organizations(self) -> None:
        self.create_organization(name="Not a member")
        self.require_sso(self.first)

        assert set(self.get_login_urls()) == {self.first.slug, self.second.slug}
        response = self.get_success_response()
        assert {org["slug"] for org in response.data} == {self.first.slug, self.second.slug}
        assert all("ssoLoginUrl" not in org for org in response.data)

    def test_ignores_other_expand_values(self) -> None:
        for expand in ("", "unknown"):
            response = self.get_success_response(qs_params={"expand": expand})
            assert {org["slug"] for org in response.data} == {self.first.slug, self.second.slug}
            assert all("ssoLoginUrl" not in org for org in response.data)

        response = self.get_success_response(qs_params={"expand": ["unknown", "ssoLoginUrl"]})
        assert all("ssoLoginUrl" in org for org in response.data)

    def test_links_to_sso_until_the_session_completed_it(self) -> None:
        self.require_sso(self.first)
        assert self.get_login_urls() == {
            self.first.slug: f"/auth/login/{self.first.slug}/",
            self.second.slug: None,
        }

        self.login_as(self.member, organization_id=self.first.id)
        assert self.get_login_urls() == {self.first.slug: None, self.second.slug: None}

    def test_links_to_sso_when_the_identity_is_no_longer_valid(self) -> None:
        self.require_sso(self.first)
        with assume_test_silo_mode(SiloMode.CELL), outbox_runner():
            member = OrganizationMember.objects.get(
                organization_id=self.first.id, user_id=self.member.id
            )
            setattr(member.flags, "sso:invalid", True)
            member.save()
        self.login_as(self.member, organization_id=self.first.id)

        assert self.get_login_urls()[self.first.slug] == f"/auth/login/{self.first.slug}/"

    def test_calls_the_cell_only_when_the_session_completed_sso(self) -> None:
        for organization in (self.first, self.second):
            self.require_sso(organization)
        self.login_as(self.member, organization_id=self.first.id)

        with patch(
            "sentry.api.helpers.token_organization_selection.organization_service",
            wraps=organization_service,
        ) as service:
            assert self.get_login_urls() == {
                self.first.slug: None,
                self.second.slug: f"/auth/login/{self.second.slug}/",
            }
        service.get_access_context.assert_called_once_with(
            organization_id=self.first.id, user_id=self.member.id, include_resource_ids=False
        )

    def test_links_an_owner_who_can_skip_sso_on_the_web(self) -> None:
        AuthProvider.objects.create(organization_id=self.first.id, provider="dummy")

        assert self.get_login_urls()[self.first.slug] == f"/auth/login/{self.first.slug}/?link=1"

    def test_does_not_widen_a_limited_token(self) -> None:
        self.require_sso(self.second)
        with outbox_runner():
            token = self.create_token(self.first)
            token.save()
        self.client.logout()

        assert self.get_login_urls(HTTP_AUTHORIZATION=f"Bearer {token.token}") == {
            self.first.slug: None
        }


@control_silo_test
class CreateTokenOrganizationsTest(TokenOrganizationsTestCase):
    endpoint = "sentry-api-0-api-tokens"
    method = "post"

    def test_limits_the_token(self) -> None:
        response = self.get_success_response(
            scopes=["org:read"], organizationIds=[str(self.first.id)], status_code=201
        )

        assert response.data["organizationIds"] == [str(self.first.id)]
        self.assert_organizations(ApiToken.objects.get(id=response.data["id"]), self.first)

    def test_requires_a_choice(self) -> None:
        response = self.get_error_response(scopes=["org:read"], status_code=400)

        assert "organizationIds" in response.data
        assert not ApiToken.objects.filter(user=self.member).exists()

    def test_rejects_an_organization_of_other_users(self) -> None:
        self.get_error_response(
            scopes=["org:read"], organizationIds=[self.create_organization().id], status_code=400
        )
        assert not ApiToken.objects.filter(user=self.member).exists()

    def test_rejects_a_choice_when_off(self) -> None:
        # Without this, the token would silently reach every organization.
        with override_options({"api.token-organizations.enabled": False}):
            self.get_error_response(
                scopes=["org:read"], organizationIds=[self.first.id], status_code=400
            )
            response = self.get_success_response(scopes=["org:read"], status_code=201)
        assert response.data["organizationIds"] is None

    def test_requires_sso_only_for_chosen_organizations(self) -> None:
        self.require_sso(self.first)

        self.get_success_response(
            scopes=["org:read"], organizationIds=[self.second.id], status_code=201
        )
        response = self.get_error_response(
            scopes=["org:read"], organizationIds=[self.first.id], status_code=401
        )
        assert response.data["detail"]["code"] == "sso-required"

        self.login_as(self.member, organization_id=self.first.id)
        response = self.get_success_response(
            scopes=["org:read"], organizationIds=[self.first.id], status_code=201
        )
        self.assert_organizations(ApiToken.objects.get(id=response.data["id"]), self.first)

    def test_requires_sudo(self) -> None:
        self.without_sudo()

        response = self.get_error_response(scopes=["org:read"], organizationIds=[], status_code=401)
        assert response.data["detail"]["code"] == "sudo-required"
        with override_options({"api.token-organizations.enabled": False}):
            response = self.get_error_response(scopes=["org:read"], status_code=401)
        assert response.data["detail"]["code"] == "sudo-required"

    def test_requires_a_recent_sign_in_without_a_password(self) -> None:
        self.member.update(password="")
        self.login_as(self.member)
        self.session[AUTH_TIME_SESSION_KEY] = time.time() - 24 * 60 * 60
        self.save_session()

        response = self.get_error_response(
            scopes=["org:read"], organizationIds=[self.first.id], status_code=403
        )
        assert response.data["detail"]["code"] == "recent-sign-in-required"

        self.session[AUTH_TIME_SESSION_KEY] = time.time()
        self.save_session()
        self.get_success_response(
            scopes=["org:read"], organizationIds=[self.first.id], status_code=201
        )


@control_silo_test
class EditTokenOrganizationsTest(TokenOrganizationsTestCase):
    endpoint = "sentry-api-0-api-token-details"
    method = "put"

    def test_adds_and_removes(self) -> None:
        token = self.create_token(self.first)

        with self.tasks():
            response = self.get_success_response(token.id, organizationIds=[self.second.id])

        assert response.data["organizationIds"] == [str(self.second.id)]
        assert response.data["name"] == "my token"
        self.assert_organizations(token, self.second)
        [email] = mail.outbox
        assert email.to == [self.member.email]
        assert 'Your personal token "my token" can now access' in email.body
        assert "- Second" in email.body

    def test_succeeds_when_the_outbox_fails_after_the_commit(self) -> None:
        token = self.create_token(self.first)

        with (
            self.tasks(),
            patch.object(
                ControlOutbox, "drain_shard", side_effect=OutboxDatabaseError("timeout")
            ) as drain_shard,
        ):
            response = self.get_success_response(token.id, organizationIds=[self.second.id])

        drain_shard.assert_called()
        assert response.data["organizationIds"] == [str(self.second.id)]
        [email] = mail.outbox
        assert "- Second" in email.body

        with outbox_runner():
            pass
        self.assert_organizations(token, self.second)

    def test_adding_requires_sudo_but_removing_does_not(self) -> None:
        token = self.create_token(self.first, self.second)
        self.without_sudo()

        with self.tasks():
            self.get_success_response(token.id, organizationIds=[self.first.id])
        self.assert_organizations(token, self.first)
        assert not mail.outbox

        response = self.get_error_response(
            token.id, organizationIds=[self.first.id, self.second.id], status_code=401
        )
        assert response.data["detail"]["code"] == "sudo-required"
        self.assert_organizations(token, self.first)

    def test_limits_a_token_that_reached_every_organization(self) -> None:
        token = self.create_user_auth_token(self.member)
        assert self.get_success_response(token.id, name="a").data["organizationIds"] is None

        self.get_success_response(token.id, organizationIds=[self.first.id])

        self.assert_organizations(token, self.first)

    def test_adding_requires_sso_but_keeping_does_not(self) -> None:
        token = self.create_token(self.first)
        for organization in (self.first, self.second):
            self.require_sso(organization)

        self.get_success_response(token.id, organizationIds=[self.first.id])
        response = self.get_error_response(
            token.id, organizationIds=[self.first.id, self.second.id], status_code=401
        )
        assert response.data["detail"]["code"] == "sso-required"
        self.assert_organizations(token, self.first)

        self.login_as(self.member, organization_id=self.second.id)
        self.get_success_response(token.id, organizationIds=[self.first.id, self.second.id])
        self.assert_organizations(token, self.first, self.second)

    def test_does_not_restore_an_organization_removed_meanwhile(self) -> None:
        token = self.create_token(self.first)
        self.without_sudo()

        def remove_first(*args: object, **kwargs: object) -> ApiToken:
            ApiTokenOrganization.objects.filter(api_token=token).delete()
            return token

        with patch(
            "sentry.api.endpoints.api_token_details.ApiToken.objects.select_for_update"
        ) as lock:
            lock.return_value.get.side_effect = remove_first
            self.get_success_response(token.id, organizationIds=[self.first.id])

        self.assert_organizations(token)

    @override_options({"api.token-organizations.enabled": True})
    def test_rejects_an_organization_the_user_leaves_meanwhile(self) -> None:
        token = self.create_token(self.first)

        def leave_after_check(*args: Any, **kwargs: Any) -> OrganizationSelection:
            selection = check_organization_selection(*args, **kwargs)
            OrganizationMemberMapping.objects.filter(
                organization_id=self.second.id, user_id=self.member.id
            ).delete()
            return selection

        with patch(
            "sentry.api.endpoints.api_token_details.check_organization_selection",
            side_effect=leave_after_check,
        ):
            response = self.get_error_response(
                token.id, organizationIds=[self.first.id, self.second.id], status_code=400
            )

        assert "organizationIds" in response.data
        assert token.organization_ids == [self.first.id]

    def test_requires_a_field(self) -> None:
        response = self.get_error_response(self.create_token().id, status_code=400)
        assert response.data == {"name": ["This field is required."]}

    def test_superuser_cannot_choose_for_the_owner(self) -> None:
        token = self.create_token(self.first)
        superuser = self.create_user(is_superuser=True)
        self.login_as(superuser, superuser=True)

        self.get_error_response(
            token.id, userId=self.member.id, organizationIds=[], status_code=403
        )
        assert ApiTokenOrganization.objects.get(api_token=token).organization_id == self.first.id


@control_silo_test
class LeaveOrganizationTest(TokenOrganizationsTestCase):
    def test_leaving_takes_the_organization_from_tokens_and_applications(self) -> None:
        personal = self.create_token(self.first, self.second)
        application = ApiApplication.objects.create(owner=self.member, name="app")
        authorization = ApiAuthorization.objects.create(
            user=self.member, application=application, all_organizations=False
        )
        for organization in (self.first, self.second):
            ApiAuthorizationOrganization.objects.create(
                api_authorization=authorization, organization_id=organization.id
            )
        app_token = ApiToken.objects.create(user=self.member, application=application)

        with assume_test_silo_mode(SiloMode.CELL), outbox_runner():
            OrganizationMember.objects.get(
                organization_id=self.first.id, user_id=self.member.id
            ).delete()

        self.assert_organizations(personal, self.second)
        with assume_test_silo_mode(SiloMode.CELL):
            replica = ApiTokenReplica.objects.get(apitoken_id=app_token.id)
        assert replica.organization_ids == [self.second.id]

    def test_removing_the_user_takes_the_organization_from_tokens(self) -> None:
        token = self.create_token(self.first, self.second)

        with assume_test_silo_mode(SiloMode.CELL), outbox_runner():
            member = OrganizationMember.objects.get(
                organization_id=self.first.id, user_id=self.member.id
            )
            member.remove_user()
            member.save()

        self.assert_organizations(token, self.second)

    def test_merging_another_member_keeps_the_organization(self) -> None:
        token = self.create_token(self.first)
        duplicate = self.create_user()
        self.create_member(organization=self.first, user=duplicate)

        with assume_test_silo_mode(SiloMode.MONOLITH), outbox_runner():
            duplicate.merge_to(self.member)

        assert ApiTokenOrganization.objects.get(api_token=token).organization_id == self.first.id


@control_silo_test
class ConcurrentTokenEditTest(TransactionTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.first = self.create_organization(owner=self.user)
        self.token = ApiToken.objects.create(user=self.user, all_organizations=False)

    def run_during_edit(self, func: Callable[[], object]) -> None:
        """Start `func` while an edit that adds an organization isn't committed yet."""

        def run() -> None:
            close_old_connections()
            try:
                func()
            finally:
                close_old_connections()

        selection = OrganizationSelection(kept=frozenset(), added=frozenset({self.first.id}))
        with ContextPropagatingThreadPoolExecutor(max_workers=1) as executor:
            with outbox_context(transaction.atomic(router.db_for_write(ApiToken)), flush=False):
                lock_added_memberships(self.user.id, selection)
                token = ApiToken.objects.select_for_update().get(id=self.token.id)
                save_token_organizations(token, selection)
                future = executor.submit(run)
                with pytest.raises(TimeoutError):
                    future.result(timeout=1)
            future.result(timeout=10)

    def test_deletes_a_token_being_edited(self) -> None:
        self.run_during_edit(self.token.delete)

        assert not ApiToken.objects.filter(id=self.token.id).exists()

    def test_leaving_takes_an_organization_being_added(self) -> None:
        mapping = OrganizationMemberMapping.objects.get(
            organization_id=self.first.id, user_id=self.user.id
        )
        assert mapping.organizationmember_id is not None

        self.run_during_edit(
            partial(
                organizationmember_mapping_service.delete,
                organization_id=self.first.id,
                organizationmember_id=mapping.organizationmember_id,
            )
        )

        assert self.token.organization_ids == []
