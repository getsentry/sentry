from django.test.client import RequestFactory

from fixtures.apidocs_test_case import APIDocsTestCase


class GroupRelatedDocs(APIDocsTestCase):
    def setUp(self) -> None:
        self.create_event("a", message="oh no")
        event = self.create_event("b", message="oh no", fingerprint=["other"])

        self.url = f"/api/0/organizations/{self.organization.slug}/issues/{event.group_id}/related/"

        self.login_as(user=self.user)

    def test_get(self) -> None:
        response = self.client.get(self.url)
        request = RequestFactory().get(self.url)

        assert response.data["data"], "expected the other issue, matched by title"
        self.validate_schema(request, response)
