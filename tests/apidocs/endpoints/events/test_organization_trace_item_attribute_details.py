from django.test.client import RequestFactory
from django.urls import reverse

from fixtures.apidocs_test_case import APIDocsTestCase


class OrganizationTraceItemAttributeDetailsDocs(APIDocsTestCase):
    feature_flags = {
        "organizations:attribute-management": True,
        "organizations:ourlogs-enabled": True,
    }

    def setUp(self) -> None:
        self.login_as(user=self.user)
        self.url = reverse(
            "sentry-api-0-organization-trace-item-attribute-details",
            kwargs={"organization_id_or_slug": self.organization.slug},
        )

    def test_get(self) -> None:
        # `message` is always listed for logs, so it is found without stored logs.
        with self.feature(self.feature_flags):
            response = self.client.get(
                self.url,
                {
                    "attributeName": "message",
                    "attributeType": "string",
                    "dataset": "logs",
                    "statsPeriod": "1h",
                    "project": self.project.id,
                },
            )
        assert response.status_code == 200, response.content
        request = RequestFactory().get(self.url)

        self.validate_schema(request, response)
