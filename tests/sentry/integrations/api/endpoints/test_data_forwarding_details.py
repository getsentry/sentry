from datetime import datetime, timedelta, timezone

from django.urls import reverse
from rest_framework.response import Response

from sentry.integrations.models.data_forwarder import DataForwarder
from sentry.integrations.models.data_forwarder_project import DataForwarderProject
from sentry.integrations.types import DataForwarderProviderSlug
from sentry.testutils.cases import APITestCase
from sentry.testutils.helpers.datetime import freeze_time
from sentry.testutils.helpers.features import with_feature
from sentry.testutils.helpers.service_accounts import authenticate_as_service_account
from sentry.testutils.silo import cell_silo_test


@cell_silo_test
class DataForwardingDetailsEndpointTest(APITestCase):
    endpoint = "sentry-api-0-organization-forwarding-details"

    def setUp(self) -> None:
        super().setUp()
        self.login_as(user=self.user)

    def get_response(self, *args: object, **kwargs: object) -> Response:
        """
        Override get_response to always add the required feature flag.
        """
        with self.feature({"organizations:data-forwarding": True}):
            return super().get_response(*args, **kwargs)


@cell_silo_test
class DataForwardingDetailsPutTest(DataForwardingDetailsEndpointTest):
    method = "PUT"

    def test_without_data_forwarding_feature_flag_access(self) -> None:
        data_forwarder = self.create_data_forwarder(
            provider=DataForwarderProviderSlug.SEGMENT,
            config={"write_key": "old_key"},
            is_enabled=True,
        )
        with self.feature({"organizations:data-forwarding": False}):
            response = self.client.put(
                reverse(self.endpoint, args=(self.organization.slug, data_forwarder.id))
            )
            assert response.status_code == 403

    def test_update_data_forwarder(self) -> None:
        data_forwarder = self.create_data_forwarder(
            provider=DataForwarderProviderSlug.SEGMENT,
            config={"write_key": "old_key"},
            is_enabled=True,
        )

        # Verify initial state before update
        assert data_forwarder.config == {"write_key": "old_key"}
        assert data_forwarder.is_enabled

        payload = {
            "provider": DataForwarderProviderSlug.SEGMENT,
            "config": {"write_key": "new_key"},
            "is_enabled": False,
            "enroll_new_projects": True,
            "project_ids": [self.project.id],
        }

        response = self.get_success_response(
            self.organization.slug, data_forwarder.id, status_code=200, **payload
        )

        assert response.data["config"] == {"write_key": "new_key"}
        assert not response.data["isEnabled"]
        assert response.data["enrollNewProjects"]

        data_forwarder = DataForwarder.objects.get(id=data_forwarder.id)
        assert data_forwarder.config == {"write_key": "new_key"}
        assert not data_forwarder.is_enabled
        assert data_forwarder.enroll_new_projects

    def test_update_reenrolls_previously_enrolled_project(self) -> None:
        data_forwarder = self.create_data_forwarder(
            provider=DataForwarderProviderSlug.SEGMENT,
            config={"write_key": "test_key"},
        )

        project = self.create_project(organization=self.organization)

        self.create_data_forwarder_project(data_forwarder=data_forwarder, project=project)

        payload = {
            "provider": DataForwarderProviderSlug.SEGMENT,
            "config": {"write_key": "test_key"},
            "project_ids": [project.id],
        }

        self.get_success_response(
            self.organization.slug, data_forwarder.id, status_code=200, **payload
        )

        project_config = DataForwarderProject.objects.get(
            data_forwarder=data_forwarder, project=project
        )
        assert project_config.is_enabled

    def test_update_with_project_ids(self) -> None:
        data_forwarder = self.create_data_forwarder(
            provider=DataForwarderProviderSlug.SEGMENT,
            config={"write_key": "test_key"},
        )

        project1 = self.create_project(organization=self.organization)
        project2 = self.create_project(organization=self.organization)
        project3 = self.create_project(organization=self.organization)

        self.create_data_forwarder_project(data_forwarder=data_forwarder, project=project1)

        payload = {
            "provider": DataForwarderProviderSlug.SEGMENT,
            "config": {"write_key": "test_key"},
            "project_ids": [project2.id, project3.id],
        }

        self.get_success_response(
            self.organization.slug, data_forwarder.id, status_code=200, **payload
        )

        enrolled_projects = set(
            DataForwarderProject.objects.filter(
                data_forwarder=data_forwarder, is_enabled=True
            ).values_list("project_id", flat=True)
        )
        assert enrolled_projects == {project2.id, project3.id}
        assert project1.id not in enrolled_projects

    def test_update_unenroll_all_projects(self) -> None:
        data_forwarder = self.create_data_forwarder(
            provider=DataForwarderProviderSlug.SEGMENT,
            config={"write_key": "test_key"},
        )

        project1 = self.create_project(organization=self.organization)
        project2 = self.create_project(organization=self.organization)

        self.create_data_forwarder_project(data_forwarder=data_forwarder, project=project1)
        self.create_data_forwarder_project(data_forwarder=data_forwarder, project=project2)

        payload = {
            "provider": DataForwarderProviderSlug.SEGMENT,
            "config": {"write_key": "test_key"},
            "project_ids": [],
        }

        self.get_success_response(
            self.organization.slug, data_forwarder.id, status_code=200, **payload
        )

        enrolled_count = DataForwarderProject.objects.filter(
            data_forwarder=data_forwarder, is_enabled=True
        ).count()
        assert enrolled_count == 0

    def test_update_with_invalid_project_ids(self) -> None:
        data_forwarder = self.create_data_forwarder(
            provider=DataForwarderProviderSlug.SEGMENT,
            config={"write_key": "test_key"},
        )

        payload = {
            "provider": DataForwarderProviderSlug.SEGMENT,
            "config": {"write_key": "test_key"},
            "project_ids": [99999, 88888],  # Invalid project IDs
        }

        response = self.get_error_response(
            self.organization.slug, data_forwarder.id, status_code=400, **payload
        )
        assert "invalid project ids" in str(response.data).lower()

    def test_update_with_malformed_project_ids(self) -> None:
        data_forwarder = self.create_data_forwarder(
            provider=DataForwarderProviderSlug.SEGMENT,
            config={"write_key": "test_key"},
        )

        for project_ids in ([{"id": self.project.id}], None, "not-a-list"):
            payload = {
                "provider": DataForwarderProviderSlug.SEGMENT,
                "config": {"write_key": "test_key"},
                "project_ids": project_ids,
            }

            response = self.get_error_response(
                self.organization.slug, data_forwarder.id, status_code=400, **payload
            )
            assert "project_ids" in response.data

    @freeze_time(datetime.now(tz=timezone.utc) - timedelta(hours=1))
    def test_update_with_project_write_bulk_enrollment(self) -> None:
        """Test bulk enrollment of multiple projects by project:write user"""
        data_forwarder = self.create_data_forwarder(
            provider=DataForwarderProviderSlug.SEGMENT,
            config={"write_key": "test_key"},
        )

        project1 = self.create_project(organization=self.organization)
        project2 = self.create_project(organization=self.organization)

        user = self.create_user()
        self.create_member(
            user=user,
            organization=self.organization,
            role="member",
            teams=[self.team],
            teamRole="admin",
        )
        self.login_as(user=user)

        # Bulk enrollment only uses project_ids
        payload = {
            "project_ids": [project1.id, project2.id],
        }

        self.get_success_response(
            self.organization.slug, data_forwarder.id, status_code=200, **payload
        )

        project_config1 = DataForwarderProject.objects.get(
            data_forwarder=data_forwarder, project=project1
        )
        assert project_config1.is_enabled

        project_config2 = DataForwarderProject.objects.get(
            data_forwarder=data_forwarder, project=project2
        )
        assert project_config2.is_enabled

    def test_update_project_overrides_with_project_write(self) -> None:
        """Test updating a single project's overrides and is_enabled by project:write user"""
        data_forwarder = self.create_data_forwarder(
            provider=DataForwarderProviderSlug.SEGMENT,
            config={"write_key": "test_key"},
        )

        project = self.create_project(organization=self.organization)

        self.create_data_forwarder_project(
            data_forwarder=data_forwarder, project=project, overrides={"old": "value"}
        )

        user = self.create_user()
        self.create_member(
            user=user,
            organization=self.organization,
            role="member",
            teams=[self.team],
            teamRole="admin",
        )
        self.login_as(user=user)

        # Single project configuration uses project_id (singular)
        payload = {
            "project_id": project.id,
            "overrides": {"new": "value"},
            "is_enabled": False,
        }

        self.get_success_response(
            self.organization.slug, data_forwarder.id, status_code=200, **payload
        )

        project_config = DataForwarderProject.objects.get(
            data_forwarder=data_forwarder, project=project
        )
        assert project_config.overrides == {"new": "value"}
        assert not project_config.is_enabled

    def test_update_project_overrides_response_redacts_config(self) -> None:
        """A project:write user updating an override must not see global config or other projects' overrides."""
        data_forwarder = self.create_data_forwarder(
            provider=DataForwarderProviderSlug.SEGMENT,
            config={"write_key": "global_secret"},
        )

        my_project = self.create_project(organization=self.organization, teams=[self.team])
        other_project = self.create_project(organization=self.organization, teams=[])

        self.create_data_forwarder_project(
            data_forwarder=data_forwarder,
            project=my_project,
            overrides={"write_key": "my_override"},
        )
        self.create_data_forwarder_project(
            data_forwarder=data_forwarder,
            project=other_project,
            overrides={"write_key": "other_secret"},
        )

        team_admin = self.create_user()
        self.create_member(
            user=team_admin,
            organization=self.organization,
            role="member",
            teams=[self.team],
            teamRole="admin",
        )
        self.login_as(user=team_admin)

        payload = {
            "project_id": my_project.id,
            "overrides": {"write_key": "updated_override"},
            "is_enabled": True,
        }

        response = self.get_success_response(
            self.organization.slug, data_forwarder.id, status_code=200, **payload
        )

        assert response.data["config"] is None

        project_configs_by_id = {
            int(pc["project"]["id"]): pc for pc in response.data["projectConfigs"]
        }

        my_config = project_configs_by_id[my_project.id]
        assert my_config["overrides"] == {"write_key": "updated_override"}
        assert my_config["effectiveConfig"] == {}

        other_config = project_configs_by_id[other_project.id]
        assert other_config["overrides"] == {}
        assert other_config["effectiveConfig"] == {}

    def _login_as_team_admin(self) -> None:
        team_admin = self.create_user()
        self.create_member(
            user=team_admin,
            organization=self.organization,
            role="member",
            teams=[self.team],
            teamRole="admin",
        )
        self.login_as(user=team_admin)

    def _create_splunk_forwarder(self) -> DataForwarder:
        return self.create_data_forwarder(
            provider=DataForwarderProviderSlug.SPLUNK,
            config={
                "instance_url": "https://splunk.example.com",
                "index": "main",
                "source": "sentry",
                "token": "org-token",
            },
        )

    def test_project_write_cannot_redirect_splunk_without_token(self) -> None:
        data_forwarder = self._create_splunk_forwarder()
        project = self.create_project(organization=self.organization, teams=[self.team])
        self.create_data_forwarder_project(data_forwarder=data_forwarder, project=project)
        self._login_as_team_admin()

        response = self.get_error_response(
            self.organization.slug,
            data_forwarder.id,
            status_code=400,
            project_id=project.id,
            overrides={"instance_url": "https://attacker.example.com"},
            is_enabled=True,
        )

        assert "overrides" in response.data
        project_config = DataForwarderProject.objects.get(
            data_forwarder=data_forwarder, project=project
        )
        assert project_config.overrides == {}
        assert project_config.get_config()["instance_url"] == "https://splunk.example.com"

    def test_project_write_can_redirect_splunk_with_own_token(self) -> None:
        data_forwarder = self._create_splunk_forwarder()
        project = self.create_project(organization=self.organization, teams=[self.team])
        self._login_as_team_admin()

        overrides = {"instance_url": "https://team-splunk.example.com", "token": "team-token"}
        self.get_success_response(
            self.organization.slug,
            data_forwarder.id,
            status_code=200,
            project_id=project.id,
            overrides=overrides,
            is_enabled=True,
        )

        project_config = DataForwarderProject.objects.get(
            data_forwarder=data_forwarder, project=project
        )
        assert project_config.overrides == overrides
        assert project_config.get_config()["token"] == "team-token"

    def test_project_write_can_override_splunk_index_only(self) -> None:
        data_forwarder = self._create_splunk_forwarder()
        project = self.create_project(organization=self.organization, teams=[self.team])
        self._login_as_team_admin()

        self.get_success_response(
            self.organization.slug,
            data_forwarder.id,
            status_code=200,
            project_id=project.id,
            overrides={"index": "team-index"},
            is_enabled=True,
        )

        project_config = DataForwarderProject.objects.get(
            data_forwarder=data_forwarder, project=project
        )
        assert project_config.overrides == {"index": "team-index"}

    def test_project_write_cannot_redirect_sqs_without_credentials(self) -> None:
        data_forwarder = self.create_data_forwarder(
            provider=DataForwarderProviderSlug.SQS,
            config={
                "queue_url": "https://sqs.us-east-1.amazonaws.com/123456789012/org-queue",
                "region": "us-east-1",
                "access_key": "org-access-key",
                "secret_key": "org-secret-key",
            },
        )
        project = self.create_project(organization=self.organization, teams=[self.team])
        self._login_as_team_admin()

        for overrides in (
            {"queue_url": "https://sqs.us-east-1.amazonaws.com/210987654321/other-queue"},
            {"region": "eu-west-1"},
            {"s3_bucket": "other-bucket"},
            {"s3_bucket": "other-bucket", "access_key": "team-access-key"},
        ):
            response = self.get_error_response(
                self.organization.slug,
                data_forwarder.id,
                status_code=400,
                project_id=project.id,
                overrides=overrides,
                is_enabled=True,
            )
            assert "overrides" in response.data

        assert not DataForwarderProject.objects.filter(
            data_forwarder=data_forwarder, project=project
        ).exists()

    def test_org_write_can_redirect_splunk_with_org_token(self) -> None:
        data_forwarder = self._create_splunk_forwarder()
        project = self.create_project(organization=self.organization, teams=[self.team])

        self.get_success_response(
            self.organization.slug,
            data_forwarder.id,
            status_code=200,
            project_id=project.id,
            overrides={"instance_url": "https://other-splunk.example.com"},
            is_enabled=True,
        )

        project_config = DataForwarderProject.objects.get(
            data_forwarder=data_forwarder, project=project
        )
        assert project_config.get_config()["token"] == "org-token"

    def test_update_unenroll_projects_with_project_write(self) -> None:
        data_forwarder = self.create_data_forwarder(
            provider=DataForwarderProviderSlug.SEGMENT,
            config={"write_key": "test_key"},
        )

        project1 = self.create_project(organization=self.organization)
        project2 = self.create_project(organization=self.organization)

        self.create_data_forwarder_project(data_forwarder=data_forwarder, project=project1)
        self.create_data_forwarder_project(data_forwarder=data_forwarder, project=project2)

        user = self.create_user()
        self.create_member(
            user=user,
            organization=self.organization,
            role="member",
            teams=[self.team],
            teamRole="admin",
        )
        self.login_as(user=user)

        payload: dict[str, list[int]] = {"project_ids": []}

        self.get_success_response(
            self.organization.slug, data_forwarder.id, status_code=200, **payload
        )

        enrolled_count = DataForwarderProject.objects.filter(
            data_forwarder=data_forwarder, is_enabled=True
        ).count()
        assert enrolled_count == 0

    def test_update_with_project_write_checks_permissions(self) -> None:
        data_forwarder = self.create_data_forwarder(
            provider=DataForwarderProviderSlug.SEGMENT,
            config={"write_key": "test_key"},
        )

        team1 = self.create_team(organization=self.organization)
        team2 = self.create_team(organization=self.organization)

        project1 = self.create_project(organization=self.organization, teams=[team1])
        project2 = self.create_project(organization=self.organization, teams=[team2])

        user = self.create_user()
        self.create_member(
            user=user,
            organization=self.organization,
            role="member",
            teams=[team1],
            teamRole="admin",
        )
        self.login_as(user=user)

        payload = {"project_ids": [project1.id, project2.id]}

        response = self.get_error_response(
            self.organization.slug, data_forwarder.id, status_code=403, **payload
        )
        assert "insufficient access" in str(response.data).lower()

    def test_update_requires_permission(self) -> None:
        data_forwarder = self.create_data_forwarder(
            provider=DataForwarderProviderSlug.SEGMENT,
            config={"write_key": "test_key"},
        )

        user_without_permission = self.create_user()
        self.login_as(user=user_without_permission)

        payload = {
            "provider": DataForwarderProviderSlug.SEGMENT,
            "config": {"write_key": "new_key"},
        }

        self.get_error_response(
            self.organization.slug, data_forwarder.id, status_code=403, **payload
        )

    def test_update_with_missing_project_id_for_project_write(self) -> None:
        data_forwarder = self.create_data_forwarder(
            provider=DataForwarderProviderSlug.SEGMENT,
            config={"write_key": "test_key"},
        )

        user = self.create_user()
        self.create_member(
            user=user,
            organization=self.organization,
            role="member",
            teams=[self.team],
            teamRole="admin",
        )
        self.login_as(user=user)

        # project:write path requires either project_ids or project_id
        payload = {
            "overrides": {"custom": "value"},
        }

        response = self.get_error_response(
            self.organization.slug, data_forwarder.id, status_code=400, **payload
        )
        assert "project_id" in str(response.data).lower()

    def test_update_with_mixed_valid_and_invalid_project_ids(self) -> None:
        """Test bulk enrollment with invalid project IDs"""
        data_forwarder = self.create_data_forwarder(
            provider=DataForwarderProviderSlug.SEGMENT,
            config={"write_key": "test_key"},
        )

        project = self.create_project(organization=self.organization)

        user = self.create_user()
        self.create_member(
            user=user,
            organization=self.organization,
            role="member",
            teams=[self.team],
            teamRole="admin",
        )
        self.login_as(user=user)

        # Bulk enrollment should not include overrides
        payload = {
            "project_ids": [project.id, 99999],
        }

        response = self.get_error_response(
            self.organization.slug, data_forwarder.id, status_code=400, **payload
        )
        assert "invalid project ids" in str(response.data).lower()
        assert "99999" in str(response.data)

    def test_update_with_project_from_different_organization(self) -> None:
        """Test bulk enrollment rejects projects from different organization"""
        data_forwarder = self.create_data_forwarder(
            provider=DataForwarderProviderSlug.SEGMENT,
            config={"write_key": "test_key"},
        )

        # Create a project in a different organization
        other_org = self.create_organization(name="Other Org")
        other_project = self.create_project(organization=other_org)

        user = self.create_user()
        self.create_member(
            user=user,
            organization=self.organization,
            role="member",
            teams=[self.team],
            teamRole="admin",
        )
        self.login_as(user=user)

        # Bulk enrollment should not include overrides
        payload = {
            "project_ids": [other_project.id],
        }

        response = self.get_error_response(
            self.organization.slug, data_forwarder.id, status_code=400, **payload
        )
        assert "invalid project ids" in str(response.data).lower()

    def test_update_without_team_membership_denies_access(self) -> None:
        data_forwarder = self.create_data_forwarder(
            provider=DataForwarderProviderSlug.SEGMENT,
            config={"write_key": "test_key"},
        )

        user = self.create_user()
        self.create_member(
            user=user,
            organization=self.organization,
            role="member",
            teams=[],  # No team membership
        )
        self.login_as(user=user)

        payload: dict[str, list[int]] = {
            "project_ids": [],
        }

        self.get_error_response(
            self.organization.slug, data_forwarder.id, status_code=403, **payload
        )

    def test_update_single_project_creates_new_config(self) -> None:
        """Test that single project configuration can create a new config"""
        data_forwarder = self.create_data_forwarder(
            provider=DataForwarderProviderSlug.SEGMENT,
            config={"write_key": "test_key"},
        )

        project = self.create_project(organization=self.organization)

        user = self.create_user()
        self.create_member(
            user=user,
            organization=self.organization,
            role="member",
            teams=[self.team],
            teamRole="admin",
        )
        self.login_as(user=user)

        payload = {
            "project_id": project.id,
            "overrides": {"custom": "value"},
            "is_enabled": True,
        }

        self.get_success_response(
            self.organization.slug, data_forwarder.id, status_code=200, **payload
        )

        project_config = DataForwarderProject.objects.get(
            data_forwarder=data_forwarder, project=project
        )
        assert project_config.overrides == {"custom": "value"}
        assert project_config.is_enabled

    def test_org_write_can_bulk_enroll(self) -> None:
        data_forwarder = self.create_data_forwarder(
            provider=DataForwarderProviderSlug.SEGMENT,
            config={"write_key": "test_key"},
        )

        project1 = self.create_project(organization=self.organization)
        project2 = self.create_project(organization=self.organization)

        user = self.create_user()
        self.create_member(
            user=user,
            organization=self.organization,
            role="manager",  # Has org:write
        )
        self.login_as(user=user)

        payload = {
            "project_ids": [project1.id, project2.id],
        }

        self.get_success_response(
            self.organization.slug, data_forwarder.id, status_code=200, **payload
        )

        enrolled_projects = set(
            DataForwarderProject.objects.filter(
                data_forwarder=data_forwarder, is_enabled=True
            ).values_list("project_id", flat=True)
        )
        assert enrolled_projects == {project1.id, project2.id}

    def test_org_write_can_update_project_overrides(self) -> None:
        data_forwarder = self.create_data_forwarder(
            provider=DataForwarderProviderSlug.SEGMENT,
            config={"write_key": "test_key"},
        )

        project = self.create_project(organization=self.organization)

        user = self.create_user()
        self.create_member(
            user=user,
            organization=self.organization,
            role="manager",  # Has org:write
            teams=[self.team],
            teamRole="admin",
        )
        self.login_as(user=user)

        payload = {
            "project_id": project.id,
            "overrides": {"custom": "value"},
            "is_enabled": True,
        }

        self.get_success_response(
            self.organization.slug, data_forwarder.id, status_code=200, **payload
        )

        project_config = DataForwarderProject.objects.get(
            data_forwarder=data_forwarder, project=project
        )
        assert project_config.overrides == {"custom": "value"}
        assert project_config.is_enabled

    def test_project_write_cannot_update_main_config(self) -> None:
        """Test that project:write users cannot update main data forwarder config"""
        data_forwarder = self.create_data_forwarder(
            provider=DataForwarderProviderSlug.SEGMENT,
            config={"write_key": "old_key"},
            is_enabled=True,
        )

        user = self.create_user()
        self.create_member(
            user=user,
            organization=self.organization,
            role="member",  # Has project:write but not org:write
            teams=[self.team],
            teamRole="admin",
        )
        self.login_as(user=user)

        payload = {
            "provider": DataForwarderProviderSlug.SEGMENT,
            "config": {"write_key": "new_key"},
            "is_enabled": False,
        }

        self.get_error_response(
            self.organization.slug, data_forwarder.id, status_code=400, **payload
        )

        # Config should remain unchanged
        data_forwarder.refresh_from_db()
        assert data_forwarder.config == {"write_key": "old_key"}
        assert data_forwarder.is_enabled

    @with_feature("organizations:service-accounts")
    def test_project_limited_service_account_enrolls_only_linked_projects(self) -> None:
        data_forwarder = self.create_data_forwarder(
            provider=DataForwarderProviderSlug.SEGMENT, config={"write_key": "org_key"}
        )
        linked = self.create_project(organization=self.organization)
        unlinked = self.create_project(organization=self.organization)
        authenticate_as_service_account(self, project_ids=[linked.id])

        self.get_error_response(
            self.organization.slug,
            data_forwarder.id,
            status_code=403,
            project_ids=[linked.id, unlinked.id],
        )
        assert not DataForwarderProject.objects.filter(data_forwarder=data_forwarder).exists()

        self.get_success_response(
            self.organization.slug, data_forwarder.id, status_code=200, project_ids=[linked.id]
        )
        assert set(
            DataForwarderProject.objects.filter(
                data_forwarder=data_forwarder, is_enabled=True
            ).values_list("project_id", flat=True)
        ) == {linked.id}

    @with_feature("organizations:service-accounts")
    def test_project_limited_service_account_cannot_unenroll_unlinked_project(self) -> None:
        data_forwarder = self.create_data_forwarder(
            provider=DataForwarderProviderSlug.SEGMENT, config={"write_key": "org_key"}
        )
        linked = self.create_project(organization=self.organization)
        unlinked = self.create_project(organization=self.organization)
        self.create_data_forwarder_project(data_forwarder=data_forwarder, project=unlinked)
        authenticate_as_service_account(self, project_ids=[linked.id])

        self.get_error_response(
            self.organization.slug, data_forwarder.id, status_code=403, project_ids=[linked.id]
        )
        assert DataForwarderProject.objects.get(
            data_forwarder=data_forwarder, project=unlinked
        ).is_enabled

    @with_feature("organizations:service-accounts")
    def test_project_limited_service_account_cannot_change_config_of_shared_forwarder(
        self,
    ) -> None:
        data_forwarder = self.create_data_forwarder(
            provider=DataForwarderProviderSlug.SEGMENT, config={"write_key": "org_key"}
        )
        linked = self.create_project(organization=self.organization)
        unlinked = self.create_project(organization=self.organization)
        self.create_data_forwarder_project(data_forwarder=data_forwarder, project=linked)
        self.create_data_forwarder_project(data_forwarder=data_forwarder, project=unlinked)
        authenticate_as_service_account(self, project_ids=[linked.id])

        self.get_error_response(
            self.organization.slug,
            data_forwarder.id,
            status_code=403,
            provider=DataForwarderProviderSlug.SEGMENT,
            config={"write_key": "new_key"},
            project_ids=[linked.id, unlinked.id],
        )
        data_forwarder.refresh_from_db()
        assert data_forwarder.config == {"write_key": "org_key"}

    @with_feature("organizations:service-accounts")
    def test_project_limited_service_account_changes_config_of_its_own_forwarder(self) -> None:
        data_forwarder = self.create_data_forwarder(
            provider=DataForwarderProviderSlug.SEGMENT, config={"write_key": "old_key"}
        )
        linked = self.create_project(organization=self.organization)
        unlinked = self.create_project(organization=self.organization)
        self.create_data_forwarder_project(data_forwarder=data_forwarder, project=linked)
        authenticate_as_service_account(self, project_ids=[linked.id])

        response = self.get_success_response(
            self.organization.slug,
            data_forwarder.id,
            status_code=200,
            provider=DataForwarderProviderSlug.SEGMENT,
            config={"write_key": "new_key"},
            project_ids=[linked.id],
        )
        assert response.data["config"] == {"write_key": "new_key"}

        # Neither the new projects nor auto-enrollment may reach past its linked projects.
        self.get_error_response(
            self.organization.slug,
            data_forwarder.id,
            status_code=403,
            provider=DataForwarderProviderSlug.SEGMENT,
            config={"write_key": "newer_key"},
            project_ids=[linked.id, unlinked.id],
        )
        self.get_error_response(
            self.organization.slug,
            data_forwarder.id,
            status_code=403,
            provider=DataForwarderProviderSlug.SEGMENT,
            config={"write_key": "newer_key"},
            enroll_new_projects=True,
            project_ids=[linked.id],
        )
        data_forwarder.refresh_from_db()
        assert data_forwarder.config == {"write_key": "new_key"}
        assert not data_forwarder.enroll_new_projects
        assert set(
            DataForwarderProject.objects.filter(data_forwarder=data_forwarder).values_list(
                "project_id", flat=True
            )
        ) == {linked.id}

    @with_feature("organizations:service-accounts")
    def test_project_limited_service_account_cannot_redirect_splunk_without_token(self) -> None:
        data_forwarder = self._create_splunk_forwarder()
        unlinked = self.create_project(organization=self.organization)
        self.create_data_forwarder_project(data_forwarder=data_forwarder, project=unlinked)
        authenticate_as_service_account(
            self, project_ids=[self.project.id], scopes=("org:read", "org:write", "project:write")
        )

        self.get_error_response(
            self.organization.slug,
            data_forwarder.id,
            status_code=400,
            project_id=self.project.id,
            overrides={"instance_url": "https://splunk-other.example.com"},
        )
        assert not DataForwarderProject.objects.filter(
            data_forwarder=data_forwarder, project=self.project
        ).exists()

    @with_feature("organizations:service-accounts")
    def test_all_projects_service_account_has_org_wide_access(self) -> None:
        data_forwarder = self.create_data_forwarder(
            provider=DataForwarderProviderSlug.SEGMENT, config={"write_key": "old_key"}
        )
        project = self.create_project(organization=self.organization)
        other_project = self.create_project(organization=self.organization)
        self.create_data_forwarder_project(data_forwarder=data_forwarder, project=other_project)
        authenticate_as_service_account(self, project_ids=None)

        response = self.get_success_response(
            self.organization.slug,
            data_forwarder.id,
            status_code=200,
            provider=DataForwarderProviderSlug.SEGMENT,
            config={"write_key": "new_key"},
            enroll_new_projects=True,
            project_ids=[project.id, other_project.id],
        )
        assert response.data["config"] == {"write_key": "new_key"}
        assert set(
            DataForwarderProject.objects.filter(data_forwarder=data_forwarder).values_list(
                "project_id", flat=True
            )
        ) == {project.id, other_project.id}


@cell_silo_test
class DataForwardingDetailsDeleteTest(DataForwardingDetailsEndpointTest):
    method = "DELETE"

    def test_without_data_forwarding_feature_flag_access(self) -> None:
        data_forwarder = self.create_data_forwarder(
            provider=DataForwarderProviderSlug.SEGMENT,
            config={"write_key": "old_key"},
            is_enabled=True,
        )
        with self.feature(
            {
                "organizations:data-forwarding": False,
            }
        ):
            response = self.client.delete(
                reverse(self.endpoint, args=(self.organization.slug, data_forwarder.id))
            )
            assert response.status_code == 204

    def test_delete_data_forwarder(self) -> None:
        data_forwarder = self.create_data_forwarder(
            provider=DataForwarderProviderSlug.SEGMENT,
            config={"write_key": "test_key"},
        )

        project1 = self.create_project(organization=self.organization)
        project2 = self.create_project(organization=self.organization)

        self.create_data_forwarder_project(
            data_forwarder=data_forwarder, project=project1, is_enabled=True
        )
        self.create_data_forwarder_project(
            data_forwarder=data_forwarder, project=project2, is_enabled=True
        )

        self.get_success_response(self.organization.slug, data_forwarder.id, status_code=204)

        assert not DataForwarder.objects.filter(id=data_forwarder.id).exists()

        assert not DataForwarderProject.objects.filter(data_forwarder_id=data_forwarder.id).exists()

    def test_delete_requires_permission(self) -> None:
        data_forwarder = self.create_data_forwarder(
            provider=DataForwarderProviderSlug.SEGMENT,
            config={"write_key": "test_key"},
        )

        user_without_permission = self.create_user()
        self.login_as(user=user_without_permission)

        self.get_error_response(self.organization.slug, data_forwarder.id, status_code=403)

        assert DataForwarder.objects.filter(id=data_forwarder.id).exists()

    def test_delete_nonexistent_data_forwarder(self) -> None:
        self.get_error_response(self.organization.slug, 99999, status_code=404)

    @with_feature("organizations:service-accounts")
    def test_project_limited_service_account_cannot_delete_shared_forwarder(self) -> None:
        data_forwarder = self.create_data_forwarder(
            provider=DataForwarderProviderSlug.SEGMENT, config={"write_key": "org_key"}
        )
        linked = self.create_project(organization=self.organization)
        unlinked = self.create_project(organization=self.organization)
        self.create_data_forwarder_project(data_forwarder=data_forwarder, project=unlinked)
        authenticate_as_service_account(self, project_ids=[linked.id])

        self.get_error_response(self.organization.slug, data_forwarder.id, status_code=403)
        assert DataForwarder.objects.filter(id=data_forwarder.id).exists()

    @with_feature("organizations:service-accounts")
    def test_project_limited_service_account_deletes_its_own_forwarder(self) -> None:
        data_forwarder = self.create_data_forwarder(
            provider=DataForwarderProviderSlug.SEGMENT, config={"write_key": "org_key"}
        )
        linked = self.create_project(organization=self.organization)
        self.create_data_forwarder_project(data_forwarder=data_forwarder, project=linked)
        authenticate_as_service_account(self, project_ids=[linked.id])

        self.get_success_response(self.organization.slug, data_forwarder.id, status_code=204)
        assert not DataForwarder.objects.filter(id=data_forwarder.id).exists()
