from datetime import timedelta
from typing import Any
from unittest.mock import MagicMock, patch

from django.urls import reverse
from django.utils import timezone

from sentry.constants import ObjectStatus
from sentry.integrations.example import ExampleRepositoryProvider
from sentry.models.projectrepository import ProjectRepositorySource
from sentry.models.repository import Repository
from sentry.models.repositorysettings import CodeReviewTrigger
from sentry.seer.scm_connect import SCM_CONNECT_HEADER
from sentry.testutils.cases import APITestCase


class OrganizationRepositoriesListTest(APITestCase):
    def setUp(self) -> None:
        super().setUp()

        self.org = self.create_organization(owner=self.user, name="baz")
        self.integration = self.create_integration(
            organization=self.org,
            provider="example",
            external_id="example:1",
        )
        self.url = reverse("sentry-api-0-organization-repositories", args=[self.org.slug])

        self.login_as(user=self.user)

    def test_simple(self) -> None:
        repo = Repository.objects.create(name="example", organization_id=self.org.id)

        response = self.client.get(self.url, format="json")

        assert response.status_code == 200, response.content
        assert len(response.data) == 1
        assert "X-Hits" in response
        assert int(response["X-Hits"]) == 1
        assert response.data[0]["id"] == str(repo.id)
        assert response.data[0]["externalSlug"] is None

    def test_get_integration_repository(self) -> None:
        repo = Repository.objects.create(
            name="getsentry/example",
            organization_id=self.org.id,
            external_id=12345,
            provider="integrations:example",
            integration_id=self.integration.id,
            config={"name": "getsentry/example"},
        )

        response = self.client.get(self.url, format="json")

        assert response.status_code == 200, response.content
        assert len(response.data) == 1
        first_row = response.data[0]
        assert first_row["id"] == str(repo.id)
        assert first_row["provider"] == {"id": "integrations:example", "name": "Example"}
        assert first_row["externalSlug"] == repo.name

    def test_get_active_repos(self) -> None:
        repo1 = Repository.objects.create(
            name="getsentry/example",
            organization_id=self.org.id,
            external_id=12345,
            provider="integrations:example",
            integration_id=self.integration.id,
            config={"name": "getsentry/example"},
        )
        repo2 = Repository.objects.create(
            name="getsentry/sentry",
            organization_id=self.org.id,
            external_id=54321,
            provider="integrations:example",
            integration_id=self.integration.id,
            config={"name": "getsentry/sentry"},
        )

        response = self.client.get(self.url, format="json")

        assert response.status_code == 200, response.content
        assert len(response.data) == 2
        assert "X-Hits" in response
        assert int(response["X-Hits"]) == 2

        first_row = response.data[0]
        assert first_row["id"] == str(repo1.id)
        assert first_row["provider"] == {"id": "integrations:example", "name": "Example"}
        assert first_row["externalSlug"] == repo1.name

        second_row = response.data[1]
        assert second_row["id"] == str(repo2.id)
        assert second_row["provider"] == {"id": "integrations:example", "name": "Example"}
        assert second_row["externalSlug"] == repo2.name

    def test_get_exclude_hidden_repo(self) -> None:
        repo = Repository.objects.create(
            name="getsentry/example",
            organization_id=self.org.id,
            external_id=12345,
            provider="integrations:example",
            integration_id=self.integration.id,
            config={"name": "getsentry/example"},
        )
        Repository.objects.create(
            name="getsentry/sentry",
            organization_id=self.org.id,
            external_id=54321,
            provider="integrations:example",
            integration_id=self.integration.id,
            config={"name": "getsentry/sentry"},
            status=ObjectStatus.HIDDEN,
        )

        response = self.client.get(self.url, format="json")

        assert response.status_code == 200, response.content
        assert len(response.data) == 1
        first_row = response.data[0]
        assert first_row["id"] == str(repo.id)
        assert first_row["provider"] == {"id": "integrations:example", "name": "Example"}
        assert first_row["externalSlug"] == repo.name

    def test_get_all_repos(self) -> None:
        repo1 = Repository.objects.create(
            name="getsentry/example",
            organization_id=self.org.id,
            external_id=12345,
            provider="integrations:example",
            integration_id=self.integration.id,
            config={"name": "getsentry/example"},
        )
        repo2 = Repository.objects.create(
            name="getsentry/sentry",
            organization_id=self.org.id,
            external_id=54321,
            provider="integrations:example",
            integration_id=self.integration.id,
            config={"name": "getsentry/sentry"},
            status=ObjectStatus.HIDDEN,
        )

        self.url = self.url + "?status="

        response = self.client.get(self.url, format="json")

        assert response.status_code == 200, response.content
        assert len(response.data) == 2

        first_row = response.data[0]
        assert first_row["id"] == str(repo1.id)
        assert first_row["provider"] == {"id": "integrations:example", "name": "Example"}
        assert first_row["externalSlug"] == repo1.name

        second_row = response.data[1]
        assert second_row["id"] == str(repo2.id)
        assert second_row["provider"] == {"id": "integrations:example", "name": "Example"}
        assert second_row["externalSlug"] == repo2.name

    def test_passing_integration_id(self) -> None:
        integration = self.create_integration(
            organization=self.org,
            provider="github",
            external_id="github:1",
        )
        repo = Repository.objects.create(
            name="example", organization_id=self.org.id, integration_id=integration.id
        )
        integration2 = self.create_integration(
            organization=self.org,
            provider="github",
            external_id="github:2",
        )
        Repository.objects.create(
            name="example2", organization_id=self.org.id, integration_id=integration2.id
        )
        response = self.client.get(f"{self.url}?integration_id={integration.id}", format="json")

        assert response.status_code == 200, response.content
        assert len(response.data) == 1
        assert response.data[0]["id"] == str(repo.id)
        assert response.data[0]["externalSlug"] is None

    def test_without_expand_settings_and_has_settings(self) -> None:
        repo = Repository.objects.create(name="example", organization_id=self.org.id)
        self.create_repository_settings(
            repository=repo,
            enabled_code_review=True,
            code_review_triggers=[CodeReviewTrigger.ON_NEW_COMMIT],
        )

        response = self.client.get(self.url, format="json")

        assert response.status_code == 200, response.content
        assert len(response.data) == 1
        assert response.data[0]["id"] == str(repo.id)
        assert "settings" not in response.data[0]

    def test_expand_settings_with_settings(self) -> None:
        repo = Repository.objects.create(name="example", organization_id=self.org.id)
        self.create_repository_settings(
            repository=repo,
            enabled_code_review=True,
            code_review_triggers=[
                CodeReviewTrigger.ON_NEW_COMMIT,
                CodeReviewTrigger.ON_READY_FOR_REVIEW,
            ],
        )

        response = self.client.get(f"{self.url}?expand=settings", format="json")

        assert response.status_code == 200, response.content
        assert len(response.data) == 1
        assert response.data[0]["id"] == str(repo.id)
        assert "settings" in response.data[0]
        assert response.data[0]["settings"]["enabledCodeReview"] is True
        assert response.data[0]["settings"]["codeReviewTriggers"] == [
            "on_new_commit",
            "on_ready_for_review",
        ]

    def test_expand_settings_without_settings(self) -> None:
        repo = Repository.objects.create(name="example", organization_id=self.org.id)

        response = self.client.get(f"{self.url}?expand=settings", format="json")

        assert response.status_code == 200, response.content
        assert len(response.data) == 1
        assert response.data[0]["id"] == str(repo.id)
        assert "settings" in response.data[0]
        assert response.data[0]["settings"] is None

    def test_without_expand_projects(self) -> None:
        repo = Repository.objects.create(name="example", organization_id=self.org.id)
        self.create_project_repository(
            project=self.create_project(organization=self.org), repository=repo
        )

        response = self.client.get(self.url, format="json")

        assert response.status_code == 200, response.content
        assert "projects" not in response.data[0]

    def test_expand_projects(self) -> None:
        repo = Repository.objects.create(name="getsentry/example", organization_id=self.org.id)
        guessed = self.create_project(organization=self.org, slug="a-guessed")
        manual = self.create_project(organization=self.org, slug="z-manual")
        deleted = self.create_project(organization=self.org, slug="deleted")
        deleted.update(status=ObjectStatus.PENDING_DELETION)
        self.create_project_repository(
            project=guessed, repository=repo, source=ProjectRepositorySource.AUTO_NAME_MATCH
        )
        self.create_project_repository(
            project=manual, repository=repo, source=ProjectRepositorySource.MANUAL
        )
        self.create_project_repository(project=deleted, repository=repo)
        unlinked = Repository.objects.create(name="getsentry/other", organization_id=self.org.id)

        response = self.client.get(f"{self.url}?expand=projects", format="json")

        assert response.status_code == 200, response.content
        projects_by_repo = {row["id"]: row["projects"] for row in response.data}
        assert projects_by_repo == {
            str(repo.id): [
                {"id": str(manual.id), "slug": "z-manual", "source": "manual", "sourceRoots": []},
                {
                    "id": str(guessed.id),
                    "slug": "a-guessed",
                    "source": "auto_name_match",
                    "sourceRoots": [],
                },
            ],
            str(unlinked.id): [],
        }

    def test_expand_projects_source_roots(self) -> None:
        _, org_integration = self.create_provider_integration_for(
            self.org, self.user, provider="github", name="Example", external_id="source-roots"
        )
        repo = Repository.objects.create(name="getsentry/monorepo", organization_id=self.org.id)
        web = self.create_project(organization=self.org, slug="web")
        for stack_root, source_root in [("app/", "packages/web/"), ("src/", "packages/web/")]:
            self.create_code_mapping(
                project=web,
                repo=repo,
                organization_integration=org_integration,
                stack_root=stack_root,
                source_root=source_root,
            )
        self.create_code_mapping(
            project=web,
            repo=repo,
            organization_integration=org_integration,
            stack_root="lib/",
            source_root="packages/shared/",
        )

        response = self.client.get(f"{self.url}?expand=projects", format="json")

        assert response.status_code == 200, response.content
        assert response.data[0]["projects"] == [
            {
                "id": str(web.id),
                "slug": "web",
                "source": "manual",
                "sourceRoots": ["packages/shared/", "packages/web/"],
            }
        ]

    def test_sort_by_last_push(self) -> None:
        project = self.create_project(organization=self.org)
        now = timezone.now()
        unknown_b = self.create_repo(project, name="getsentry/b-unknown")
        unknown_a = self.create_repo(project, name="getsentry/a-unknown")
        stale = self.create_repo(project, name="getsentry/c-stale")
        stale.update(last_pushed_at=now - timedelta(days=30))
        recent = self.create_repo(project, name="getsentry/d-recent")
        recent.update(last_pushed_at=now - timedelta(days=1))
        expected = [str(repo.id) for repo in (recent, stale, unknown_a, unknown_b)]

        paged = []
        for page in range(2):
            response = self.client.get(
                f"{self.url}?sort=-last_push&per_page=2&cursor=2:{page}:0", format="json"
            )
            assert response.status_code == 200, response.content
            assert int(response["X-Hits"]) == 4
            paged += [row["id"] for row in response.data]
        assert paged == expected

    def test_sorts_by_name_by_default(self) -> None:
        project = self.create_project(organization=self.org)
        second = self.create_repo(project, name="getsentry/b")
        second.update(last_pushed_at=timezone.now())
        first = self.create_repo(project, name="getsentry/a")

        response = self.client.get(self.url, format="json")

        assert response.status_code == 200, response.content
        assert [row["id"] for row in response.data] == [str(first.id), str(second.id)]

    def test_invalid_sort(self) -> None:
        response = self.client.get(f"{self.url}?sort=stars", format="json")

        assert response.status_code == 400
        assert "sort" in response.data["detail"]

    def test_expand_projects_leaves_out_projects_without_access(self) -> None:
        self.org.flags.allow_joinleave = False
        self.org.save()
        member = self.create_user()
        team = self.create_team(organization=self.org)
        self.create_member(
            organization=self.org, user=member, has_global_access=False, teams=[team]
        )
        repo = Repository.objects.create(name="getsentry/example", organization_id=self.org.id)
        visible = self.create_project(organization=self.org, teams=[team], slug="visible")
        hidden = self.create_project(organization=self.org, teams=[], slug="hidden")
        self.create_project_repository(project=visible, repository=repo)
        self.create_project_repository(project=hidden, repository=repo)
        self.login_as(user=member)

        response = self.client.get(f"{self.url}?expand=projects", format="json")

        assert response.status_code == 200, response.content
        assert [p["slug"] for p in response.data[0]["projects"]] == ["visible"]


class OrganizationRepositoriesScmConnectHeaderTest(APITestCase):
    def setUp(self) -> None:
        super().setUp()
        self.org = self.create_organization(owner=self.user)
        self.url = reverse("sentry-api-0-organization-repositories", args=[self.org.slug])
        self.login_as(user=self.user)

    def test_empty_list_without_source_control(self) -> None:
        response = self.client.get(self.url, format="json")

        assert response.status_code == 200, response.content
        assert response.data == []
        assert response[SCM_CONNECT_HEADER] == "no_scm_integration"

    def test_empty_list_with_only_source_control_seer_cant_use(self) -> None:
        self.create_integration(organization=self.org, provider="example", external_id="example:1")

        response = self.client.get(self.url, format="json")

        assert response.status_code == 200, response.content
        assert response[SCM_CONNECT_HEADER] == "no_scm_integration"

    def test_empty_list_with_source_control_connected(self) -> None:
        # Connected, but no repositories added yet: connecting source control wouldn't help.
        self.create_integration(organization=self.org, provider="github", external_id="github:1")

        response = self.client.get(self.url, format="json")

        assert response.status_code == 200, response.content
        assert response.data == []
        assert SCM_CONNECT_HEADER not in response

    def test_list_with_repositories(self) -> None:
        self.create_repo(project=self.create_project(organization=self.org), name="example")

        response = self.client.get(self.url, format="json")

        assert response.status_code == 200, response.content
        assert len(response.data) == 1
        assert SCM_CONNECT_HEADER not in response

    def test_empty_later_page(self) -> None:
        response = self.client.get(self.url, {"cursor": "100:1:0"}, format="json")

        assert response.status_code == 200, response.content
        assert response.data == []
        assert SCM_CONNECT_HEADER not in response


class OrganizationRepositoriesSeerTest(APITestCase):
    def setUp(self) -> None:
        super().setUp()
        self.org = self.create_organization(owner=self.user)
        self.project = self.create_project(organization=self.org)
        self.url = reverse("sentry-api-0-organization-repositories", args=[self.org.slug])
        self.login_as(user=self.user)
        self.integrationless_repo = self.create_repo(project=self.project, name="org/orphaned")

    def get_as_seer(self) -> Any:
        return self.client.get(self.url, format="json", HTTP_X_SEER_REFERRER="seer-agent")

    def test_seer_leaves_out_repo_without_integration(self) -> None:
        integration = self.create_integration(
            organization=self.org, provider="github", external_id="github:1"
        )
        repo = self.create_repo(
            project=self.project,
            name="org/connected",
            provider="integrations:github",
            integration_id=integration.id,
        )

        response = self.get_as_seer()

        assert response.status_code == 200, response.content
        assert [row["id"] for row in response.data] == [str(repo.id)]
        assert int(response["X-Hits"]) == 1

    def test_user_still_sees_repo_without_integration(self) -> None:
        response = self.client.get(self.url, format="json")

        assert response.status_code == 200, response.content
        assert [row["id"] for row in response.data] == [str(self.integrationless_repo.id)]
        assert SCM_CONNECT_HEADER not in response


class OrganizationRepositoriesCreateTest(APITestCase):
    def test_simple(self) -> None:
        self.login_as(user=self.user)

        org = self.create_organization(owner=self.user, name="baz")
        self.integration = self.create_integration(
            organization=org, provider="example", external_id="example:1"
        )

        url = reverse("sentry-api-0-organization-repositories", args=[org.slug])
        response = self.client.post(
            url,
            data={
                "provider": "integrations:example",
                "name": "getsentry/sentry",
                "installation": self.integration.id,
            },
        )

        assert response.status_code == 201, (response.status_code, response.content)
        assert response.data["id"]

        repo = Repository.objects.get(id=response.data["id"])
        assert repo.provider == "integrations:example"
        assert repo.name == "getsentry/sentry"

    def test_admin_ok(self) -> None:
        org = self.create_organization(owner=self.user, name="baz")
        self.integration = self.create_integration(
            organization=org, provider="example", external_id="example:1"
        )
        team = self.create_team(name="people", organization=org)

        user = self.create_user(email="admin@example.org")
        self.create_member(organization=org, user=user, teams=[team], role="admin")

        self.login_as(user=user)

        url = reverse("sentry-api-0-organization-repositories", args=[org.slug])
        response = self.client.post(
            url,
            data={
                "provider": "integrations:example",
                "name": "getsentry/sentry",
                "installation": self.integration.id,
            },
        )

        assert response.status_code == 201, (response.status_code, response.content)

    def test_member_ok(self) -> None:
        org = self.create_organization(owner=self.user, name="baz")
        self.integration = self.create_integration(
            organization=org, provider="example", external_id="example:1"
        )
        team = self.create_team(name="people", organization=org)

        user = self.create_user(email="member@example.org")
        self.create_member(organization=org, user=user, teams=[team], role="member")

        self.login_as(user=user)

        url = reverse("sentry-api-0-organization-repositories", args=[org.slug])
        response = self.client.post(
            url,
            data={
                "provider": "integrations:example",
                "name": "getsentry/sentry",
                "installation": self.integration.id,
            },
        )

        assert response.status_code == 201, (response.status_code, response.content)

    def test_non_string_provider(self) -> None:
        self.login_as(user=self.user)

        org = self.create_organization(owner=self.user, name="baz")

        url = reverse("sentry-api-0-organization-repositories", args=[org.slug])
        response = self.client.post(url, data={"provider": {}}, format="json")

        assert response.status_code == 400, (response.status_code, response.content)
        assert response.data["error_type"] == "validation"


class OrganizationIntegrationRepositoriesCreateTest(APITestCase):
    def setUp(self) -> None:
        super().setUp()
        self.org = self.create_organization(owner=self.user, name="baz")
        self.integraiton = self.create_integration(
            organization=self.org, provider="example", external_id="example:1"
        )
        self.url = reverse("sentry-api-0-organization-repositories", args=[self.org.slug])
        self.login_as(user=self.user)
        self.repo_config_data = {
            "integration_id": self.integration.id,
            "external_id": "my_external_id",
            "name": "getsentry/sentry",
            "url": "https://github.com/getsentry/sentry",
            "config": {"name": "getsentry/sentry"},
        }

    @patch.object(
        ExampleRepositoryProvider, "get_repository_data", return_value={"my_config_key": "some_var"}
    )
    def test_simple(self, mock_build_repository_config: MagicMock) -> None:
        with patch.object(
            ExampleRepositoryProvider, "build_repository_config", return_value=self.repo_config_data
        ) as mock_get_repository_data:
            response = self.client.post(
                self.url, data={"provider": "integrations:example", "name": "getsentry/sentry"}
            )
            mock_get_repository_data.assert_called_once_with(
                organization=self.org, data={"my_config_key": "some_var"}
            )

        assert response.status_code == 201, (response.status_code, response.content)
        assert response.data["id"]

        repo = Repository.objects.get(id=response.data["id"])
        assert repo.provider == "integrations:example"
        assert repo.name == "getsentry/sentry"
        assert repo.url == "https://github.com/getsentry/sentry"
        assert repo.config == {"name": "getsentry/sentry"}

    @patch.object(
        ExampleRepositoryProvider, "get_repository_data", return_value={"my_config_key": "some_var"}
    )
    def test_floating_repo(self, mock_build_repository_config: MagicMock) -> None:
        repo = Repository.objects.create(
            organization_id=self.org.id,
            name="getsentry/sentry",
            status=2,
            external_id="my_external_id",
        )
        with patch.object(
            ExampleRepositoryProvider, "build_repository_config", return_value=self.repo_config_data
        ) as mock_get_repository_data:
            response = self.client.post(
                self.url, data={"provider": "integrations:example", "name": "getsentry/sentry"}
            )
            mock_get_repository_data.assert_called_once_with(
                organization=self.org, data={"my_config_key": "some_var"}
            )

        assert response.status_code == 201, (response.status_code, response.content)
        assert response.data["id"]
        assert response.data["id"] == str(repo.id)

        repo = Repository.objects.get(id=response.data["id"])
        assert repo.provider == "integrations:example"
        assert repo.name == "getsentry/sentry"
        assert repo.url == "https://github.com/getsentry/sentry"
        assert repo.config == {"name": "getsentry/sentry"}
        assert repo.status == 0

    @patch.object(
        ExampleRepositoryProvider, "get_repository_data", return_value={"my_config_key": "some_var"}
    )
    def test_existing_repo(self, mock_build_repository_config: MagicMock) -> None:
        Repository.objects.create(
            organization_id=self.org.id,
            name="getsentry/sentry",
            status=0,
            external_id="my_external_id",
            integration_id=2,
            provider="integrations:example",
            url="https://github.com/getsentry/sentry",
        )

        with patch.object(
            ExampleRepositoryProvider, "build_repository_config", return_value=self.repo_config_data
        ) as mock_get_repository_data:
            response = self.client.post(
                self.url, data={"provider": "integrations:example", "name": "getsentry/sentry"}
            )
            mock_get_repository_data.assert_called_once_with(
                organization=self.org, data={"my_config_key": "some_var"}
            )

        assert response.status_code == 400
        assert (
            response.content
            == b'{"detail":{"code":"repo_exists","message":"A repository with that configuration already exists","extra":{}}}'
        )

    @patch.object(
        ExampleRepositoryProvider, "get_repository_data", return_value={"my_config_key": "some_var"}
    )
    def test_existing_repo_race_returns_201(self, mock_build_repository_config: MagicMock) -> None:
        # Simulates a concurrent writer (e.g. link_all_repos) having already
        # inserted the row: matching provider/external_id AND integration_id.
        # Dispatch should return the existing row as 201 rather than 400.
        existing = Repository.objects.create(
            organization_id=self.org.id,
            name="getsentry/sentry",
            status=0,
            external_id="my_external_id",
            integration_id=self.integration.id,
            provider="integrations:example",
            url="https://github.com/getsentry/sentry",
        )

        with patch.object(
            ExampleRepositoryProvider, "build_repository_config", return_value=self.repo_config_data
        ):
            response = self.client.post(
                self.url, data={"provider": "integrations:example", "name": "getsentry/sentry"}
            )

        assert response.status_code == 201, (response.status_code, response.content)
        assert response.data["id"] == str(existing.id)
        assert Repository.objects.count() == 1
