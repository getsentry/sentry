from datetime import timedelta

from django.urls import reverse
from django.utils import timezone

from sentry.models.project import Project
from sentry.preprod.models import PreprodArtifact
from sentry.preprod.snapshots.models import PreprodSnapshotMetrics
from sentry.testutils.cases import APITestCase


class OrganizationPreprodSnapshotListTest(APITestCase):
    def setUp(self) -> None:
        super().setUp()
        self.login_as(user=self.user)
        self.org = self.create_organization(owner=self.user)
        self.project = self.create_project(organization=self.org)
        self.url = reverse("sentry-api-0-organization-preprod-snapshots", args=[self.org.slug])

    def _create_snapshot(
        self,
        project: Project | None = None,
        app_id: str = "com.example.app",
        head_ref: str | None = None,
        minutes_ago: int = 0,
    ) -> PreprodArtifact:
        commit_comparison = None
        if head_ref is not None:
            commit_comparison = self.create_commit_comparison(
                organization=self.org, head_ref=head_ref
            )
        artifact = PreprodArtifact.objects.create(
            project=project or self.project,
            state=PreprodArtifact.ArtifactState.UPLOADED,
            app_id=app_id,
            commit_comparison=commit_comparison,
        )
        artifact.update(date_added=timezone.now() - timedelta(minutes=minutes_ago))
        PreprodSnapshotMetrics.objects.create(preprod_artifact=artifact, image_count=3)
        return artifact

    def test_lists_snapshots_newest_first(self) -> None:
        older = self._create_snapshot(minutes_ago=10)
        newer = self._create_snapshot(head_ref="main")

        response = self.client.get(self.url)

        assert response.status_code == 200
        assert [item["head_artifact_id"] for item in response.data] == [
            str(newer.id),
            str(older.id),
        ]
        item = response.data[0]
        assert item["project_slug"] == self.project.slug
        assert item["app_id"] == "com.example.app"
        assert item["state"] == "UPLOADED"
        assert item["image_count"] == 3
        assert item["is_selective"] is False
        assert item["vcs_info"]["head_ref"] == "main"
        assert response.data[1]["vcs_info"] == {}

    def test_skips_builds_without_snapshots(self) -> None:
        PreprodArtifact.objects.create(
            project=self.project, state=PreprodArtifact.ArtifactState.UPLOADED
        )
        snapshot = self._create_snapshot()

        response = self.client.get(self.url)

        assert response.status_code == 200
        assert [item["head_artifact_id"] for item in response.data] == [str(snapshot.id)]

    def test_skips_expired_snapshots(self) -> None:
        expired = self._create_snapshot()
        expired.update(date_expires=timezone.now() - timedelta(minutes=1))
        snapshot = self._create_snapshot()

        response = self.client.get(self.url)

        assert response.status_code == 200
        assert [item["head_artifact_id"] for item in response.data] == [str(snapshot.id)]

    def test_filters(self) -> None:
        other_project = self.create_project(organization=self.org)
        match = self._create_snapshot(head_ref="main")
        self._create_snapshot(project=other_project, head_ref="main")
        self._create_snapshot(app_id="com.example.other", head_ref="main")
        self._create_snapshot(head_ref="feature")

        response = self.client.get(
            self.url,
            {"project": self.project.slug, "app_id": "com.example.app", "branch": "main"},
        )

        assert response.status_code == 200
        assert [item["head_artifact_id"] for item in response.data] == [str(match.id)]

    def test_paginates(self) -> None:
        for minutes_ago in range(3):
            self._create_snapshot(minutes_ago=minutes_ago)

        response = self.client.get(self.url, {"per_page": 2})

        assert response.status_code == 200
        assert len(response.data) == 2
        assert 'rel="next"; results="true"' in response["Link"]

    def test_hides_inaccessible_projects(self) -> None:
        self.org.flags.allow_joinleave = False
        self.org.save()
        team = self.create_team(organization=self.org)
        hidden_project = self.create_project(organization=self.org, teams=[team])
        self._create_snapshot(project=hidden_project)
        member = self.create_user()
        self.create_member(organization=self.org, user=member, role="member", teams=[])
        self.login_as(user=member)

        response = self.client.get(self.url)

        assert response.status_code == 200
        assert response.data == []
