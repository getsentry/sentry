from datetime import timedelta
from threading import Event
from typing import Any
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import pytest
from django.core import mail
from django.db import close_old_connections, router, transaction
from django.utils import timezone
from rest_framework import serializers

from sentry.agent_handoff.codes import HandoffFlow, ProjectSetupContext, issue_handoff
from sentry.api.helpers.oauth_consent import (
    has_existing_consent,
    persist_authorization,
    revoke_authorization,
)
from sentry.api.helpers.token_organization_selection import OrganizationSelection
from sentry.hybridcloud.models import ApiTokenReplica
from sentry.hybridcloud.models.outbox import outbox_context
from sentry.models.apiapplication import ApiApplication
from sentry.models.apiauthorization import ApiAuthorization
from sentry.models.apiauthorizationorganization import ApiAuthorizationOrganization
from sentry.models.apidevicecode import DeviceCodeStatus
from sentry.models.apigrant import ApiGrant, InvalidGrantError
from sentry.models.apitoken import ApiToken
from sentry.models.organization import Organization, OrganizationStatus
from sentry.models.organizationmembermapping import OrganizationMemberMapping
from sentry.onboarding.agentic_progress.service import get_onboarding_progress_service
from sentry.silo.base import SiloMode
from sentry.testutils.cases import TransactionTestCase
from sentry.testutils.helpers.options import override_options
from sentry.testutils.outbox import outbox_runner
from sentry.testutils.silo import assume_test_silo_mode, control_silo_test
from sentry.utils.concurrent import ContextPropagatingThreadPoolExecutor
from tests.sentry.api.endpoints.test_token_organizations import TokenOrganizationsTestCase


class ApplicationOrganizationsTestCase(TokenOrganizationsTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.application = self.create_api_application(owner=self.create_user())

    def authorize(self, *organizations: Organization) -> ApiAuthorization:
        persist_authorization(
            self.application,
            self.member.id,
            ["org:read"],
            None,
            OrganizationSelection(
                kept=frozenset(), added=frozenset(org.id for org in organizations)
            ),
        )
        return ApiAuthorization.objects.get(application=self.application, user=self.member)

    def mark_for_deletion(self, organization: Organization) -> None:
        with assume_test_silo_mode(SiloMode.CELL), outbox_runner():
            organization.update(status=OrganizationStatus.PENDING_DELETION)

    def assert_application_organizations(self, *organizations: Organization) -> None:
        authorization = ApiAuthorization.objects.get(application=self.application, user=self.member)
        assert authorization.all_organizations is False
        assert authorization.organization_ids == sorted(org.id for org in organizations)

    def assert_token_reaches(self, token: ApiToken, *organizations: Organization) -> None:
        with assume_test_silo_mode(SiloMode.CELL):
            replica = ApiTokenReplica.objects.get(apitoken_id=token.id)
        assert replica.organization_ids is not None
        assert set(replica.organization_ids) == {org.id for org in organizations}


@control_silo_test
class AuthorizeOrganizationsTest(ApplicationOrganizationsTestCase):
    endpoint = "sentry-api-0-oauth-authorize"

    def prepare(self, **query: str) -> dict[str, Any]:
        return self.get_success_response(
            method="get",
            client_id=self.application.client_id,
            response_type="code",
            scope="org:read",
            **query,
        ).data

    def exchange(self, redirect_url: str) -> ApiToken:
        [code] = parse_qs(urlsplit(redirect_url).query)["code"]
        with outbox_runner():
            return ApiToken.from_grant(ApiGrant.objects.get(code=code))

    def test_returns_the_earlier_choice(self) -> None:
        consent = self.prepare()
        assert consent["tokenOrganizations"] == {"selectedIds": None}

        self.authorize(self.second)
        consent = self.prepare()
        assert consent["tokenOrganizations"]["selectedIds"] == [str(self.second.id)]
        assert consent["hasExistingConsent"] is True

    def test_tokens_get_the_chosen_organizations(self) -> None:
        with self.tasks():
            response = self.get_success_response(
                method="post",
                op="approve",
                transactionId=self.prepare()["transactionId"],
                organizationIds=[str(self.first.id)],
            )

        self.assert_application_organizations(self.first)
        token = self.exchange(response.data["redirectUrl"])
        assert token.all_organizations is False
        self.assert_token_reaches(token, self.first)
        [email] = mail.outbox
        assert email.subject == "An application has new access to your Sentry account"
        assert "- First" in email.body

    def test_emails_user_when_an_approval_adds_an_organization(self) -> None:
        self.authorize(self.first)
        chosen = [str(self.first.id), str(self.second.id)]
        for _ in range(2):
            with self.tasks():
                self.get_success_response(
                    method="post",
                    op="approve",
                    transactionId=self.prepare(prompt="consent")["transactionId"],
                    organizationIds=chosen,
                )

        # The second approval repeats the first, so it sends nothing.
        [email] = mail.outbox
        assert email.subject == "An application has new access to your Sentry account"
        assert "- Second" in email.body
        assert "- First" not in email.body

    def test_errors_that_the_user_can_fix_keep_the_request(self) -> None:
        transaction_id = self.prepare()["transactionId"]
        self.require_sso(self.first)

        response = self.get_error_response(
            method="post", op="approve", transactionId=transaction_id, status_code=400
        )
        assert "organizationIds" in response.data

        response = self.get_error_response(
            method="post",
            op="approve",
            transactionId=transaction_id,
            organizationIds=[self.first.id],
            status_code=401,
        )
        assert response.data["detail"]["code"] == "sso-required"

        has_sudo = self.without_sudo()
        response = self.get_error_response(
            method="post",
            op="approve",
            transactionId=transaction_id,
            organizationIds=[self.second.id],
            status_code=401,
        )
        assert response.data["detail"]["code"] == "sudo-required"
        assert not ApiAuthorization.objects.filter(user=self.member).exists()

        has_sudo.return_value = True
        self.get_success_response(
            method="post",
            op="approve",
            transactionId=transaction_id,
            organizationIds=[self.second.id],
        )
        self.assert_application_organizations(self.second)

    def test_approving_the_same_organizations_needs_no_sudo(self) -> None:
        self.authorize(self.first, self.second)
        self.without_sudo()

        with self.tasks():
            self.get_success_response(
                method="post",
                op="approve",
                transactionId=self.prepare()["transactionId"],
                organizationIds=[self.first.id],
            )

        self.assert_application_organizations(self.first)
        assert not mail.outbox

    def test_approval_limits_earlier_tokens(self) -> None:
        ApiAuthorization.objects.create(application=self.application, user=self.member)
        with outbox_runner():
            token = ApiToken.objects.create(application=self.application, user=self.member)

        with outbox_runner():
            self.get_success_response(
                method="post",
                op="approve",
                transactionId=self.prepare()["transactionId"],
                organizationIds=[self.first.id],
            )

        self.assert_token_reaches(token, self.first)

        # Losing the authorization must not widen a token it limited.
        ApiAuthorization.objects.filter(application=self.application).delete()
        token.refresh_from_db()
        assert token.organization_ids == []

    def test_asks_again_when_nothing_chosen_is_left(self) -> None:
        def has_consent() -> bool:
            return has_existing_consent(self.application, self.member.id, ["org:read"])

        authorization = ApiAuthorization.objects.create(
            application=self.application, user=self.member, scope_list=["org:read"]
        )
        assert not has_consent()

        self.authorize(self.first, self.second)
        assert has_consent()

        ApiAuthorizationOrganization.objects.filter(api_authorization=authorization).delete()
        assert not has_consent()

    def test_ignores_a_chosen_organization_that_is_being_deleted(self) -> None:
        self.authorize(self.first, self.second)
        self.mark_for_deletion(self.second)

        consent = self.prepare()
        assert consent["tokenOrganizations"]["selectedIds"] == [str(self.first.id)]
        assert consent["hasExistingConsent"] is True

        self.mark_for_deletion(self.first)

        consent = self.prepare()
        assert consent["tokenOrganizations"]["selectedIds"] == []
        assert consent["hasExistingConsent"] is False

    def test_repeating_an_approval_leaves_tokens_alone(self) -> None:
        self.authorize(self.first)
        ApiToken.objects.create(application=self.application, user=self.member)
        selection = OrganizationSelection(kept=frozenset({self.first.id}), added=frozenset())

        with patch.object(ApiToken, "update") as update:
            persist_authorization(self.application, self.member.id, [], None, selection)

        assert not update.called
        self.assert_application_organizations(self.first)

    def test_rejects_an_organization_the_user_left_meanwhile(self) -> None:
        OrganizationMemberMapping.objects.filter(
            organization_id=self.first.id, user_id=self.member.id
        ).delete()

        with pytest.raises(serializers.ValidationError):
            self.authorize(self.first)

        assert not ApiAuthorization.objects.filter(application=self.application).exists()

    def test_application_with_one_organization(self) -> None:
        self.application.update(requires_org_level_access=True, scopes=["org:read"])
        self.without_sudo().return_value = True

        response = self.get_success_response(
            method="post",
            op="approve",
            transactionId=self.prepare()["transactionId"],
            selectedOrganizationId=str(self.first.id),
        )

        self.assert_application_organizations(self.first)
        self.assert_token_reaches(self.exchange(response.data["redirectUrl"]), self.first)

    def test_does_not_exchange_a_code_without_an_authorization(self) -> None:
        response = self.get_success_response(
            method="post",
            op="approve",
            transactionId=self.prepare()["transactionId"],
            organizationIds=[self.first.id],
        )
        ApiAuthorization.objects.filter(user=self.member).delete()

        with pytest.raises(InvalidGrantError):
            self.exchange(response.data["redirectUrl"])
        assert not ApiToken.objects.filter(user=self.member).exists()

    def test_unavailable_when_off(self) -> None:
        with override_options({"api.token-organizations.enabled": False}):
            consent = self.prepare()
            assert consent["tokenOrganizations"] is None
            self.get_error_response(
                method="post",
                op="approve",
                transactionId=consent["transactionId"],
                organizationIds=[self.first.id],
                status_code=400,
            )
            self.get_success_response(
                method="post", op="approve", transactionId=consent["transactionId"]
            )
        authorization = ApiAuthorization.objects.get(user=self.member)
        assert authorization.all_organizations is True


@control_silo_test
class DeviceOrganizationsTest(ApplicationOrganizationsTestCase):
    endpoint = "sentry-api-0-oauth-device"

    def test_approves_with_organizations(self) -> None:
        device = self.create_api_device_code(self.application, scope_list=["org:read"])
        consent = self.get_success_response(method="get", user_code=device.user_code).data
        assert consent["tokenOrganizations"] == {"selectedIds": None}

        response = self.get_error_response(
            method="post", op="approve", userCode=device.user_code, status_code=400
        )
        assert "organizationIds" in response.data
        device.refresh_from_db()
        assert device.status == DeviceCodeStatus.PENDING

        self.get_success_response(
            method="post", op="approve", userCode=device.user_code, organizationIds=[self.first.id]
        )
        device.refresh_from_db()
        assert device.status == DeviceCodeStatus.APPROVED
        self.assert_application_organizations(self.first)


@control_silo_test
class EditApplicationOrganizationsTest(ApplicationOrganizationsTestCase):
    endpoint = "sentry-api-0-api-authorizations"
    method = "put"

    def test_changes_the_tokens_of_the_application(self) -> None:
        authorization = self.authorize(self.first)
        with outbox_runner():
            token = ApiToken.objects.create(application=self.application, user=self.member)
        self.assert_token_reaches(token, self.first)
        [listed] = self.get_success_response(method="get").data
        assert listed["organizationIds"] == [str(self.first.id)]

        with self.tasks(), outbox_runner():
            response = self.get_success_response(
                authorization=authorization.id, organizationIds=[self.second.id]
            )

        assert response.data["organizationIds"] == [str(self.second.id)]
        self.assert_token_reaches(token, self.second)
        assert len(mail.outbox) == 1

    def test_adding_requires_sudo_but_removing_does_not(self) -> None:
        authorization = self.authorize(self.first)
        self.without_sudo()

        self.get_error_response(
            authorization=authorization.id,
            organizationIds=[self.first.id, self.second.id],
            status_code=401,
        )
        self.assert_application_organizations(self.first)

        self.get_success_response(authorization=authorization.id, organizationIds=[])
        self.assert_application_organizations()

    def test_changes_an_expired_token_that_can_still_be_refreshed(self) -> None:
        authorization = self.authorize(self.first, self.second)
        with outbox_runner():
            token = ApiToken.objects.create(
                user=self.member,
                application=self.application,
                all_organizations=False,
                expires_at=timezone.now() - timedelta(days=1),
            )
        self.assert_token_reaches(token, self.first, self.second)

        with outbox_runner():
            self.get_success_response(
                authorization=authorization.id, organizationIds=[self.first.id]
            )

        self.assert_token_reaches(token, self.first)

    def test_rejects_an_application_with_one_organization(self) -> None:
        authorization = ApiAuthorization.objects.create(
            application=self.application, user=self.member, organization_id=self.first.id
        )
        self.get_error_response(
            authorization=authorization.id, organizationIds=[self.second.id], status_code=400
        )

    def test_rejects_the_authorization_of_another_user(self) -> None:
        authorization = ApiAuthorization.objects.create(
            application=self.application, user=self.create_user()
        )
        self.get_error_response(authorization=authorization.id, organizationIds=[], status_code=404)


@control_silo_test
class AgentHandoffOrganizationsTest(ApplicationOrganizationsTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.application = self.create_api_application(client_secret=None)
        self.enterContext(
            self.options(
                {
                    "onboarding.agent-handoff.client-id": self.application.client_id,
                    "oauth.setup-code.allowed-client-ids": [self.application.client_id],
                }
            )
        )

    def claim(self) -> dict[str, Any]:
        run, _ = get_onboarding_progress_service().create_or_resume(
            user_id=self.member.id, organization_id=self.first.id, client_run_id="browser"
        )
        issued = issue_handoff(
            flow=HandoffFlow.ONBOARDING,
            user_id=self.member.id,
            organization_id=self.first.id,
            application_id=self.application.id,
            scope_list=["org:read"],
            ip_address="127.0.0.1",
            context=ProjectSetupContext(run_id=run.run_id),
        )
        response = self.client.post(
            "/api/0/agent-handoff/",
            {"handoff_code": issued.code},
            content_type="application/json",
            REMOTE_ADDR="127.0.0.1",
        )
        assert response.status_code == 200
        return response.json()

    def test_uses_device_login_until_the_organization_is_granted(self) -> None:
        assert self.claim().get("setupCode") is None
        assert not ApiAuthorization.objects.filter(user=self.member).exists()

        self.authorize(self.second)
        assert self.claim().get("setupCode") is None

        self.authorize(self.first)
        assert self.claim().get("setupCode") is not None
        self.assert_application_organizations(self.first)

    def test_gives_no_organizations_when_access_is_revoked_meanwhile(self) -> None:
        self.authorize(self.first)

        def revoke_and_persist(*args: Any) -> None:
            revoke_authorization(self.member.id, self.application.id, scoping_organization_id=None)
            persist_authorization(*args)

        with patch("sentry.agent_handoff.claims.persist_authorization", revoke_and_persist):
            self.claim()

        self.assert_application_organizations()


@control_silo_test
class ConcurrentIssueTest(TransactionTestCase):
    def test_removal_reaches_a_token_being_issued(self) -> None:
        application: ApiApplication = self.create_api_application()
        user_id = self.user.id
        organization = self.create_organization(owner=self.user)
        persist_authorization(
            application,
            user_id,
            ["org:read"],
            None,
            OrganizationSelection(kept=frozenset(), added=frozenset({organization.id})),
        )
        started = Event()

        def remove() -> None:
            close_old_connections()
            try:
                started.set()
                persist_authorization(
                    application,
                    user_id,
                    [],
                    None,
                    OrganizationSelection(kept=frozenset(), added=frozenset()),
                )
            finally:
                close_old_connections()

        with ContextPropagatingThreadPoolExecutor(max_workers=1) as executor:
            with transaction.atomic(router.db_for_write(ApiToken)):
                token = ApiToken.issue_to_application(
                    application=application, user_id=user_id, scoping_organization_id=None
                )
                future = executor.submit(remove)
                assert started.wait(timeout=10)
                with pytest.raises(TimeoutError):
                    future.result(timeout=1)
            future.result(timeout=10)

        with outbox_runner():
            pass
        with assume_test_silo_mode(SiloMode.CELL):
            assert ApiTokenReplica.objects.get(apitoken_id=token.id).organization_ids == []

    def test_revokes_an_application_being_edited(self) -> None:
        application = self.create_api_application()
        user_id = self.user.id
        organization = self.create_organization(owner=self.user)
        persist_authorization(application, user_id, ["org:read"], None)

        def revoke() -> None:
            close_old_connections()
            try:
                with outbox_context(transaction.atomic(router.db_for_write(ApiToken)), flush=False):
                    revoke_authorization(user_id, application.id, scoping_organization_id=None)
            finally:
                close_old_connections()

        with ContextPropagatingThreadPoolExecutor(max_workers=1) as executor:
            with transaction.atomic(router.db_for_write(ApiAuthorization)):
                persist_authorization(
                    application,
                    user_id,
                    [],
                    None,
                    OrganizationSelection(kept=frozenset(), added=frozenset({organization.id})),
                )
                future = executor.submit(revoke)
                with pytest.raises(TimeoutError):
                    future.result(timeout=1)
            future.result(timeout=10)

        assert not ApiAuthorization.objects.filter(application=application).exists()
