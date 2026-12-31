from django.test.client import RequestFactory
from django.urls import reverse

from fixtures.apidocs_test_case import APIDocsTestCase


class OrganizationSdkDefaultsDocsTest(APIDocsTestCase):
    def setUp(self) -> None:
        self.url = reverse(
            "sentry-api-0-organization-sdk-defaults",
            kwargs={"organization_id_or_slug": self.organization.slug},
        )
        self.login_as(user=self.user)

    def test_get(self) -> None:
        response = self.client.get(self.url)
        assert response.status_code == 200, response.content
        request = RequestFactory().get(self.url)

        self.validate_schema(request, response)
