"""Shared Sentry-side wiring for Seer Context integrations.

A provider subclasses these classes and sets `app`, its `SeerContextOAuthApp` from
`oauth.py`. That app describes the provider's OAuth endpoints and responses; this module
has no provider-specific logic.

- `SeerContextOAuthApiStep` is the only pipeline step. It sends the user to the provider
  with PKCE, then exchanges the code and identifies the authorized provider organizations
  in the same request, before any integration is created. While the Sentry organization's
  previous connection is still being removed, it refuses before exchanging the code, so
  the provider issues no tokens. A grant covers one organization unless the app sets
  `allows_multiple_organizations`.
- `SeerContextIntegrationProvider.build_integration` creates or reuses one integration per
  set of provider organizations. Sentry organizations that authorize the same set share
  the grant. Switching a Sentry organization to a different set requires removing the
  current connection first. Neither set can be connected until that removal finishes.
- `SeerContextIntegration` has no user-editable config. When no other Sentry organization
  still uses the grant, uninstall clears the local tokens and revokes the grant at the
  provider. It clears the tokens even when revocation fails or a token refresh holds the
  lock, in which case the provider isn't called.
- `SeerContextOrgMonitoringProvider` gives Seer an encrypted bearer token for the
  provider's API, and the organization names the grant covers when the app limits them.
  It does this only while the integration is active and the
  `organizations:integrations-<app.key>` flag is enabled.

`key`, `provider_key`, the redirect path and the pipeline state keys all derive from
`app.key`.
"""

from __future__ import annotations

import base64
import hashlib
import logging
import secrets
from collections.abc import Mapping, MutableMapping
from typing import Any, ClassVar
from urllib.parse import urlencode

from django.http import HttpRequest
from django.utils.crypto import constant_time_compare
from django.utils.functional import Promise
from django.utils.translation import gettext_lazy as _
from django.utils.translation import ngettext

from sentry import features
from sentry.constants import ObjectStatus
from sentry.identity.oauth2 import ERR_INVALID_STATE, OAuth2ApiSerializer
from sentry.integrations.base import (
    IntegrationData,
    IntegrationFeatures,
    IntegrationInstallation,
    IntegrationProvider,
)
from sentry.integrations.models.organization_integration import OrganizationIntegration
from sentry.integrations.pipeline import IntegrationPipeline
from sentry.integrations.seer_context.oauth import (
    SeerContextClient,
    SeerContextOAuthApp,
    SeerContextOrganization,
)
from sentry.integrations.services.integration import integration_service
from sentry.models.organization import Organization
from sentry.pipeline.types import PipelineStepResult
from sentry.pipeline.views.base import ApiPipelineSteps
from sentry.seer.agent.monitoring_providers import OAuthGrantOrgMonitoringProvider
from sentry.seer.sentry_data_models import HeaderAuthConnectionData
from sentry.seer.utils import encrypt_access_token_for_seer
from sentry.shared_integrations.exceptions import IntegrationConfigurationError
from sentry.utils.http import absolute_uri

logger = logging.getLogger(__name__)


def redirect_path(app: SeerContextOAuthApp) -> str:
    return f"/extensions/{app.key}/setup/"


def external_id(organizations: list[SeerContextOrganization]) -> str:
    """One provider organization keeps its own id, so existing integrations keep matching.

    Several are hashed: the ids are opaque and their list can exceed the column's length.
    """
    ids = sorted(organization["external_id"] for organization in organizations)
    if len(ids) == 1:
        return ids[0]
    return f"orgs-{hashlib.sha256(','.join(ids).encode()).hexdigest()[:32]}"


def display_name(app: SeerContextOAuthApp, organizations: list[SeerContextOrganization]) -> str:
    names = ", ".join(sorted(organization["name"] for organization in organizations))
    if len(organizations) > 1 and len(names) > 100:
        names = f"{len(organizations)} organizations"
    return f"{app.name} ({names})"


class SeerContextOAuthApiStep:
    """Authorize an organization-wide grant with PKCE, without a personal identity."""

    step_name = "oauth_login"

    def __init__(self, app: SeerContextOAuthApp) -> None:
        self.app = app
        self.verifier_key = f"{app.key}_code_verifier"
        self.state_key = f"{app.key}_oauth_state"

    def get_step_data(self, pipeline: IntegrationPipeline, request: HttpRequest) -> dict[str, str]:
        verifier = pipeline.fetch_state(self.verifier_key)
        state = pipeline.fetch_state(self.state_key)
        if not verifier or not state:
            verifier = secrets.token_urlsafe(64)
            state = secrets.token_urlsafe(32)
            pipeline.bind_state(self.verifier_key, verifier)
            pipeline.bind_state(self.state_key, state)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(
            b"="
        )
        params = urlencode(
            {
                # First, so that a provider's parameters can't replace the state or PKCE.
                **self.app.authorize_params(),
                "client_id": self.app.client_id,
                "response_type": "code",
                "state": state,
                "redirect_uri": absolute_uri(redirect_path(self.app)),
                "code_challenge": challenge.decode(),
                "code_challenge_method": "S256",
            }
        )
        return {"oauthUrl": f"{self.app.authorize_url}?{params}"}

    def get_serializer_cls(self) -> type[OAuth2ApiSerializer]:
        return OAuth2ApiSerializer

    def handle_post(
        self,
        validated_data: dict[str, str],
        pipeline: IntegrationPipeline,
        request: HttpRequest,
    ) -> PipelineStepResult:
        state = pipeline.fetch_state(self.state_key)
        if not state or not constant_time_compare(validated_data["state"], state):
            return PipelineStepResult.error(ERR_INVALID_STATE)
        verifier = pipeline.fetch_state(self.verifier_key)
        if not verifier:
            return PipelineStepResult.error(self.app.authorization_error)
        # Uninstalling leaves the link until the deletion cron, every 15 minutes, removes it.
        # Connecting the same provider organizations before then would keep that link and
        # lose it to the deletion, and connecting others would leave two integrations that
        # the monitoring provider can't choose between. This runs before the code exchange,
        # so the provider issues no tokens that would be thrown away.
        if OrganizationIntegration.objects.filter(
            organization_id=pipeline.organization.id,
            integration__provider=self.app.key,
            status__in=(ObjectStatus.PENDING_DELETION, ObjectStatus.DELETION_IN_PROGRESS),
        ).exists():
            return PipelineStepResult.error(
                f"The previous {self.app.name} connection is still being removed. "
                "Try connecting again in about 15 minutes."
            )
        try:
            token = self.app.exchange_authorization_code(
                validated_data["code"], absolute_uri(redirect_path(self.app)), verifier
            )
            organizations = self.app.fetch_organizations(token.access_token.get_secret_value())
        except IntegrationConfigurationError as error:
            return PipelineStepResult.error(str(error))
        pipeline.bind_state("oauth_data", {"token": token.as_metadata()})
        # Kept apart from the tokens, under a key whose name doesn't mark the ids as
        # secrets, since `external_id` hashes them.
        pipeline.bind_state("provider_organizations", organizations)
        return PipelineStepResult.advance()


class SeerContextIntegration(IntegrationInstallation):
    """An installation that holds one provider grant, shared by every Sentry org that
    authorized the same provider organization. Subclasses set `app` and `access_description`."""

    app: ClassVar[SeerContextOAuthApp]
    # What Seer can read, shown on the integration's configuration page.
    access_description: ClassVar[str | Promise]

    def get_client(self) -> SeerContextClient:
        return SeerContextClient(self.app, self.model)

    def get_config_data(self) -> Mapping[str, Any]:
        return {}

    def update_organization_config(self, data: MutableMapping[str, Any]) -> None:
        if data:
            raise IntegrationConfigurationError(
                f"Reconnect {self.app.name} to change this integration's authorization."
            )

    def get_dynamic_display_information(self) -> Mapping[str, Any]:
        instructions = [
            _("{access_description} Reconnect {name} to update its authorization.").format(
                access_description=self.access_description, name=self.app.name
            )
        ]
        # A single organization is already in the integration's name.
        names = (
            self.app.granted_organization_names(self.model.metadata)
            if self.app.allows_multiple_organizations
            else None
        )
        if names:
            instructions.append(
                ngettext(
                    "Authorized {name} organization: {organizations}",
                    "Authorized {name} organizations: {organizations}",
                    len(names),
                ).format(
                    name=self.app.name,
                    # The page renders instructions as Markdown, so show each name as code.
                    organizations=", ".join(
                        f"`{organization.replace('`', '')}`" for organization in names
                    ),
                )
            )
        if self.app.allows_multiple_organizations:
            # Reconnecting keeps the same organizations; see `build_integration`.
            instructions.append(
                _(
                    "To change which {name} organizations Seer can read, uninstall this "
                    "integration, then install it again."
                ).format(name=self.app.name)
            )
        return {"configure_integration": {"instructions": instructions}}

    def uninstall(self) -> None:
        try:
            self.get_client().revoke_access(self.organization_id)
        except Exception as error:
            # Provider downtime must not prevent disconnecting or expose token responses.
            logger.warning(
                "seer_context.uninstall.revoke_failed",
                extra={
                    "provider": self.app.key,
                    "integration_id": self.model.id,
                    "error_type": type(error).__name__,
                },
            )


class SeerContextIntegrationProvider(IntegrationProvider):
    """Subclasses set `app`, `integration_cls` and `metadata`. `key` comes from `app`."""

    app: ClassVar[SeerContextOAuthApp]

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        # The redirect path, state keys and feature flag all derive from `app.key`.
        cls.key = cls.app.key

    features = frozenset([IntegrationFeatures.SEER_CONTEXT])
    requires_feature_flag = True
    allow_multiple = False

    @property
    def name(self) -> str:
        return f"{self.app.name} for Seer"

    def get_pipeline_api_steps(self) -> ApiPipelineSteps[IntegrationPipeline]:
        return [SeerContextOAuthApiStep(self.app)]

    def build_integration(self, state: Mapping[str, Any]) -> IntegrationData:
        data = state.get("oauth_data")
        organizations: list[SeerContextOrganization] | None = state.get("provider_organizations")
        if not data or not organizations:
            raise IntegrationConfigurationError(f"Missing {self.app.name} authorization data.")
        assert self.pipeline.organization is not None
        integration_external_id = external_id(organizations)
        # The external id covers the whole set of provider organizations, so a grant for any
        # other set is a different integration. `SeerContextOAuthApiStep` has already refused
        # a connection whose previous one is still being removed.
        if (
            OrganizationIntegration.objects.filter(
                organization_id=self.pipeline.organization.id, integration__provider=self.key
            )
            .exclude(integration__external_id=integration_external_id)
            .exists()
        ):
            raise IntegrationConfigurationError(self.app.organization_change_error)
        return {
            "external_id": integration_external_id,
            "name": display_name(self.app, organizations),
            "metadata": {**self.app.organization_metadata(organizations), **data["token"]},
        }


class SeerContextOrgMonitoringProvider(OAuthGrantOrgMonitoringProvider):
    """Gives Seer the grant's access token, gated on `organizations:integrations-<app.key>`.

    Subclasses set `app` and register the class in `org_monitoring_provider_registry` under
    `app.key`. `provider_key` comes from `app`.
    """

    app: ClassVar[SeerContextOAuthApp]

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        cls.provider_key = cls.app.key

    def build_connection(self, organization: Organization) -> list[HeaderAuthConnectionData] | None:
        if not features.has(f"organizations:integrations-{self.app.key}", organization):
            return None
        ctx = integration_service.organization_context(
            organization_id=organization.id, provider=self.provider_key
        )
        integration = ctx.integration
        org_integration = ctx.organization_integration
        if (
            integration is None
            or org_integration is None
            or integration.status != ObjectStatus.ACTIVE
            or org_integration.status != ObjectStatus.ACTIVE
        ):
            return None
        token = integration_service.get_access_token(
            integration_id=integration.id, organization_id=organization.id
        )
        if token is None:
            return None
        encrypted_header = encrypt_access_token_for_seer(f"Bearer {token.token}")
        if not encrypted_header:
            return None
        return [
            self.header_auth_connection(
                url=self.app.api_url,
                encrypted_auth_headers={"Authorization": encrypted_header},
                integration_id=integration.id,
                auth_method="oauth",
                provider_organizations=self.app.granted_organization_names(integration.metadata),
            )
        ]
