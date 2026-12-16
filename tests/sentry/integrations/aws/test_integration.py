from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qs, urlsplit

import pytest
import responses
from botocore.exceptions import ClientError
from cryptography.fernet import Fernet
from django.test import override_settings
from django.urls import reverse
from rest_framework.exceptions import ValidationError

from sentry.hybridcloud.rpc.service import RpcException
from sentry.integrations.aws.client import (
    AWS_ACCOUNT_ID_MESSAGE,
    AWS_CUSTOMER_ROLE_PATH,
    AWS_MCP_REGIONS,
    AWS_NOT_CONFIGURED_MESSAGE,
    AWS_ROLE_ACCESS_MESSAGE,
)
from sentry.integrations.aws.integration import (
    AwsIntegration,
    AwsIntegrationProvider,
    AwsOrgMonitoringProvider,
)
from sentry.integrations.models.integration import Integration
from sentry.integrations.models.organization_integration import OrganizationIntegration
from sentry.seer.sentry_data_models import RefreshMonitoringProviderTokenErrorResponse
from sentry.shared_integrations.exceptions import IntegrationConfigurationError
from sentry.silo.base import SiloMode
from sentry.testutils.cases import APITestCase, IntegrationTestCase, TestCase
from sentry.testutils.helpers.datetime import freeze_time
from sentry.testutils.silo import assume_test_silo_mode, control_silo_test

PRINCIPAL_ARN = "arn:aws:iam::987654321098:role/SeerWorkload"
# A principal the published template accepts (AWS_SEER_PRINCIPAL_PATTERN).
PUBLISHED_PRINCIPAL_ARN = "arn:aws:iam::943013980633:role/seer-aws-mcp-test"
TEMPLATE_URL = "https://templates.example.com/seer-role-v1.json"


@control_silo_test
@override_settings(AWS_SEER_PRINCIPAL_ARN=PRINCIPAL_ARN)
class AwsApiPipelineTest(APITestCase):
    method = "post"
    account_id = "123456789012"
    principal_arn = PRINCIPAL_ARN

    @property
    def role_arn(self) -> str:
        return f"arn:aws:iam::{self.account_id}:role/sentry-seer/sentry-org-{self.organization.id}"

    @property
    def endpoint(self) -> str:
        return "sentry-api-0-organization-pipeline"

    def setUp(self) -> None:
        super().setUp()
        self.login_as(self.user)
        self.enterContext(self.feature("organizations:integrations-aws"))

    def _step(
        self, *, status_code: int = 200, org_slug: str | None = None, **data: Any
    ) -> dict[str, Any]:
        response = self.get_response(
            org_slug or self.organization.slug, "integration_pipeline", **data
        )
        assert response.status_code == status_code, response.content
        return response.data

    def _initialize(self, *, status_code: int = 200, org_slug: str | None = None) -> dict[str, Any]:
        return self._step(
            action="initialize", provider="aws", status_code=status_code, org_slug=org_slug
        )

    def _submit_role(self, **fields: Any) -> dict[str, Any]:
        return self._step(accountId=self.account_id, region="us-east-1", **fields)

    def _org_integration(self) -> OrganizationIntegration:
        return OrganizationIntegration.objects.select_related("integration").get(
            organization_id=self.organization.id,
            integration__provider="aws",
            integration__external_id=str(self.organization.id),
        )

    def _verification_receipt(self, role_arn: str, *, assumable: bool = True) -> str:
        """Verify through the cell endpoint, faking only AWS."""
        url = reverse(
            "sentry-api-0-organization-monitoring-provider-aws-verify-connection",
            args=[self.organization.slug],
        )
        denied = ClientError({"Error": {"Code": "AccessDenied"}}, "AssumeRole")
        session = {
            "Credentials": {
                "AccessKeyId": "ASIATEMPORARYEXAMPLE1",
                "SecretAccessKey": "synthetic-secret-key",
                "SessionToken": "synthetic-session-token",
                "Expiration": datetime(2030, 1, 1, tzinfo=UTC),
            }
        }
        sts = MagicMock()
        # Only the stored external ID is accepted, as the trust policy requires.
        sts.assume_role.side_effect = [session, denied, denied] if assumable else [denied]
        with (
            assume_test_silo_mode(SiloMode.CELL),
            override_settings(SEER_GHE_ENCRYPT_KEY=Fernet.generate_key().decode()),
            patch("sentry.integrations.aws.client.boto3.client", return_value=sts),
            patch(
                "sentry.integrations.aws.client._workload_credentials",
                return_value={
                    "aws_access_key_id": "source",
                    "aws_secret_access_key": "source-secret",
                    "aws_session_token": "source-session",
                },
            ),
            responses.RequestsMock(assert_all_requests_are_fired=False) as signin,
        ):
            signin.post(
                "https://us-east-1.oauth.signin.aws/v1/token?x-amz-client-auth-method=iam",
                json={"access_token": "mcp-token", "token_type": "Bearer", "expires_in": 880},
            )
            response = self.client.post(
                url, data={"roleArn": role_arn, "region": "us-east-1"}, format="json"
            )
        assert response.status_code == 200, response.content
        return response.data["verificationReceipt"]

    def test_unconfigured_cell_returns_actionable_error(self) -> None:
        with override_settings(AWS_SEER_PRINCIPAL_ARN=""):
            assert self._initialize(status_code=404)["detail"] == AWS_NOT_CONFIGURED_MESSAGE

    def test_setup_external_id_is_stable_and_server_generated(self) -> None:
        step = self._initialize()
        assert step["step"] == "aws_role"
        setup = step["data"]
        external_id = setup["externalId"]
        assert external_id == f"sentry-org-{self.organization.id}"
        parameters = setup["cloudFormationTemplate"]["Parameters"]
        assert parameters["ExternalId"]["Default"] == external_id
        assert parameters["SentryPrincipalArn"]["Default"] == setup["principalArn"]

        assert self._step(method="get")["data"]["externalId"] == external_id
        # Reinitialization discards the pipeline state, but not the deployed trust policy.
        assert self._initialize()["data"]["externalId"] == external_id

    def test_setup_template_deploys_with_its_own_defaults(self) -> None:
        # PRINCIPAL_ARN is not a Sentry cell role, as in development: the download must
        # not carry a constraint that its own default fails.
        parameters = self._initialize()["data"]["cloudFormationTemplate"]["Parameters"]
        principal, external_id = parameters["SentryPrincipalArn"], parameters["ExternalId"]
        assert principal["Default"] == PRINCIPAL_ARN
        assert "AllowedPattern" not in principal
        assert re.fullmatch(external_id["AllowedPattern"], external_id["Default"])

    def test_setup_names_the_role_the_template_creates(self) -> None:
        setup = self._initialize()["data"]
        assert setup["roleName"] == f"sentry-org-{self.organization.id}"
        assert setup["rolePath"] == AWS_CUSTOMER_ROLE_PATH
        role = setup["cloudFormationTemplate"]["Resources"]["SeerRole"]["Properties"]
        assert role["Path"] == setup["rolePath"]

    def test_setup_has_no_quick_create_links_without_a_published_template(self) -> None:
        with override_settings(
            SENTRY_AWS_SEER_CLOUDFORMATION_URL="", AWS_SEER_PRINCIPAL_ARN=PUBLISHED_PRINCIPAL_ARN
        ):
            setup = self._initialize()["data"]
        assert setup["quickCreateUrls"] == {}
        # Setup still offers the template download.
        assert setup["cloudFormationTemplate"]["Parameters"]

    def test_setup_has_no_quick_create_links_for_an_unpublished_principal(self) -> None:
        with override_settings(SENTRY_AWS_SEER_CLOUDFORMATION_URL=TEMPLATE_URL):
            assert self._initialize()["data"]["quickCreateUrls"] == {}

    def test_setup_links_to_quick_create_in_every_region(self) -> None:
        with override_settings(
            SENTRY_AWS_SEER_CLOUDFORMATION_URL=TEMPLATE_URL,
            AWS_SEER_PRINCIPAL_ARN=PUBLISHED_PRINCIPAL_ARN,
        ):
            setup = self._initialize()["data"]
        external_id = f"sentry-org-{self.organization.id}"
        urls = setup["quickCreateUrls"]
        assert list(urls) == setup["regions"] == list(AWS_MCP_REGIONS)
        for region, url in urls.items():
            parsed = urlsplit(url)
            assert parsed.netloc == f"{region}.console.aws.amazon.com"
            assert parse_qs(parsed.query) == {"region": [region]}
            path, _, query = parsed.fragment.partition("?")
            assert path == "/stacks/create/review"
            assert parse_qs(query) == {
                "templateURL": [TEMPLATE_URL],
                "stackName": [f"Sentry-Seer-{external_id}"],
                "param_SentryPrincipalArn": [PUBLISHED_PRINCIPAL_ARN],
                "param_ExternalId": [external_id],
            }

    def test_setup_external_id_is_organization_bound(self) -> None:
        other_org = self.create_organization(owner=self.user)
        external_id = self._initialize()["data"]["externalId"]
        assert self._initialize(org_slug=other_org.slug)["data"]["externalId"] != external_id

    def test_install_records_verification_from_cell_endpoint(self) -> None:
        external_id = self._initialize()["data"]["externalId"]
        step = self._submit_role()
        assert step["step"] == "aws_verification"
        assert step["data"] == {
            "roleArn": self.role_arn,
            "region": "us-east-1",
            "externalId": external_id,
        }
        assert not Integration.objects.filter(provider="aws").exists()

        other_receipt = self._verification_receipt(
            "arn:aws:iam::123456789012:role/sentry-seer/Other"
        )
        # Even an authentic receipt is not valid for a different role.
        error = self._submit_role(
            status_code=400, verificationReceipt=other_receipt, connectionStatus="connected"
        )
        assert "verify" in error["data"]["detail"]

        with freeze_time("2024-01-01T00:00:00Z"):
            expired = self._verification_receipt(self.role_arn)
        for invalid in [expired, other_receipt + "invalid"]:
            self._step(status_code=400, verificationReceipt=invalid)
        assert not Integration.objects.filter(provider="aws").exists()

        # The verification step records the outcome of the cell-silo verify-connection
        # endpoint; a customer-controlled external ID in the body is ignored.
        step = self._submit_role(
            verificationReceipt=self._verification_receipt(self.role_arn),
            connectionStatus="connected",
            externalId="customer-controlled-value",
        )
        assert step["status"] == "complete"
        org_integration = self._org_integration()
        assert org_integration.integration.metadata == {}
        config = org_integration.config
        assert config == {
            **step["data"]["configData"],
            "verified_principal_arn": self.principal_arn,
        }
        assert config["last_verified_at"] is not None
        del config["last_verified_at"]
        assert config == {
            "role_arn": self.role_arn,
            "region": "us-east-1",
            "external_id": external_id,
            "verified_principal_arn": self.principal_arn,
            "connection_status": "connected",
            "error_detail": None,
        }

    def test_install_completes_with_failed_verification_recorded(self) -> None:
        self._initialize()
        self._submit_role()
        step = self._submit_role(
            verificationReceipt=self._verification_receipt(self.role_arn, assumable=False),
            connectionStatus="connected",
            errorDetail=None,
        )
        assert step["status"] == "complete"
        config = self._org_integration().config
        assert config["last_verified_at"] is not None
        assert config["connection_status"] == "error"
        assert config["error_detail"] == AWS_ROLE_ACCESS_MESSAGE
        assert config == {
            **step["data"]["configData"],
            "verified_principal_arn": self.principal_arn,
        }

    def test_receipt_requires_the_current_cell_principal(self) -> None:
        self._initialize()
        self._submit_role()
        receipt = self._verification_receipt(self.role_arn)
        replacement = "arn:aws:iam::987654321098:role/ReplacementWorkload"
        with override_settings(AWS_SEER_PRINCIPAL_ARN=replacement):
            error = self._step(status_code=400, verificationReceipt=receipt)
            assert "workload role changed" in error["data"]["detail"]
            assert not Integration.objects.filter(provider="aws").exists()

            step = self._step(verificationReceipt=self._verification_receipt(self.role_arn))
            assert step["data"]["configData"]["connection_status"] == "connected"
            assert self._org_integration().config["verified_principal_arn"] == replacement

        # Settings are served from control, but the effective status follows the cell.
        installation = self._org_integration().integration.get_installation(self.organization.id)
        assert installation.get_config_data()["connection_status"] == "unverified"

    def test_verification_step_requires_cell_receipt(self) -> None:
        self._initialize()
        self._submit_role()
        error = self._submit_role(status_code=400, connectionStatus="connected")
        assert list(error) == ["verificationReceipt"]
        assert not Integration.objects.filter(provider="aws").exists()

    def test_setup_derives_the_role_arn_from_the_account_id(self) -> None:
        self._initialize()
        step = self._step(accountId=f" {self.account_id} ", region="us-east-1")
        assert step["step"] == "aws_verification"
        assert step["data"]["roleArn"] == (
            f"arn:aws:iam::123456789012:role/sentry-seer/sentry-org-{self.organization.id}"
        )

    def test_rejects_invalid_role_configuration(self) -> None:
        self._initialize()
        for data, field in [
            ({"region": "us-east-1"}, "accountId"),
            ({"roleArn": self.role_arn, "region": "us-east-1"}, "accountId"),
            ({"accountId": "1234", "region": "us-east-1"}, "accountId"),
            ({"accountId": "12345678901a", "region": "us-east-1"}, "accountId"),
            ({"accountId": self.account_id, "region": "us-east-1.example.com"}, "region"),
        ]:
            with self.subTest(data=data):
                assert list(self._step(status_code=400, **data)) == [field]
        error = self._step(status_code=400, accountId="1234", region="us-east-1")
        assert error == {"accountId": [AWS_ACCOUNT_ID_MESSAGE]}
        error = self._step(status_code=400, region="us-east-1")
        assert error == {"accountId": [AWS_ACCOUNT_ID_MESSAGE]}
        assert not Integration.objects.filter(provider="aws").exists()

    def _install_connected(self) -> AwsIntegration:
        config = {
            "role_arn": self.role_arn,
            "region": "us-east-1",
            "external_id": "11111111-1111-4111-8111-111111111111",
            "verified_principal_arn": self.principal_arn,
            "connection_status": "connected",
            "error_detail": None,
            "last_verified_at": "2024-01-01T00:00:00+00:00",
        }
        integration = self.create_integration(
            organization=self.organization,
            provider="aws",
            external_id=str(self.organization.id),
            oi_params={"config": config},
        )
        installation = integration.get_installation(organization_id=self.organization.id)
        assert isinstance(installation, AwsIntegration)
        return installation

    def test_settings_preserve_external_id_and_mark_unverified(self) -> None:
        installation = self._install_connected()
        org_integration = self._org_integration()
        external_id = org_integration.config["external_id"]
        installation.update_organization_config(
            {"region": "eu-west-1", "external_id": "customer-controlled-value"}
        )
        org_integration.refresh_from_db()
        assert org_integration.config == {
            "role_arn": self.role_arn,
            "region": "eu-west-1",
            "external_id": external_id,
            "connection_status": "unverified",
            "error_detail": None,
            "last_verified_at": None,
        }

        with pytest.raises(ValidationError):
            installation.update_organization_config({"role_arn": "not-an-arn"})
        org_integration.refresh_from_db()
        assert org_integration.config["region"] == "eu-west-1"

    def test_settings_noop_does_not_reset_verification(self) -> None:
        installation = self._install_connected()
        config = self._org_integration().config
        installation.update_organization_config({"region": "us-east-1"})
        assert self._org_integration().config == config

    def test_status_is_unverified_when_the_cell_cannot_be_reached(self) -> None:
        installation = self._install_connected()
        assert installation.get_config_data()["connection_status"] == "connected"
        with patch(
            "sentry.integrations.aws.integration.aws_seer_service.get_principal_arn",
            side_effect=RpcException("aws_seer", "get_principal_arn", "unreachable"),
        ):
            assert installation.get_config_data()["connection_status"] == "unverified"

    def test_install_requires_feature_flag(self) -> None:
        with self.feature({"organizations:integrations-aws": False}):
            error = self._initialize(status_code=404)
        assert error["detail"] == "This integration is not available for your organization."


@control_silo_test
class AwsIntegrationProviderTest(IntegrationTestCase):
    @property
    def provider(self) -> type[AwsIntegrationProvider]:
        return AwsIntegrationProvider

    def test_missing_verification_is_not_timestamped(self) -> None:
        integration = self.create_integration(
            organization=self.organization, provider="aws", external_id=str(self.organization.id)
        )
        self.provider().post_install(integration, self.pipeline.organization, extra={"config": {}})
        oi = OrganizationIntegration.objects.get(
            organization_id=self.organization.id, integration=integration
        )
        assert oi.config == {
            "connection_status": "error",
            "error_detail": "Verification failed to run during setup.",
            "last_verified_at": None,
        }

    def test_build_requires_role_configuration(self) -> None:
        provider = self.provider()
        provider.set_pipeline(self.pipeline)
        with pytest.raises(IntegrationConfigurationError, match="Missing AWS role configuration"):
            provider.build_integration({})


class AwsOrgMonitoringProviderTest(TestCase):
    def test_issues_no_credentials_for_a_missing_organization(self) -> None:
        response = AwsOrgMonitoringProvider().refresh_credentials(
            organization_id=self.organization.id + 1000, integration_id=1
        )
        assert response == RefreshMonitoringProviderTokenErrorResponse(
            error="integration_not_found"
        )
