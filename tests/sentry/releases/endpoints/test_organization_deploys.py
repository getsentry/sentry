from datetime import UTC, datetime, timedelta

from django.db import connection
from django.db.models import F
from django.test.utils import CaptureQueriesContext

from sentry.api.serializers import serialize
from sentry.api.serializers.models.deploy import OrganizationDeploySerializer
from sentry.models.apitoken import ApiToken
from sentry.models.deploy import Deploy
from sentry.models.environment import Environment
from sentry.models.orgauthtoken import OrgAuthToken
from sentry.models.project import Project
from sentry.models.release import Release
from sentry.silo.base import SiloMode
from sentry.testutils.cases import APITestCase
from sentry.testutils.helpers.datetime import before_now
from sentry.testutils.silo import assume_test_silo_mode
from sentry.utils import json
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
            user_agent="sentry-cli/2.58.2",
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
            "userAgent": "sentry-cli/2.58.2",
        }
        # Deploys created before the user agent was recorded have none.
        assert response.data[0]["userAgent"] is None
        assert response.data[2]["userAgent"] is None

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

    def test_filter_by_url(self) -> None:
        release = self.create_release_for("backend@1.0.0", self.backend)
        other_release = self.create_release_for("backend@2.0.0", self.backend)
        url = "https://backend-abc123.example.app"
        now = datetime.now(UTC)
        # Older than the default 90-day window.
        old = self.create_deploy(release, self.production, now - timedelta(days=120), url=url)
        recent = self.create_deploy(other_release, self.staging, now - timedelta(hours=1), url=url)
        self.create_deploy(
            release, self.production, now - timedelta(hours=2), url="https://other.example.app"
        )
        self.create_deploy(release, self.production, now - timedelta(hours=3))

        # Without a window, deploys from any time are returned, across releases and
        # environments.
        response = self.get_success_response(self.organization.slug, url=url)
        assert [d["id"] for d in response.data] == [str(recent.id), str(old.id)]
        assert [d["url"] for d in response.data] == [url, url]

        # A window that the request sends still applies.
        response = self.get_success_response(self.organization.slug, url=url, statsPeriod="1d")
        assert [d["id"] for d in response.data] == [str(recent.id)]

        response = self.get_success_response(
            self.organization.slug,
            url=url,
            start=(now - timedelta(days=121)).isoformat(),
            end=(now - timedelta(days=119)).isoformat(),
        )
        assert [d["id"] for d in response.data] == [str(old.id)]

        response = self.get_success_response(
            self.organization.slug, url=url, environment="production"
        )
        assert [d["id"] for d in response.data] == [str(old.id)]

    def test_filter_by_url_is_an_exact_match(self) -> None:
        release = self.create_release_for("backend@1.0.0", self.backend)
        url = "https://backend-abc123.example.app"
        self.create_deploy(release, self.production, before_now(hours=1), url=url)

        for other_url in (
            "https://backend-abc123.example.app/",
            "https://BACKEND-abc123.example.app",
            "http://backend-abc123.example.app",
            "https://backend-abc123.example",
            "backend-abc123.example.app",
        ):
            response = self.get_success_response(self.organization.slug, url=other_url)
            assert response.data == [], other_url

    def test_blank_url_is_no_url_filter(self) -> None:
        release = self.create_release_for("backend@1.0.0", self.backend)
        self.create_deploy(
            release, self.production, before_now(days=120), url="https://ci.example.com/1"
        )
        recent = self.create_deploy(release, self.production, before_now(hours=1))

        # Every deploy is returned, and the default window still applies.
        response = self.get_success_response(self.organization.slug, url="")
        assert [d["id"] for d in response.data] == [str(recent.id)]

    def test_filter_by_url_and_project(self) -> None:
        url = "https://shared.example.app"
        backend_deploy = self.create_deploy(
            self.create_release_for("backend@1.0.0", self.backend),
            self.production,
            before_now(days=120),
            url=url,
        )
        frontend_deploy = self.create_deploy(
            self.create_release_for("frontend@1.0.0", self.frontend),
            self.production,
            before_now(hours=1),
            url=url,
        )

        response = self.get_success_response(self.organization.slug, url=url)
        assert [d["id"] for d in response.data] == [
            str(frontend_deploy.id),
            str(backend_deploy.id),
        ]

        response = self.get_success_response(
            self.organization.slug, url=url, project=self.backend.slug
        )
        assert [d["id"] for d in response.data] == [str(backend_deploy.id)]

        self.get_error_response(
            self.organization.slug, url=url, project="no-such-project", status_code=403
        )

    def test_filter_by_url_does_not_return_other_organizations_deploys(self) -> None:
        url = "https://shared.example.app"
        other_org = self.create_organization()
        other_project = self.create_project(organization=other_org)
        other_env = self.create_environment(name="production", project=other_project)
        self.create_deploy(
            self.create_release(project=other_project, version="backend@1.0.0"),
            other_env,
            before_now(days=120),
            url=url,
        )

        response = self.get_success_response(self.organization.slug, url=url)
        assert response.data == []

    def test_filter_by_url_keeps_whitespace(self) -> None:
        release = self.create_release_for("backend@1.0.0", self.backend)
        url = "https://backend-abc123.example.app"
        self.create_deploy(release, self.production, before_now(hours=1), url=url)

        # The value is not trimmed, so a padded URL is looked up as sent and matches nothing.
        response = self.get_success_response(self.organization.slug, url=f" {url} ")
        assert response.data == []

    def test_user_agent(self) -> None:
        release = self.create_release_for("backend@1.0.0", self.backend)
        self.create_deploy(release, self.production, before_now(hours=3))
        self.create_deploy(release, self.production, before_now(hours=2), user_agent="")
        self.create_deploy(
            release,
            self.production,
            before_now(hours=1),
            user_agent="sentry-cli/2.58.2 vite-plugin/4.6.1",
        )

        response = self.get_success_response(self.organization.slug)
        assert [d["userAgent"] for d in response.data] == [
            "sentry-cli/2.58.2 vite-plugin/4.6.1",
            "",
            None,
        ]

    def test_exclude_user_agent_prefix(self) -> None:
        release = self.create_release_for("backend@1.0.0", self.backend)
        user_agents = [
            None,
            "",
            "sentry-cli/2.58.2",
            "sentry_vercel/1.0",
            "sentry_vercel/",
            # `_` and `%` in the prefix are literal, not wildcards.
            "sentry-vercel/1.0",
            # Case-sensitive.
            "Sentry_Vercel/1.0",
            # Not at the start.
            "curl/8.7.1 sentry_vercel/1.0",
        ]
        deploys = [
            self.create_deploy(
                release, self.production, before_now(hours=len(user_agents) - i), user_agent=ua
            )
            for i, ua in enumerate(user_agents)
        ]

        response = self.get_success_response(
            self.organization.slug, excludeUserAgentPrefix="sentry_vercel/"
        )
        assert [d["userAgent"] for d in response.data] == [
            "curl/8.7.1 sentry_vercel/1.0",
            "Sentry_Vercel/1.0",
            "sentry-vercel/1.0",
            "sentry-cli/2.58.2",
            "",
            None,
        ]

        response = self.get_success_response(self.organization.slug, excludeUserAgentPrefix="s%")
        assert len(response.data) == len(deploys)

    def test_blank_exclude_user_agent_prefix_is_no_filter(self) -> None:
        release = self.create_release_for("backend@1.0.0", self.backend)
        deploys = [
            self.create_deploy(release, self.production, before_now(hours=2)),
            self.create_deploy(
                release, self.production, before_now(hours=1), user_agent="sentry-cli/2.58.2"
            ),
        ]

        response = self.get_success_response(self.organization.slug, excludeUserAgentPrefix="")
        assert len(response.data) == len(deploys)

    def test_exclude_user_agent_prefix_keeps_the_default_window(self) -> None:
        release = self.create_release_for("backend@1.0.0", self.backend)
        now = datetime.now(UTC)
        old = self.create_deploy(
            release, self.production, now - timedelta(days=120), user_agent="sentry-cli/2.58.2"
        )
        self.create_deploy(
            release, self.production, now - timedelta(hours=1), user_agent="sentry_vercel/1.0"
        )

        # Unlike `url`, this filter does not lift the default 90 days.
        response = self.get_success_response(
            self.organization.slug, excludeUserAgentPrefix="sentry_vercel/"
        )
        assert response.data == []

        response = self.get_success_response(
            self.organization.slug,
            excludeUserAgentPrefix="sentry_vercel/",
            start=(now - timedelta(days=121)).isoformat(),
            end=now.isoformat(),
        )
        assert [d["id"] for d in response.data] == [str(old.id)]

    def test_exclude_user_agent_prefix_finds_another_client_in_a_window(self) -> None:
        # One request answers "did anything but this client create a deploy for the
        # project lately": the newest such deploy, or nothing.
        backend_release = self.create_release_for("backend@1.0.0", self.backend)
        frontend_release = self.create_release_for("frontend@1.0.0", self.frontend)
        query = {
            "project": self.backend.slug,
            "statsPeriod": "30d",
            "excludeUserAgentPrefix": "sentry_vercel/",
            "per_page": 1,
        }
        for hours in (1, 2, 3):
            self.create_deploy(
                backend_release,
                self.production,
                before_now(hours=hours),
                user_agent="sentry_vercel/1.0",
            )
        # Outside the window, and on another project's release.
        self.create_deploy(
            backend_release, self.production, before_now(days=31), user_agent="sentry-cli/2.58.2"
        )
        self.create_deploy(
            frontend_release, self.production, before_now(hours=1), user_agent="sentry-cli/2.58.2"
        )

        response = self.get_success_response(self.organization.slug, **query)
        assert response.data == []

        self.create_deploy(
            backend_release, self.staging, before_now(days=29), user_agent="sentry-cli/2.58.2"
        )
        newest = self.create_deploy(backend_release, self.staging, before_now(days=20))

        response = self.get_success_response(self.organization.slug, **query)
        assert [d["id"] for d in response.data] == [str(newest.id)]
        assert response.data[0]["userAgent"] is None

    def test_exclude_user_agent_prefix_with_environment(self) -> None:
        release = self.create_release_for("backend@1.0.0", self.backend)
        self.create_deploy(
            release, self.production, before_now(hours=3), user_agent="sentry_vercel/1.0"
        )
        production = self.create_deploy(
            release, self.production, before_now(hours=2), user_agent="sentry-cli/2.58.2"
        )
        self.create_deploy(
            release, self.staging, before_now(hours=1), user_agent="sentry-cli/2.58.2"
        )

        response = self.get_success_response(
            self.organization.slug,
            excludeUserAgentPrefix="sentry_vercel/",
            environment="production",
        )
        assert [d["id"] for d in response.data] == [str(production.id)]

    def test_exclude_user_agent_prefix_keeps_whitespace(self) -> None:
        release = self.create_release_for("backend@1.0.0", self.backend)
        self.create_deploy(
            release, self.production, before_now(hours=2), user_agent=" sentry-cli/2.58.2"
        )
        no_space = self.create_deploy(
            release, self.production, before_now(hours=1), user_agent="sentry-cli/2.58.2"
        )

        # The prefix is not trimmed, so only the user agent with the leading space matches.
        response = self.get_success_response(
            self.organization.slug, excludeUserAgentPrefix=" sentry-cli/"
        )
        assert [d["id"] for d in response.data] == [str(no_space.id)]

    def test_invalid_exclude_user_agent_prefix(self) -> None:
        response = self.get_error_response(
            self.organization.slug, status_code=400, excludeUserAgentPrefix="a\x00b"
        )
        assert "excludeUserAgentPrefix" in response.data

    def test_exclude_user_agent_prefix_with_url_and_environment(self) -> None:
        release = self.create_release_for("backend@1.0.0", self.backend)
        url = "https://backend-abc123.example.app"
        ours = {"url": url, "user_agent": "sentry_vercel/1.0"}
        theirs = {"url": url, "user_agent": "sentry-cli/2.58.2"}
        self.create_deploy(release, self.production, before_now(days=120), **ours)
        old = self.create_deploy(release, self.production, before_now(days=100), **theirs)
        staging = self.create_deploy(release, self.staging, before_now(hours=1), **theirs)
        self.create_deploy(
            release, self.production, before_now(hours=2), user_agent="sentry-cli/2.58.2"
        )

        # `url` still lifts the default window when both filters are sent.
        response = self.get_success_response(
            self.organization.slug, url=url, excludeUserAgentPrefix="sentry_vercel/"
        )
        assert [d["id"] for d in response.data] == [str(staging.id), str(old.id)]

        response = self.get_success_response(
            self.organization.slug,
            url=url,
            excludeUserAgentPrefix="sentry_vercel/",
            environment="production",
        )
        assert [d["id"] for d in response.data] == [str(old.id)]

    def test_invalid_url(self) -> None:
        response = self.get_error_response(self.organization.slug, status_code=400, url="a\x00b")
        assert "url" in response.data

    def test_date_finished_keeps_sub_second_precision(self) -> None:
        release = self.create_release_for("backend@1.0.0", self.backend)
        url = "https://backend-abc123.example.app"
        finished = before_now(days=120).replace(microsecond=123456)
        self.create_deploy(release, self.production, finished, url=url)

        response = self.get_success_response(self.organization.slug, url=url)
        assert response.data[0]["dateFinished"] == finished
        # The rendered timestamp keeps the microseconds, so a caller can compare times exactly.
        assert json.loads(response.content)[0]["dateFinished"] == finished.strftime(
            "%Y-%m-%dT%H:%M:%S.123456Z"
        )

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
