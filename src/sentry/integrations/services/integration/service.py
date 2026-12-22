# Please do not use
#     from __future__ import annotations
# in modules such as this one where hybrid cloud data models or service classes are
# defined, because we want to reflect on type annotations and avoid forward references.

from abc import abstractmethod
from datetime import datetime
from typing import Any

from sentry.constants import ObjectStatus
from sentry.hybridcloud.rpc.pagination import RpcPaginationArgs, RpcPaginationResult
from sentry.hybridcloud.rpc.service import RpcService, rpc_method
from sentry.integrations.services.integration import RpcIntegration, RpcOrganizationIntegration
from sentry.integrations.services.integration.model import (
    RpcAccessToken,
    RpcIntegrationExternalProject,
    RpcIntegrationIdentityContext,
    RpcOrganizationContext,
    RpcOrganizationContextList,
    RpcScmRepoSyncState,
)
from sentry.silo.base import SiloMode


class IntegrationService(RpcService):
    key = "integration"
    local_mode = SiloMode.CONTROL

    @classmethod
    def get_local_implementation(cls) -> RpcService:
        from sentry.integrations.services.integration.impl import DatabaseBackedIntegrationService

        return DatabaseBackedIntegrationService()

    @rpc_method
    @abstractmethod
    def page_integration_ids(
        self,
        *,
        provider_keys: list[str],
        organization_id: int,
        args: RpcPaginationArgs,
    ) -> RpcPaginationResult:
        pass

    @rpc_method
    @abstractmethod
    def send_message(
        self,
        *,
        integration_id: int,
        organization_id: int,
        channel: str,
        message: str,
    ) -> bool:
        pass

    @rpc_method
    @abstractmethod
    def get_integrations(
        self,
        *,
        integration_ids: list[int] | None = None,
        organization_id: int | None = None,
        status: int | None = None,
        providers: list[str] | None = None,
        org_integration_status: int | None = None,
        limit: int | None = None,
        organization_integration_id: int | None = None,
    ) -> list[RpcIntegration]:
        """
        Returns all RpcIntegrations matching the provided kwargs.
        """

    @rpc_method
    @abstractmethod
    def get_integration(
        self,
        *,
        integration_id: int | None = None,
        provider: str | None = None,
        external_id: str | None = None,
        organization_id: int | None = None,
        organization_integration_id: int | None = None,
        status: int | None = None,
        using_replica: bool = False,
    ) -> RpcIntegration | None:
        """
        Returns an RpcIntegration using either the id or a combination of the provider and external_id
        """

    @rpc_method
    @abstractmethod
    def get_organization_integrations(
        self,
        *,
        org_integration_ids: list[int] | None = None,
        integration_id: int | None = None,
        organization_id: int | None = None,
        organization_ids: list[int] | None = None,
        status: int | None = None,
        providers: list[str] | None = None,
        has_grace_period: bool | None = None,
        grace_period_expired: bool | None = None,
        limit: int | None = None,
        name: str | None = None,
        using_replica: bool = False,
    ) -> list[RpcOrganizationIntegration]:
        """
        Returns all RpcOrganizationIntegrations from the matching kwargs.
        If providers is set, it will also be filtered by the integration providers set in the list.
        If has_grace_period is set, it will filter by whether the grace_period is null or not.
        """

    @rpc_method
    @abstractmethod
    def get_organization_ids_with_providers(
        self,
        *,
        providers: list[str],
        status: int | None = None,
    ) -> list[int]:
        """
        Returns distinct organization IDs that have an integration with one of the given providers.
        Lightweight alternative to get_organization_integrations when only org IDs are needed.
        """

    @rpc_method
    def get_organization_integration(
        self, *, integration_id: int, organization_id: int
    ) -> RpcOrganizationIntegration | None:
        """
        Returns an RpcOrganizationIntegration from the integration and organization ids.
        """
        ois = self.get_organization_integrations(
            integration_id=integration_id, organization_id=organization_id, limit=1
        )
        return ois[0] if len(ois) > 0 else None

    @rpc_method
    @abstractmethod
    def start_grace_period_for_provider(
        self,
        *,
        organization_id: int,
        provider: str,
        grace_period_end: datetime,
        status: int | None = ObjectStatus.ACTIVE,
        skip_oldest: bool = False,
    ) -> list[RpcOrganizationIntegration]:
        """
        Start grace period for all OrganizationIntegrations of a given provider for an organization

        Args:
            organization_id (int): The Organization whose OrganizationIntegrations will be grace perioded
            provider (str): The provider key - e.g. "github"
            grace_period_end (datetime): The grace period end date
            status (int, optional): The status of the OrganizationIntegrations. Defaults to ObjectStatus.ACTIVE. Put None to include all statuses.
            skip_oldest (bool, optional): Flag for if we want to skip grace period for the oldest OrganizationIntegration per Integration. Defaults to False.

        Returns:
            list[RpcOrganizationIntegration]: The updated OrganizationIntegrations
        """

    @rpc_method
    @abstractmethod
    def organization_context(
        self,
        *,
        organization_id: int,
        integration_id: int | None = None,
        provider: str | None = None,
        external_id: str | None = None,
    ) -> RpcOrganizationContext:
        """
        Returns a tuple of RpcIntegration and RpcOrganizationIntegration. The integration is selected
        by either integration_id, or a combination of provider and external_id.
        """

    @rpc_method
    @abstractmethod
    def organization_contexts(
        self,
        *,
        organization_id: int | None = None,
        integration_id: int | None = None,
        provider: str | None = None,
        external_id: str | None = None,
    ) -> RpcOrganizationContextList:
        """
        Returns a tuple of RpcIntegration and RpcOrganizationIntegrations. The integrations are selected
        by either integration_id, or a combination of provider and external_id.
        """

    @rpc_method
    @abstractmethod
    def update_integrations(
        self,
        *,
        integration_ids: list[int],
        name: str | None = None,
        metadata: dict[str, Any] | None = None,
        status: int | None = None,
    ) -> list[RpcIntegration]:
        """
        Returns a list of RpcIntegrations after updating the fields provided.
        To set a field as null, use the `set_{FIELD}_null` keyword argument.
        """

    @rpc_method
    @abstractmethod
    def add_organization(self, *, integration_id: int, org_ids: list[int]) -> RpcIntegration | None:
        """
        Adds organizations to an existing integration
        """

    @rpc_method
    @abstractmethod
    def update_integration(
        self,
        *,
        integration_id: int,
        name: str | None = None,
        metadata: dict[str, Any] | None = None,
        status: int | None = None,
    ) -> RpcIntegration | None:
        """
        Returns an RpcIntegration after updating the fields provided.
        To set a field as null, use the `set_{FIELD}_null` keyword argument.
        """

    @rpc_method
    @abstractmethod
    def update_organization_integrations(
        self,
        *,
        org_integration_ids: list[int],
        config: dict[str, Any] | None = None,
        status: int | None = None,
        grace_period_end: datetime | None = None,
        set_grace_period_end_null: bool | None = None,
    ) -> list[RpcOrganizationIntegration]:
        """
        Returns a list of RpcOrganizationIntegrations after updating the fields provided.
        To set a field as null, use the `set_{FIELD}_null` keyword argument.
        """

    @rpc_method
    @abstractmethod
    def update_organization_integration(
        self,
        *,
        org_integration_id: int,
        config: dict[str, Any] | None = None,
        expected_config: dict[str, Any] | None = None,
        status: int | None = None,
        grace_period_end: datetime | None = None,
        set_grace_period_end_null: bool | None = None,
    ) -> RpcOrganizationIntegration | None:
        """
        Returns an RpcOrganizationIntegration after updating the fields provided.
        If expected_config is supplied, skip the update and return None if it no longer matches.
        To set a field as null, use the `set_{FIELD}_null` keyword argument.
        """

    @rpc_method
    @abstractmethod
    def send_incident_alert_notification(
        self,
        *,
        sentry_app_id: int,
        action_id: int,
        incident_id: int,
        new_status: int,
        incident_attachment_json: str,
        organization_id: int,
        metric_value: float,
        notification_uuid: str | None = None,
    ) -> bool:
        pass

    @rpc_method
    @abstractmethod
    def send_msteams_incident_alert_notification(
        self, *, integration_id: int, channel: str, attachment: dict[str, Any]
    ) -> bool:
        raise NotImplementedError

    @rpc_method
    @abstractmethod
    def delete_integration(self, *, integration_id: int) -> None:
        pass

    @rpc_method
    @abstractmethod
    def get_integration_external_project(
        self, *, organization_id: int, integration_id: int, external_id: str
    ) -> RpcIntegrationExternalProject | None:
        pass

    @rpc_method
    @abstractmethod
    def get_integration_external_projects(
        self, *, organization_id: int, integration_id: int, external_id: str | None = None
    ) -> list[RpcIntegrationExternalProject]:
        pass

    @rpc_method
    @abstractmethod
    def get_integration_identity_context(
        self,
        *,
        integration_provider: str | None = None,
        integration_external_id: str | None = None,
        identity_external_id: str | None = None,
        identity_provider_external_id: str | None = None,
    ) -> RpcIntegrationIdentityContext:
        pass

    @rpc_method
    @abstractmethod
    def refresh_github_access_token(
        self, *, integration_id: int, organization_id: int
    ) -> RpcIntegration | None:
        pass

    @rpc_method
    @abstractmethod
    def get_custom_mcp_headers(
        self,
        *,
        integration_id: int,
        organization_id: int,
        revision: str,
        url: str,
        force_refresh: bool,
    ) -> dict[str, str] | None:
        """Return Seer-encrypted headers for this exact active connection only."""
        pass

    @rpc_method
    @abstractmethod
    def get_access_token(
        self, *, integration_id: int, organization_id: int, force_refresh: bool = False
    ) -> RpcAccessToken | None:
        """Return an access token for the integration's provider, minted or refreshed in control.

        For callers outside control that hand the token on: they can't mint or refresh one, and
        can't retry after a 401, so the token has at least five minutes left. A GitLab instance
        can configure tokens that last under ten minutes; those have at least half their
        lifetime left instead. For a new token once ``expires_at`` passes, call this again.
        Supports GitHub, GitHub Enterprise, Cursor Origin, GitLab, Linear, Supabase and
        PlanetScale. ``force_refresh`` obtains a replacement for a rejected Linear, Supabase or
        PlanetScale token; other providers do not support forced renewal through this method and
        return None when requested.

        None when the organization has no active install of an active integration with that id
        from one of those providers, or when there's no token to give (the provider refused or
        failed, or a GitLab install has no identity to take one from).
        """

    @rpc_method
    @abstractmethod
    def refresh_github_permissions(
        self, *, integration_id: int, organization_id: int
    ) -> RpcIntegration | None:
        """Re-read what a GitHub App installation grants, from any silo.

        Reads ``GET /app/installations/{id}`` with the app's JWT, without minting
        or rotating the installation token, and returns the integration with
        the new ``metadata["permissions"]`` and ``metadata["last_refresh_at"]``.

        Org-scoped like ``refresh_github_access_token``: the caller has to name
        an organization the install is actually linked to. The read itself is
        authed with the app's own JWT and would work without one, but reaching
        an installation through an integration id alone is not a door we want
        open.

        None when the integration is missing, not GitHub, not active, or not
        installed on that organization.
        """

    @rpc_method
    @abstractmethod
    def get_scm_repo_sync_state(
        self,
        *,
        organization_id: int,
        providers: list[str],
        sync_integration_ids: list[int] | None = None,
    ) -> RpcScmRepoSyncState:
        """Whether supported SCM is connected, and sync state for the selected active integrations.

        With no IDs supplied, check syncs for all active integrations from these providers.
        """

    @rpc_method
    @abstractmethod
    def get_gcp_service_account_email(
        self,
        *,
        organization_id: int,
    ) -> str | None:
        pass

    @rpc_method
    @abstractmethod
    def get_jira_integration_by_client_key(
        self,
        *,
        client_key: str,
    ) -> RpcIntegration | None:
        """
        Returns the Jira integration for a Connect clientKey, including one already
        rekeyed to its cloud ID. Temporary, for Connect requests while Jira integrations
        move to cloud ID keys.
        """


integration_service = IntegrationService.create_delegation()
