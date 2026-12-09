from datetime import UTC, datetime, timedelta

from django.db import connection
from django.db.models import F
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from sentry.api.serializers import serialize
from sentry.api.serializers.models.deploy import OrganizationDeploySerializer
from sentry.models.apitoken import ApiToken
from sentry.models.deploy import Deploy
from sentry.models.environment import Environment
from sentry.models.orgauthtoken import OrgAuthToken
from sentry.models.project import Project
from sentry.models.release import Release
from sentry.models.releaseprojectenvironment import ReleaseProjectEnvironment
from sentry.silo.base import SiloMode
from sentry.testutils.cases import APITestCase
from sentry.testutils.helpers.datetime import before_now
from sentry.testutils.silo import assume_test_silo_mode
from sentry.utils.security.orgauthtoken_token import generate_token, hash_token


class OrganizationDeploysTest(APITestCase):
    endpoint = "sentry-api-0-organization-deploys"

    def setUp(self) -> None:
        super().setUp()
        self.login_as(user=self.user)
        self.backend = self.create_project(slug="backend")
        self.frontend = self.create_project(slug="frontend")
        self.production = self.create_environment(name="production", project=self.backend)
        self.staging = self.create_environment(name="staging", project=self.backend)

    def create_deploy(
        self,
        release: Release,
        environment: Environment,
        date_finished: datetime,
        **kwargs: object,
    ) -> Deploy:
        return Deploy.objects.create(
            organization_id=release.organization_id,
            release=release,
            environment_id=environment.id,
            date_finished=date_finished,
            **kwargs,
        )

    def create_release_for(self, version: str, *projects: Project) -> Release:
        return self.create_release(
            project=projects[0], additional_projects=list(projects[1:]), version=version
        )

    def test_returns_full_history_most_recent_first(self) -> None:
        v1 = self.create_release_for("backend@1.0.0", self.backend)
        v2 = self.create_release_for("backend@2.0.0", self.backend)
        first = self.create_deploy(v1, self.production, before_now(hours=3))
        second = self.create_deploy(
            v2,
            self.production,
            before_now(hours=2),
            date_started=before_now(hours=2, minutes=5),
            name="Deploy 2",
            url="https://ci.example.com/2",
        )
        # A rollback: v1 is deployed to the same environment again.
        rollback = self.create_deploy(v1, self.production, before_now(hours=1))

        response = self.get_success_response(self.organization.slug)

        assert [d["id"] for d in response.data] == [
            str(rollback.id),
            str(second.id),
            str(first.id),
        ]
        assert [d["release"] for d in response.data] == [
            "backend@1.0.0",
            "backend@2.0.0",
            "backend@1.0.0",
        ]
        assert response.data[1] == {
            "id": str(second.id),
            "environment": "production",
            "dateStarted": second.date_started,
            "dateFinished": second.date_finished,
            "name": "Deploy 2",
            "url": "https://ci.example.com/2",
            "release": "backend@2.0.0",
            "projects": [{"id": str(self.backend.id), "slug": "backend"}],
        }

    def test_time_window(self) -> None:
        release = self.create_release_for("backend@1.0.0", self.backend)
        now = datetime.now(UTC)
        old = self.create_deploy(release, self.production, now - timedelta(days=120))
        last_week = self.create_deploy(release, self.production, now - timedelta(days=7))
        recent = self.create_deploy(release, self.production, now - timedelta(hours=1))

        # Defaults to the last 90 days.
        response = self.get_success_response(self.organization.slug)
        assert [d["id"] for d in response.data] == [str(recent.id), str(last_week.id)]

        response = self.get_success_response(self.organization.slug, statsPeriod="1d")
        assert [d["id"] for d in response.data] == [str(recent.id)]

        response = self.get_success_response(
            self.organization.slug,
            start=(now - timedelta(days=121)).isoformat(),
            end=(now - timedelta(days=6)).isoformat(),
        )
        assert [d["id"] for d in response.data] == [str(last_week.id), str(old.id)]

    def test_window_includes_start_and_excludes_end(self) -> None:
        release = self.create_release_for("backend@1.0.0", self.backend)
        start = before_now(hours=2).replace(microsecond=0)
        end = before_now(hours=1).replace(microsecond=0)
        at_start = self.create_deploy(release, self.production, start)
        self.create_deploy(release, self.production, end)

        response = self.get_success_response(
            self.organization.slug, start=start.isoformat(), end=end.isoformat()
        )
        assert [d["id"] for d in response.data] == [str(at_start.id)]

    def test_stats_period_overrides_start_and_end(self) -> None:
        release = self.create_release_for("backend@1.0.0", self.backend)
        recent = self.create_deploy(release, self.production, before_now(hours=1))
        self.create_deploy(release, self.production, before_now(days=7))

        response = self.get_success_response(
            self.organization.slug,
            statsPeriod="1d",
            start=before_now(days=8).isoformat(),
            end=before_now(days=6).isoformat(),
        )
        assert [d["id"] for d in response.data] == [str(recent.id)]

    def test_invalid_time_window(self) -> None:
        self.get_error_response(self.organization.slug, start="null", end="null", status_code=400)
        self.get_error_response(
            self.organization.slug, start=before_now(hours=1).isoformat(), status_code=400
        )
        self.get_error_response(
            self.organization.slug, end=before_now(hours=1).isoformat(), status_code=400
        )
        self.get_error_response(
            self.organization.slug,
            start=before_now(hours=1).isoformat(),
            end=before_now(hours=2).isoformat(),
            status_code=400,
        )
        self.get_error_response(self.organization.slug, statsPeriod="nope", status_code=400)

    def test_filter_by_environment(self) -> None:
        release = self.create_release_for("backend@1.0.0", self.backend)
        to_staging = self.create_deploy(release, self.staging, before_now(hours=2))
        to_production = self.create_deploy(release, self.production, before_now(hours=1))

        response = self.get_success_response(self.organization.slug, environment="staging")
        assert [d["id"] for d in response.data] == [str(to_staging.id)]
        assert response.data[0]["environment"] == "staging"

        response = self.get_success_response(
            self.organization.slug, environment=["staging", "production"]
        )
        assert [d["id"] for d in response.data] == [str(to_production.id), str(to_staging.id)]

        self.get_error_response(self.organization.slug, environment="nope", status_code=404)

    def test_filter_by_release_environment(self) -> None:
        vercel_production = self.create_environment(name="vercel-production", project=self.backend)
        vercel_preview = self.create_environment(name="vercel-preview", project=self.backend)
        # Events of this release arrive in production. Its deploys carry other names.
        running = self.create_release(
            project=self.backend, version="backend@1.0.0", environments=[self.production]
        )
        preview_only = self.create_release_for("backend@2.0.0", self.backend)
        to_staging = self.create_deploy(running, self.staging, before_now(hours=3))
        to_vercel_production = self.create_deploy(running, vercel_production, before_now(hours=2))
        self.create_deploy(preview_only, vercel_preview, before_now(hours=1))

        response = self.get_success_response(
            self.organization.slug, releaseEnvironment="production"
        )
        assert [d["id"] for d in response.data] == [
            str(to_vercel_production.id),
            str(to_staging.id),
        ]
        # Each deploy keeps the name it was recorded under.
        assert [d["environment"] for d in response.data] == ["vercel-production", "staging"]

        # No deploy was recorded under the name the events carry.
        response = self.get_success_response(self.organization.slug, environment="production")
        assert response.data == []

        # Both filters apply when both are sent.
        response = self.get_success_response(
            self.organization.slug,
            releaseEnvironment="production",
            environment="vercel-production",
        )
        assert [d["id"] for d in response.data] == [str(to_vercel_production.id)]

        response = self.get_success_response(
            self.organization.slug, releaseEnvironment="vercel-preview"
        )
        assert response.data == []

        self.get_error_response(self.organization.slug, releaseEnvironment="nope", status_code=404)
        self.get_error_response(
            self.organization.slug, releaseEnvironment=["production", "nope"], status_code=404
        )

    def test_release_environment_takes_several_names(self) -> None:
        in_production = self.create_release(
            project=self.backend, version="backend@1.0.0", environments=[self.production]
        )
        in_staging = self.create_release(
            project=self.backend, version="backend@2.0.0", environments=[self.staging]
        )
        nowhere = self.create_release_for("backend@3.0.0", self.backend)
        first = self.create_deploy(in_production, self.production, before_now(hours=3))
        second = self.create_deploy(in_staging, self.staging, before_now(hours=2))
        self.create_deploy(nowhere, self.staging, before_now(hours=1))

        response = self.get_success_response(
            self.organization.slug, releaseEnvironment=["production", "staging"]
        )
        assert [d["id"] for d in response.data] == [str(second.id), str(first.id)]

    def test_release_environment_takes_the_empty_name(self) -> None:
        # Events that report no environment arrive in the environment with the empty name.
        no_environment = self.create_environment(name="", project=self.backend)
        unnamed = self.create_release(
            project=self.backend, version="backend@1.0.0", environments=[no_environment]
        )
        in_production = self.create_release(
            project=self.backend, version="backend@2.0.0", environments=[self.production]
        )
        deploy = self.create_deploy(unnamed, self.staging, before_now(hours=2))
        self.create_deploy(in_production, self.production, before_now(hours=1))

        response = self.get_success_response(self.organization.slug, releaseEnvironment="")
        assert [d["id"] for d in response.data] == [str(deploy.id)]

    def test_release_environment_includes_deploys_recorded_under_the_name(self) -> None:
        # Creating a deploy ties its release to the deploy's environment, so a deploy recorded
        # under the name is matched before any event of the release arrives.
        release = self.create_release_for("backend@1.0.0", self.backend)
        url = reverse(
            "sentry-api-0-organization-release-deploys",
            kwargs={
                "organization_id_or_slug": self.organization.slug,
                "version": release.version,
            },
        )
        created = self.client.post(url, {"environment": "production"})
        assert created.status_code == 201, created.content

        response = self.get_success_response(
            self.organization.slug, releaseEnvironment="production"
        )
        assert [d["id"] for d in response.data] == [created.data["id"]]

    def test_release_environment_is_matched_per_project(self) -> None:
        self.production.add_project(self.frontend)
        shared = self.create_release_for("shared@1.0.0", self.backend, self.frontend)
        # Only the frontend's events of this release arrive in production.
        ReleaseProjectEnvironment.objects.create(
            release=shared, project=self.frontend, environment=self.production
        )
        deploy = self.create_deploy(shared, self.staging, before_now(hours=1))

        response = self.get_success_response(
            self.organization.slug, project=self.frontend.id, releaseEnvironment="production"
        )
        assert [d["id"] for d in response.data] == [str(deploy.id)]

        response = self.get_success_response(
            self.organization.slug, project=self.backend.id, releaseEnvironment="production"
        )
        assert response.data == []

        response = self.get_success_response(
            self.organization.slug, releaseEnvironment="production"
        )
        assert [d["id"] for d in response.data] == [str(deploy.id)]

    def test_filter_by_project(self) -> None:
        backend_release = self.create_release_for("backend@1.0.0", self.backend)
        frontend_release = self.create_release_for("frontend@1.0.0", self.frontend)
        shared_release = self.create_release_for("abc123", self.backend, self.frontend)
        backend_deploy = self.create_deploy(backend_release, self.production, before_now(hours=3))
        frontend_deploy = self.create_deploy(frontend_release, self.production, before_now(hours=2))
        shared_deploy = self.create_deploy(shared_release, self.production, before_now(hours=1))

        response = self.get_success_response(self.organization.slug, project=self.backend.id)
        assert [d["id"] for d in response.data] == [str(shared_deploy.id), str(backend_deploy.id)]
        # Only the requested projects are listed.
        assert response.data[0]["projects"] == [{"id": str(self.backend.id), "slug": "backend"}]

        response = self.get_success_response(self.organization.slug, project=self.frontend.slug)
        assert [d["id"] for d in response.data] == [str(shared_deploy.id), str(frontend_deploy.id)]

        response = self.get_success_response(self.organization.slug)
        assert [d["id"] for d in response.data] == [
            str(shared_deploy.id),
            str(frontend_deploy.id),
            str(backend_deploy.id),
        ]
        assert response.data[0]["projects"] == [
            {"id": str(self.backend.id), "slug": "backend"},
            {"id": str(self.frontend.id), "slug": "frontend"},
        ]

    def test_unknown_project_is_forbidden(self) -> None:
        release = self.create_release_for("backend@1.0.0", self.backend)
        self.create_deploy(release, self.production, before_now(hours=1))

        self.get_error_response(self.organization.slug, project="no-such-project", status_code=403)
        self.get_error_response(
            self.organization.slug, projectSlug="no-such-project", status_code=403
        )
        self.get_error_response(
            self.organization.slug, project=["no-such-project", self.backend.slug], status_code=403
        )

    def test_deleted_environment(self) -> None:
        release = self.create_release_for("backend@1.0.0", self.backend)
        Deploy.objects.create(
            organization_id=self.organization.id,
            release=release,
            environment_id=self.staging.id + 1000,
            date_finished=before_now(hours=1),
        )

        response = self.get_success_response(self.organization.slug)
        assert [d["environment"] for d in response.data] == [None]

    def test_pagination(self) -> None:
        release = self.create_release_for("backend@1.0.0", self.backend)
        deploys = [
            self.create_deploy(release, self.production, before_now(hours=hours))
            for hours in (1, 2, 3)
        ]

        response = self.get_success_response(self.organization.slug, per_page=2)
        assert [d["id"] for d in response.data] == [str(deploys[0].id), str(deploys[1].id)]

        response = self.get_success_response(
            self.organization.slug, per_page=2, cursor=self.get_cursor_headers(response)[1]
        )
        assert [d["id"] for d in response.data] == [str(deploys[2].id)]

    def test_pagination_is_stable_when_deploys_finish_at_the_same_time(self) -> None:
        release = self.create_release_for("backend@1.0.0", self.backend)
        finished = before_now(hours=1)
        first, second, third = (
            self.create_deploy(release, self.production, finished) for _ in range(3)
        )

        response = self.get_success_response(self.organization.slug, per_page=2)
        assert [d["id"] for d in response.data] == [str(third.id), str(second.id)]

        response = self.get_success_response(
            self.organization.slug, per_page=2, cursor=self.get_cursor_headers(response)[1]
        )
        assert [d["id"] for d in response.data] == [str(first.id)]

    def test_does_not_return_other_organizations_deploys(self) -> None:
        other_org = self.create_organization()
        other_project = self.create_project(organization=other_org)
        other_release = self.create_release(project=other_project, version="backend@1.0.0")
        other_env = self.create_environment(name="production", project=other_project)
        self.create_deploy(other_release, other_env, before_now(hours=1))

        response = self.get_success_response(self.organization.slug)
        assert response.data == []

    def test_only_returns_deploys_for_accessible_projects(self) -> None:
        self.organization.flags.allow_joinleave = False
        self.organization.save()
        member = self.create_user(is_superuser=False)
        team = self.create_team(organization=self.organization)
        self.create_member(user=member, organization=self.organization, role="member", teams=[team])
        visible_project = self.create_project(teams=[team], slug="visible")
        visible_release = self.create_release_for("visible@1.0.0", visible_project)
        hidden_release = self.create_release_for("backend@1.0.0", self.backend)
        shared_release = self.create_release_for("abc123", visible_project, self.backend)
        visible_deploy = self.create_deploy(visible_release, self.production, before_now(hours=3))
        self.create_deploy(hidden_release, self.production, before_now(hours=2))
        shared_deploy = self.create_deploy(shared_release, self.production, before_now(hours=1))
        self.login_as(user=member)

        response = self.get_success_response(self.organization.slug)
        assert [d["id"] for d in response.data] == [str(shared_deploy.id), str(visible_deploy.id)]
        assert response.data[0]["projects"] == [{"id": str(visible_project.id), "slug": "visible"}]

        # Asking for a project the member cannot access is refused, not silently dropped.
        self.get_error_response(self.organization.slug, project=self.backend.id, status_code=403)
        self.get_error_response(
            self.organization.slug, project=[self.backend.id, visible_project.id], status_code=403
        )

        # A token of that member without release scopes is limited the same way.
        with assume_test_silo_mode(SiloMode.CONTROL):
            token = ApiToken.objects.create(user=member, scope_list=["project:read"])
        response = self.client_class().get(
            f"/api/0/organizations/{self.organization.slug}/deploys/",
            HTTP_AUTHORIZATION=f"Bearer {token.plaintext_token}",
        )
        assert response.status_code == 200
        assert [d["id"] for d in response.data] == [str(shared_deploy.id), str(visible_deploy.id)]

    def test_open_membership_covers_projects_of_other_teams(self) -> None:
        member = self.create_user(is_superuser=False)
        team = self.create_team(organization=self.organization)
        self.create_member(user=member, organization=self.organization, role="member", teams=[team])
        own_project = self.create_project(teams=[team], slug="own")
        own_deploy = self.create_deploy(
            self.create_release_for("own@1.0.0", own_project), self.production, before_now(hours=2)
        )
        other_deploy = self.create_deploy(
            self.create_release_for("backend@1.0.0", self.backend),
            self.production,
            before_now(hours=1),
        )
        self.login_as(user=member)

        response = self.get_success_response(self.organization.slug)
        assert [d["id"] for d in response.data] == [str(other_deploy.id), str(own_deploy.id)]

        response = self.get_success_response(self.organization.slug, project=self.backend.slug)
        assert [d["id"] for d in response.data] == [str(other_deploy.id)]

        # A blank `project` counts as no project.
        response = self.get_success_response(self.organization.slug, project="")
        assert [d["id"] for d in response.data] == [str(other_deploy.id), str(own_deploy.id)]

    def test_release_tokens_cover_every_project(self) -> None:
        # As on the releases list, a user token with `project:releases` and an org token
        # with `org:ci` are not limited to the member's projects.
        self.organization.flags.allow_joinleave = False
        self.organization.save()
        member = self.create_user(is_superuser=False)
        team = self.create_team(organization=self.organization)
        self.create_member(user=member, organization=self.organization, role="member", teams=[team])
        own_project = self.create_project(teams=[team], slug="own")
        own_deploy = self.create_deploy(
            self.create_release_for("own@1.0.0", own_project), self.production, before_now(hours=2)
        )
        other_deploy = self.create_deploy(
            self.create_release_for("backend@1.0.0", self.backend),
            self.production,
            before_now(hours=1),
        )
        org_token = generate_token(self.organization.slug, "")
        with assume_test_silo_mode(SiloMode.CONTROL):
            user_token = ApiToken.objects.create(user=member, scope_list=["project:releases"])
            OrgAuthToken.objects.create(
                organization_id=self.organization.id,
                name="ci",
                token_hashed=hash_token(org_token),
                token_last_characters="ABCD",
                scope_list=["org:ci"],
                date_last_used=None,
            )
        url = f"/api/0/organizations/{self.organization.slug}/deploys/"

        for token in (user_token.plaintext_token, org_token):
            client = self.client_class()
            response = client.get(url, HTTP_AUTHORIZATION=f"Bearer {token}")
            assert response.status_code == 200
            assert [d["id"] for d in response.data] == [str(other_deploy.id), str(own_deploy.id)]

            response = client.get(
                url, {"project": "no-such-project"}, HTTP_AUTHORIZATION=f"Bearer {token}"
            )
            assert response.status_code == 403

    def test_requires_authentication_and_scope(self) -> None:
        client = self.client_class()
        response = client.get(f"/api/0/organizations/{self.organization.slug}/deploys/")
        assert response.status_code == 401

        with assume_test_silo_mode(SiloMode.CONTROL):
            token = ApiToken.objects.create(user=self.user, scope_list=["event:read"])
        response = client.get(
            f"/api/0/organizations/{self.organization.slug}/deploys/",
            HTTP_AUTHORIZATION=f"Bearer {token.plaintext_token}",
        )
        assert response.status_code == 403

    def test_serializer_does_not_query_per_deploy(self) -> None:
        releases = [
            self.create_release_for(f"backend@{n}.0.0", self.backend, self.frontend)
            for n in range(3)
        ]
        for release in releases:
            self.create_deploy(release, self.production, before_now(hours=1))
            self.create_deploy(release, self.staging, before_now(hours=2))
        deploys = list(Deploy.objects.annotate(release_version=F("release__version")))

        with CaptureQueriesContext(connection) as queries:
            serialize(
                deploys,
                self.user,
                OrganizationDeploySerializer(projects=[self.backend, self.frontend]),
            )
        # One for the environment names, one for the releases' projects.
        assert len(queries) == 2

    def test_no_projects(self) -> None:
        organization = self.create_organization(owner=self.user)
        response = self.get_success_response(organization.slug)
        assert response.data == []
