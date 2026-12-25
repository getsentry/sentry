from sentry.constants import ObjectStatus
from sentry.integrations.models.repository_project_path_config import (
    RepositoryProjectPathConfig,
)
from sentry.models.projectrepository import ProjectRepository, ProjectRepositorySource
from sentry.models.repository import Repository
from sentry.seer.models.project_repository import SeerProjectRepository
from sentry.seer.scm_connect import SCM_CONNECT_HEADER
from sentry.silo.base import SiloMode
from sentry.testutils.cases import APITestCase
from sentry.testutils.silo import assume_test_silo_mode


class ProjectRepoPostTest(APITestCase):
    endpoint = "sentry-api-0-project-repo"
    method = "post"

    def setUp(self) -> None:
        super().setUp()
        self.login_as(self.user)
        self.repo = Repository.objects.create(
            organization_id=self.organization.id,
            name="getsentry/sentry",
            provider="integrations:github",
            external_id="123",
        )

    def test_creates_link(self) -> None:
        response = self.get_success_response(
            self.organization.slug,
            self.project.slug,
            repositoryId=self.repo.id,
            status_code=201,
        )
        assert response.data["repositoryId"] == str(self.repo.id)
        assert response.data["projectId"] == str(self.project.id)
        assert response.data["created"] is True

        pr = ProjectRepository.objects.get(project=self.project, repository=self.repo)
        assert pr.source == ProjectRepositorySource.SCM_ONBOARDING

    def test_idempotent(self) -> None:
        ProjectRepository.objects.create(
            project=self.project,
            repository=self.repo,
            source=ProjectRepositorySource.MANUAL,
        )

        response = self.get_success_response(
            self.organization.slug,
            self.project.slug,
            repositoryId=self.repo.id,
            status_code=200,
        )
        assert response.data["created"] is False
        assert response.data["source"] == "manual"
        assert (
            ProjectRepository.objects.filter(project=self.project, repository=self.repo).count()
            == 1
        )

    def test_creates_link_from_cli(self) -> None:
        response = self.get_success_response(
            self.organization.slug,
            self.project.slug,
            repositoryId=self.repo.id,
            source="cli",
            status_code=201,
        )
        assert response.data["source"] == "cli"

        pr = ProjectRepository.objects.get(project=self.project, repository=self.repo)
        assert pr.source == ProjectRepositorySource.CLI

    def test_cli_upgrades_weaker_link(self) -> None:
        ProjectRepository.objects.create(
            project=self.project,
            repository=self.repo,
            source=ProjectRepositorySource.AUTO_EVENT,
        )

        response = self.get_success_response(
            self.organization.slug,
            self.project.slug,
            repositoryId=self.repo.id,
            source="cli",
            status_code=200,
        )
        assert response.data["source"] == "cli"

    def test_cli_keeps_stronger_link(self) -> None:
        ProjectRepository.objects.create(
            project=self.project,
            repository=self.repo,
            source=ProjectRepositorySource.MANUAL,
        )

        response = self.get_success_response(
            self.organization.slug,
            self.project.slug,
            repositoryId=self.repo.id,
            source="cli",
            status_code=200,
        )
        assert response.data["source"] == "manual"

    def test_rejects_other_sources(self) -> None:
        self.get_error_response(
            self.organization.slug,
            self.project.slug,
            repositoryId=self.repo.id,
            source="manual",
            status_code=400,
        )

    def test_repo_not_found(self) -> None:
        self.get_error_response(
            self.organization.slug,
            self.project.slug,
            repositoryId=999999,
            status_code=404,
        )

    def test_repo_from_other_org(self) -> None:
        other_org = self.create_organization()
        other_repo = Repository.objects.create(
            organization_id=other_org.id,
            name="other/repo",
            provider="integrations:github",
            external_id="456",
        )

        self.get_error_response(
            self.organization.slug,
            self.project.slug,
            repositoryId=other_repo.id,
            status_code=404,
        )

    def test_inactive_repo(self) -> None:
        self.repo.status = ObjectStatus.HIDDEN
        self.repo.save()

        self.get_error_response(
            self.organization.slug,
            self.project.slug,
            repositoryId=self.repo.id,
            status_code=404,
        )

    def test_missing_repository_id(self) -> None:
        self.get_error_response(
            self.organization.slug,
            self.project.slug,
            status_code=400,
        )


class ProjectRepoGetTest(APITestCase):
    endpoint = "sentry-api-0-project-repo"
    method = "get"

    def setUp(self) -> None:
        super().setUp()
        self.login_as(self.user)
        self.integration, _ = self.create_provider_integration_for(
            self.organization, self.user, provider="github", name="GitHub", external_id="gh-1"
        )
        self.repo = Repository.objects.create(
            organization_id=self.organization.id,
            name="getsentry/sentry",
            provider="integrations:github",
            external_id="123",
            integration_id=self.integration.id,
        )

    def test_empty(self) -> None:
        response = self.get_success_response(self.organization.slug, self.project.slug)
        assert response.data == []
        # Source control is connected, so connecting it wouldn't fill the list.
        assert SCM_CONNECT_HEADER not in response

    def test_empty_without_source_control(self) -> None:
        with assume_test_silo_mode(SiloMode.CONTROL):
            self.integration.update(status=ObjectStatus.DISABLED)

        response = self.get_success_response(self.organization.slug, self.project.slug)

        assert response.data == []
        assert response[SCM_CONNECT_HEADER] == "no_scm_integration"

    def test_returns_linked_repo_without_count(self) -> None:
        ProjectRepository.objects.create(
            project=self.project,
            repository=self.repo,
            source=ProjectRepositorySource.MANUAL,
        )

        response = self.get_success_response(self.organization.slug, self.project.slug)

        assert len(response.data) == 1
        row = response.data[0]
        assert row["repoName"] == "getsentry/sentry"
        assert row["providerKey"] == "github"
        assert row["source"] == "manual"
        assert row["externalId"] == "123"
        assert row["integrationId"] == str(self.integration.id)
        assert "mappingCount" not in row

    def test_include_mapping_count_zero(self) -> None:
        ProjectRepository.objects.create(
            project=self.project,
            repository=self.repo,
            source=ProjectRepositorySource.MANUAL,
        )

        response = self.get_success_response(
            self.organization.slug,
            self.project.slug,
            qs_params={"includeMappingCount": "1"},
        )

        assert len(response.data) == 1
        assert response.data[0]["mappingCount"] == 0

    def test_include_mapping_count_with_mappings(self) -> None:
        integration, org_integration = self.create_provider_integration_for(
            self.organization, self.user, provider="github", name="GitHub", external_id="gh-2"
        )
        repo_b = Repository.objects.create(
            organization_id=self.organization.id,
            name="getsentry/relay",
            provider="integrations:github",
            external_id="456",
            integration_id=integration.id,
        )

        # repo A: 2 mappings, repo B: 1 mapping; a third repo on another project must not appear
        other_project = self.create_project(organization=self.organization)
        other_repo = Repository.objects.create(
            organization_id=self.organization.id,
            name="getsentry/other",
            provider="integrations:github",
            external_id="789",
        )
        ProjectRepository.objects.create(
            project=other_project, repository=other_repo, source=ProjectRepositorySource.MANUAL
        )

        self.create_code_mapping(
            project=self.project,
            repo=self.repo,
            organization_integration=org_integration,
            stack_root="src/",
        )
        self.create_code_mapping(
            project=self.project,
            repo=self.repo,
            organization_integration=org_integration,
            stack_root="tests/",
        )
        self.create_code_mapping(
            project=self.project,
            repo=repo_b,
            organization_integration=org_integration,
        )

        response = self.get_success_response(
            self.organization.slug,
            self.project.slug,
            qs_params={"includeMappingCount": "1"},
        )

        assert len(response.data) == 2
        by_name = {row["repoName"]: row for row in response.data}
        assert by_name["getsentry/sentry"]["mappingCount"] == 2
        assert by_name["getsentry/relay"]["mappingCount"] == 1

    def test_excludes_inactive_repos(self) -> None:
        ProjectRepository.objects.create(
            project=self.project,
            repository=self.repo,
            source=ProjectRepositorySource.MANUAL,
        )
        self.repo.status = ObjectStatus.HIDDEN
        self.repo.save()

        response = self.get_success_response(self.organization.slug, self.project.slug)
        assert response.data == []

    def _link_integrationless_repo(self) -> Repository:
        repo = Repository.objects.create(
            organization_id=self.organization.id,
            name="getsentry/orphaned",
            provider="integrations:github",
            external_id="999",
        )
        ProjectRepository.objects.create(
            project=self.project, repository=repo, source=ProjectRepositorySource.MANUAL
        )
        return repo

    def test_seer_leaves_out_repo_without_integration(self) -> None:
        ProjectRepository.objects.create(
            project=self.project, repository=self.repo, source=ProjectRepositorySource.MANUAL
        )
        self._link_integrationless_repo()

        response = self.get_success_response(
            self.organization.slug,
            self.project.slug,
            extra_headers={"HTTP_X_SEER_REFERRER": "seer-agent"},
        )

        assert [row["repoName"] for row in response.data] == ["getsentry/sentry"]

    def test_user_still_sees_repo_without_integration(self) -> None:
        self._link_integrationless_repo()

        response = self.get_success_response(self.organization.slug, self.project.slug)

        assert [row["repoName"] for row in response.data] == ["getsentry/orphaned"]


class ProjectRepoDeleteTest(APITestCase):
    endpoint = "sentry-api-0-project-repo-details"
    method = "delete"

    def setUp(self) -> None:
        super().setUp()
        self.login_as(self.user)
        self.repo = self.create_repo(name="getsentry/sentry", provider="integrations:github")
        self.link = self.create_project_repository(
            repository=self.repo, source=ProjectRepositorySource.CLI
        )

    def test_removes_only_the_link(self) -> None:
        other_link = self.create_project_repository(
            project=self.create_project(organization=self.organization), repository=self.repo
        )

        self.get_success_response(
            self.organization.slug, self.project.slug, self.repo.id, status_code=204
        )

        assert not ProjectRepository.objects.filter(id=self.link.id).exists()
        assert ProjectRepository.objects.filter(id=other_link.id).exists()
        assert Repository.objects.filter(id=self.repo.id).exists()

    def test_not_linked(self) -> None:
        other_project = self.create_project(organization=self.organization)

        self.get_error_response(
            self.organization.slug, other_project.slug, self.repo.id, status_code=404
        )

        assert ProjectRepository.objects.filter(id=self.link.id).exists()

    def test_keeps_link_with_code_mappings(self) -> None:
        mapping = self.create_code_mapping(repo=self.repo)

        response = self.get_error_response(
            self.organization.slug, self.project.slug, self.repo.id, status_code=409
        )

        assert response.data["detail"] == "The link has code mappings. Delete them first."
        assert RepositoryProjectPathConfig.objects.filter(id=mapping.id).exists()

    def test_keeps_link_with_seer_settings(self) -> None:
        settings = self.create_seer_project_repository(repository=self.repo)

        self.get_error_response(
            self.organization.slug, self.project.slug, self.repo.id, status_code=409
        )

        assert SeerProjectRepository.objects.filter(id=settings.id).exists()

    def _delete_with_scope(self, scope: str) -> int:
        with assume_test_silo_mode(SiloMode.CONTROL):
            token = self.create_user_auth_token(user=self.user, scope_list=[scope])
            self.client.logout()
        return self.get_response(
            self.organization.slug,
            self.project.slug,
            self.repo.id,
            extra_headers={"HTTP_AUTHORIZATION": f"Bearer {token.token}"},
        ).status_code

    def test_project_write_can_unlink(self) -> None:
        assert self._delete_with_scope("project:write") == 204

    def test_project_read_cannot_unlink(self) -> None:
        assert self._delete_with_scope("project:read") == 403
        assert ProjectRepository.objects.filter(id=self.link.id).exists()
