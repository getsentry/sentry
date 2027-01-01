from django.test.client import RequestFactory
from django.urls import reverse

from fixtures.apidocs_test_case import APIDocsTestCase
from sentry.integrations.github.install_session import (
    InstallSessionStatus,
    create_install_session,
    finish,
)
from sentry.testutils.helpers.features import with_feature
from sentry.testutils.silo import control_silo_test


@control_silo_test
@with_feature("organizations:github-headless-install")
class GithubInstallSessionDocs(APIDocsTestCase):
    def setUp(self) -> None:
        self.organization = self.create_organization(owner=self.user)
        self.login_as(user=self.user)

    def test_post(self) -> None:
        url = reverse(
            "sentry-api-0-organization-github-install-sessions", args=[self.organization.slug]
        )
        data = {"githubOrg": "octo-org"}

        response = self.client.post(url, data)
        assert response.status_code == 201
        self.validate_schema(RequestFactory().post(url, data), response)

    def test_get(self) -> None:
        session = create_install_session(
            organization_id=self.organization.id,
            creator_id=self.user.id,
            created_by_agent=False,
            github_org="octo-org",
        )
        url = reverse(
            "sentry-api-0-organization-github-install-session-details",
            args=[self.organization.slug, session.id],
        )

        response = self.client.get(url)
        assert response.data["status"] == "pending"
        self.validate_schema(RequestFactory().get(url), response)

        assert finish(session, InstallSessionStatus.FAILED, detail="Something went wrong.")
        response = self.client.get(url)
        assert response.data["status"] == "failed"
        self.validate_schema(RequestFactory().get(url), response)
