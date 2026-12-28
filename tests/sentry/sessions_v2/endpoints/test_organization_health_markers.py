from django.urls import reverse

from sentry.sessions_v2.health_markers import DEFAULT_HEALTH_MARKERS
from sentry.sessions_v2.models import HealthMarker, HealthMarkerKind
from sentry.testutils.cases import APITestCase
from sentry.testutils.helpers.features import with_feature
from sentry.testutils.helpers.options import override_options

FEATURE = "organizations:sessions-v2"
DEFAULT_IDS = ["crashed", "anr", "errored", "unhandled"]


class HealthMarkerTestCase(APITestCase):
    def setUp(self) -> None:
        super().setUp()
        self.login_as(user=self.user)
        self.project  # noqa: B018  queries are resolved against one of the org's projects

    def list_url(self) -> str:
        return reverse(
            "sentry-api-0-organization-health-markers",
            kwargs={"organization_id_or_slug": self.organization.slug},
        )

    def details_url(self, marker_id: str | int) -> str:
        return reverse(
            "sentry-api-0-organization-health-marker-details",
            kwargs={"organization_id_or_slug": self.organization.slug, "marker_id": marker_id},
        )

    def create_marker(self, **kwargs: object) -> HealthMarker:
        defaults: dict[str, object] = {
            "organization": self.organization,
            "name": "Checkout failed",
            "query": "flags.new_checkout:true session.errors:>0",
            "created_by_id": self.user.id,
        }
        return HealthMarker.objects.create(**{**defaults, **kwargs})


class OrganizationHealthMarkersEndpointTest(HealthMarkerTestCase):
    def test_without_feature(self) -> None:
        assert self.client.get(self.list_url()).status_code == 404
        response = self.client.post(self.list_url(), {"name": "x", "query": "session.errors:>0"})
        assert response.status_code == 404
        assert not HealthMarker.objects.exists()

    @with_feature(FEATURE)
    def test_lists_defaults_first(self) -> None:
        marker = self.create_marker()

        response = self.client.get(self.list_url())

        assert response.status_code == 200, response.data
        assert [row["id"] for row in response.data] == [*DEFAULT_IDS, str(marker.id)]
        assert response.data[1] == {
            "id": "anr",
            "name": "ANR",
            "query": "session.status:abnormal",
            "kind": "session",
            "projectId": None,
            "isDefault": True,
            "createdBy": None,
            "dateCreated": None,
        }
        assert [row["name"] for row in response.data[:4]] == [
            "Crashed",
            "ANR",
            "Errored",
            "Unhandled",
        ]
        saved = response.data[4]
        assert saved["name"] == "Checkout failed"
        assert saved["query"] == "flags.new_checkout:true session.errors:>0"
        assert saved["kind"] == "session"
        assert saved["projectId"] is None
        assert saved["isDefault"] is False
        assert saved["createdBy"] == {"id": str(self.user.id), "name": self.user.get_display_name()}
        assert saved["dateCreated"] == marker.date_added

    @with_feature(FEATURE)
    def test_lists_only_this_orgs_markers(self) -> None:
        other_org = self.create_organization()
        self.create_marker(organization=other_org)

        response = self.client.get(self.list_url())

        assert [row["id"] for row in response.data] == DEFAULT_IDS

    @with_feature(FEATURE)
    def test_lists_markers_of_selected_projects(self) -> None:
        other_project = self.create_project(organization=self.organization)
        org_wide = self.create_marker()
        mine = self.create_marker(project=self.project)
        self.create_marker(project=other_project)

        response = self.client.get(self.list_url(), {"project": self.project.id})

        assert [row["id"] for row in response.data[4:]] == [str(org_wide.id), str(mine.id)]
        assert response.data[5]["projectId"] == self.project.id

    @with_feature(FEATURE)
    def test_defaults_lead_only_the_first_page(self) -> None:
        first = self.create_marker(name="First")
        second = self.create_marker(name="Second")

        page_one = self.client.get(self.list_url(), {"per_page": 1})
        page_two = self.client.get(self.list_url(), {"per_page": 1, "cursor": "1:1:0"})

        assert [row["id"] for row in page_one.data] == [*DEFAULT_IDS, str(first.id)]
        assert [row["id"] for row in page_two.data] == [str(second.id)]

    @with_feature(FEATURE)
    def test_create(self) -> None:
        response = self.client.post(
            self.list_url(),
            {
                "name": "Checkout failed",
                "query": "flags.new_checkout:true session.errors:>0",
                "projectId": self.project.id,
            },
            format="json",
        )

        assert response.status_code == 201, response.data
        marker = HealthMarker.objects.get()
        assert marker.organization_id == self.organization.id
        assert marker.project_id == self.project.id
        assert marker.kind == HealthMarkerKind.SESSION
        assert marker.created_by_id == self.user.id
        assert response.data["id"] == str(marker.id)
        assert response.data["projectId"] == self.project.id
        assert response.data["isDefault"] is False

    @with_feature(FEATURE)
    def test_create_conversation_marker(self) -> None:
        response = self.client.post(
            self.list_url(),
            {
                "name": "User frustrated",
                "query": "tags[sentry.enrichment.user_frustrated,number]:>=0.8",
                "kind": "conversation",
            },
            format="json",
        )

        assert response.status_code == 201, response.data
        assert response.data["kind"] == "conversation"
        assert HealthMarker.objects.get().kind == HealthMarkerKind.CONVERSATION

    @with_feature(FEATURE)
    def test_create_rejects_invalid_query(self) -> None:
        response = self.client.post(
            self.list_url(), {"name": "Broken", "query": "session.errors:>abc"}, format="json"
        )

        assert response.status_code == 400
        assert "query" in response.data
        assert not HealthMarker.objects.exists()

    @with_feature(FEATURE)
    def test_create_requires_name_and_query(self) -> None:
        response = self.client.post(self.list_url(), {}, format="json")

        assert response.status_code == 400
        assert set(response.data) >= {"name", "query"}

    @with_feature(FEATURE)
    def test_create_rejects_unknown_kind(self) -> None:
        response = self.client.post(
            self.list_url(),
            {"name": "x", "query": "session.errors:>0", "kind": "trace"},
            format="json",
        )

        assert response.status_code == 400
        assert "kind" in response.data

    @with_feature(FEATURE)
    def test_create_rejects_project_of_another_org(self) -> None:
        other_project = self.create_project(organization=self.create_organization())

        response = self.client.post(
            self.list_url(),
            {"name": "x", "query": "session.errors:>0", "projectId": other_project.id},
            format="json",
        )

        assert response.status_code == 400
        assert "projectId" in response.data

    @with_feature(FEATURE)
    def test_member_cannot_create_for_project_without_access(self) -> None:
        self.organization.flags.allow_joinleave = False
        self.organization.save()
        team = self.create_team(organization=self.organization)
        project = self.create_project(organization=self.organization, teams=[team])
        member = self.create_user()
        self.create_member(user=member, organization=self.organization, role="member")
        self.login_as(user=member)

        response = self.client.post(
            self.list_url(),
            {"name": "x", "query": "session.errors:>0", "projectId": project.id},
            format="json",
        )

        assert response.status_code == 400
        assert "projectId" in response.data


class OrganizationHealthMarkerDetailsEndpointTest(HealthMarkerTestCase):
    def test_without_feature(self) -> None:
        marker = self.create_marker()
        assert self.client.put(self.details_url(marker.id), {"name": "x"}).status_code == 404
        assert self.client.delete(self.details_url(marker.id)).status_code == 404
        assert HealthMarker.objects.filter(id=marker.id).exists()

    @with_feature(FEATURE)
    def test_update(self) -> None:
        marker = self.create_marker()

        response = self.client.put(
            self.details_url(marker.id),
            {"name": "Checkout broken", "query": "session.errors:>1"},
            format="json",
        )

        assert response.status_code == 200, response.data
        marker.refresh_from_db()
        assert (marker.name, marker.query) == ("Checkout broken", "session.errors:>1")
        assert response.data["name"] == "Checkout broken"
        assert response.data["id"] == str(marker.id)

    @with_feature(FEATURE)
    def test_update_keeps_fields_left_out(self) -> None:
        marker = self.create_marker(project=self.project)

        response = self.client.put(self.details_url(marker.id), {"name": "x"}, format="json")

        assert response.status_code == 200, response.data
        marker.refresh_from_db()
        assert marker.query == "flags.new_checkout:true session.errors:>0"
        assert marker.project_id == self.project.id

    @with_feature(FEATURE)
    def test_update_rejects_invalid_query(self) -> None:
        marker = self.create_marker()

        response = self.client.put(
            self.details_url(marker.id), {"query": "session.errors:>abc"}, format="json"
        )

        assert response.status_code == 400
        marker.refresh_from_db()
        assert marker.query == "flags.new_checkout:true session.errors:>0"

    @with_feature(FEATURE)
    def test_delete(self) -> None:
        marker = self.create_marker()

        response = self.client.delete(self.details_url(marker.id))

        assert response.status_code == 204
        assert not HealthMarker.objects.filter(id=marker.id).exists()

    @with_feature(FEATURE)
    def test_defaults_cannot_be_changed(self) -> None:
        for default in DEFAULT_HEALTH_MARKERS:
            put = self.client.put(self.details_url(default.id), {"name": "x"}, format="json")
            delete = self.client.delete(self.details_url(default.id))
            assert put.status_code == 400
            assert delete.status_code == 400

    @with_feature(FEATURE)
    def test_unknown_marker(self) -> None:
        assert self.client.delete(self.details_url("not-a-marker")).status_code == 404
        assert self.client.delete(self.details_url(999999)).status_code == 404

    @with_feature(FEATURE)
    def test_marker_of_another_org(self) -> None:
        marker = self.create_marker(organization=self.create_organization())

        assert self.client.delete(self.details_url(marker.id)).status_code == 404
        assert HealthMarker.objects.filter(id=marker.id).exists()

    @with_feature(FEATURE)
    def test_member_cannot_change_someone_elses_marker(self) -> None:
        marker = self.create_marker()
        member = self.create_user()
        self.create_member(user=member, organization=self.organization, role="member")
        self.login_as(user=member)

        response = self.client.delete(self.details_url(marker.id))

        assert response.status_code == 403
        assert HealthMarker.objects.filter(id=marker.id).exists()

    @with_feature(FEATURE)
    def test_member_can_change_own_marker(self) -> None:
        member = self.create_user()
        self.create_member(user=member, organization=self.organization, role="member")
        marker = self.create_marker(created_by_id=member.id)
        self.login_as(user=member)

        response = self.client.put(self.details_url(marker.id), {"name": "Mine"}, format="json")

        assert response.status_code == 200, response.data


class HealthMarkersClassifiersTest(HealthMarkerTestCase):
    @with_feature(FEATURE)
    def test_lists_classifiers_last_read_only(self) -> None:
        self.create_telemetry_classifier(
            project=self.project,
            name="User frustrated",
            result_attribute="user_frustrated",
            prebuilt_classifier_key="conversation_frustrated_user",
        )

        with override_options({"telemetry-classifiers.fake-inference.enabled": True}):
            response = self.client.get(self.list_url())

        assert response.status_code == 200, response.data
        assert response.data[-1] == {
            "id": "classifier:user_frustrated",
            "name": "User frustrated",
            "query": "classifier.user_frustrated:true",
            "kind": "session",
            "projectId": self.project.id,
            "isDefault": True,
            "createdBy": None,
            "dateCreated": None,
            "source": "classifier",
            "model": "local-rules",
        }
