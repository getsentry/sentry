from sentry import audit_log
from sentry.constants import ObjectStatus
from sentry.incidents.grouptype import MetricIssue
from sentry.models.auditlogentry import AuditLogEntry
from sentry.models.project import Project
from sentry.silo.base import SiloMode
from sentry.telemetry_classifiers.models import TelemetryClassifier
from sentry.testutils.cases import APITestCase
from sentry.testutils.outbox import outbox_runner
from sentry.testutils.silo import assume_test_silo_mode, cell_silo_test
from sentry.workflow_engine.models import Detector


@cell_silo_test
class OrganizationTelemetryClassifierDetailsGetTest(APITestCase):
    endpoint = "sentry-api-0-organization-telemetry-classifier-details"
    features = {"organizations:classifiers-ui": True}

    def setUp(self) -> None:
        super().setUp()
        self.login_as(self.user)
        self.classifier = self.create_telemetry_classifier(
            name="Frustration",
            result_attribute="frustration",
            filter_query="gen_ai.agent.name:support",
            created_by_id=self.user.id,
        )

    def test_requires_feature(self) -> None:
        self.get_error_response(self.organization.slug, self.classifier.id, status_code=404)

    def test_returns_classifier(self) -> None:
        with self.feature(self.features):
            response = self.get_success_response(self.organization.slug, self.classifier.id)

        assert response.data.pop("createdBy")["id"] == str(self.user.id)
        assert response.data == {
            "id": str(self.classifier.id),
            "projectId": str(self.project.id),
            "name": "Frustration",
            "resultAttribute": "frustration",
            "dataset": "conversation",
            "filterQuery": "gen_ai.agent.name:support",
            "status": "enabled",
            "prebuiltClassifierKey": "conversation_user_frustration",
            "prebuiltClassifierName": "Agent not helpful",
            "prebuiltClassifierDescription": "When your agent fails to give users what they asked for.",
            "naturalLanguagePrompt": None,
            "outputType": "binary",
            "binaryThreshold": 0.8,
            "dateAdded": self.classifier.date_added,
            "dateUpdated": self.classifier.date_updated,
        }

    def test_hides_and_reports_classifier_with_invalid_definition(self) -> None:
        invalid = self.create_telemetry_classifier(prebuilt_classifier_key="removed_classifier")

        with (
            self.feature(self.features),
            self.assertLogs("sentry.telemetry_classifiers.definitions", "ERROR") as logs,
        ):
            self.get_error_response(self.organization.slug, invalid.id, status_code=404)

        assert logs.records[0].__dict__["classifier_id"] == invalid.id

    def test_unknown_or_invalid_id(self) -> None:
        with self.feature(self.features):
            self.get_error_response(self.organization.slug, self.classifier.id + 1, status_code=404)
            self.get_error_response(self.organization.slug, "not-an-id", status_code=404)

    def test_classifier_in_other_organization(self) -> None:
        other_org = self.create_organization()
        other = self.create_telemetry_classifier(
            project=self.create_project(organization=other_org)
        )

        with self.feature(self.features):
            self.get_error_response(self.organization.slug, other.id, status_code=404)

    def test_classifier_on_inaccessible_project(self) -> None:
        self.organization.flags.allow_joinleave = False
        self.organization.save()
        member = self.create_user()
        self.create_member(
            organization=self.organization, user=member, role="member", teams=[self.team]
        )
        hidden = self.create_telemetry_classifier(
            project=self.create_project(
                organization=self.organization,
                teams=[self.create_team(organization=self.organization)],
            )
        )
        self.login_as(member)

        with self.feature(self.features):
            self.get_success_response(self.organization.slug, self.classifier.id)
            self.get_error_response(self.organization.slug, hidden.id, status_code=404)


@cell_silo_test
class OrganizationTelemetryClassifierDetailsPutTest(APITestCase):
    endpoint = "sentry-api-0-organization-telemetry-classifier-details"
    method = "put"
    features = {"organizations:classifiers-ui": True}

    def setUp(self) -> None:
        super().setUp()
        self.login_as(self.user)
        self.classifier = self.create_telemetry_classifier(
            name="Refusals",
            result_attribute="refusal",
            created_by_id=self.user.id,
        )

    def test_requires_feature(self) -> None:
        self.get_error_response(
            self.organization.slug, self.classifier.id, status="disabled", status_code=404
        )

        self.classifier.refresh_from_db()
        assert self.classifier.status == "enabled"

    def test_disables_and_enables(self) -> None:
        date_updated = self.classifier.date_updated

        with self.feature(self.features):
            response = self.get_success_response(
                self.organization.slug, self.classifier.id, status="disabled"
            )

            self.classifier.refresh_from_db()
            assert self.classifier.status == "disabled"
            assert self.classifier.date_updated > date_updated
            assert self.classifier.created_by_id == self.user.id
            assert response.data.pop("createdBy")["id"] == str(self.user.id)
            assert response.data == {
                "id": str(self.classifier.id),
                "projectId": str(self.project.id),
                "name": "Refusals",
                "resultAttribute": "refusal",
                "dataset": "conversation",
                "filterQuery": "",
                "status": "disabled",
                "prebuiltClassifierKey": "conversation_user_frustration",
                "prebuiltClassifierName": "Agent not helpful",
                "prebuiltClassifierDescription": "When your agent fails to give users what they asked for.",
                "naturalLanguagePrompt": None,
                "outputType": "binary",
                "binaryThreshold": 0.8,
                "dateAdded": self.classifier.date_added,
                "dateUpdated": self.classifier.date_updated,
            }

            response = self.get_success_response(
                self.organization.slug, self.classifier.id, status="enabled"
            )

        assert response.data["status"] == "enabled"
        self.classifier.refresh_from_db()
        assert self.classifier.status == "enabled"

    def test_hides_classifier_with_invalid_definition(self) -> None:
        invalid = self.create_telemetry_classifier(prebuilt_classifier_key="removed_classifier")

        with self.feature(self.features):
            self.get_error_response(
                self.organization.slug, invalid.id, status="disabled", status_code=404
            )

        invalid.refresh_from_db()
        assert invalid.status == "enabled"

    def test_renames(self) -> None:
        with self.feature(self.features):
            response = self.get_success_response(
                self.organization.slug, self.classifier.id, name="Renamed"
            )

        assert response.data["name"] == "Renamed"
        self.classifier.refresh_from_db()
        assert self.classifier.name == "Renamed"
        assert self.classifier.status == "enabled"

    def test_requires_valid_status(self) -> None:
        with self.feature(self.features):
            response = self.get_error_response(
                self.organization.slug, self.classifier.id, status="paused", status_code=400
            )
            assert "status" in response.data

    def test_rejects_other_fields(self) -> None:
        with self.feature(self.features):
            response = self.get_error_response(
                self.organization.slug,
                self.classifier.id,
                status="disabled",
                resultAttribute="renamed",
                status_code=400,
            )

        assert response.data["nonFieldErrors"] == ["Only name and status can be updated."]
        self.classifier.refresh_from_db()
        assert self.classifier.result_attribute == "refusal"
        assert self.classifier.status == "enabled"

    def test_member_can_update(self) -> None:
        member = self.create_user()
        self.create_member(
            organization=self.organization, user=member, role="member", teams=[self.team]
        )
        self.login_as(member)

        with self.feature(self.features):
            response = self.get_success_response(
                self.organization.slug, self.classifier.id, status="disabled"
            )

        assert response.data["status"] == "disabled"
        self.classifier.refresh_from_db()
        assert self.classifier.status == "disabled"

    def test_team_admin_can_update(self) -> None:
        team_admin = self.create_user()
        self.create_member(
            organization=self.organization,
            user=team_admin,
            role="member",
            team_roles=[(self.team, "admin")],
        )
        self.login_as(team_admin)

        with self.feature(self.features):
            response = self.get_success_response(
                self.organization.slug, self.classifier.id, status="disabled"
            )

        assert response.data["status"] == "disabled"
        assert response.data["createdBy"]["id"] == str(self.user.id)

    def test_classifier_on_inaccessible_project(self) -> None:
        self.organization.flags.allow_joinleave = False
        self.organization.save()
        member = self.create_user()
        self.create_member(organization=self.organization, user=member, role="member", teams=[])
        self.login_as(member)

        with self.feature(self.features):
            self.get_error_response(
                self.organization.slug, self.classifier.id, status="disabled", status_code=404
            )


@cell_silo_test
class OrganizationTelemetryClassifierDetailsDeleteTest(APITestCase):
    endpoint = "sentry-api-0-organization-telemetry-classifier-details"
    method = "delete"
    features = {"organizations:classifiers-ui": True}

    def setUp(self) -> None:
        super().setUp()
        self.login_as(self.user)
        self.classifier = self.create_telemetry_classifier(created_by_id=self.user.id)

    def test_requires_feature(self) -> None:
        self.get_error_response(self.organization.slug, self.classifier.id, status_code=404)

        assert TelemetryClassifier.objects.filter(id=self.classifier.id).exists()

    def test_deletes_classifier(self) -> None:
        other = self.create_telemetry_classifier()

        with self.feature(self.features):
            self.get_success_response(self.organization.slug, self.classifier.id, status_code=204)

        assert not TelemetryClassifier.objects.filter(id=self.classifier.id).exists()
        assert TelemetryClassifier.objects.filter(id=other.id).exists()

    def test_deletes_prebuilt_classifier(self) -> None:
        prebuilt = self.create_telemetry_classifier(
            name="Refusals",
            result_attribute="refusal",
            prebuilt_classifier_key="refusal",
            natural_language_prompt=None,
            compiled_prompt=None,
            output_type=None,
        )

        with self.feature(self.features):
            self.get_success_response(self.organization.slug, prebuilt.id, status_code=204)

        assert not TelemetryClassifier.objects.filter(id=prebuilt.id).exists()

    def test_unknown_or_invalid_id(self) -> None:
        with self.feature(self.features):
            self.get_error_response(self.organization.slug, self.classifier.id + 1, status_code=404)
            self.get_error_response(self.organization.slug, "not-an-id", status_code=404)

    def test_classifier_in_other_organization(self) -> None:
        other_org = self.create_organization()
        other = self.create_telemetry_classifier(
            project=self.create_project(organization=other_org)
        )

        with self.feature(self.features):
            self.get_error_response(self.organization.slug, other.id, status_code=404)

        assert TelemetryClassifier.objects.filter(id=other.id).exists()

    def test_member_can_delete(self) -> None:
        member = self.create_user()
        self.create_member(
            organization=self.organization, user=member, role="member", teams=[self.team]
        )
        self.login_as(member)

        with self.feature(self.features):
            self.get_success_response(self.organization.slug, self.classifier.id, status_code=204)

        assert not TelemetryClassifier.objects.filter(id=self.classifier.id).exists()

    def _create_monitor(self, classifier_id: int, project: Project | None = None) -> Detector:
        return self.create_detector(
            project=project or self.project,
            type=MetricIssue.slug,
            config={"detection_type": "static", "classifier_id": classifier_id},
        )

    def test_deletes_monitors(self) -> None:
        monitor = self._create_monitor(self.classifier.id)
        others = [
            self._create_monitor(self.create_telemetry_classifier(project=self.project).id),
            self._create_monitor(self.classifier.id, project=self.create_project()),
        ]

        with self.feature(self.features), outbox_runner():
            self.get_success_response(self.organization.slug, self.classifier.id, status_code=204)

        monitor.refresh_from_db()
        assert monitor.status == ObjectStatus.PENDING_DELETION
        with assume_test_silo_mode(SiloMode.CONTROL):
            assert AuditLogEntry.objects.filter(
                event=audit_log.get_event_id("DETECTOR_REMOVE"), target_object=monitor.id
            ).exists()
        for other in others:
            other.refresh_from_db()
            assert other.status == ObjectStatus.ACTIVE

    def test_requires_access_to_monitors(self) -> None:
        monitor = self._create_monitor(self.classifier.id)
        self.organization.update_option("sentry:alerts_member_write", False)
        member = self.create_user()
        self.create_member(
            organization=self.organization, user=member, role="member", teams=[self.team]
        )
        self.login_as(member)

        with self.feature(self.features):
            self.get_error_response(self.organization.slug, self.classifier.id, status_code=403)

        assert TelemetryClassifier.objects.filter(id=self.classifier.id).exists()
        monitor.refresh_from_db()
        assert monitor.status == ObjectStatus.ACTIVE

    def test_classifier_on_inaccessible_project(self) -> None:
        self.organization.flags.allow_joinleave = False
        self.organization.save()
        member = self.create_user()
        self.create_member(organization=self.organization, user=member, role="member", teams=[])
        self.login_as(member)

        with self.feature(self.features):
            self.get_error_response(self.organization.slug, self.classifier.id, status_code=404)

        assert TelemetryClassifier.objects.filter(id=self.classifier.id).exists()
