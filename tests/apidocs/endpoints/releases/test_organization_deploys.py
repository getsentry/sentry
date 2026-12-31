from django.test.client import RequestFactory
from django.urls import reverse

from fixtures.apidocs_test_case import APIDocsTestCase
from sentry.models.deploy import Deploy
from sentry.testutils.helpers.datetime import before_now


class OrganizationDeploysDocs(APIDocsTestCase):
    def setUp(self) -> None:
        project = self.create_project(name="foo")
        release = self.create_release(project=project, version="1")
        environment = self.create_environment(name="production", project=project)

        Deploy.objects.create(
            organization_id=project.organization_id,
            release=release,
            environment_id=environment.id,
            date_started=before_now(days=1, minutes=5),
            date_finished=before_now(days=1),
            name="Deploy 1",
            url="https://ci.example.com/deploys/1",
            user_agent="sentry-cli/2.58.2",
        )
        Deploy.objects.create(
            organization_id=project.organization_id,
            release=release,
            environment_id=environment.id,
        )

        self.url = reverse(
            "sentry-api-0-organization-deploys",
            kwargs={"organization_id_or_slug": project.organization.slug},
        )

        self.login_as(user=self.user)

    def test_get(self) -> None:
        response = self.client.get(self.url)
        request = RequestFactory().get(self.url)

        assert len(response.data) == 2
        self.validate_schema(request, response)
