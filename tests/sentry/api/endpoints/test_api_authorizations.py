from datetime import timedelta

from django.utils import timezone

from sentry.models.apiapplication import ApiApplication
from sentry.models.apiauthorization import ApiAuthorization
from sentry.models.apidevicecode import ApiDeviceCode, DeviceCodeStatus
from sentry.models.apigrant import ApiGrant
from sentry.models.apisetupcode import ApiSetupCode
from sentry.models.apitoken import ApiToken
from sentry.testutils.cases import APITestCase
from sentry.testutils.silo import control_silo_test


class ApiAuthorizationsTest(APITestCase):
    endpoint = "sentry-api-0-api-authorizations"

    def setUp(self) -> None:
        super().setUp()
        self.login_as(self.user)


@control_silo_test
class ApiAuthorizationsListTest(ApiAuthorizationsTest):
    def test_simple(self) -> None:
        app = ApiApplication.objects.create(name="test", owner=self.user)
        auth = ApiAuthorization.objects.create(application=app, user=self.user)
        ApiAuthorization.objects.create(
            application=app, user=self.create_user("example@example.com")
        )

        response = self.get_success_response()
        assert len(response.data) == 1
        assert response.data[0]["id"] == str(auth.id)
        assert response.data[0]["organization"] is None

    def test_fresh_app_hides_secret_from_non_owner(self) -> None:
        other_user = self.create_user("other@example.com")
        app = ApiApplication.objects.create(name="test", owner=other_user)
        ApiAuthorization.objects.create(application=app, user=self.user)

        response = self.get_success_response()
        assert len(response.data) == 1
        assert response.data[0]["application"]["clientSecret"] is None

    def test_rejects_token(self) -> None:
        token = self.create_user_auth_token(self.user, scope_list=["org:read"])

        self.get_error_response(
            extra_headers={"HTTP_AUTHORIZATION": f"Bearer {token.token}"}, status_code=403
        )

    def test_org_level_auth(self) -> None:
        org = self.create_organization(owner=self.user, slug="test-org-slug")
        app = ApiApplication.objects.create(
            name="test", owner=self.user, requires_org_level_access=True
        )
        ApiAuthorization.objects.create(application=app, user=self.user, organization_id=org.id)

        response = self.get_success_response()
        assert len(response.data) == 1
        assert response.data[0]["organization"]["slug"] == org.slug


@control_silo_test
class ApiAuthorizationsDeleteTest(ApiAuthorizationsTest):
    method = "delete"

    def setUp(self) -> None:
        super().setUp()
        self.user = self.create_user(email="test@example.com")
        self.login_as(user=self.user)

        self.application = ApiApplication.objects.create(owner=self.create_user(), name="test")
        self.authorization = ApiAuthorization.objects.create(
            user=self.user,
            application=self.application,
        )

    def test_simple(self) -> None:
        app = ApiApplication.objects.create(name="test", owner=self.user)
        auth = ApiAuthorization.objects.create(application=app, user=self.user)
        token = ApiToken.objects.create(application=app, user=self.user)

        self.get_success_response(authorization=auth.id, status_code=204)
        assert not ApiAuthorization.objects.filter(id=auth.id).exists()
        assert not ApiToken.objects.filter(id=token.id).exists()

    def test_with_org(self) -> None:
        org1 = self.organization
        org2 = self.create_organization(owner=self.user, slug="test-org-2")
        app_with_org = ApiApplication.objects.create(
            name="test-app", owner=self.user, requires_org_level_access=True
        )
        org1_auth = ApiAuthorization.objects.create(
            application=app_with_org, user=self.user, organization_id=org1.id
        )
        org2_auth = ApiAuthorization.objects.create(
            application=app_with_org, user=self.user, organization_id=org2.id
        )
        org1_token = ApiToken.objects.create(
            application=app_with_org, user=self.user, scoping_organization_id=org1.id
        )
        org2_token = ApiToken.objects.create(
            application=app_with_org, user=self.user, scoping_organization_id=org2.id
        )

        self.get_success_response(authorization=org1_auth.id, status_code=204)
        assert not ApiAuthorization.objects.filter(id=org1_auth.id).exists()
        assert not ApiToken.objects.filter(id=org1_token.id).exists()

        assert ApiAuthorization.objects.filter(id=org2_auth.id).exists()
        assert ApiToken.objects.filter(id=org2_token.id).exists()

    def test_delete_authorization_cleans_up_grants(self) -> None:
        # Create API grants associated with this authorization
        grant_1 = ApiGrant.objects.create(
            user=self.user,
            application=self.application,
            redirect_uri="https://example.com",
            expires_at=timezone.now() + timedelta(minutes=10),
        )

        grant_2 = ApiGrant.objects.create(
            user=self.user,
            application=self.application,
            redirect_uri="https://example.com",
            expires_at=timezone.now() + timedelta(minutes=10),
        )

        # Only exchange one of the grants
        token = ApiToken.from_grant(grant_1)
        token.save()

        # grant_2 should still exist at this point
        assert ApiGrant.objects.filter(id=grant_2.id).exists()

        # Make the delete request
        self.get_success_response(
            authorization=self.authorization.id,
            status_code=204,
        )

        # Verify the authorization is deleted
        assert not ApiAuthorization.objects.filter(id=self.authorization.id).exists()

        # Verify associated grants are deleted
        assert not ApiGrant.objects.filter(id=grant_1.id).exists()
        assert not ApiGrant.objects.filter(id=grant_2.id).exists()

        # Verify associated tokens are deleted
        assert not ApiToken.objects.filter(id=token.id).exists()

    def test_deletes_codes_that_were_not_exchanged(self) -> None:
        device_code = ApiDeviceCode.objects.create(
            application=self.application, user=self.user, status=DeviceCodeStatus.APPROVED
        )
        setup_code, _ = ApiSetupCode.mint(self.application, self.user.id, ["org:read"], None)
        other_device_code = ApiDeviceCode.objects.create(
            application=self.application, user=self.create_user(), status=DeviceCodeStatus.APPROVED
        )

        self.get_success_response(authorization=self.authorization.id, status_code=204)

        assert not ApiDeviceCode.objects.filter(id=device_code.id).exists()
        assert not ApiSetupCode.objects.filter(id=setup_code.id).exists()
        assert ApiDeviceCode.objects.filter(id=other_device_code.id).exists()

    def test_rejects_token(self) -> None:
        token = self.create_user_auth_token(self.user, scope_list=["org:admin"])

        self.get_error_response(
            authorization=self.authorization.id,
            extra_headers={"HTTP_AUTHORIZATION": f"Bearer {token.token}"},
            status_code=403,
        )

        assert ApiAuthorization.objects.filter(id=self.authorization.id).exists()

    def test_delete_authorization_with_no_grants(self) -> None:
        """Test that deletion works when there are no associated grants"""
        self.get_success_response(
            authorization=self.authorization.id,
            status_code=204,
        )
        assert not ApiAuthorization.objects.filter(id=self.authorization.id).exists()

    def test_delete_authorization_with_organization_scoped_grants(self) -> None:
        """Test that only grants for the specific org are deleted"""
        org1 = self.create_organization()
        org2 = self.create_organization()

        # Create grants for different orgs
        grant1 = ApiGrant.objects.create(
            user=self.user,
            application=self.application,
            organization_id=org1.id,
            redirect_uri="https://example.com",
        )
        grant2 = ApiGrant.objects.create(
            user=self.user,
            application=self.application,
            organization_id=org2.id,
            redirect_uri="https://example.com",
        )

        # Create authorization for org1
        auth1 = ApiAuthorization.objects.create(
            user=self.user,
            application=self.application,
            organization_id=org1.id,
        )

        # Delete authorization for org1
        self.get_success_response(
            authorization=auth1.id,
            status_code=204,
        )

        # Verify only org1's grant is deleted
        assert not ApiGrant.objects.filter(id=grant1.id).exists()
        assert ApiGrant.objects.filter(id=grant2.id).exists()
