from django.test import override_settings
from django.urls import include, re_path

from sentry.api.endpoints.demo_api_findings import DemoApiFindingsEndpoint
from sentry.testutils.cases import APITestCase

# the endpoint isn't in the API's urls.py, so the tests route it themselves
urlpatterns = [
    re_path(
        r"^api/0/organizations/(?P<organization_id_or_slug>[^/]+)/demo-api-findings/$",
        DemoApiFindingsEndpoint.as_view(),
        name="demo-api-findings",
    ),
    re_path("", include("sentry.conf.urls")),
]


@override_settings(ROOT_URLCONF=__name__)
class DemoApiFindingsGetTest(APITestCase):
    endpoint = "demo-api-findings"

    def setUp(self) -> None:
        super().setUp()
        self.login_as(self.user)

    def test_cursor_defaults_to_blank(self) -> None:
        response = self.get_success_response(self.organization.slug, status_code=204)
        assert response["X-Demo-Cursor"] == ""

        response = self.get_success_response(self.organization.slug, cursor="", status_code=204)
        assert response["X-Demo-Cursor"] == ""

    def test_cursor_keeps_whitespace(self) -> None:
        response = self.get_success_response(
            self.organization.slug, cursor="  0:100:0 ", status_code=204
        )
        assert response["X-Demo-Cursor"] == "  0:100:0 "

    def test_cursor_uses_last_repeated_value(self) -> None:
        response = self.get_success_response(
            self.organization.slug, cursor=["first", "last"], status_code=204
        )
        assert response["X-Demo-Cursor"] == "last"

    def test_cursor_rejects_null_character(self) -> None:
        response = self.get_error_response(self.organization.slug, cursor="a\x00b", status_code=400)
        assert response.data == {"cursor": ["Null characters are not allowed."]}

    def test_invalid_per_page(self) -> None:
        response = self.get_error_response(
            self.organization.slug, per_page=0, cursor="0:100:0", status_code=400
        )
        assert set(response.data) == {"per_page"}


@override_settings(ROOT_URLCONF=__name__)
class DemoApiFindingsPostTest(APITestCase):
    endpoint = "demo-api-findings"
    method = "post"

    def setUp(self) -> None:
        super().setUp()
        self.login_as(self.user)

    def test_valid_name(self) -> None:
        self.get_success_response(self.organization.slug, name="demo", status_code=204)

    def test_invalid_name(self) -> None:
        for params in ({}, {"name": ""}, {"name": None}, {"name": ["demo"]}):
            response = self.get_error_response(self.organization.slug, status_code=400, **params)
            assert set(response.data) == {"name"}

    def test_body_is_not_an_object(self) -> None:
        response = self.get_error_response(
            self.organization.slug, raw_data='["demo"]', status_code=400
        )
        assert set(response.data) == {"non_field_errors"}
