from django.urls import reverse
from rest_framework.response import Response

from sentry.integrations.api.endpoints.organization_code_mappings import (
    BRANCH_NAME_ERROR_MESSAGE,
    INVALID_SOURCE_ROOT_ERROR_MESSAGE,
)
from sentry.models.projectrepository import ProjectRepository
from sentry.models.repository import Repository
from sentry.testutils.cases import APITestCase


class OrganizationCodeMappingsTest(APITestCase):
    def setUp(self) -> None:
        super().setUp()

        self.login_as(user=self.user)
        self.user2 = self.create_user("nisanthan@sentry.io", is_superuser=False)
        self.team = self.create_team(
            organization=self.organization, name="Mariachi Band", members=[self.user]
        )
        self.team2 = self.create_team(
            organization=self.organization,
            name="Ecosystem",
        )
        self.create_member(
            organization=self.organization,
            user=self.user2,
            has_global_access=False,
            teams=[self.team2],
        )
        self.project1 = self.create_project(
            organization=self.organization, teams=[self.team], name="Bengal"
        )
        self.project2 = self.create_project(
            organization=self.organization, teams=[self.team, self.team2], name="Tiger"
        )
        self.repo1 = Repository.objects.create(
            name="example", organization_id=self.organization.id, integration_id=self.integration.id
        )
        self.url = reverse(
            "sentry-api-0-organization-code-mappings",
            args=[self.organization.slug],
        )

    def make_post(self, data: dict[str, object] | None = None) -> Response:
        config_data = {
            "repositoryId": self.repo1.id,
            "projectId": self.project1.id,
            "stackRoot": "/stack/root",
            "sourceRoot": "/source/root",
            "defaultBranch": "master",
            "integrationId": self.integration.id,
        }
        if data:
            config_data.update(data)
        response: Response = self.client.post(self.url, data=config_data, format="json")
        return response

    def test_basic_get_with_integrationId(self) -> None:
        path_config1 = self.create_code_mapping(
            project=self.project1,
            repo=self.repo1,
            stack_root="stack/root",
            source_root="source/root",
        )
        path_config2 = self.create_code_mapping(
            project=self.project2,
            repo=self.repo1,
            stack_root="another/path",
            source_root="hey/there",
        )

        url_path = f"{self.url}?integrationId={self.integration.id}"
        response = self.client.get(url_path, format="json")

        assert response.status_code == 200, response.content

        assert response.data[0] == {
            "automaticallyGenerated": False,
            "hasCodeOwner": False,
            "id": str(path_config1.id),
            "projectId": str(self.project1.id),
            "projectSlug": self.project1.slug,
            "repoId": str(self.repo1.id),
            "repoName": self.repo1.name,
            "provider": {
                "aspects": {},
                "features": [
                    "codeowners",
                    "commits",
                    "issue-basic",
                    "issue-sync",
                    "stacktrace-link",
                ],
                "name": "GitHub",
                "canDisable": False,
                "key": "github",
                "slug": "github",
                "canAdd": True,
            },
            "integrationId": str(self.integration.id),
            "stackRoot": "stack/root",
            "sourceRoot": "source/root",
            "defaultBranch": "master",
        }

        assert response.data[1] == {
            "automaticallyGenerated": False,
            "hasCodeOwner": False,
            "id": str(path_config2.id),
            "projectId": str(self.project2.id),
            "projectSlug": self.project2.slug,
            "repoId": str(self.repo1.id),
            "repoName": self.repo1.name,
            "provider": {
                "aspects": {},
                "features": [
                    "codeowners",
                    "commits",
                    "issue-basic",
                    "issue-sync",
                    "stacktrace-link",
                ],
                "name": "GitHub",
                "canDisable": False,
                "key": "github",
                "slug": "github",
                "canAdd": True,
            },
            "integrationId": str(self.integration.id),
            "stackRoot": "another/path",
            "sourceRoot": "hey/there",
            "defaultBranch": "master",
        }

    def test_basic_get_with_projectId(self) -> None:
        path_config1 = self.create_code_mapping(
            project=self.project1,
            repo=self.repo1,
            stack_root="stack/root",
            source_root="source/root",
            default_branch="master",
        )

        url_path = f"{self.url}?project={self.project1.id}"
        response = self.client.get(url_path, format="json")

        assert response.status_code == 200, response.content

        assert response.data[0] == {
            "automaticallyGenerated": False,
            "hasCodeOwner": False,
            "id": str(path_config1.id),
            "projectId": str(self.project1.id),
            "projectSlug": self.project1.slug,
            "repoId": str(self.repo1.id),
            "repoName": self.repo1.name,
            "provider": {
                "aspects": {},
                "features": [
                    "codeowners",
                    "commits",
                    "issue-basic",
                    "issue-sync",
                    "stacktrace-link",
                ],
                "name": "GitHub",
                "canDisable": False,
                "key": "github",
                "slug": "github",
                "canAdd": True,
            },
            "integrationId": str(self.integration.id),
            "stackRoot": "stack/root",
            "sourceRoot": "source/root",
            "defaultBranch": "master",
        }

    def test_has_code_owner_reflects_linked_codeowners(self) -> None:
        mapping_with = self.create_code_mapping(
            project=self.project1,
            repo=self.repo1,
            stack_root="with/owner",
            source_root="src/owner",
            default_branch="master",
        )
        mapping_without = self.create_code_mapping(
            project=self.project1,
            repo=self.repo1,
            stack_root="without/owner",
            source_root="src/no-owner",
            default_branch="master",
        )
        self.create_codeowners(project=self.project1, code_mapping=mapping_with)

        url_path = f"{self.url}?integrationId={self.integration.id}"
        response = self.client.get(url_path, format="json")

        assert response.status_code == 200, response.content
        by_id = {item["id"]: item for item in response.data}
        assert by_id[str(mapping_with.id)]["hasCodeOwner"] is True
        assert by_id[str(mapping_without.id)]["hasCodeOwner"] is False

    def test_basic_get_with_no_integrationId_and_projectId(self) -> None:
        self.create_code_mapping(
            project=self.project1,
            repo=self.repo1,
            stack_root="stack/root",
            source_root="source/root",
            default_branch="master",
        )
        self.create_code_mapping(
            project=self.project2,
            repo=self.repo1,
            stack_root="another/path",
            source_root="hey/there",
        )

        url_path = f"{self.url}"
        response = self.client.get(url_path, format="json")

        assert response.status_code == 200, response.content
        assert len(response.data) == 2

    def test_basic_get_with_invalid_integrationId(self) -> None:
        url_path = f"{self.url}?integrationId=999999999"
        response = self.client.get(url_path, format="json")

        assert response.status_code == 404, response.content

    def test_basic_get_with_invalid_projectId(self) -> None:
        url_path = f"{self.url}?project=999999999"
        response = self.client.get(url_path, format="json")

        assert response.status_code == 403, response.content

    def test_basic_get_with_projectId_minus_1(self) -> None:
        self.login_as(user=self.user2)
        self.organization.flags.allow_joinleave = False
        self.organization.save()
        self.create_code_mapping(
            project=self.project1,
            repo=self.repo1,
            stack_root="stack/root",
            source_root="source/root",
            default_branch="master",
        )
        self.create_code_mapping(
            project=self.project2,
            repo=self.repo1,
            stack_root="another/path",
            source_root="hey/there",
        )
        url_path = f"{self.url}?projectId=-1"
        response = self.client.get(url_path, format="json")

        assert response.status_code == 200, response.content
        assert len(response.data) == 1

    def test_basic_post_with_valid_integrationId(self) -> None:
        response = self.make_post()
        assert response.status_code == 201, response.content
        assert response.data == {
            "automaticallyGenerated": False,
            "hasCodeOwner": False,
            "id": str(response.data["id"]),
            "projectId": str(self.project1.id),
            "projectSlug": self.project1.slug,
            "repoId": str(self.repo1.id),
            "repoName": self.repo1.name,
            "provider": {
                "aspects": {},
                "features": [
                    "codeowners",
                    "commits",
                    "issue-basic",
                    "issue-sync",
                    "stacktrace-link",
                ],
                "name": "GitHub",
                "canDisable": False,
                "key": "github",
                "slug": "github",
                "canAdd": True,
            },
            "integrationId": str(self.integration.id),
            "stackRoot": "/stack/root",
            "sourceRoot": "/source/root",
            "defaultBranch": "master",
        }
        assert ProjectRepository.objects.filter(
            project=self.project1, repository=self.repo1
        ).exists()

    def test_basic_post_with_snake_case_keys(self) -> None:
        # The keys the published schema documents.
        response = self.client.post(
            self.url,
            data={
                "repository_id": self.repo1.id,
                "project_id": self.project1.id,
                "stack_root": "/stack/root",
                "source_root": "/source/root",
                "default_branch": "master",
                "integration_id": self.integration.id,
            },
            format="json",
        )
        assert response.status_code == 201, response.content
        assert response.data["projectId"] == str(self.project1.id)
        assert response.data["integrationId"] == str(self.integration.id)

    def test_basic_post_from_member_permissions(self) -> None:
        self.login_as(user=self.user2)
        response = self.make_post()
        assert response.status_code == 201, response.content

    def test_basic_post_from_non_member_permissions(self) -> None:
        # disable open membership => no project level access
        # user2 is not in a team1 that has access to project1
        self.organization.flags.allow_joinleave = False
        self.organization.save()
        self.login_as(user=self.user2)
        response = self.make_post()
        assert response.status_code == 403, response.content

    def test_basic_post_with_invalid_integrationId(self) -> None:
        response = self.make_post({"integrationId": 999999999})
        assert response.status_code == 404, response.content

    def test_basic_post_with_no_integrationId(self) -> None:
        response = self.make_post({"integrationId": None})
        assert response.status_code == 400, response.content
        assert response.data == "Missing param: integrationId"

    def test_empty_roots_post(self) -> None:
        response = self.make_post({"stackRoot": "", "sourceRoot": ""})
        assert response.status_code == 201, response.content

    def test_invalid_project_id(self) -> None:
        response = self.make_post({"projectId": "dogs_are_great"})
        assert response.status_code == 400, response.content
        assert response.data == "Invalid projectId param. Expected an integer."

    def test_project_does_not_exist(self) -> None:
        bad_org = self.create_organization()
        bad_project = self.create_project(organization=bad_org)
        response = self.make_post({"projectId": bad_project.id})
        assert response.status_code == 400
        assert response.data == {"projectId": ["Project does not exist"]}

    def test_repo_does_not_exist_on_given_integrationId(self) -> None:
        bad_integration = self.create_integration(
            organization=self.organization,
            external_id="radsfas",
            provider="github",
        )
        bad_repo = Repository.objects.create(
            name="another", organization_id=self.organization.id, integration_id=bad_integration.id
        )
        response = self.make_post(
            {"repositoryId": bad_repo.id, "integrationId": self.integration.id}
        )

        assert response.status_code == 400
        assert response.data == {"repositoryId": ["Repository does not exist"]}

    def test_repo_does_not_exist_on_given_organization(self) -> None:
        bad_org = self.create_organization(owner=self.user, name="foo")
        bad_integration = self.create_integration(
            organization=bad_org, provider="github", external_id="radsfas"
        )
        bad_repo = Repository.objects.create(
            name="another", organization_id=bad_org.id, integration_id=bad_integration.id
        )
        response = self.make_post({"repositoryId": bad_repo.id})

        assert response.status_code == 400
        assert response.data == {"repositoryId": ["Repository does not exist"]}

    def test_validate_path_conflict(self) -> None:
        self.make_post()
        response = self.make_post()
        assert response.status_code == 400
        assert response.data == {
            "nonFieldErrors": [
                "Code path config already exists with this project, repository, "
                "stack trace root, and source root"
            ]
        }

    def test_validate_path_conflict_different_repository(self) -> None:
        # The same prefixes for the same project in a different repository
        # are allowed by the (project_repository, stack_root, source_root)
        # uniqueness constraint and produced by automatic code mapping
        # creation, so they must not be treated as a duplicate.
        response = self.make_post({"stackRoot": "", "sourceRoot": ""})
        assert response.status_code == 201, response.content

        repo2 = Repository.objects.create(
            name="another",
            organization_id=self.organization.id,
            integration_id=self.integration.id,
        )
        response = self.make_post(
            {"repositoryId": repo2.id, "stackRoot": "", "sourceRoot": ""}
        )
        assert response.status_code == 201, response.content

    def test_space_in_stack_root(self) -> None:
        response = self.make_post({"stackRoot": "has space"})
        assert response.status_code == 400
        assert response.data == {
            "stackRoot": ["Path may not contain spaces or quotations"],
        }

    def test_space_in_source_root(self) -> None:
        response = self.make_post({"sourceRoot": "has space"})
        assert response.status_code == 400
        assert response.data == {
            "sourceRoot": ["Path may not contain spaces or quotations"],
        }

    def test_quote_in_stack_root(self) -> None:
        response = self.make_post({"stackRoot": "f'f"})
        assert response.status_code == 400
        assert response.data == {
            "stackRoot": ["Path may not contain spaces or quotations"],
        }

    def test_parent_directory_in_stack_root(self) -> None:
        response = self.make_post({"stackRoot": "../../"})
        assert response.status_code == 201

    def test_unsafe_source_root(self) -> None:
        for source_root in (
            "../config",
            "src/../../config",
            "..\\config",
            "%2e%2e/config",
            "%25252e%25252e/config",
            "C:/config",
            "C:/../config",
            "C:\\..\\config",
            "/C:/config",
            "src/%00/config",
        ):
            response = self.make_post({"sourceRoot": source_root})
            assert response.status_code == 400
            assert response.data == {"sourceRoot": [INVALID_SOURCE_ROOT_ERROR_MESSAGE]}

    def test_safely_normalizable_source_root(self) -> None:
        response = self.make_post({"sourceRoot": "src/../app"})
        assert response.status_code == 201

    def test_null_byte_in_path_root(self) -> None:
        response = self.make_post({"stackRoot": "src/\x00/file.py"})
        assert response.status_code == 400
        assert response.data == {"stackRoot": ["Null characters are not allowed."]}

    def test_null_byte_in_source_root_uses_builtin_validation(self) -> None:
        response = self.make_post({"sourceRoot": "src/\x00/file.py"})
        assert response.status_code == 400
        assert response.data == {"sourceRoot": ["Null characters are not allowed."]}

    def test_quote_in_branch(self) -> None:
        response = self.make_post({"defaultBranch": "f'f"})
        assert response.status_code == 400
        assert response.data == {"defaultBranch": [BRANCH_NAME_ERROR_MESSAGE]}

    def test_forward_slash_in_branch(self) -> None:
        response = self.make_post({"defaultBranch": "prod/deploy-branch"})
        assert response.status_code == 201, response.content

    def test_period_in_branch(self) -> None:
        response = self.make_post({"defaultBranch": "release-2.0.0"})
        assert response.status_code == 201, response.content

    def test_leading_forward_slash_in_branch_conflict(self) -> None:
        response = self.make_post({"defaultBranch": "/prod/deploy-branch"})
        assert response.status_code == 400
        assert response.data == {"defaultBranch": [BRANCH_NAME_ERROR_MESSAGE]}

    def test_ending_forward_slash_in_branch_conflict(self) -> None:
        response = self.make_post({"defaultBranch": "prod/deploy-branch/"})
        assert response.status_code == 400
        assert response.data == {"defaultBranch": [BRANCH_NAME_ERROR_MESSAGE]}

    def test_get_with_integration_from_another_org_returns_404(self) -> None:
        """GET with integrationId from another organization returns 404."""
        other_org = self.create_organization(name="other-org")
        other_integration = self.create_integration(
            organization=other_org,
            external_id="other-external-id",
            provider="github",
        )

        url_path = f"{self.url}?integrationId={other_integration.id}"
        response = self.client.get(url_path, format="json")

        assert response.status_code == 404, response.content

    def test_get_with_integrationId_enforces_project_access(self) -> None:
        """GET with integrationId only returns mappings for projects user can access."""
        self.organization.flags.allow_joinleave = False
        self.organization.save()

        # user2 is only on team2, which has access to project2 but not project1
        self.login_as(user=self.user2)

        self.create_code_mapping(
            project=self.project1,
            repo=self.repo1,
            stack_root="inaccessible/path",
            source_root="source/root",
        )
        accessible_mapping = self.create_code_mapping(
            project=self.project2,
            repo=self.repo1,
            stack_root="accessible/path",
            source_root="source/root",
        )

        url_path = f"{self.url}?integrationId={self.integration.id}"
        response = self.client.get(url_path, format="json")

        assert response.status_code == 200, response.content
        assert len(response.data) == 1
        assert response.data[0]["id"] == str(accessible_mapping.id)
        assert response.data[0]["projectId"] == str(self.project2.id)

    def test_get_with_open_membership_includes_all_accessible_projects(self) -> None:
        """GET returns mappings for all accessible projects when org has open membership."""
        self.organization.flags.allow_joinleave = True
        self.organization.save()

        self.login_as(user=self.user2)

        mapping1 = self.create_code_mapping(
            project=self.project1,
            repo=self.repo1,
            stack_root="stack/root",
            source_root="source/root",
        )
        mapping2 = self.create_code_mapping(
            project=self.project2,
            repo=self.repo1,
            stack_root="another/path",
            source_root="source/root",
        )

        url_path = f"{self.url}?integrationId={self.integration.id}"
        response = self.client.get(url_path, format="json")

        assert response.status_code == 200, response.content
        assert len(response.data) == 2
        returned_ids = {item["id"] for item in response.data}
        assert returned_ids == {str(mapping1.id), str(mapping2.id)}

    def test_get_no_params_with_open_membership_includes_all_accessible_projects(self) -> None:
        """GET without integrationId or project params returns all accessible mappings."""
        self.organization.flags.allow_joinleave = True
        self.organization.save()

        self.login_as(user=self.user2)

        mapping1 = self.create_code_mapping(
            project=self.project1,
            repo=self.repo1,
            stack_root="stack/root",
            source_root="source/root",
        )
        mapping2 = self.create_code_mapping(
            project=self.project2,
            repo=self.repo1,
            stack_root="another/path",
            source_root="source/root",
        )

        response = self.client.get(self.url, format="json")

        assert response.status_code == 200, response.content
        assert len(response.data) == 2
        returned_ids = {item["id"] for item in response.data}
        assert returned_ids == {str(mapping1.id), str(mapping2.id)}
