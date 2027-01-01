from django.test import override_settings

from sentry.models.apitokenorganization import ApiTokenOrganization
from sentry.seer import agent_token
from sentry.testutils.cases import APITestCase
from sentry.testutils.cell import override_cells
from sentry.testutils.silo import control_silo_test
from sentry.types.cell import Cell, Locality

us = Cell("us", 1, "https://us.testserver")
de = Cell("de", 2, "https://de.testserver")
st = Cell("acme", 3, "https://acme.testserver")
cell_config = (us, de, st)
SECRET = "test-seer-api-shared-secret-thirty-two-bytes!"

us_locality = Locality(name="us", cells=frozenset(["us"]), new_org_cell="us")
de_locality = Locality(name="de", cells=frozenset(["de"]), new_org_cell="de")
st_locality = Locality(
    name="acme",
    cells=frozenset(["acme"]),
    new_org_cell="acme",
)


@control_silo_test
class UserUserRolesTest(APITestCase):
    endpoint = "sentry-api-0-user-regions"

    def setUp(self) -> None:
        super().setUp()
        self.user = self.create_user()

    @override_cells(cell_config)
    def test_get(self) -> None:
        self.login_as(user=self.user)
        self.create_organization(cell="us", owner=self.user)
        self.create_organization(cell="de", owner=self.user)
        self.create_organization(cell="acme", owner=self.user)

        response = self.get_response("me")
        assert response.status_code == 200
        assert "regions" in response.data
        assert response.data["regions"] == [
            st_locality.api_serialize(),
            de_locality.api_serialize(),
            us_locality.api_serialize(),
        ]

    @override_cells(cell_config)
    def test_get_only_memberships(self) -> None:
        self.login_as(user=self.user)
        other = self.create_user()
        self.create_organization(cell="acme", owner=other)
        self.create_organization(cell="de", owner=self.user)

        response = self.get_response("me")
        assert response.status_code == 200
        assert "regions" in response.data
        assert response.data["regions"] == [de_locality.api_serialize()]

    @override_cells(cell_config)
    def test_get_other_user_error(self) -> None:
        self.login_as(user=self.user)
        other = self.create_user()
        self.create_organization(cell="acme", owner=other)

        response = self.get_response(other.id)
        assert response.status_code == 403

    @override_cells(cell_config)
    def test_allow_superuser_to_query_all(self) -> None:
        superuser = self.create_user(is_superuser=True)
        self.login_as(user=superuser, superuser=True)

        test_user_1 = self.create_user()
        self.create_organization(cell="us", owner=test_user_1)
        self.create_organization(cell="de", owner=test_user_1)
        self.create_organization(cell="acme", owner=test_user_1)

        test_user_2 = self.create_user()
        response = self.get_response(test_user_1.id)
        assert response.status_code == 200
        assert "regions" in response.data
        assert response.data["regions"] == [
            st_locality.api_serialize(),
            de_locality.api_serialize(),
            us_locality.api_serialize(),
        ]

        response = self.get_response(test_user_2.id)
        assert response.status_code == 200
        assert "regions" in response.data
        assert response.data["regions"] == []

    @override_cells(cell_config)
    def test_get_for_user_with_auth_token(self) -> None:
        self.create_organization(cell="us", owner=self.user)
        self.create_organization(cell="de", owner=self.user)
        auth_token = self.create_user_auth_token(user=self.user, scope_list=["org:read"])
        response = self.get_success_response(
            "me", extra_headers={"HTTP_AUTHORIZATION": f"Bearer {auth_token.token}"}
        )
        assert "regions" in response.data
        assert response.data["regions"] == [
            de_locality.api_serialize(),
            us_locality.api_serialize(),
        ]

    @override_cells(cell_config)
    def test_limited_token_gets_only_regions_of_its_organizations(self) -> None:
        organization = self.create_organization(cell="us", owner=self.user)
        self.create_organization(cell="de", owner=self.user)
        auth_token = self.create_user_auth_token(
            user=self.user, scope_list=["org:read"], all_organizations=False
        )
        ApiTokenOrganization.objects.create(api_token=auth_token, organization_id=organization.id)

        response = self.get_success_response(
            "me", extra_headers={"HTTP_AUTHORIZATION": f"Bearer {auth_token.token}"}
        )

        assert response.data["regions"] == [us_locality.api_serialize()]

    @override_cells(cell_config)
    @override_settings(SEER_API_SHARED_SECRET=SECRET)
    def test_get_for_user_with_agent_token_error(self) -> None:
        organization = self.create_organization(cell="us", owner=self.user)
        bearer, _ = agent_token.encode_agent_token(
            user_id=self.user.id,
            organization_id=organization.id,
            scopes=["org:read"],
            session_id="user-regions",
        )

        with self.feature(agent_token.FEATURE_FLAG):
            response = self.get_response(
                "me", extra_headers={"HTTP_AUTHORIZATION": f"Bearer {bearer}"}
            )

        assert response.status_code == 403
        assert "insufficient_scope" not in response.get("WWW-Authenticate", "")

    @override_cells(cell_config)
    def test_get_other_user_with_auth_token_error(self) -> None:
        other_user = self.create_user()
        self.create_organization(cell="us", owner=other_user)
        self.create_organization(cell="de", owner=other_user)

        auth_token = self.create_user_auth_token(user=self.user, scope_list=["org:read"])
        self.get_error_response(
            other_user.id,
            extra_headers={"HTTP_AUTHORIZATION": f"Bearer {auth_token.token}"},
            status_code=403,
        )

    @override_cells(cell_config)
    def test_get_for_user_with_wrong_scopes_error(self) -> None:
        self.create_organization(cell="us", owner=self.user)
        self.create_organization(cell="de", owner=self.user)

        auth_token = self.create_user_auth_token(user=self.user, scope_list=["project:read"])
        self.get_error_response(
            "me",
            extra_headers={"HTTP_AUTHORIZATION": f"Bearer {auth_token.token}"},
            status_code=403,
        )

    @override_cells(cell_config)
    def test_get_for_user_with_no_auth(self) -> None:
        self.create_organization(cell="us", owner=self.user)
        self.create_organization(cell="de", owner=self.user)

        self.get_error_response("me", status_code=401)
        self.get_error_response(self.user.id, status_code=401)
