from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
import responses
from django.test import override_settings
from responses import matchers

from sentry.constants import ObjectStatus
from sentry.db.models.fields.encryption import EncryptedJSONField
from sentry.hybridcloud.models.outbox import ControlOutbox
from sentry.integrations.base import IntegrationFeatures
from sentry.integrations.linear.client import LINEAR_TOKEN_URL
from sentry.integrations.models.integration import Integration
from sentry.integrations.models.organization_integration import OrganizationIntegration
from sentry.integrations.pagerduty.utils import add_service
from sentry.integrations.services.integration import (
    RpcAccessToken,
    RpcIntegration,
    RpcOrganizationIntegration,
    RpcScmRepoSyncState,
    integration_service,
)
from sentry.integrations.services.integration.serial import (
    serialize_integration,
    serialize_organization_integration,
)
from sentry.integrations.source_code_management.repo_sync_status import (
    FEATURE,
    RepoSyncTrigger,
    record_sync_failed,
    record_sync_requested,
)
from sentry.integrations.types import EventLifecycleOutcome, ExternalProviders
from sentry.sentry_apps.models.sentry_app import SentryApp
from sentry.shared_integrations.exceptions import IntegrationConfigurationError
from sentry.silo.base import SiloMode
from sentry.testutils.asserts import assert_count_of_metric, assert_failure_metric
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.datetime import freeze_time
from sentry.testutils.helpers.features import with_feature
from sentry.testutils.silo import all_silo_test, assume_test_silo_mode
from sentry.users.models.identity import Identity
from sentry.utils.http import absolute_uri
from sentry.utils.locking import UnableToAcquireLock


class BaseIntegrationServiceTest(TestCase):
    def setUp(self) -> None:
        with assume_test_silo_mode(SiloMode.CONTROL):
            self.user = self.create_user()
        with assume_test_silo_mode(SiloMode.CELL):
            self.organization = self.create_organization(owner=self.user)
        with assume_test_silo_mode(SiloMode.CONTROL):
            self.integration1 = self.create_integration(
                organization=self.organization,
                name="Example",
                provider="example",
                external_id="example:1",
                status=ObjectStatus.ACTIVE,
                metadata={"meta": "data"},
            )
            self.org_integration1 = OrganizationIntegration.objects.get(
                organization_id=self.organization.id, integration_id=self.integration1.id
            )
            self.integration2 = self.create_integration(
                organization=self.organization,
                name="Github",
                provider="github",
                external_id="github:1",
                oi_params={"config": {"oi_conf": "data"}, "status": ObjectStatus.PENDING_DELETION},
            )
            self.org_integration2 = OrganizationIntegration.objects.get(
                organization_id=self.organization.id, integration_id=self.integration2.id
            )
            self.integration3 = self.create_integration(
                organization=self.organization,
                name="Example",
                provider="example",
                external_id="example:2",
            )
            self.org_integration3 = OrganizationIntegration.objects.get(
                organization_id=self.organization.id, integration_id=self.integration3.id
            )
        self.integrations = [self.integration1, self.integration2, self.integration3]
        self.org_integrations = [
            self.org_integration1,
            self.org_integration2,
            self.org_integration3,
        ]

    def verify_result(
        self,
        result: list[RpcIntegration] | list[RpcOrganizationIntegration],
        expected: list[Integration] | list[OrganizationIntegration],
    ) -> None:
        """Ensures APIModels in result, match the Models in expected"""
        assert len(result) == len(expected)
        result_ids = [api_item.id for api_item in result]
        assert all([item.id in result_ids for item in expected])

    def verify_integration_result(
        self, result: RpcIntegration | None, expected: Integration
    ) -> None:
        assert result is not None
        serialized_fields = ["id", "provider", "external_id", "name", "metadata", "status"]
        for field in serialized_fields:
            assert getattr(result, field) == getattr(expected, field)

    def verify_org_integration_result(
        self,
        result: RpcIntegration | RpcOrganizationIntegration | None,
        expected: Integration | OrganizationIntegration,
    ) -> None:
        assert result is not None
        serialized_fields = [
            "id",
            "default_auth_id",
            "organization_id",
            "integration_id",
            "config",
            "status",
            "grace_period_end",
        ]
        for field in serialized_fields:
            assert getattr(result, field) == getattr(expected, field)


@all_silo_test
class IntegrationServiceTest(BaseIntegrationServiceTest):
    def test_serialize_integration(self) -> None:
        api_integration1 = serialize_integration(self.integration1)
        self.verify_integration_result(result=api_integration1, expected=self.integration1)

    def test_get_integrations(self) -> None:
        # by ids
        result = integration_service.get_integrations(
            integration_ids=[self.integration1.id, self.integration2.id]
        )
        self.verify_result(result=result, expected=[self.integration1, self.integration2])

        # by organization_id
        result = integration_service.get_integrations(organization_id=self.organization.id)
        self.verify_result(result=result, expected=self.integrations)

        # by Integration attributes
        result = integration_service.get_integrations(
            organization_id=self.organization.id, providers=["example"]
        )
        self.verify_result(result=result, expected=[self.integration1, self.integration3])

        # by OrganizationIntegration attributes
        result = integration_service.get_integrations(
            organization_id=self.organization.id,
            org_integration_status=ObjectStatus.PENDING_DELETION,
        )
        self.verify_result(result=result, expected=[self.integration2])

        # with limit
        result = integration_service.get_integrations(organization_id=self.organization.id, limit=2)
        assert len(result) == 2

        # no results
        result = integration_service.get_integrations(organization_id=-1)
        assert len(result) == 0
        result = integration_service.get_integrations()
        assert len(result) == 0

    def test_get_integration(self) -> None:
        # by id
        result = integration_service.get_integration(integration_id=self.integration3.id)
        self.verify_integration_result(result=result, expected=self.integration3)

        # by provider and external_id
        result = integration_service.get_integration(provider="example", external_id="example:1")
        self.verify_integration_result(result=result, expected=self.integration1)

        # With replica usage
        result = integration_service.get_integration(
            provider="example", external_id="example:1", using_replica=True
        )
        self.verify_integration_result(result=result, expected=self.integration1)

        # no results
        result = integration_service.get_integration(provider="🚀")
        assert result is None
        result = integration_service.get_integration()
        assert result is None

        # non-unique result
        assert integration_service.get_integration(organization_id=self.organization.id) is None

    def test_get_gcp_service_account_email(self) -> None:
        service_account_email = "sentry-test@sentry-connectors.iam.gserviceaccount.com"
        self.create_gcp_service_account(
            organization=self.organization,
            service_account_email=service_account_email,
        )

        assert (
            integration_service.get_gcp_service_account_email(organization_id=self.organization.id)
            == service_account_email
        )
        assert integration_service.get_gcp_service_account_email(organization_id=-1) is None

    def test_get_jira_integration_by_client_key(self) -> None:
        connect = self.create_provider_integration(provider="jira", external_id="client-key-1")
        rekeyed = self.create_provider_integration(provider="jira", external_id="cloud-id-2")
        self.create_jira_connect_client_key(integration=rekeyed, client_key="client-key-2")

        result = integration_service.get_jira_integration_by_client_key(client_key="client-key-1")
        assert result is not None and result.id == connect.id
        result = integration_service.get_jira_integration_by_client_key(client_key="client-key-2")
        assert result is not None and result.id == rekeyed.id
        assert integration_service.get_jira_integration_by_client_key(client_key="unknown") is None

    def test_update_integrations(self) -> None:
        new_metadata = {"new": "data"}
        integrations = [self.integration1, self.integration3]
        integration_service.update_integrations(
            integration_ids=[i.id for i in integrations], metadata=new_metadata
        )
        for i in integrations:
            original_time = i.date_updated
            assert i.metadata != new_metadata
            i.refresh_from_db()
            assert i.metadata == new_metadata
            assert original_time != i.date_updated, "date_updated should change"

    def test_get_installation(self) -> None:
        api_integration1 = serialize_integration(integration=self.integration1)
        api_install = api_integration1.get_installation(organization_id=self.organization.id)
        install = self.integration1.get_installation(organization_id=self.organization.id)
        assert api_install.org_integration is not None
        assert api_install.org_integration.id == self.org_integration1.id
        assert api_install.__class__ == install.__class__

    def test_has_feature(self) -> None:
        for feature in IntegrationFeatures:
            api_integration2 = serialize_integration(integration=self.integration2)
            integration_has_feature = self.integration2.has_feature(feature)
            api_integration_has_feature = api_integration2.has_feature(feature=feature)
            assert integration_has_feature == api_integration_has_feature

    @patch("sentry.integrations.services.integration.impl.record_lifecycle_termination_level")
    @patch("sentry.integrations.services.integration.impl.MsTeamsClient")
    @patch("sentry.integrations.services.integration.impl.Integration.objects.get")
    def test_msteams_incident_configuration_error_records_termination_level(
        self,
        mock_get_integration: MagicMock,
        mock_client: MagicMock,
        mock_record_termination: MagicMock,
    ) -> None:
        error = IntegrationConfigurationError("Invalid Teams configuration")
        mock_get_integration.return_value = self.integration1
        mock_client.return_value.send_card.side_effect = error

        result = integration_service.send_msteams_incident_alert_notification(
            integration_id=self.integration1.id,
            channel="channel-id",
            attachment={},
        )

        assert result is False
        assert mock_record_termination.call_count == 1
        assert mock_record_termination.call_args.args[1] is error


@all_silo_test
class OrganizationIntegrationServiceTest(BaseIntegrationServiceTest):
    def test_serialize_org_integration(self) -> None:
        rpc_org_integration1 = serialize_organization_integration(self.org_integration1)
        self.verify_org_integration_result(
            result=rpc_org_integration1, expected=self.org_integration1
        )

    def test_get_organization_integrations_does_not_decrypt_integration_metadata(self) -> None:
        # The result carries no integration fields, so decrypting the integration's metadata for
        # every listed row is wasted work on integrations installed in many organizations.
        with patch.object(
            EncryptedJSONField,
            "from_db_value",
            autospec=True,
            side_effect=EncryptedJSONField.from_db_value,
        ) as decrypt:
            result = integration_service.get_organization_integrations(
                integration_id=self.integration1.id
            )

        self.verify_result(result=result, expected=[self.org_integration1])
        assert decrypt.call_count == 0

    def test_get_organization_integrations(self) -> None:
        # by ids
        result = integration_service.get_organization_integrations(
            org_integration_ids=[self.org_integration2.id, self.org_integration3.id]
        )
        self.verify_result(result=result, expected=[self.org_integration2, self.org_integration3])

        # by integration_id
        result = integration_service.get_organization_integrations(
            org_integration_ids=[self.org_integration1.id]
        )
        self.verify_result(result=result, expected=[self.org_integration1])

        # by integration_id with replica
        result = integration_service.get_organization_integrations(
            integration_id=self.org_integration1.integration_id,
            using_replica=True,
        )
        self.verify_result(result=result, expected=[self.org_integration1])

        # by OrganizationIntegration attributes
        result = integration_service.get_organization_integrations(
            organization_id=self.organization.id,
            status=ObjectStatus.ACTIVE,
        )
        self.verify_result(result=result, expected=[self.org_integration1, self.org_integration3])

        # by Integration attributes
        result = integration_service.get_organization_integrations(
            organization_id=self.organization.id,
            providers=["github"],
        )
        self.verify_result(result=result, expected=[self.org_integration2])

        # with limit
        result = integration_service.get_organization_integrations(
            organization_id=self.organization.id,
            limit=2,
        )
        assert len(result) == 2

        # no results
        result = integration_service.get_organization_integrations(organization_id=-1)
        assert len(result) == 0
        result = integration_service.get_organization_integrations()
        assert len(result) == 0

    def test_get_organization_ids_with_providers(self) -> None:
        # integration2 is "github" with OI status=PENDING_DELETION
        # integration1/3 are "example" with OI status=ACTIVE

        # by provider, no status filter
        result = integration_service.get_organization_ids_with_providers(providers=["github"])
        assert set(result) == {self.organization.id}

        # by provider with status filter — github OI is PENDING_DELETION, not ACTIVE
        result = integration_service.get_organization_ids_with_providers(
            providers=["github"], status=ObjectStatus.ACTIVE
        )
        assert result == []

        # active example integrations
        result = integration_service.get_organization_ids_with_providers(
            providers=["example"], status=ObjectStatus.ACTIVE
        )
        assert set(result) == {self.organization.id}

        # multiple providers
        result = integration_service.get_organization_ids_with_providers(
            providers=["github", "example"]
        )
        assert set(result) == {self.organization.id}

        # no match
        result = integration_service.get_organization_ids_with_providers(providers=["nonexistent"])
        assert result == []

    def test_get_organization_integration(self) -> None:
        result = integration_service.get_organization_integration(
            integration_id=self.integration2.id,
            organization_id=self.organization.id,
        )
        self.verify_org_integration_result(result=result, expected=self.org_integration2)

        result = integration_service.get_organization_integration(
            integration_id=-1, organization_id=-1
        )
        assert result is None

    def test_get_organization_integration__pd(self) -> None:
        with assume_test_silo_mode(SiloMode.CONTROL):
            integration = self.create_integration(
                organization=self.organization,
                name=ExternalProviders.PAGERDUTY.name,
                provider=ExternalProviders.PAGERDUTY.name,
                external_id="pd:1",
                oi_params={"config": {}},
            )
            org_integration = OrganizationIntegration.objects.get(
                organization_id=self.organization.id, integration_id=integration.id
            )
            pds = add_service(
                org_integration,
                integration_key="key1",
                service_name="service1",
            )
            pds2 = add_service(
                org_integration,
                integration_key="key2",
                service_name="service1",
            )

        result = integration_service.get_organization_integration(
            integration_id=integration.id,
            organization_id=self.organization.id,
        )
        assert result
        assert result.config["pagerduty_services"] == [
            pds,
            pds2,
        ]

    def test_organization_context(self) -> None:
        new_org = self.create_organization()
        with assume_test_silo_mode(SiloMode.CONTROL):
            org_integration = self.integration3.add_organization(new_org.id)
        assert org_integration is not None

        result = integration_service.organization_context(
            organization_id=new_org.id,
            provider="example",
        )
        self.verify_integration_result(result=result.integration, expected=self.integration3)
        self.verify_org_integration_result(
            result=result.organization_integration, expected=org_integration
        )

    def test_update_if_config_matches(self) -> None:
        oi = self.org_integration1
        new_config = {"nested": {"value": 1}}
        now = datetime.now(timezone.utc)
        with assume_test_silo_mode(SiloMode.CONTROL):
            outboxes = ControlOutbox.objects.filter(
                category=oi.category, shard_identifier=oi.organization_id, object_identifier=oi.id
            )
            outboxes.delete()  # Ignore installation outboxes.

        result = integration_service.update_organization_integration(
            org_integration_id=oi.id,
            expected_config={},
            config=new_config,
            status=ObjectStatus.DISABLED,
            grace_period_end=now,
        )
        assert result is not None
        assert result.config == new_config
        assert result.status == ObjectStatus.DISABLED
        assert result.grace_period_end == now
        with assume_test_silo_mode(SiloMode.CONTROL):
            assert outboxes.count() == 1

        # Neither a stale write nor a matching read-only call should queue an outbox.
        assert (
            integration_service.update_organization_integration(
                org_integration_id=oi.id, expected_config={}, config={"stale": True}
            )
            is None
        )
        assert (
            integration_service.update_organization_integration(
                org_integration_id=oi.id, expected_config=new_config
            )
            == result
        )
        with assume_test_silo_mode(SiloMode.CONTROL):
            assert outboxes.count() == 1

        cleared = integration_service.update_organization_integration(
            org_integration_id=oi.id, expected_config=new_config, set_grace_period_end_null=True
        )
        assert cleared is not None
        assert cleared.config == new_config
        assert cleared.status == ObjectStatus.DISABLED
        assert cleared.grace_period_end is None

    def test_conditional_update_rolls_back_on_outbox_failure(self) -> None:
        oi = self.org_integration1
        with assume_test_silo_mode(SiloMode.CONTROL):
            with (
                patch.object(ControlOutbox, "save", side_effect=RuntimeError("outbox failure")),
                pytest.raises(RuntimeError, match="outbox failure"),
            ):
                OrganizationIntegration.update_if_config_matches(
                    org_integration_id=oi.id, expected_config={}, config={"updated": True}
                )
            oi.refresh_from_db()
            assert oi.config == {}

    @freeze_time()
    def test_update_organization_integrations(self) -> None:
        now = datetime.now(timezone.utc)

        new_config = {"new": "config"}
        org_integrations = [self.org_integration1, self.org_integration3]
        integration_service.update_organization_integrations(
            org_integration_ids=[oi.id for oi in org_integrations],
            config=new_config,
            grace_period_end=now,
        )

        for oi in org_integrations:
            assert oi.config != new_config
            oi.refresh_from_db()
            assert oi.config == new_config
            assert oi.grace_period_end == now

        # Check that null fields work as well
        integration_service.update_organization_integrations(
            org_integration_ids=[oi.id for oi in org_integrations], set_grace_period_end_null=True
        )
        for oi in org_integrations:
            oi.refresh_from_db()
            assert oi.config == new_config
            assert oi.grace_period_end is None

    @patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    def test_send_incident_alert_missing_sentryapp(self, mock_record: MagicMock) -> None:
        result = integration_service.send_incident_alert_notification(
            sentry_app_id=9876,  # does not exist
            action_id=1,
            incident_id=1,
            new_status=10,
            metric_value=100,
            organization_id=self.organization.id,
            incident_attachment_json="{}",
        )
        assert not result

        # SLO asserts
        assert_failure_metric(
            mock_record, SentryApp.DoesNotExist("SentryApp matching query does not exist.")
        )

        # PREPARE_WEBHOOK (failure)
        assert_count_of_metric(
            mock_record=mock_record, outcome=EventLifecycleOutcome.STARTED, outcome_count=1
        )
        assert_count_of_metric(
            mock_record=mock_record, outcome=EventLifecycleOutcome.FAILURE, outcome_count=1
        )


@all_silo_test
@with_feature(FEATURE)
class GetScmRepoSyncStateTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        with assume_test_silo_mode(SiloMode.CELL):
            organization = self.organization
        with assume_test_silo_mode(SiloMode.CONTROL):
            self.integration = self.create_integration(
                organization=organization, provider="github", external_id="github:1"
            )

    def test_no_integration_from_these_providers(self) -> None:
        state = integration_service.get_scm_repo_sync_state(
            organization_id=self.organization.id, providers=["gitlab"]
        )
        assert state == RpcScmRepoSyncState(has_integration=False, syncing=False)

    def test_syncing(self) -> None:
        with assume_test_silo_mode(SiloMode.CONTROL):
            record_sync_requested(
                self.organization.id, self.integration.id, RepoSyncTrigger.INSTALL
            )

        state = integration_service.get_scm_repo_sync_state(
            organization_id=self.organization.id, providers=["github"]
        )
        assert state == RpcScmRepoSyncState(has_integration=True, syncing=True)

        excluded = integration_service.get_scm_repo_sync_state(
            organization_id=self.organization.id, providers=["github"], sync_integration_ids=[]
        )
        assert excluded == RpcScmRepoSyncState(has_integration=True, syncing=False)

    def test_a_failed_sync_is_not_syncing(self) -> None:
        with assume_test_silo_mode(SiloMode.CONTROL):
            record_sync_requested(
                self.organization.id, self.integration.id, RepoSyncTrigger.INSTALL
            )
            record_sync_failed(self.organization.id, self.integration.id, "rate_limited")

        state = integration_service.get_scm_repo_sync_state(
            organization_id=self.organization.id, providers=["github"]
        )
        assert state == RpcScmRepoSyncState(
            has_integration=True, syncing=False, failure_reason="rate_limited"
        )


@all_silo_test
class StartGracePeriodForProviderTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        with assume_test_silo_mode(SiloMode.CELL):
            self.org1 = self.organization
            self.org2 = self.create_organization(name="Test Org 2")
            self.org3 = self.create_organization(name="Test Org 3")

        with assume_test_silo_mode(SiloMode.CONTROL):
            self.github_integration_1 = self.create_integration(
                organization=self.org2,
                name="GitHub Integration 1",
                provider="github",
                external_id="github:repo1",
                status=ObjectStatus.ACTIVE,
            )

            self.github_integration_2 = self.create_integration(
                organization=self.org1,
                name="GitHub Integration 2",
                provider="github",
                external_id="github:repo2",
                status=ObjectStatus.ACTIVE,
            )

            now = datetime.now(timezone.utc)
            # Add the same GitHub integrations to other orgs (multi-org scenario)
            # Org2 uses github_integration_1 and is older than org1's so org1 should get the grace period
            self.org1_github_oi_1 = self.create_organization_integration(
                integration=self.github_integration_1,
                organization_id=self.org1.id,
                status=ObjectStatus.ACTIVE,
                date_added=now,  # Older than org 2
            )

            # Org3 uses github_integration_2 and is newer than org1's
            self.org3_github_oi_2 = self.create_organization_integration(
                integration=self.github_integration_2,
                organization_id=self.org3.id,
                status=ObjectStatus.ACTIVE,
                date_added=now + timedelta(days=5),  # Newer than org1
            )

            # Get org2's OrganizationIntegration for github_integration_1
            self.org2_github_oi_1 = OrganizationIntegration.objects.get(
                organization_id=self.org2.id, integration_id=self.github_integration_1.id
            )
            # Get org1's OrganizationIntegration for github_integration_2
            self.org1_github_oi_2 = OrganizationIntegration.objects.get(
                organization_id=self.org1.id, integration_id=self.github_integration_2.id
            )

    @freeze_time()
    def test_start_grace_period_for_provider_github_with_skip_oldest(self) -> None:
        grace_period_end = datetime.now(timezone.utc) + timedelta(days=7)
        with assume_test_silo_mode(SiloMode.CELL):
            grace_perioded_ois = integration_service.start_grace_period_for_provider(
                organization_id=self.org1.id,
                provider="github",
                grace_period_end=grace_period_end,
                status=ObjectStatus.ACTIVE,
                skip_oldest=True,
            )

        # Expected behavior with skip_oldest=True:
        # - org1_github_oi_1 should get grace perioded since org 2's OI is older
        # - org1_github_oi_2 should not get grace perioded (since it's the oldest OI for this integration)
        # - org3_github_oi_2 should not get grace perioded (OIs that aren't from the downgrading org should be untouched)

        lof_grace_perioded_ois = [oi.id for oi in grace_perioded_ois]

        with assume_test_silo_mode(SiloMode.CONTROL):
            self.org1_github_oi_1.refresh_from_db()
            self.org1_github_oi_2.refresh_from_db()
            self.org3_github_oi_2.refresh_from_db()
            self.org2_github_oi_1.refresh_from_db()

        # Assertions for github_integration_1
        assert self.org1_github_oi_1.id in lof_grace_perioded_ois
        assert self.org1_github_oi_1.grace_period_end == grace_period_end
        assert self.org2_github_oi_1.grace_period_end is None
        assert self.org2_github_oi_1.id not in lof_grace_perioded_ois

        # Assertions for github_integration_2
        assert self.org1_github_oi_2.id not in lof_grace_perioded_ois
        assert self.org1_github_oi_2.grace_period_end is None
        assert self.org3_github_oi_2.id not in lof_grace_perioded_ois
        assert self.org3_github_oi_2.grace_period_end is None

        assert len(lof_grace_perioded_ois) == 1, "Should only include org1_github_oi_1"

    def test_start_grace_period_for_provider_github_without_skip_oldest(self) -> None:
        grace_period_end = datetime.now(timezone.utc) + timedelta(days=7)

        grace_perioded_ois = integration_service.start_grace_period_for_provider(
            organization_id=self.org1.id,
            provider="github",
            grace_period_end=grace_period_end,
            status=ObjectStatus.ACTIVE,
            skip_oldest=False,
        )

        # Expected behavior with skip_oldest=False:
        # - Both org1's GitHub OrganizationIntegrations should get grace perioded
        # - Other orgs' OIs should NOT be included

        lof_grace_perioded_ois = [oi.id for oi in grace_perioded_ois]

        with assume_test_silo_mode(SiloMode.CONTROL):
            self.org1_github_oi_1.refresh_from_db()
            self.org1_github_oi_2.refresh_from_db()

            ois_grace_perioded = OrganizationIntegration.objects.filter(
                organization_id=self.org1.id,
                grace_period_end__isnull=False,
            )

        for oi in ois_grace_perioded:
            assert oi.id in lof_grace_perioded_ois
            assert oi.grace_period_end == grace_period_end

        assert self.org1_github_oi_1.id in lof_grace_perioded_ois
        assert self.org1_github_oi_2.id in lof_grace_perioded_ois
        assert self.org1_github_oi_1.grace_period_end == grace_period_end
        assert self.org1_github_oi_2.grace_period_end == grace_period_end

        assert len(lof_grace_perioded_ois) == 2, "Both org1's GitHub OIs should be grace perioded"

    def test_start_grace_period_for_provider_github_for_all_statuses(self) -> None:
        grace_period_end = datetime.now(timezone.utc) + timedelta(days=7)
        self.github_integration_3 = self.create_integration(
            organization=self.org1,
            name="GitHub Integration 3",
            provider="github",
            external_id="github:repo3",
            status=None,
        )
        with assume_test_silo_mode(SiloMode.CONTROL):
            self.org1_github_oi_3 = OrganizationIntegration.objects.get(
                organization_id=self.org1.id, integration_id=self.github_integration_3.id
            )
            self.org1_github_oi_3.status = ObjectStatus.HIDDEN
            self.org1_github_oi_3.save()

        grace_perioded_ois = integration_service.start_grace_period_for_provider(
            organization_id=self.org1.id,
            provider="github",
            grace_period_end=grace_period_end,
            status=None,
            skip_oldest=False,
        )

        # Expected behavior with skip_oldest=False:
        # - Both org1's GitHub OrganizationIntegrations should get grace perioded
        # - Other orgs' OIs should NOT be included

        lof_grace_perioded_ois = [oi.id for oi in grace_perioded_ois]

        with assume_test_silo_mode(SiloMode.CONTROL):
            self.org1_github_oi_1.refresh_from_db()
            self.org1_github_oi_2.refresh_from_db()
            self.org1_github_oi_3.refresh_from_db()

            ois_grace_perioded = OrganizationIntegration.objects.filter(
                organization_id=self.org1.id,
                grace_period_end__isnull=False,
            )

        for oi in ois_grace_perioded:
            assert oi.id in lof_grace_perioded_ois
            assert oi.grace_period_end == grace_period_end

        assert len(lof_grace_perioded_ois) == 3, "All org1's GitHub OIs should be grace perioded"

    def test_start_grace_period_for_provider_github_for_all_statuses_with_skip_oldest(self) -> None:
        grace_period_end = datetime.now(timezone.utc) + timedelta(days=7)
        self.github_integration_3 = self.create_integration(
            organization=self.org1,
            name="GitHub Integration 3",
            provider="github",
            external_id="github:repo3",
            status=None,
        )
        with assume_test_silo_mode(SiloMode.CONTROL):
            self.org1_github_oi_3 = OrganizationIntegration.objects.get(
                organization_id=self.org1.id, integration_id=self.github_integration_3.id
            )
            self.org1_github_oi_3.status = ObjectStatus.HIDDEN
            self.org1_github_oi_3.save()

        grace_perioded_ois = integration_service.start_grace_period_for_provider(
            organization_id=self.org1.id,
            provider="github",
            grace_period_end=grace_period_end,
            status=None,
            skip_oldest=True,
        )

        # Expected behavior with skip_oldest=False:
        # - Both org1's GitHub OrganizationIntegrations should get grace perioded
        # - Other orgs' OIs should NOT be included

        lof_grace_perioded_ois = [oi.id for oi in grace_perioded_ois]

        with assume_test_silo_mode(SiloMode.CONTROL):
            self.org1_github_oi_1.refresh_from_db()
            self.org1_github_oi_2.refresh_from_db()
            self.org1_github_oi_3.refresh_from_db()
            ois_grace_perioded = OrganizationIntegration.objects.filter(
                organization_id=self.org1.id,
                grace_period_end__isnull=False,
            )

        for oi in ois_grace_perioded:
            assert oi.id in lof_grace_perioded_ois
            assert oi.grace_period_end == grace_period_end

        assert len(lof_grace_perioded_ois) == 1, (
            "Only org1_github_oi_1 should be grace perioded since it's NOT the oldest OI for its integration"
        )

        assert self.org1_github_oi_1.id in lof_grace_perioded_ois
        assert self.org1_github_oi_1.grace_period_end == grace_period_end
        assert self.org1_github_oi_2.id not in lof_grace_perioded_ois
        assert self.org1_github_oi_2.grace_period_end is None
        assert self.org1_github_oi_3.id not in lof_grace_perioded_ois
        assert self.org1_github_oi_3.grace_period_end is None


@all_silo_test
@override_settings(LINEAR_CLIENT_ID="sentry-app-id", LINEAR_CLIENT_SECRET="sentry-app-secret")
@freeze_time("2025-01-01T05:22:00Z")
class GetAccessTokenTest(TestCase):
    def create_linear(self, **metadata: Any) -> Integration:
        return self.create_integration(
            organization=self.organization,
            provider="linear",
            external_id="workspace-id",
            metadata={
                "refresh_token": "linear-refresh-token",
                "workspace_id": "workspace-id",
                "access_token": "linear-token",
                "expires_at": "2025-01-01T06:22:00+00:00",
                **metadata,
            },
        )

    def mock_linear_token(self) -> None:
        responses.add(
            responses.POST,
            LINEAR_TOKEN_URL,
            match=[
                matchers.urlencoded_params_matcher(
                    {
                        "grant_type": "refresh_token",
                        "refresh_token": "linear-refresh-token",
                        "client_id": "sentry-app-id",
                        "client_secret": "sentry-app-secret",
                    }
                )
            ],
            json={
                "access_token": "linear-token-2",
                "refresh_token": "linear-refresh-token-2",
                "expires_in": 3600,
                "token_type": "Bearer",
                "scope": "read write",
            },
        )

    def age_past_forced_refresh_reuse_window(self, integration: Integration) -> None:
        """Make the stored credentials look older than FORCED_REFRESH_REUSE_WINDOW."""
        with assume_test_silo_mode(SiloMode.CONTROL):
            Integration.objects.filter(id=integration.id).update(
                date_updated=datetime(2025, 1, 1, 5, 21, tzinfo=timezone.utc)
            )

    @responses.activate
    def test_linear_reuses_valid_token(self) -> None:
        integration = self.create_linear()
        assert self.get_token(integration) == RpcAccessToken(
            token="linear-token", expires_at=datetime(2025, 1, 1, 6, 22, tzinfo=timezone.utc)
        )
        assert len(responses.calls) == 0

    @responses.activate
    def test_linear_renews_before_expiry_and_persists_token(self) -> None:
        integration = self.create_linear(expires_at="2025-01-01T05:25:00+00:00")
        self.mock_linear_token()

        token = self.get_token(integration)

        assert token == RpcAccessToken(
            token="linear-token-2", expires_at=datetime(2025, 1, 1, 6, 22, tzinfo=timezone.utc)
        )
        assert self.get_token(integration) == token
        assert len(responses.calls) == 1
        with assume_test_silo_mode(SiloMode.CONTROL):
            integration.refresh_from_db()
        assert integration.metadata["access_token"] == "linear-token-2"
        assert integration.metadata["refresh_token"] == "linear-refresh-token-2"
        assert "client_secret" not in integration.metadata
        assert integration.metadata["workspace_id"] == "workspace-id"
        assert "linear-token-2" not in repr(token)

    @responses.activate
    def test_linear_replaces_rejected_unexpired_token(self) -> None:
        integration = self.create_linear()
        self.age_past_forced_refresh_reuse_window(integration)
        self.mock_linear_token()

        token = integration_service.get_access_token(
            integration_id=integration.id,
            organization_id=self.organization.id,
            force_refresh=True,
        )

        assert token is not None
        assert token.token == "linear-token-2"
        assert self.get_token(integration) == token
        assert len(responses.calls) == 1

    @responses.activate
    def test_linear_concurrent_forced_refreshes_reuse_replaced_token(self) -> None:
        # Tool calls holding the same rejected token force refreshes one after another;
        # only the first one rotates the credentials.
        integration = self.create_linear()
        self.age_past_forced_refresh_reuse_window(integration)
        self.mock_linear_token()

        first = integration_service.get_access_token(
            integration_id=integration.id,
            organization_id=self.organization.id,
            force_refresh=True,
        )
        second = integration_service.get_access_token(
            integration_id=integration.id,
            organization_id=self.organization.id,
            force_refresh=True,
        )

        assert first is not None
        assert first.token == "linear-token-2"
        assert second == first
        assert len(responses.calls) == 1

    @responses.activate
    @patch("sentry.utils.locking.lock.Lock.blocking_acquire", side_effect=UnableToAcquireLock)
    def test_linear_lock_timeout_reuses_stored_token(self, mock_acquire: MagicMock) -> None:
        # Another caller's refresh holds the lock longer than the wait, but the stored
        # token is still valid, so the waiter hands it out instead of failing.
        integration = self.create_linear()

        assert self.get_token(integration) == RpcAccessToken(
            token="linear-token", expires_at=datetime(2025, 1, 1, 6, 22, tzinfo=timezone.utc)
        )
        assert len(responses.calls) == 0

    @responses.activate
    @patch("sentry.utils.locking.lock.Lock.blocking_acquire", side_effect=UnableToAcquireLock)
    def test_linear_lock_timeout_forced_refresh_reuses_recent_replacement(
        self, mock_acquire: MagicMock
    ) -> None:
        # The lock holder just replaced the rejected token; a forcing waiter that timed
        # out on the lock reuses the replacement instead of reporting a failed refresh.
        integration = self.create_linear()

        token = integration_service.get_access_token(
            integration_id=integration.id,
            organization_id=self.organization.id,
            force_refresh=True,
        )

        assert token is not None
        assert token.token == "linear-token"
        assert len(responses.calls) == 0

    @responses.activate
    @patch("sentry.utils.locking.lock.Lock.blocking_acquire", side_effect=UnableToAcquireLock)
    def test_linear_lock_timeout_forced_refresh_without_replacement_fails(
        self, mock_acquire: MagicMock
    ) -> None:
        # The stored credentials predate the reuse window, so they're the ones the
        # forcing caller saw rejected; without the lock there's nothing safe to hand out.
        integration = self.create_linear()
        self.age_past_forced_refresh_reuse_window(integration)

        token = integration_service.get_access_token(
            integration_id=integration.id,
            organization_id=self.organization.id,
            force_refresh=True,
        )

        assert token is None
        assert len(responses.calls) == 0

    @responses.activate
    @patch("sentry.utils.locking.lock.Lock.blocking_acquire", side_effect=UnableToAcquireLock)
    def test_linear_lock_timeout_with_expiring_token_fails(self, mock_acquire: MagicMock) -> None:
        # The stored token is about to expire (that's what the lock holder is fixing),
        # so the waiter can't use it and reports the token unavailable.
        integration = self.create_linear(expires_at="2025-01-01T05:25:00+00:00")

        assert self.get_token(integration) is None
        assert len(responses.calls) == 0

    @responses.activate
    def test_linear_missing_expiry_obtains_new_token(self) -> None:
        integration = self.create_linear(expires_at=None)
        self.mock_linear_token()
        token = self.get_token(integration)
        assert token is not None
        assert token.token == "linear-token-2"

    @responses.activate
    def test_linear_token_failure_returns_none(self) -> None:
        integration = self.create_linear(expires_at="2025-01-01T00:00:00+00:00")
        responses.add(responses.POST, LINEAR_TOKEN_URL, status=401)
        assert self.get_token(integration) is None
        with assume_test_silo_mode(SiloMode.CONTROL):
            integration.refresh_from_db()
        assert integration.metadata["access_token"] == "linear-token"
        assert integration.metadata["refresh_token"] == "linear-refresh-token"
        assert integration.status == ObjectStatus.ACTIVE

    @responses.activate
    def test_linear_revoked_grant_requires_reauthorization(self) -> None:
        integration = self.create_linear(expires_at=None)
        responses.add(
            responses.POST,
            LINEAR_TOKEN_URL,
            status=400,
            json={"error": "invalid_grant"},
        )

        assert self.get_token(integration) is None

        with assume_test_silo_mode(SiloMode.CONTROL):
            integration.refresh_from_db()
        assert integration.status == ObjectStatus.DISABLED
        assert self.get_token(integration) is None
        assert len(responses.calls) == 1

    @responses.activate
    def test_linear_next_refresh_uses_rotated_refresh_token(self) -> None:
        integration = self.create_linear(expires_at=None)
        self.mock_linear_token()
        assert self.get_token(integration) is not None
        self.age_past_forced_refresh_reuse_window(integration)
        responses.add(
            responses.POST,
            LINEAR_TOKEN_URL,
            match=[
                matchers.urlencoded_params_matcher(
                    {
                        "grant_type": "refresh_token",
                        "refresh_token": "linear-refresh-token-2",
                        "client_id": "sentry-app-id",
                        "client_secret": "sentry-app-secret",
                    }
                )
            ],
            json={
                "access_token": "linear-token-3",
                "refresh_token": "linear-refresh-token-3",
                "expires_in": 86400,
                "token_type": "Bearer",
                "scope": "read write",
            },
        )

        token = integration_service.get_access_token(
            integration_id=integration.id, organization_id=self.organization.id, force_refresh=True
        )

        assert token is not None
        assert token.token == "linear-token-3"
        with assume_test_silo_mode(SiloMode.CONTROL):
            integration.refresh_from_db()
        assert integration.metadata["refresh_token"] == "linear-refresh-token-3"
        assert len(responses.calls) == 2

    @responses.activate
    def test_linear_cannot_refresh_another_organizations_install(self) -> None:
        integration = self.create_linear()
        assert (
            integration_service.get_access_token(
                integration_id=integration.id,
                organization_id=self.create_organization().id,
                force_refresh=True,
            )
            is None
        )
        assert len(responses.calls) == 0

    @responses.activate
    def test_linear_does_not_overwrite_concurrent_reauthorization(self) -> None:
        integration = self.create_linear(expires_at=None)

        def replace_credentials(request: Any) -> tuple[int, dict[str, str], str]:
            with assume_test_silo_mode(SiloMode.CONTROL):
                Integration.objects.filter(id=integration.id).update(
                    metadata={
                        "access_token": "reauthorized-token",
                        "refresh_token": "reauthorized-refresh-token",
                    },
                    date_updated=datetime(2025, 1, 1, 5, 22, 1, tzinfo=timezone.utc),
                )
            return (
                200,
                {"Content-Type": "application/json"},
                '{"access_token":"stale-token","refresh_token":"stale-refresh-token","expires_in":3600,"token_type":"Bearer","scope":"read write"}',
            )

        responses.add_callback(responses.POST, LINEAR_TOKEN_URL, callback=replace_credentials)
        assert self.get_token(integration) is None
        with assume_test_silo_mode(SiloMode.CONTROL):
            integration.refresh_from_db()
        assert integration.metadata == {
            "access_token": "reauthorized-token",
            "refresh_token": "reauthorized-refresh-token",
        }

    @responses.activate
    def test_linear_revoked_old_grant_does_not_disable_concurrent_reauthorization(self) -> None:
        integration = self.create_linear(expires_at=None)

        def reauthorize_during_refresh(request: Any) -> tuple[int, dict[str, str], str]:
            with assume_test_silo_mode(SiloMode.CONTROL):
                Integration.objects.filter(id=integration.id).update(
                    metadata={
                        "access_token": "reauthorized-token",
                        "refresh_token": "reauthorized-refresh-token",
                    },
                    date_updated=datetime(2025, 1, 1, 5, 22, 1, tzinfo=timezone.utc),
                )
            return (400, {"Content-Type": "application/json"}, '{"error":"invalid_grant"}')

        responses.add_callback(
            responses.POST, LINEAR_TOKEN_URL, callback=reauthorize_during_refresh
        )

        assert self.get_token(integration) is None

        with assume_test_silo_mode(SiloMode.CONTROL):
            integration.refresh_from_db()
        assert integration.status == ObjectStatus.ACTIVE
        assert integration.metadata["refresh_token"] == "reauthorized-refresh-token"

    @responses.activate
    def test_linear_unstamped_reauthorization_is_not_disabled(self) -> None:
        integration = self.create_linear(expires_at=None)

        def reauthorize_without_bumping_stamp(request: Any) -> tuple[int, dict[str, str], str]:
            # A writer that replaces the credentials without bumping date_updated
            # (e.g. a queryset update) must still be visible to the disable guard.
            with assume_test_silo_mode(SiloMode.CONTROL):
                Integration.objects.filter(id=integration.id).update(
                    metadata={
                        "access_token": "reauthorized-token",
                        "refresh_token": "reauthorized-refresh-token",
                    },
                )
            return (400, {"Content-Type": "application/json"}, '{"error":"invalid_grant"}')

        responses.add_callback(
            responses.POST, LINEAR_TOKEN_URL, callback=reauthorize_without_bumping_stamp
        )

        assert self.get_token(integration) is None

        with assume_test_silo_mode(SiloMode.CONTROL):
            integration.refresh_from_db()
        assert integration.status == ObjectStatus.ACTIVE
        assert integration.metadata["refresh_token"] == "reauthorized-refresh-token"

    def create_github(self, expires_at: str = "2025-01-01T06:22:00") -> Integration:
        return self.create_integration(
            organization=self.organization,
            provider="github",
            external_id="1",
            metadata={"access_token": "gh-token", "expires_at": expires_at},
        )

    def create_github_enterprise(self, expires_at: str = "2025-01-01T06:22:00") -> Integration:
        return self.create_integration(
            organization=self.organization,
            provider="github_enterprise",
            external_id="ghe.example.com:2",
            metadata={
                "access_token": "ghe-token",
                "expires_at": expires_at,
                "domain_name": "ghe.example.com/org",
                "installation_id": "2",
                "installation": {"private_key": "key", "id": "3", "verify_ssl": True},
            },
        )

    def get_token(
        self, integration: Integration, organization_id: int | None = None
    ) -> RpcAccessToken | None:
        return integration_service.get_access_token(
            integration_id=integration.id,
            organization_id=organization_id or self.organization.id,
        )

    @responses.activate
    def test_github_returns_the_stored_token(self) -> None:
        token = self.get_token(self.create_github())

        assert token == RpcAccessToken(
            token="gh-token", expires_at=datetime(2025, 1, 1, 6, 22, tzinfo=timezone.utc)
        )
        assert "gh-token" not in repr(token)
        assert len(responses.calls) == 0

    @responses.activate
    @patch("sentry.integrations.github.client.get_jwt", return_value="app-jwt")
    def test_github_mints_a_token_about_to_expire(self, mock_jwt: MagicMock) -> None:
        integration = self.create_github(expires_at="2025-01-01T05:25:00")
        responses.add(
            responses.POST,
            "https://api.github.com/app/installations/1/access_tokens",
            json={"token": "gh-token-2", "expires_at": "2025-01-01T06:22:00Z", "permissions": {}},
        )

        assert self.get_token(integration) == RpcAccessToken(
            token="gh-token-2", expires_at=datetime(2025, 1, 1, 6, 22, tzinfo=timezone.utc)
        )

    @responses.activate
    def test_github_enterprise_returns_the_stored_token(self) -> None:
        assert self.get_token(self.create_github_enterprise()) == RpcAccessToken(
            token="ghe-token", expires_at=datetime(2025, 1, 1, 6, 22, tzinfo=timezone.utc)
        )
        assert len(responses.calls) == 0

    @responses.activate
    @patch("sentry.integrations.github_enterprise.client.get_jwt", return_value="app-jwt")
    def test_github_enterprise_mints_a_token_about_to_expire(self, mock_jwt: MagicMock) -> None:
        integration = self.create_github_enterprise(expires_at="2025-01-01T05:25:00")
        responses.add(
            responses.POST,
            "https://ghe.example.com/api/v3/app/installations/2/access_tokens",
            json={"token": "ghe-token-2", "expires_at": "2025-01-01T06:22:00Z", "permissions": {}},
        )

        assert self.get_token(integration) == RpcAccessToken(
            token="ghe-token-2", expires_at=datetime(2025, 1, 1, 6, 22, tzinfo=timezone.utc)
        )
        mock_jwt.assert_called_once_with(github_id="3", github_private_key="key")

    @responses.activate
    def test_cursor_origin_returns_the_stored_token(self) -> None:
        integration = self.create_integration(
            organization=self.organization,
            provider="cursor_origin",
            external_id="i_01example",
            metadata={"access_token": "oit_stored", "expires_at": "2025-01-01T05:36:00+00:00"},
        )

        assert self.get_token(integration) == RpcAccessToken(
            token="oit_stored", expires_at=datetime(2025, 1, 1, 5, 36, tzinfo=timezone.utc)
        )
        assert len(responses.calls) == 0

    def create_gitlab(self, **identity_data: Any) -> tuple[Integration, Identity]:
        identity = self.create_identity(
            user=self.user,
            identity_provider=self.create_identity_provider(type="gitlab"),
            external_id="gitlab-user-1",
            data={
                "access_token": "gl-token",
                "refresh_token": "gl-refresh",
                "client_id": "gl-client",
                "client_secret": "gl-secret",
                **identity_data,
            },
        )
        integration = self.create_integration(
            organization=self.organization,
            provider="gitlab",
            external_id="gitlab.example.com:1",
            metadata={"base_url": "https://gitlab.example.com", "verify_ssl": True},
            oi_params={"default_auth_id": identity.id},
        )
        return integration, identity

    @responses.activate
    def test_gitlab_returns_the_stored_token(self) -> None:
        integration, _ = self.create_gitlab(
            expires=int(datetime(2025, 1, 1, 6, 22, tzinfo=timezone.utc).timestamp())
        )

        # A token is handed out only until five minutes before it expires: a refresh inside
        # that margin revokes it.
        assert self.get_token(integration) == RpcAccessToken(
            token="gl-token", expires_at=datetime(2025, 1, 1, 6, 17, tzinfo=timezone.utc)
        )
        assert len(responses.calls) == 0

    @responses.activate
    def test_gitlab_refreshes_a_token_about_to_expire(self) -> None:
        integration, identity = self.create_gitlab(
            expires=int(datetime(2025, 1, 1, 5, 25, tzinfo=timezone.utc).timestamp())
        )
        responses.add(
            responses.POST,
            "https://gitlab.example.com/oauth/token",
            match=[
                matchers.urlencoded_params_matcher(
                    {
                        "grant_type": "refresh_token",
                        "refresh_token": "gl-refresh",
                        "redirect_uri": absolute_uri("/extensions/gitlab/setup/"),
                        "client_id": "gl-client",
                        "client_secret": "gl-secret",
                    }
                )
            ],
            json={
                "access_token": "gl-token-2",
                "refresh_token": "gl-refresh-2",
                "token_type": "bearer",
                "expires_in": 7200,
                "scope": "api",
            },
        )

        assert self.get_token(integration) == RpcAccessToken(
            token="gl-token-2", expires_at=datetime(2025, 1, 1, 7, 17, tzinfo=timezone.utc)
        )
        with assume_test_silo_mode(SiloMode.CONTROL):
            identity.refresh_from_db()
        assert identity.data["access_token"] == "gl-token-2"
        assert identity.data["refresh_token"] == "gl-refresh-2"
        assert identity.data["expires"] == int(
            datetime(2025, 1, 1, 7, 22, tzinfo=timezone.utc).timestamp()
        )

    @responses.activate
    def test_gitlab_refreshes_a_short_lived_token_only_once(self) -> None:
        """An instance can configure 5-minute tokens, which the RPC's 5-minute margin would
        count as expiring as soon as they're issued, refreshing on every call."""
        integration, _ = self.create_gitlab(
            expires_in=300,
            expires=int(datetime(2025, 1, 1, 5, 23, tzinfo=timezone.utc).timestamp()),
        )
        responses.add(
            responses.POST,
            "https://gitlab.example.com/oauth/token",
            json={"access_token": "gl-token-2", "refresh_token": "gl-refresh-2", "expires_in": 300},
        )

        first = self.get_token(integration)
        second = self.get_token(integration)

        # Handed out until half its lifetime before it expires, rather than five minutes.
        assert (
            first
            == second
            == RpcAccessToken(
                token="gl-token-2",
                expires_at=datetime(2025, 1, 1, 5, 24, 30, tzinfo=timezone.utc),
            )
        )
        assert len(responses.calls) == 1

    @responses.activate
    def test_gitlab_token_without_a_known_expiry(self) -> None:
        """Stored before Sentry recorded GitLab's expiry, with no refresh token to get one."""
        integration, _ = self.create_gitlab(refresh_token=None)

        assert self.get_token(integration) == RpcAccessToken(token="gl-token", expires_at=None)
        assert len(responses.calls) == 0

    @patch("sentry.integrations.services.integration.impl.logger")
    def test_none_for_a_gitlab_install_without_an_identity(self, mock_logger: MagicMock) -> None:
        integration, _ = self.create_gitlab()
        with assume_test_silo_mode(SiloMode.CONTROL):
            OrganizationIntegration.objects.get(
                organization_id=self.organization.id, integration_id=integration.id
            ).update(default_auth_id=None)

        assert self.get_token(integration) is None
        mock_logger.warning.assert_called_once_with(
            "integration_service.access_token.unavailable",
            extra={
                "integration_id": integration.id,
                "organization_id": self.organization.id,
                "provider": "gitlab",
                "error": "IntegrationConfigurationError",
                "status_code": None,
            },
        )

    @responses.activate
    @patch("sentry.integrations.github.client.get_jwt", return_value="app-jwt")
    @patch("sentry.integrations.services.integration.impl.logger")
    def test_none_when_the_provider_fails(
        self, mock_logger: MagicMock, mock_jwt: MagicMock
    ) -> None:
        integration = self.create_github(expires_at="2025-01-01T05:25:00")
        responses.add(
            responses.POST, "https://api.github.com/app/installations/1/access_tokens", status=503
        )

        assert self.get_token(integration) is None
        mock_logger.warning.assert_called_once_with(
            "integration_service.access_token.unavailable",
            extra={
                "integration_id": integration.id,
                "organization_id": self.organization.id,
                "provider": "github",
                "error": "ApiError",
                "status_code": 503,
            },
        )

    def test_none_for_another_provider(self) -> None:
        integration = self.create_integration(
            organization=self.organization, provider="bitbucket", external_id="bitbucket:1"
        )

        assert self.get_token(integration) is None

    def test_none_for_an_unknown_integration(self) -> None:
        integration = self.create_github()

        assert (
            integration_service.get_access_token(
                integration_id=integration.id + 1000, organization_id=self.organization.id
            )
            is None
        )

    def test_none_for_a_disabled_integration(self) -> None:
        integration = self.create_github()
        with assume_test_silo_mode(SiloMode.CONTROL):
            Integration.objects.filter(id=integration.id).update(status=ObjectStatus.DISABLED)

        assert self.get_token(integration) is None

    def test_none_for_an_organization_without_the_install(self) -> None:
        integration = self.create_github()

        assert self.get_token(integration, organization_id=self.create_organization().id) is None

    def test_none_for_an_install_being_removed(self) -> None:
        integration = self.create_github()
        # Another organization's active install of the same integration doesn't count.
        self.create_organization_integration(
            integration=integration, organization_id=self.create_organization().id
        )
        with assume_test_silo_mode(SiloMode.CONTROL):
            OrganizationIntegration.objects.get(
                organization_id=self.organization.id, integration_id=integration.id
            ).update(status=ObjectStatus.PENDING_DELETION)

        assert self.get_token(integration) is None
