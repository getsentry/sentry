from datetime import timedelta

from django.utils import timezone

from sentry.integrations.integration_health import record_access
from sentry.integrations.models.integration_health import (
    IntegrationHealth,
    IntegrationRequirement,
)
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.datetime import freeze_time
from sentry.testutils.silo import cell_silo_test

START = "2025-01-01T00:00:00Z"


@cell_silo_test
class RecordAccessTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.integration = self.create_integration(
            organization=self.organization, provider="github", external_id="1"
        )

    def _record(self, reason: str | None) -> None:
        record_access(
            organization_id=self.organization.id,
            integration_id=self.integration.id,
            reason=reason,
        )

    def _health(self) -> IntegrationHealth:
        return IntegrationHealth.objects.get(
            organization_id=self.organization.id,
            integration_id=self.integration.id,
            requirement=IntegrationRequirement.ACCESS,
        )

    def test_success_creates_healthy_row(self) -> None:
        with freeze_time(START):
            self._record(None)
            now = timezone.now()

        health = self._health()
        assert health.reason is None
        assert health.first_failed_at is None
        assert health.last_failed_at is None
        assert health.last_success_at == now
        assert health.date_expires == now + timedelta(days=30)

    def test_failure_creates_row_with_reason(self) -> None:
        with freeze_time(START):
            self._record("ip_allow_list")
            now = timezone.now()

        health = self._health()
        assert health.reason == "ip_allow_list"
        assert health.first_failed_at == now
        assert health.last_failed_at == now
        assert health.last_success_at is None
        assert health.date_expires == now + timedelta(days=30)

    def test_repeated_failure_keeps_when_the_problem_started(self) -> None:
        with freeze_time(START) as frozen:
            self._record("ip_allow_list")
            started = timezone.now()
            frozen.shift(timedelta(days=1))
            self._record("installation_suspended")
            now = timezone.now()

        health = self._health()
        assert health.reason == "installation_suspended"
        assert health.first_failed_at == started
        assert health.last_failed_at == now
        assert health.date_expires == now + timedelta(days=30)

    def test_success_clears_the_problem(self) -> None:
        with freeze_time(START) as frozen:
            self._record("unauthorized")
            failed = timezone.now()
            IntegrationHealth.objects.update(notified_at=failed)
            frozen.shift(timedelta(days=1))
            self._record(None)
            now = timezone.now()

        health = self._health()
        assert health.reason is None
        assert health.first_failed_at is None
        assert health.notified_at is None
        assert health.last_failed_at == failed
        assert health.last_success_at == now
        assert health.date_expires == now + timedelta(days=30)

    def test_failure_after_success_starts_a_new_problem(self) -> None:
        with freeze_time(START) as frozen:
            self._record("unauthorized")
            frozen.shift(timedelta(days=1))
            self._record(None)
            succeeded = timezone.now()
            frozen.shift(timedelta(days=1))
            self._record("host_unreachable")
            now = timezone.now()

        health = self._health()
        assert health.reason == "host_unreachable"
        assert health.first_failed_at == now
        assert health.last_success_at == succeeded

    def test_rows_are_per_organization(self) -> None:
        other_org = self.create_organization()

        self._record("unauthorized")
        record_access(organization_id=other_org.id, integration_id=self.integration.id, reason=None)

        assert self._health().reason == "unauthorized"
        assert (
            IntegrationHealth.objects.get(
                organization_id=other_org.id, integration_id=self.integration.id
            ).reason
            is None
        )
