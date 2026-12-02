from django.test.client import RequestFactory

from fixtures.apidocs_test_case import APIDocsTestCase


class ProjectIssuesDocs(APIDocsTestCase):
    def setUp(self) -> None:
        self.group_id = self.create_event("a").group_id
        self.create_event("b")

        self.url = f"/api/0/projects/{self.project.organization.slug}/{self.project.slug}/issues/"

        self.login_as(user=self.user)

    def test_get(self) -> None:
        response = self.client.get(self.url)
        request = RequestFactory().get(self.url)

        self.validate_schema(request, response)

    def test_commit_resolution_responses(self) -> None:
        repo = self.create_repo(project=self.project)
        commit = self.create_commit(project=self.project, repo=repo)
        update_url = f"/api/0/organizations/{self.organization.slug}/issues/?id={self.group_id}"
        data = {
            "status": "resolved",
            "statusDetails": {"inCommit": {"commit": commit.key, "repository": repo.name}},
        }
        update_response = self.client.put(update_url, data)

        self.validate_schema(RequestFactory().put(update_url, data), update_response)
        assert update_response.data["statusDetails"]["inCommit"]["id"] == commit.key

        url = f"{self.url}?query=is:resolved"
        response = self.client.get(url)
        request = RequestFactory().get(url)

        self.validate_schema(request, response)
        assert response.data[0]["statusDetails"]["inCommit"]["id"] == commit.key

    def test_put(self) -> None:
        data = {"isPublic": False, "status": "unresolved", "statusDetails": {}}
        response = self.client.put(self.url, data)
        request = RequestFactory().put(self.url, data)

        self.validate_schema(request, response)

    def test_delete(self) -> None:
        response = self.client.delete(self.url)
        request = RequestFactory().delete(self.url)

        self.validate_schema(request, response)
