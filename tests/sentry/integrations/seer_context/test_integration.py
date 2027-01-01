import base64
import hashlib
from datetime import timedelta
from typing import Any, ClassVar
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qs, urlparse

import pytest
import requests
import responses
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from responses import matchers

from sentry.constants import ObjectStatus
from sentry.integrations.models.integration import Integration
from sentry.integrations.models.organization_integration import OrganizationIntegration
from sentry.integrations.seer_context.integration import (
    SeerContextIntegration,
    SeerContextIntegrationProvider,
)
from sentry.integrations.seer_context.oauth import SeerContextClient
from sentry.shared_integrations.exceptions import IntegrationConfigurationError
from sentry.testutils.cases import APITestCase, IntegrationTestCase
from sentry.testutils.helpers.datetime import freeze_time
from sentry.testutils.silo import control_silo_test
from sentry.users.models.identity import Identity
from sentry.utils.http import absolute_uri
from sentry.utils.locking import UnableToAcquireLock
from tests.sentry.integrations.seer_context.test_base import (
    CLIENT_ID,
    CLIENT_SECRET,
    LINEAR_SPEC,
    PLANETSCALE_SPEC,
    SUPABASE_SPEC,
    VERCEL_SEER_SPEC,
    ProviderSpec,
)


class SpecCases:
    """Concrete subclasses also need `@override_settings(**spec.settings)`."""

    spec: ClassVar[ProviderSpec]

    @property
    def token_metadata(self) -> dict[str, str]:
        return {
            "access_token": f"{self.spec.key}-token",
            "refresh_token": f"{self.spec.key}-refresh-token",
            "expires_at": "2025-01-01T01:00:00+00:00",
        }

    @property
    def metadata(self) -> dict[str, str]:
        return {**self.spec.organization_metadata, **self.token_metadata}

    def mock_provider(self, *, access_token: str | None = None) -> None:
        responses.add(
            responses.POST,
            self.spec.app.token_url,
            status=self.spec.token_status,
            json=self.spec.token_response(access_token=access_token or f"{self.spec.key}-token"),
        )
        responses.add(
            self.spec.organizations_method,
            self.spec.app.organizations_url,
            json=self.spec.organizations_body(),
        )
        self.spec.mock_grant_check()


class ProviderCases(SpecCases, IntegrationTestCase):
    """Run for each provider by a subclass that sets `spec`."""

    __test__ = False

    @property
    def provider(self) -> type[SeerContextIntegrationProvider]:
        return self.spec.provider_cls

    def create_grant(self) -> Integration:
        return self.create_integration(
            organization=self.organization,
            provider=self.spec.key,
            external_id=self.spec.external_id,
            metadata=self.metadata,
        )

    def installation(self, integration: Integration) -> SeerContextIntegration:
        installation = integration.get_installation(organization_id=self.organization.id)
        assert isinstance(installation, self.spec.integration_cls)
        return installation

    def mock_revoke(self, **kwargs: Any) -> None:
        responses.add(
            responses.POST,
            self.spec.app.revoke_url,
            **{"status": self.spec.revoke_status, **kwargs},
        )

    def assert_disabled_without_tokens(self, integration: Integration) -> None:
        integration.refresh_from_db()
        assert integration.status == ObjectStatus.DISABLED
        assert integration.metadata == self.spec.organization_metadata

    def test_provider_name_marks_seer_only_integration(self) -> None:
        assert self.provider().name == f"{self.spec.app.name} for Seer"

    def test_build_integration_stores_organization_grant(self) -> None:
        provider = self.provider()
        provider.set_pipeline(self.pipeline)
        organization = {"external_id": self.spec.external_id, "name": "Example"}
        assert provider.build_integration(
            {
                "oauth_data": {"token": self.token_metadata},
                "provider_organizations": [organization],
            }
        ) == {
            "external_id": self.spec.external_id,
            "name": f"{self.spec.app.name} (Example)",
            "metadata": self.metadata,
        }

    def test_build_integration_requires_organizations(self) -> None:
        provider = self.provider()
        provider.set_pipeline(self.pipeline)
        with pytest.raises(IntegrationConfigurationError):
            provider.build_integration({"oauth_data": {"token": self.token_metadata}})

    def instructions(self, installation: SeerContextIntegration) -> list[str]:
        return installation.get_dynamic_display_information()["configure_integration"][
            "instructions"
        ]

    def test_instructions_name_the_provider(self) -> None:
        installation = self.installation(self.create_grant())
        assert self.instructions(installation)[0] == (
            f"{installation.access_description} "
            f"Reconnect {self.spec.app.name} to update its authorization."
        )

    def test_requires_authorization(self) -> None:
        with pytest.raises(
            IntegrationConfigurationError, match=f"Missing {self.spec.app.name} authorization"
        ):
            self.provider().build_integration({})

    def test_config_does_not_expose_or_accept_credentials(self) -> None:
        integration = self.create_grant()
        installation = self.installation(integration)
        assert installation.get_config_data() == {}
        assert installation.get_organization_config() == []
        with pytest.raises(IntegrationConfigurationError, match=f"Reconnect {self.spec.app.name}"):
            installation.update_organization_config({"access_token": "other-token"})
        integration.refresh_from_db()
        assert integration.metadata == self.metadata
        assert OrganizationIntegration.objects.get(integration=integration).config == {}

    @responses.activate
    def test_uninstall_revokes_and_clears_last_organization_grant(self) -> None:
        integration = self.create_grant()
        self.mock_revoke(match=[self.spec.revoke_matcher(f"{self.spec.key}-refresh-token")])
        self.installation(integration).uninstall()
        self.assert_disabled_without_tokens(integration)
        assert len(responses.calls) == 1

    @responses.activate
    def test_uninstall_preserves_grant_used_by_another_sentry_organization(self) -> None:
        integration = self.create_grant()
        integration.add_organization(self.create_organization())
        self.installation(integration).uninstall()
        integration.refresh_from_db()
        assert integration.metadata == self.metadata
        assert integration.status == ObjectStatus.ACTIVE
        assert len(responses.calls) == 0

    @responses.activate
    def test_uninstall_ignores_other_installations_pending_deletion(self) -> None:
        integration = self.create_grant()
        other_link = integration.add_organization(self.create_organization())
        assert other_link is not None
        other_link.update(status=ObjectStatus.PENDING_DELETION)
        self.mock_revoke()
        self.installation(integration).uninstall()
        self.assert_disabled_without_tokens(integration)
        assert len(responses.calls) == 1

    @responses.activate
    def test_provider_failure_does_not_block_uninstall_or_preserve_tokens(self) -> None:
        integration = self.create_grant()
        self.mock_revoke(status=503)
        self.installation(integration).uninstall()
        self.assert_disabled_without_tokens(integration)
        assert len(responses.calls) == 1

    @responses.activate
    def test_network_failure_does_not_block_uninstall_or_preserve_tokens(self) -> None:
        integration = self.create_grant()
        self.mock_revoke(body=requests.ConnectionError())
        self.installation(integration).uninstall()
        self.assert_disabled_without_tokens(integration)
        assert len(responses.calls) == 1

    @responses.activate
    def test_uninstall_without_oauth_configuration_clears_tokens(self) -> None:
        integration = self.create_grant()
        with override_settings(**{self.spec.app.client_secret_setting: ""}):
            self.installation(integration).uninstall()
        self.assert_disabled_without_tokens(integration)
        assert len(responses.calls) == 0

    @responses.activate
    def test_uninstall_without_refresh_token_clears_access_token(self) -> None:
        integration = self.create_grant()
        integration.update(metadata={**self.spec.organization_metadata, "access_token": "token"})
        self.installation(integration).uninstall()
        self.assert_disabled_without_tokens(integration)
        assert len(responses.calls) == 0

    @responses.activate
    @patch("sentry.utils.locking.lock.Lock.blocking_acquire", side_effect=UnableToAcquireLock)
    def test_lock_timeout_still_clears_tokens(self, mock_acquire: MagicMock) -> None:
        integration = self.create_grant()
        self.installation(integration).uninstall()
        self.assert_disabled_without_tokens(integration)
        assert len(responses.calls) == 0

    @responses.activate
    @patch("sentry.utils.locking.lock.Lock.blocking_acquire", side_effect=UnableToAcquireLock)
    def test_lock_timeout_clears_tokens_stored_by_refresh_holding_the_lock(
        self, mock_acquire: MagicMock
    ) -> None:
        integration = self.create_grant()
        unshared_integration = SeerContextClient._unshared_integration

        def refresh_commits_after_read(
            client: SeerContextClient, organization_id: int
        ) -> Integration | None:
            read = unshared_integration(client, organization_id)
            Integration.objects.filter(id=integration.id).update(
                metadata={**self.metadata, "access_token": "refreshed-token"},
                date_updated=timezone.now() + timedelta(seconds=1),
            )
            return read

        with patch.object(
            SeerContextClient,
            "_unshared_integration",
            autospec=True,
            side_effect=refresh_commits_after_read,
        ):
            self.installation(integration).uninstall()
        self.assert_disabled_without_tokens(integration)
        assert len(responses.calls) == 0

    @responses.activate
    @patch("sentry.utils.locking.lock.Lock.blocking_acquire", side_effect=UnableToAcquireLock)
    def test_lock_timeout_preserves_grant_used_by_another_sentry_organization(
        self, mock_acquire: MagicMock
    ) -> None:
        integration = self.create_grant()
        integration.add_organization(self.create_organization())
        self.installation(integration).uninstall()
        integration.refresh_from_db()
        assert integration.status == ObjectStatus.ACTIVE
        assert integration.metadata == self.metadata
        assert len(responses.calls) == 0

    @responses.activate
    def test_failed_revocation_preserves_concurrent_reauthorization(self) -> None:
        integration = self.create_grant()
        replacement_metadata = {
            **self.metadata,
            "access_token": "replacement-token",
            "refresh_token": "replacement-refresh-token",
        }

        def reauthorize(request: Any) -> tuple[int, dict[str, str], str]:
            Integration.objects.filter(id=integration.id).update(
                metadata=replacement_metadata,
                date_updated=timezone.now() + timedelta(seconds=1),
            )
            return 503, {}, ""

        responses.add_callback(responses.POST, self.spec.app.revoke_url, callback=reauthorize)
        self.installation(integration).uninstall()
        integration.refresh_from_db()
        assert integration.status == ObjectStatus.ACTIVE
        assert integration.metadata == replacement_metadata
        assert len(responses.calls) == 1


class PipelineCases(SpecCases, APITestCase):
    """Run for each provider by a subclass that sets `spec`."""

    __test__ = False
    endpoint = "sentry-api-0-organization-pipeline"

    def setUp(self) -> None:
        super().setUp()
        self.login_as(self.user)

    def pipeline_url(self, organization_slug: str | None = None) -> str:
        return reverse(
            self.endpoint,
            args=[organization_slug or self.organization.slug, "integration_pipeline"],
        )

    def initialize_pipeline(self, organization_slug: str | None = None) -> tuple[str, str]:
        url = self.pipeline_url(organization_slug)
        with self.feature(f"organizations:integrations-{self.spec.key}"):
            response = self.client.post(
                url, data={"action": "initialize", "provider": self.spec.key}, format="json"
            )
        assert response.status_code == 200, response.content
        assert response.data["step"] == "oauth_login"
        return url, response.data["data"]["oauthUrl"]

    def authorize(self, url: str, oauth_url: str) -> Any:
        state = parse_qs(urlparse(oauth_url).query)["state"][0]
        return self.client.post(url, data={"code": "provider-code", "state": state}, format="json")

    def create_grant(self, **kwargs: Any) -> Integration:
        return self.create_integration(
            organization=self.organization,
            provider=self.spec.key,
            **{"external_id": self.spec.external_id, "metadata": self.metadata, **kwargs},
        )

    def assert_secrets_hidden(self, content: bytes) -> None:
        text = content.decode()
        for secret in (f"{self.spec.key}-token", f"{self.spec.key}-refresh-token", CLIENT_SECRET):
            assert secret not in text

    def test_starts_organization_authorization_with_pkce(self) -> None:
        _, oauth_url = self.initialize_pipeline()
        parsed = urlparse(oauth_url)
        assert f"{parsed.scheme}://{parsed.netloc}{parsed.path}" == self.spec.app.authorize_url
        params = parse_qs(parsed.query)
        assert params["client_id"] == [CLIENT_ID]
        assert params["response_type"] == ["code"]
        assert params["redirect_uri"] == [absolute_uri(self.spec.redirect_path)]
        assert params["code_challenge_method"] == ["S256"]
        assert len(params["code_challenge"][0]) == 43
        assert params["state"][0]
        assert CLIENT_SECRET not in oauth_url
        extra_params = self.spec.app.authorize_params()
        for name, value in extra_params.items():
            assert params[name] == [value]
        if "scope" not in extra_params:
            # Scopes are configured on the provider's OAuth app, not requested.
            assert "scope" not in params
        assert "resource" not in params

    def test_reading_pipeline_preserves_pkce_and_state(self) -> None:
        url, oauth_url = self.initialize_pipeline()
        response = self.client.get(url)
        assert response.status_code == 200
        assert response.data["data"]["oauthUrl"] == oauth_url

    def test_each_installation_has_independent_state_and_pkce(self) -> None:
        _, first = self.initialize_pipeline()
        _, second = self.initialize_pipeline(self.create_organization(owner=self.user).slug)
        first_params = parse_qs(urlparse(first).query)
        second_params = parse_qs(urlparse(second).query)
        assert first_params["state"] != second_params["state"]
        assert first_params["code_challenge"] != second_params["code_challenge"]

    @responses.activate
    def test_installs_shared_grant_without_personal_identity(self) -> None:
        url, oauth_url = self.initialize_pipeline()
        self.mock_provider()
        response = self.authorize(url, oauth_url)

        assert response.status_code == 200, response.content
        assert response.data["status"] == "complete"
        integration = Integration.objects.get(
            provider=self.spec.key, external_id=self.spec.external_id
        )
        assert integration.name == f"{self.spec.app.name} (Example)"
        assert integration.metadata == self.metadata
        org_integration = OrganizationIntegration.objects.get(
            organization_id=self.organization.id, integration_id=integration.id
        )
        assert org_integration.default_auth_id is None
        assert not Identity.objects.filter(idp__type=self.spec.key).exists()
        assert responses.calls[1].request.headers["Authorization"] == (
            f"Bearer {self.spec.key}-token"
        )
        params = parse_qs(urlparse(oauth_url).query)
        token_request = responses.calls[0].request
        assert isinstance(token_request.body, str)
        token_params = parse_qs(token_request.body)
        verifier = token_params["code_verifier"][0]
        assert (
            base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
            .rstrip(b"=")
            .decode()
            == params["code_challenge"][0]
        )
        assert token_params["redirect_uri"] == params["redirect_uri"]
        for name, value in self.spec.token_client_params.items():
            assert token_params[name] == [value]
        for name, value in self.spec.token_client_headers.items():
            assert token_request.headers[name] == value
        self.assert_secrets_hidden(response.content)
        assert verifier not in response.content.decode()

    @responses.activate
    def test_invalid_state_never_exchanges_tokens(self) -> None:
        url, _ = self.initialize_pipeline()
        response = self.client.post(
            url, data={"code": "code", "state": "wrong-state"}, format="json"
        )
        assert response.status_code == 400
        assert not Integration.objects.filter(provider=self.spec.key).exists()
        assert len(responses.calls) == 0

    @responses.activate
    def test_failed_authorization_can_be_retried(self) -> None:
        url, oauth_url = self.initialize_pipeline()
        responses.add(responses.POST, self.spec.app.token_url, status=400)
        response = self.authorize(url, oauth_url)
        assert response.status_code == 400
        assert response.data["data"]["detail"] == self.spec.app.authorization_error
        assert not Integration.objects.filter(provider=self.spec.key).exists()
        assert self.client.get(url).data["step"] == "oauth_login"
        responses.reset()
        self.mock_provider()
        assert self.authorize(url, oauth_url).data["status"] == "complete"

    @responses.activate
    def test_callback_uses_the_existing_trampoline(self) -> None:
        _, oauth_url = self.initialize_pipeline()
        response = self.client.get(
            self.spec.redirect_path,
            data={"code": "code", "state": parse_qs(urlparse(oauth_url).query)["state"][0]},
        )
        assert response.status_code == 200
        assert b"window.opener.postMessage" in response.content
        assert len(responses.calls) == 0

    @responses.activate
    def test_reauthorization_replaces_the_shared_organization_grant(self) -> None:
        integration = self.create_grant(status=ObjectStatus.DISABLED)
        url, oauth_url = self.initialize_pipeline()
        self.mock_provider(access_token="replacement-token")
        assert self.authorize(url, oauth_url).status_code == 200
        integration.refresh_from_db()
        assert integration.status == ObjectStatus.ACTIVE
        assert integration.metadata["access_token"] == "replacement-token"
        assert Integration.objects.filter(provider=self.spec.key).count() == 1

    @responses.activate
    def test_separately_authorized_sentry_organizations_share_token_rotation(self) -> None:
        url, oauth_url = self.initialize_pipeline()
        self.mock_provider()
        assert self.authorize(url, oauth_url).status_code == 200
        other_org = self.create_organization(owner=self.user)
        url, oauth_url = self.initialize_pipeline(other_org.slug)
        responses.reset()
        self.mock_provider(access_token="replacement-token")
        assert self.authorize(url, oauth_url).status_code == 200
        integration = Integration.objects.get(provider=self.spec.key)
        assert integration.metadata["access_token"] == "replacement-token"
        assert OrganizationIntegration.objects.filter(integration=integration).count() == 2

    @responses.activate
    def test_reconnect_cannot_silently_switch_provider_organizations(self) -> None:
        integration = self.create_grant(external_id="existing-org")
        url, oauth_url = self.initialize_pipeline()
        self.mock_provider()
        response = self.authorize(url, oauth_url)
        assert response.status_code == 400
        assert response.data["data"]["detail"] == self.spec.app.organization_change_error
        integration.refresh_from_db()
        assert integration.metadata == self.metadata
        assert Integration.objects.filter(provider=self.spec.key).count() == 1

    def assert_connecting_waits_for_removal(self, external_id: str) -> None:
        integration = self.create_grant(external_id=external_id)
        link = OrganizationIntegration.objects.get(integration=integration)
        link.update(status=ObjectStatus.PENDING_DELETION)
        url, oauth_url = self.initialize_pipeline()
        self.mock_provider(access_token="replacement-token")
        response = self.authorize(url, oauth_url)
        assert response.status_code == 400
        assert response.data["data"]["detail"] == (
            f"The previous {self.spec.app.name} connection is still being removed. "
            "Try connecting again in about 15 minutes."
        )
        # Refused before the code exchange, so the provider issued no tokens.
        assert not responses.calls
        integration.refresh_from_db()
        assert integration.metadata == self.metadata
        assert Integration.objects.filter(provider=self.spec.key).count() == 1

        # The scheduled deletion removes the link. Authorizing again from the same install
        # modal, without starting a new pipeline, then connects.
        link.delete()
        assert self.authorize(url, oauth_url).status_code == 200
        [link] = OrganizationIntegration.objects.filter(organization_id=self.organization.id)
        assert link.status == ObjectStatus.ACTIVE
        assert link.integration.external_id == self.spec.external_id
        assert link.integration.metadata["access_token"] == "replacement-token"

    @responses.activate
    def test_reconnecting_the_same_organizations_waits_for_the_previous_removal(self) -> None:
        # Otherwise the install would keep the link the deletion is about to remove.
        self.assert_connecting_waits_for_removal(self.spec.external_id)

    @responses.activate
    def test_connecting_other_organizations_waits_for_the_previous_removal(self) -> None:
        # Otherwise the organization would have two integrations, and Seer would get neither.
        self.assert_connecting_waits_for_removal("existing-org")

    def test_details_do_not_expose_credentials(self) -> None:
        integration = self.create_grant()
        response = self.client.get(
            reverse(
                "sentry-api-0-organization-integration-details",
                args=[self.organization.slug, integration.id],
            )
        )
        assert response.status_code == 200
        assert response.data["configData"] == {}
        assert response.data["configOrganization"] == []
        self.assert_secrets_hidden(response.content)

    def test_requires_feature_flag(self) -> None:
        response = self.client.post(
            self.pipeline_url(),
            data={"action": "initialize", "provider": self.spec.key},
            format="json",
        )
        assert response.status_code == 404

    @responses.activate
    def test_non_admin_cannot_install(self) -> None:
        member = self.create_user()
        self.create_member(organization=self.organization, user=member, role="member")
        self.login_as(member)
        with self.feature(f"organizations:integrations-{self.spec.key}"):
            response = self.client.post(
                self.pipeline_url(),
                data={"action": "initialize", "provider": self.spec.key},
                format="json",
            )
        assert response.status_code == 403
        assert len(responses.calls) == 0


@control_silo_test
@override_settings(**SUPABASE_SPEC.settings)
class SupabaseProviderTest(ProviderCases):
    __test__ = True
    spec = SUPABASE_SPEC

    def test_instructions_leave_out_the_single_organization(self) -> None:
        installation = self.installation(self.create_grant())
        assert len(self.instructions(installation)) == 1


@control_silo_test
@override_settings(**SUPABASE_SPEC.settings)
@freeze_time("2025-01-01T00:00:00Z")
class SupabasePipelineTest(PipelineCases):
    __test__ = True
    spec = SUPABASE_SPEC

    @responses.activate
    def test_grant_for_several_organizations_is_not_installed(self) -> None:
        url, oauth_url = self.initialize_pipeline()
        self.mock_provider()
        responses.replace(
            responses.GET,
            self.spec.app.organizations_url,
            json=self.spec.organizations_body(
                self.spec.organization(), self.spec.organization("other-org", "Other")
            ),
        )
        response = self.authorize(url, oauth_url)
        assert response.status_code == 400
        assert response.data["data"]["detail"] == self.spec.app.multiple_organizations_error
        assert not Integration.objects.filter(provider=self.spec.key).exists()


@control_silo_test
@override_settings(**LINEAR_SPEC.settings)
class LinearProviderTest(ProviderCases):
    __test__ = True
    spec = LINEAR_SPEC


@control_silo_test
@override_settings(**LINEAR_SPEC.settings)
@freeze_time("2025-01-01T00:00:00Z")
class LinearPipelineTest(PipelineCases):
    __test__ = True
    spec = LINEAR_SPEC


@control_silo_test
@override_settings(**PLANETSCALE_SPEC.settings)
class PlanetScaleProviderTest(ProviderCases):
    __test__ = True
    spec = PLANETSCALE_SPEC

    def installation_with_metadata(self, **metadata: Any) -> SeerContextIntegration:
        integration = self.create_grant()
        integration.update(metadata={**self.token_metadata, **metadata})
        return self.installation(integration)

    def test_instructions_list_the_granted_organizations(self) -> None:
        installation = self.installation_with_metadata(organization_names=["acme", "acme-staging"])
        assert self.instructions(installation)[1] == (
            "Authorized PlanetScale organizations: `acme`, `acme-staging`"
        )

    def test_instructions_list_one_granted_organization(self) -> None:
        installation = self.installation_with_metadata(organization_names=["acme"])
        assert self.instructions(installation)[1] == "Authorized PlanetScale organization: `acme`"

    def test_instructions_list_the_organization_of_an_older_install(self) -> None:
        installation = self.installation_with_metadata(organization_name="acme")
        assert self.instructions(installation)[1] == "Authorized PlanetScale organization: `acme`"

    def test_instructions_keep_organization_names_inside_code(self) -> None:
        installation = self.installation_with_metadata(organization_names=["ac`me"])
        assert self.instructions(installation)[1] == "Authorized PlanetScale organization: `acme`"

    def test_instructions_leave_out_an_empty_organization_list(self) -> None:
        installation = self.installation_with_metadata(organization_names=[])
        assert not any(line.startswith("Authorized") for line in self.instructions(installation))

    def test_instructions_explain_how_to_change_the_organizations(self) -> None:
        installation = self.installation_with_metadata(organization_names=["acme"])
        assert self.instructions(installation)[-1] == (
            "To change which PlanetScale organizations Seer can read, uninstall this "
            "integration, then install it again."
        )

    def test_organization_change_error_explains_how_to_change_the_organizations(self) -> None:
        assert self.spec.app.organization_change_error == (
            "To change which PlanetScale organizations Seer can read, uninstall the current "
            "PlanetScale integration, then install it again."
        )


@control_silo_test
@override_settings(**PLANETSCALE_SPEC.settings)
@freeze_time("2025-01-01T00:00:00Z")
class PlanetScalePipelineTest(PipelineCases):
    __test__ = True
    spec = PLANETSCALE_SPEC

    def mock_organizations(self, *organizations: dict[str, str]) -> None:
        responses.replace(
            responses.GET,
            self.spec.app.organizations_url,
            json=self.spec.organizations_body(*organizations),
        )

    @responses.activate
    def test_installs_only_the_organizations_the_grant_covers(self) -> None:
        url, oauth_url = self.initialize_pipeline()
        self.mock_provider()
        # The list holds every organization the user belongs to, selected or not.
        self.mock_organizations(
            self.spec.organization(),
            self.spec.organization("other-org", "Other"),
            self.spec.organization("unselected-org", "Unselected"),
        )
        self.spec.mock_grant_check("Other")
        self.spec.mock_grant_check("Unselected", status=403)
        assert self.authorize(url, oauth_url).data["status"] == "complete"
        integration = Integration.objects.get(provider=self.spec.key)
        assert integration.external_id.startswith("orgs-")
        assert integration.name == "PlanetScale (Example, Other)"
        assert integration.metadata["organization_names"] == ["Example", "Other"]

    @responses.activate
    def test_same_organizations_share_one_grant_in_any_order(self) -> None:
        url, oauth_url = self.initialize_pipeline()
        self.mock_provider()
        self.mock_organizations(
            self.spec.organization(), self.spec.organization("other-org", "Other")
        )
        self.spec.mock_grant_check("Other")
        assert self.authorize(url, oauth_url).status_code == 200
        other_org = self.create_organization(owner=self.user)
        url, oauth_url = self.initialize_pipeline(other_org.slug)
        self.mock_organizations(
            self.spec.organization("other-org", "Other"), self.spec.organization()
        )
        assert self.authorize(url, oauth_url).status_code == 200
        integration = Integration.objects.get(provider=self.spec.key)
        assert OrganizationIntegration.objects.filter(integration=integration).count() == 2

    @responses.activate
    def test_grant_covering_no_listed_organization_is_not_installed(self) -> None:
        url, oauth_url = self.initialize_pipeline()
        self.mock_provider()
        responses.replace(
            responses.GET,
            f"{self.spec.app.organizations_url}/Example/databases",
            status=404,
            json={},
        )
        response = self.authorize(url, oauth_url)
        assert response.status_code == 400
        assert response.data["data"]["detail"] == self.spec.app.no_granted_organizations_error
        assert "select at least one organization" in response.data["data"]["detail"]
        assert not Integration.objects.filter(provider=self.spec.key).exists()


@control_silo_test
@override_settings(**VERCEL_SEER_SPEC.settings)
class VercelSeerProviderTest(ProviderCases):
    __test__ = True
    spec = VERCEL_SEER_SPEC

    def test_instructions_leave_out_the_team_id(self) -> None:
        # Seer is limited by team id, which means nothing to the people reading this page.
        installation = self.installation(self.create_grant())
        assert len(self.instructions(installation)) == 1


@control_silo_test
@override_settings(**VERCEL_SEER_SPEC.settings)
@freeze_time("2025-01-01T00:00:00Z")
class VercelSeerPipelineTest(PipelineCases):
    __test__ = True
    spec = VERCEL_SEER_SPEC

    def mock_teams(self, *teams: dict[str, str]) -> None:
        responses.replace(
            responses.GET,
            self.spec.app.organizations_url,
            json=self.spec.organizations_body(*teams),
        )

    def mock_grant_checks(self, statuses: dict[str, int]) -> None:
        url = f"{self.spec.app.api_url}/v10/projects"
        responses.remove(responses.GET, url)
        for team_id, status in statuses.items():
            responses.add(
                responses.GET,
                url,
                status=status,
                json={},
                match=[matchers.query_param_matcher({"teamId": team_id, "limit": "1"})],
            )

    @responses.activate
    def test_installs_the_selected_team_of_a_user_in_several(self) -> None:
        url, oauth_url = self.initialize_pipeline()
        self.mock_provider()
        self.mock_teams(self.spec.organization("team_other", "Other"), self.spec.organization())
        self.mock_grant_checks({"team_other": 403, "team_example": 200})
        assert self.authorize(url, oauth_url).data["status"] == "complete"
        integration = Integration.objects.get(provider=self.spec.key)
        assert integration.external_id == "team_example"
        assert integration.name == "Vercel (Example)"
        assert integration.metadata["team_id"] == "team_example"

    @responses.activate
    def test_grant_for_several_teams_is_not_installed(self) -> None:
        url, oauth_url = self.initialize_pipeline()
        self.mock_provider()
        self.mock_teams(self.spec.organization("team_other", "Other"), self.spec.organization())
        self.mock_grant_checks({"team_other": 200, "team_example": 200})
        response = self.authorize(url, oauth_url)
        assert response.status_code == 400
        assert response.data["data"]["detail"] == self.spec.app.multiple_organizations_error
        assert not Integration.objects.filter(provider=self.spec.key).exists()

    @responses.activate
    def test_uninstall_leaves_the_vercel_integration_alone(self) -> None:
        vercel = self.create_integration(
            organization=self.organization,
            provider="vercel",
            external_id="team_example",
            metadata={"access_token": "vercel-integration-token"},
        )
        vercel_metadata = dict(vercel.metadata)
        grant = self.create_grant()
        responses.add(responses.POST, self.spec.app.revoke_url)

        grant.get_installation(organization_id=self.organization.id).uninstall()

        grant.refresh_from_db()
        assert grant.status == ObjectStatus.DISABLED
        vercel.refresh_from_db()
        assert vercel.status == ObjectStatus.ACTIVE
        assert vercel.metadata == vercel_metadata
        assert len(responses.calls) == 1
