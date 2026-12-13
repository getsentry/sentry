from django.urls import reverse
from rest_framework import status
from rest_framework.response import Response

from sentry.api.serializers import serialize
from sentry.integrations.api.endpoints.organization_code_mappings import (
    INVALID_SOURCE_ROOT_ERROR_MESSAGE,
)
from sentry.integrations.models.repository_project_path_config import RepositoryProjectPathConfig
from sentry.models.projectrepository import ProjectRepository, ProjectRepositorySource
from sentry.models.repository import Repository
from sentry.testutils.cases import APITestCase


class OrganizationCodeMappingDetailsTest(APITestCase):
    endpoint = "sentry-api-0-organization-code-mapping-details"

    def setUp(self) -> None:
        super().setUp()

        self.login_as(user=self.user)
        self.user2 = self.create_user("nisanthan@sentry.io", is_superuser=False)
        self.org = self.create_organization(owner=self.user, name="baz")
        self.org.flags.allow_joinleave = False
        self.org.save()
        self.team = self.create_team(organization=self.org, name="Mariachi Band")
        self.team2 = self.create_team(
            organization=self.org,
            name="Ecosystem",
        )
        self.create_member(
            organization=self.org,
            user=self.user2,
            has_global_access=False,
            teams=[self.team, self.team2],
        )
        self.project = self.create_project(organization=self.org, teams=[self.team], name="Bengal")
        self.project2 = self.create_project(organization=self.org, teams=[self.team2], name="Tiger")
        self.integration, self.org_integration = self.create_provider_integration_for(
            self.org, self.user, provider="github", name="Example", external_id="abcd"
        )
        self.repo = Repository.objects.create(
            name="example", organization_id=self.org.id, integration_id=self.integration.id
        )
        self.project_repo, _ = ProjectRepository.objects.get_or_create(
            project=self.project,
            repository=self.repo,
            defaults={"source": ProjectRepositorySource.MANUAL},
        )
        self.config = RepositoryProjectPathConfig.objects.create(
            organization_integration_id=self.org_integration.id,
            integration_id=self.org_integration.integration_id,
            organization_id=self.org_integration.organization_id,
            stack_root="/stack/root",
            source_root="/source/root",
            default_branch="master",
            project_repository=self.project_repo,
        )

        self.url = reverse(
            self.endpoint,
            args=[self.org.slug, self.config.id],
        )

    def make_put(self, data: dict[str, object]) -> Response:
        # reconstruct the original object
        config_data = serialize(self.config, self.user)
        response: Response = self.client.put(
            self.url,
            {**config_data, **data, "repositoryId": self.repo.id},
        )
        return response

    def test_non_project_member_permissions(self) -> None:
        non_member = self.create_user()
        non_member_om = self.create_member(organization=self.org, user=non_member)
        self.login_as(user=non_member)

        response = self.client.put(self.url, {"sourceRoot": ""})
        assert response.status_code == status.HTTP_403_FORBIDDEN

        response = self.make_put({"sourceRoot": "newRoot"})
        assert response.status_code == status.HTTP_403_FORBIDDEN

        response = self.client.delete(self.url)
        assert response.status_code == status.HTTP_403_FORBIDDEN

        self.create_team_membership(team=self.team, member=non_member_om)

        response = self.make_put({"projectId": self.project2.id, "sourceRoot": "newRoot"})
        assert response.status_code == status.HTTP_403_FORBIDDEN

        response = self.make_put({"sourceRoot": "newRoot"})
        assert response.status_code == status.HTTP_200_OK

        # Needed for DELETE on OrganizationIntegrationsLoosePermission
        non_member_om.update(role="admin")

        response = self.client.delete(self.url)
        assert response.status_code == status.HTTP_204_NO_CONTENT

    def test_basic_delete(self) -> None:
        resp = self.client.delete(self.url)
        assert resp.status_code == 204
        assert not RepositoryProjectPathConfig.objects.filter(id=str(self.config.id)).exists()

    def test_delete_with_non_integer_config_id(self) -> None:
        url = reverse(self.endpoint, args=[self.org.slug, "invalid"])

        resp = self.client.delete(url)

        assert resp.status_code == 404

    def test_basic_edit(self) -> None:
        resp = self.make_put({"sourceRoot": "newRoot"})
        assert resp.status_code == 200
        assert resp.data["id"] == str(self.config.id)
        assert resp.data["sourceRoot"] == "newRoot"

    def test_edit_branch_with_same_roots_in_another_repo(self) -> None:
        repo2 = Repository.objects.create(
            name="example2", organization_id=self.org.id, integration_id=self.integration.id
        )
        project_repo2 = ProjectRepository.objects.create(
            project=self.project, repository=repo2, source=ProjectRepositorySource.MANUAL
        )
        RepositoryProjectPathConfig.objects.create(
            organization_integration_id=self.org_integration.id,
            integration_id=self.org_integration.integration_id,
            organization_id=self.org_integration.organization_id,
            stack_root=self.config.stack_root,
            source_root=self.config.source_root,
            default_branch="main",
            project_repository=project_repo2,
        )

        resp = self.make_put({"defaultBranch": "main"})

        assert resp.status_code == 200, resp.content
        self.config.refresh_from_db()
        assert self.config.default_branch == "main"

    def test_edit_rejects_same_roots_in_same_repo(self) -> None:
        RepositoryProjectPathConfig.objects.create(
            organization_integration_id=self.org_integration.id,
            integration_id=self.org_integration.integration_id,
            organization_id=self.org_integration.organization_id,
            stack_root="/other/stack",
            source_root="/other/source",
            default_branch="master",
            project_repository=self.project_repo,
        )

        resp = self.make_put({"stackRoot": "/other/stack", "sourceRoot": "/other/source"})

        assert resp.status_code == 400
        self.config.refresh_from_db()
        assert self.config.stack_root == "/stack/root"

    def test_edit_rejects_unsafe_source_root(self) -> None:
        resp = self.make_put({"sourceRoot": "../config"})

        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert resp.data == {"sourceRoot": [INVALID_SOURCE_ROOT_ERROR_MESSAGE]}
        self.config.refresh_from_db()
        assert self.config.source_root == "/source/root"

    def test_edit_with_out_of_range_config_id(self) -> None:
        url = reverse(self.endpoint, args=[self.org.slug, "999999999999999999999"])

        resp = self.client.put(url)

        assert resp.status_code == 404

    def test_edit_rejects_missing_required_fields(self) -> None:
        resp = self.client.put(self.url, {"sourceRoot": ""})

        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert resp.data == {
            "projectId": ["This field is required."],
            "repositoryId": ["This field is required."],
            "stackRoot": ["This field is required."],
        }

    def test_edit_snake_case_project_id_is_access_checked(self) -> None:
        member = self.create_user()
        self.create_member(
            organization=self.org, user=member, has_global_access=False, teams=[self.team]
        )
        self.login_as(user=member)

        # every key is snake_case so `projectId` never appears in the body, but the
        # serializer still reads it as project_id and would move the mapping
        resp = self.client.put(
            self.url,
            {
                "repository_id": self.repo.id,
                "project_id": self.project2.id,
                "stack_root": "/stack/root",
                "source_root": "/source/root",
                "default_branch": "master",
            },
        )

        assert resp.status_code == status.HTTP_403_FORBIDDEN
        self.config.refresh_from_db()
        assert self.config.project_repository.project_id == self.project.id

    def test_basic_edit_from_member_permissions(self) -> None:
        self.login_as(user=self.user2)
        resp = self.make_put({"sourceRoot": "newRoot"})
        assert resp.status_code == 200

    def test_delete_with_existing_codeowners(self) -> None:
        self.create_codeowners(project=self.project, code_mapping=self.config)
        resp = self.client.delete(self.url)
        assert resp.status_code == 409
        assert (
            resp.data
            == "Cannot delete Code Mapping. Must delete Code Owner that uses this mapping first."
        )
        assert RepositoryProjectPathConfig.objects.filter(id=str(self.config.id)).exists()

    def test_delete_another_orgs_code_mapping(self) -> None:
        invalid_user = self.create_user()
        invalid_organization = self.create_organization(owner=invalid_user)
        self.login_as(user=invalid_user)
        url = reverse(
            self.endpoint,
            args=[invalid_organization.slug, self.config.id],
        )
        resp = self.client.delete(url)
        assert resp.status_code == 404
