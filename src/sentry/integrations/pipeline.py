from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from typing import Any, Never, TypedDict

import sentry_sdk
from django.db import IntegrityError, router, transaction
from django.http.request import HttpRequest
from django.http.response import HttpResponseBase, HttpResponseRedirect
from django.utils import timezone
from django.utils.translation import gettext as _
from sentry_sdk.traces import SegmentNameSource

from sentry import analytics, features
from sentry.analytics.events.integration_pipeline_step import IntegrationPipelineStep
from sentry.api.serializers import serialize
from sentry.auth.superuser import superuser_has_permission
from sentry.constants import ObjectStatus
from sentry.features.exceptions import FeatureNotRegistered
from sentry.integrations.base import (
    IntegrationData,
    IntegrationDomain,
    IntegrationProvider,
    is_provider_enabled,
)
from sentry.integrations.manager import default_manager
from sentry.integrations.models.integration import (
    Integration,
    OrganizationIntegrationDeletionInProgress,
)
from sentry.integrations.models.organization_integration import OrganizationIntegration
from sentry.integrations.utils.metrics import (
    IntegrationPipelineViewEvent,
    IntegrationPipelineViewType,
)
from sentry.models.organization import Organization
from sentry.organizations.absolute_url import generate_organization_url
from sentry.organizations.services.organization import organization_service
from sentry.organizations.services.organization.model import RpcOrganization
from sentry.pipeline.base import Pipeline
from sentry.pipeline.store import PipelineSessionStore
from sentry.pipeline.types import PipelineStepResult
from sentry.pipeline.views.base import ApiPipelineSteps, PipelineView
from sentry.shared_integrations.exceptions import IntegrationError, IntegrationProviderError
from sentry.users.models.identity import Identity, IdentityProvider, IdentityStatus
from sentry.users.models.user import User
from sentry.users.services.user.model import RpcUser
from sentry.utils import metrics
from sentry.web.helpers import render_to_response

__all__ = [
    "IntegrationPipeline",
    "IntegrationPipelineError",
    "get_enabled_features",
    "initialize_integration_pipeline",
    "install_integration",
]

logger = logging.getLogger(__name__)


class IntegrationPipelineError(Exception):
    """Raised when an integration pipeline cannot be initialized."""

    def __init__(self, message: str, not_found: bool = False) -> None:
        self.not_found = not_found
        super().__init__(message)


def get_enabled_features(
    provider: IntegrationProvider, organization: Organization | RpcOrganization
) -> dict[str, bool]:
    """
    Whether the organization has each of the provider's features, by feature flag. An integration
    can only be set up with at least one of them. Features without a flag count as enabled.
    """
    is_feature_enabled: dict[str, bool] = {}
    for feature in provider.features:
        feature_flag_name = "organizations:integrations-%s" % feature.value
        try:
            features.get(feature_flag_name, None)
            is_feature_enabled[feature_flag_name] = features.has(feature_flag_name, organization)
        except FeatureNotRegistered:
            is_feature_enabled[feature_flag_name] = True
    return is_feature_enabled


def initialize_integration_pipeline(
    request: HttpRequest,
    organization: Organization | RpcOrganization,
    provider_id: str,
) -> IntegrationPipeline:
    """
    Creates, validates, and initializes an IntegrationPipeline for the given
    organization and provider. Raises IntegrationPipelineError if any pre-checks
    fail (feature flags disabled or provider cannot be added).
    """
    scope = sentry_sdk.get_current_scope()
    scope.set_transaction_name(f"integration.{provider_id}", source=SegmentNameSource.VIEW)

    pipeline = IntegrationPipeline(
        request=request, organization=organization, provider_key=provider_id
    )

    assert isinstance(pipeline.provider, IntegrationProvider)

    if not is_provider_enabled(pipeline.provider, organization):
        raise IntegrationPipelineError(
            "This integration is not available for your organization.", not_found=True
        )

    is_feature_enabled = get_enabled_features(pipeline.provider, organization)
    if not any(is_feature_enabled.values()):
        raise IntegrationPipelineError(
            "At least one feature from this list has to be enabled in order to setup the integration:\n%s"
            % "\n".join(is_feature_enabled)
        )

    if not pipeline.provider.can_add and not pipeline.provider.can_add_externally:
        raise IntegrationPipelineError("Integration cannot be added.", not_found=True)

    pipeline.initialize()
    return pipeline


class _IntegrationDefaults(TypedDict):
    metadata: dict[str, Any]
    name: str
    status: int


def ensure_integration(
    key: str,
    data: IntegrationData,
    *,
    overwrite_existing_integration: bool = True,
    merge_metadata: bool = False,
) -> Integration:
    defaults: _IntegrationDefaults = {
        "metadata": data.get("metadata", {}),
        "name": data.get("name", data["external_id"]),
        "status": ObjectStatus.ACTIVE,
    }
    integration, created = Integration.objects.get_or_create(
        provider=key, external_id=data["external_id"], defaults=defaults
    )
    if created:
        return integration
    if not overwrite_existing_integration and _has_live_installations(integration):
        return integration

    # Model.update() does not bump date_updated (the pre_save signal only fires on
    # save()). Token-refresh code uses date_updated as a version stamp to detect
    # concurrent reauthorizations, so bump it explicitly to make this write visible.
    if not merge_metadata:
        integration.update(date_updated=timezone.now(), **defaults)
        return integration

    # Keep keys written outside this flow (e.g. by a background sync) instead
    # of replacing the whole blob. Lock the row so a concurrent metadata write
    # isn't lost between the read and the update.
    with transaction.atomic(router.db_for_write(Integration)):
        integration = Integration.objects.select_for_update().get(id=integration.id)
        integration.update(
            metadata={**integration.metadata, **defaults["metadata"]},
            name=defaults["name"],
            status=defaults["status"],
            date_updated=timezone.now(),
        )
    return integration


def _has_live_installations(integration: Integration) -> bool:
    # Uninstalling only removes the OrganizationIntegration, leaving the
    # Integration row behind. Once no organization is using it, the stored
    # global fields are stale and safe to replace on the next install.
    return (
        OrganizationIntegration.objects.filter(integration_id=integration.id)
        .exclude(status__in=[ObjectStatus.PENDING_DELETION, ObjectStatus.DELETION_IN_PROGRESS])
        .exists()
    )


def install_integration(
    *,
    provider: IntegrationProvider,
    data: IntegrationData,
    organization: RpcOrganization,
    user: User | RpcUser,
) -> tuple[Integration, OrganizationIntegration]:
    """
    Core model operations for installing an integration: create/update
    Integration, link identity, create OrganizationIntegration.

    Doesn't check that the user may install integrations, write the audit log or
    run the provider's post_install: those are up to the caller.

    Raises IntegrationError on failure.
    """
    if not provider.reject_pending_deletion_reinstall:
        return _install_integration_transaction(provider, data, organization, user)

    try:
        with transaction.atomic(using=router.db_for_write(Integration)):
            return _install_integration_transaction(provider, data, organization, user)
    except OrganizationIntegrationDeletionInProgress as error:
        raise IntegrationError(
            _(
                "This integration is already being removed. "
                "Removal is queued automatically; try installing it again in about 15 minutes."
            )
        ) from error


def _install_integration_transaction(
    provider: IntegrationProvider,
    data: IntegrationData,
    organization: RpcOrganization,
    user: User | RpcUser,
) -> tuple[Integration, OrganizationIntegration]:
    if "expect_exists" in data:
        # Created by the provider's install webhook, and it may have been uninstalled
        # since the link was opened.
        integration = Integration.objects.get_or_none(
            provider=provider.integration_key,
            external_id=data["external_id"],
            status=ObjectStatus.ACTIVE,
        )
        if integration is None:
            raise IntegrationError(
                "This installation no longer exists. Reinstall the app and try again."
            )
    else:
        integration = ensure_integration(
            provider.integration_key,
            data,
            overwrite_existing_integration=provider.overwrite_existing_integration,
        )

    # Does this integration provide a user identity for the user setting up
    # the integration?
    identity = data.get("user_identity")
    identity_model = None
    if identity:
        # Some identity providers may not be directly associated to the
        # external integration. Integrations may specify the external_id to
        # be used for the idp.
        idp_external_id = data.get("idp_external_id", data["external_id"])
        idp_config = data.get("idp_config", {})

        idp, created = IdentityProvider.objects.get_or_create(
            external_id=idp_external_id, type=identity["type"], defaults={"config": idp_config}
        )
        if not created:
            idp.update(config=idp_config)

        identity_data = {
            "status": IdentityStatus.VALID,
            "scopes": identity["scopes"],
            "data": identity["data"],
            "date_verified": timezone.now(),
        }

        try:
            identity_model = Identity.objects.link_identity(
                user=user,
                idp=idp,
                external_id=identity["external_id"],
                should_reattach=False,
                defaults=identity_data,
            )
        except IntegrityError:
            # If the external_id is already used for a different user then throw an error
            # otherwise we have the same user with a new external id
            # and we update the identity with the new external_id and identity data
            try:
                matched_identity = Identity.objects.get(
                    idp=idp, external_id=identity["external_id"]
                )
            except Identity.DoesNotExist:
                # The user is linked to a different external_id. It's ok to relink
                # here because they'll still be able to log in with the new external_id.
                identity_model = Identity.objects.update_external_id_and_defaults(
                    idp, identity["external_id"], user, identity_data
                )
            else:
                provider.get_logger().info(
                    "finish_pipeline.identity_linked_different_user",
                    extra={
                        "idp_id": idp.id,
                        "external_id": identity["external_id"],
                        "object_id": matched_identity.id,
                        "user_id": user.id,
                        "type": identity["type"],
                        "organization_id": organization.id,
                        "provider_key": provider.key,
                    },
                )
                # If we don't need a default identity, we don't have to throw an error
                if provider.needs_default_identity:
                    proper_name = idp.get_provider().name
                    raise IntegrationError(
                        _(
                            "The provided %(proper_name)s account is linked to a different Sentry user. "
                            "To continue linking the current Sentry user, please use a different %(proper_name)s account."
                        )
                        % ({"proper_name": proper_name})
                    )

    default_auth_id = None
    if provider.needs_default_identity:
        if not (identity and identity_model):
            raise NotImplementedError("Integration requires an identity")
        default_auth_id = identity_model.id

    org_integration = integration.add_organization(
        organization,
        user,
        default_auth_id=default_auth_id,
        reject_pending_deletion=provider.reject_pending_deletion_reinstall,
    )
    if org_integration is None:
        raise IntegrationError("Could not create the integration for this organization.")

    return integration, org_integration


class IntegrationPipeline(Pipeline[Never, PipelineSessionStore]):
    pipeline_name = "integration_pipeline"

    organization: RpcOrganization

    @property
    def provider(self) -> IntegrationProvider:
        ret = default_manager.get(self._provider_key)
        ret.set_pipeline(self)
        ret.update_config(self.config)
        return ret

    def get_pipeline_views(
        self,
    ) -> Sequence[
        PipelineView[IntegrationPipeline] | Callable[[], PipelineView[IntegrationPipeline]]
    ]:
        return []

    def get_pipeline_api_steps(self) -> ApiPipelineSteps[IntegrationPipeline] | None:
        return self.provider.get_pipeline_api_steps()

    def get_analytics_event(self) -> analytics.Event | None:
        pipeline_type = "reauth" if self.fetch_state("integration_id") else "install"
        return IntegrationPipelineStep(
            user_id=self.request.user.id,
            organization_id=self.organization.id,
            integration=self.provider.key,
            step_index=self.step_index,
            pipeline_type=pipeline_type,
        )

    def initialize(self) -> None:
        super().initialize()

        metrics.incr(
            "sentry.integrations.installation_attempt",
            tags={"integration_name": self.provider.key},
            sample_rate=1.0,
        )

    def finish_pipeline(self) -> HttpResponseBase:
        with IntegrationPipelineViewEvent(
            interaction_type=IntegrationPipelineViewType.FINISH_PIPELINE,
            domain=IntegrationDomain.GENERAL,
            provider_key=self.provider.key,
        ).capture() as lifecycle:
            org_context = organization_service.get_organization_by_id(
                id=self.organization.id, user_id=self.request.user.id
            )

            if not org_context or (
                (not org_context.member or "org:integrations" not in org_context.member.scopes)
                and not superuser_has_permission(self.request, ["org:integrations"])
            ):
                error_message = "You must be an organization owner, manager or admin to install this integration."
                logger.info(
                    "build-integration.permission_error",
                    extra={
                        "error_message": error_message,
                        "organization_id": self.organization.id if self.organization else None,
                        "user_id": self.request.user.id,
                        "provider_key": self.provider.key,
                    },
                )
                return self.error(error_message)

            try:
                data = self.provider.build_integration(self.state.data)
            except IntegrationError as e:
                lifecycle.add_extras(
                    {
                        "error_message": str(e),
                        "error_status": getattr(e, "code", None),
                        "organization_id": self.organization.id if self.organization else None,
                        "provider_key": self.provider.key,
                    }
                )
                lifecycle.record_failure(e)
                return self.error(str(e))
            except IntegrationProviderError as e:
                self.get_logger().info(
                    "build-integration.provider-error",
                    extra={
                        "error_message": str(e),
                        "error_status": getattr(e, "code", None),
                        "organization_id": self.organization.id if self.organization else None,
                        "provider_key": self.provider.key,
                    },
                )
                return self.render_warning(str(e))

            try:
                response = self._finish_pipeline(data)
            except IntegrationError as e:
                lifecycle.record_failure(e)
                return self._dialog_response({"error": str(e)}, False)

            extra = data.get("post_install_data", {})

            self.provider.create_audit_log_entry(
                self.integration, self.organization, self.request, "install", extra=extra
            )
            self.provider.post_install(self.integration, self.organization, extra=extra)
            self.clear_session()

        metrics.incr(
            "sentry.integrations.installation_finished",
            tags={"integration_name": self.provider.key},
            sample_rate=1.0,
        )

        return response

    def _install_integration(self, data: IntegrationData) -> OrganizationIntegration:
        assert self.request.user.is_authenticated
        self.integration, org_integration = install_integration(
            provider=self.provider,
            data=data,
            organization=self.organization,
            user=self.request.user,
        )
        return org_integration

    def _finish_pipeline(self, data: IntegrationData) -> HttpResponseBase:
        org_integration = self._install_integration(data)

        extra = data.get("post_install_data", {})
        redirect_url_format = extra.get("redirect_url_format", None)
        if redirect_url_format is not None:
            return self._get_redirect_response(redirect_url_format=redirect_url_format)
        return self._dialog_success(org_integration)

    def _dialog_success(self, org_integration: OrganizationIntegration) -> HttpResponseBase:
        return self._dialog_response(serialize(org_integration, self.request.user), True)

    def _dialog_response(self, data: object, success: bool) -> HttpResponseBase:
        document_origin = "document.origin"
        if features.has("system:multi-region"):
            document_origin = f'"{generate_organization_url(self.organization.slug)}"'
        context = {
            "payload": {"success": success, "data": data},
            "document_origin": document_origin,
        }
        self.get_logger().info(
            "dialog_response",
            extra={
                "document_origin": document_origin,
                "success": success,
                "organization_id": self.organization.id if self.organization else None,
                "provider_key": self.provider.key,
                "dialog": data,
            },
        )
        return render_to_response("sentry/integrations/dialog-complete.html", context, self.request)

    def api_finish_pipeline(self) -> PipelineStepResult:
        with IntegrationPipelineViewEvent(
            interaction_type=IntegrationPipelineViewType.FINISH_PIPELINE,
            domain=IntegrationDomain.GENERAL,
            provider_key=self.provider.key,
        ).capture() as lifecycle:
            org_context = organization_service.get_organization_by_id(
                id=self.organization.id, user_id=self.request.user.id
            )

            if not org_context or (
                (not org_context.member or "org:integrations" not in org_context.member.scopes)
                and not superuser_has_permission(self.request, ["org:integrations"])
            ):
                return PipelineStepResult.error(
                    "You must be an organization owner, manager or admin to install this integration."
                )

            try:
                data = self.provider.build_integration(self.state.data)
            except IntegrationError as e:
                lifecycle.record_failure(e)
                return PipelineStepResult.error(str(e))
            except IntegrationProviderError as e:
                return PipelineStepResult.error(str(e))

            try:
                org_integration = self._install_integration(data)
            except IntegrationError as e:
                lifecycle.record_failure(e)
                return PipelineStepResult.error(str(e))

            extra = data.get("post_install_data", {})

            self.provider.create_audit_log_entry(
                self.integration, self.organization, self.request, "install", extra=extra
            )
            self.provider.post_install(self.integration, self.organization, extra=extra)
            self.clear_session()

        metrics.incr(
            "sentry.integrations.installation_finished",
            tags={"integration_name": self.provider.key},
            sample_rate=1.0,
        )

        # A provider can update the organization config on a separate instance in post_install.
        org_integration.refresh_from_db()
        return PipelineStepResult.complete(
            data=serialize(org_integration, self.request.user),
        )

    def _get_redirect_response(self, redirect_url_format: str) -> HttpResponseRedirect:
        redirect_url = redirect_url_format.format(org_slug=self.organization.slug)
        return HttpResponseRedirect(redirect_url)
