import pytest

from sentry.api.helpers.oauth_device import complete_device_request
from sentry.api.helpers.oauth_service_account import (
    InvalidServiceAccountSelection,
    ServiceAccountSelectionError,
    get_service_account_options,
    resolve_service_account_selection,
)
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.features import with_feature
from sentry.testutils.silo import control_silo_test


@control_silo_test
@with_feature("organizations:service-accounts")
class ResolveServiceAccountSelectionTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.application = self.create_api_application(requires_org_level_access=True)
        self.service_account = self.create_service_account(
            organization=self.organization, scope_list=["org:read", "event:read"]
        )

    def resolve(
        self,
        scopes: list[str],
        user_id: int | None = None,
        organization_id: int | None = None,
    ) -> int | None:
        return resolve_service_account_selection(
            self.application,
            user_id or self.user.id,
            organization_id or self.organization.id,
            str(self.service_account.id),
            scopes,
        )

    def assert_rejected(
        self,
        reason: ServiceAccountSelectionError,
        scopes: list[str],
        user_id: int | None = None,
        organization_id: int | None = None,
    ) -> None:
        with pytest.raises(InvalidServiceAccountSelection) as error:
            self.resolve(scopes, user_id=user_id, organization_id=organization_id)
        assert error.value.reason == reason

    def test_owner_authorizes_account(self) -> None:
        assert self.resolve(["org:read"]) == self.service_account.id

    def test_no_selection_authorizes_self(self) -> None:
        assert (
            resolve_service_account_selection(
                self.application, self.user.id, self.organization.id, None, ["org:read"]
            )
            is None
        )

    def test_requires_org_scoped_application(self) -> None:
        self.application.update(requires_org_level_access=False)
        self.assert_rejected(ServiceAccountSelectionError.ORGANIZATION_REQUIRED, scopes=[])

    def test_member_cannot_authorize_account(self) -> None:
        member = self.create_user()
        self.create_member(user=member, organization=self.organization, role="member")
        self.assert_rejected(
            ServiceAccountSelectionError.NOT_PERMITTED, scopes=["org:read"], user_id=member.id
        )

    def test_scopes_beyond_account(self) -> None:
        self.assert_rejected(
            ServiceAccountSelectionError.SCOPES_NOT_GRANTABLE, scopes=["project:write"]
        )

    def test_account_in_other_org(self) -> None:
        other_org = self.create_organization(owner=self.user)
        self.assert_rejected(
            ServiceAccountSelectionError.INVALID,
            scopes=["org:read"],
            organization_id=other_org.id,
        )

    def test_options_list_grantable_accounts(self) -> None:
        self.create_service_account(
            organization=self.organization, name="narrow", scope_list=["org:read"]
        )
        options = get_service_account_options(
            self.application, self.user.id, [self.organization.id], ["event:read"]
        )
        assert [account.id for account in options] == [self.service_account.id]

    def test_device_approval_records_account(self) -> None:
        device = self.create_api_device_code(
            application=self.application, scope_list=["event:read"]
        )
        status = complete_device_request(
            device.id,
            self.user.id,
            "approve",
            str(self.organization.id),
            str(self.service_account.id),
        )
        device.refresh_from_db()
        assert status == "approved"
        assert device.user_id == self.user.id
        assert device.service_account_id == self.service_account.id


@control_silo_test
class ResolveServiceAccountSelectionWithoutFeatureTest(TestCase):
    def test_feature_required(self) -> None:
        application = self.create_api_application(requires_org_level_access=True)
        service_account = self.create_service_account(organization=self.organization)
        with pytest.raises(InvalidServiceAccountSelection) as error:
            resolve_service_account_selection(
                application,
                self.user.id,
                self.organization.id,
                str(service_account.id),
                ["org:read"],
            )
        assert error.value.reason == ServiceAccountSelectionError.NOT_PERMITTED
