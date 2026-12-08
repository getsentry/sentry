import sentry_sdk
from django.db import router, transaction
from jwt import (
    DecodeError,
    ExpiredSignatureError,
    InvalidAlgorithmError,
    InvalidKeyError,
    InvalidSignatureError,
    MissingRequiredClaimError,
)
from rest_framework import status
from rest_framework.request import Request
from rest_framework.response import Response

from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import control_silo_endpoint
from sentry.integrations.base import IntegrationDomain
from sentry.integrations.jira.integration import JiraIntegrationProvider
from sentry.integrations.jira.tasks import sync_metadata
from sentry.integrations.jira.webhooks.base import JiraWebhookBase
from sentry.integrations.models.integration import Integration
from sentry.integrations.models.jira_connect_client_key import (
    JiraConnectClientKey,
    jira_integration_for_client_key,
)
from sentry.integrations.pipeline import ensure_integration
from sentry.integrations.project_management.metrics import ProjectManagementFailuresReason
from sentry.integrations.utils.atlassian_connect import authenticate_asymmetric_jwt, verify_claims
from sentry.integrations.utils.metrics import (
    IntegrationPipelineViewEvent,
    IntegrationPipelineViewType,
)
from sentry.utils import jwt


@control_silo_endpoint
class JiraSentryInstalledWebhook(JiraWebhookBase):
    owner = ApiOwner.PROJECT_MANAGEMENT_INTEGRATIONS
    publish_status = {
        "POST": ApiPublishStatus.PRIVATE,
    }
    """
    Webhook hit by Jira whenever someone installs the Sentry integration in their Jira instance.
    """

    def post(self, request: Request, *args: object, **kwargs: object) -> Response:
        with IntegrationPipelineViewEvent(
            interaction_type=IntegrationPipelineViewType.VERIFY_INSTALLATION,
            domain=IntegrationDomain.PROJECT_MANAGEMENT,
            provider_key=self.provider,
        ).capture() as lifecycle:
            token = self.get_token(request)
            state = request.data
            if not state:
                lifecycle.record_failure(ProjectManagementFailuresReason.INSTALLATION_STATE_MISSING)
                return self.respond(status=status.HTTP_400_BAD_REQUEST)

            try:
                key_id = jwt.peek_header(token).get("kid")
            except DecodeError:
                lifecycle.record_halt(halt_reason="Failed to fetch key id")
                return self.respond(
                    {"detail": "Failed to fetch key id"}, status=status.HTTP_400_BAD_REQUEST
                )

            lifecycle.add_extras(
                {
                    "key_id": key_id,
                    "base_url": state.get("baseUrl", ""),
                    "description": state.get("description", ""),
                    "clientKey": state.get("clientKey", ""),
                }
            )

            if not key_id:
                lifecycle.record_halt(halt_reason="Missing key_id (kid)")
                return self.respond(
                    {"detail": "Missing key id"}, status=status.HTTP_400_BAD_REQUEST
                )
            try:
                decoded_claims = authenticate_asymmetric_jwt(token, key_id)
                verify_claims(decoded_claims, request.path, request.GET, method="POST")
            except InvalidKeyError:
                lifecycle.record_halt(halt_reason="JWT contained invalid key_id (kid)")
                return self.respond(
                    {"detail": "Invalid key id"}, status=status.HTTP_400_BAD_REQUEST
                )
            except ExpiredSignatureError as e:
                lifecycle.record_failure(e)
                return self.respond(
                    {"detail": "Expired signature"}, status=status.HTTP_400_BAD_REQUEST
                )
            except InvalidSignatureError:
                lifecycle.record_halt(halt_reason="JWT contained invalid signature")
                return self.respond(
                    {"detail": "Invalid signature"}, status=status.HTTP_400_BAD_REQUEST
                )
            except InvalidAlgorithmError:
                lifecycle.record_halt(halt_reason="JWT signed with unexpected algorithm")
                return self.respond(
                    {"detail": "Invalid algorithm"}, status=status.HTTP_400_BAD_REQUEST
                )
            except MissingRequiredClaimError:
                lifecycle.record_halt(halt_reason="JWT is missing required claim")
                return self.respond(
                    {"detail": "Missing required claim"}, status=status.HTTP_400_BAD_REQUEST
                )
            except DecodeError:
                lifecycle.record_halt(halt_reason="Could not decode JWT token")
                return self.respond(
                    {"detail": "Could not decode JWT token"}, status=status.HTTP_400_BAD_REQUEST
                )

            # Bind iss to whichever value build_integration will persist as
            # Integration.external_id, mirroring its branch order exactly. The
            # request body is attacker-controlled and not covered by the JWT, so
            # the issuer must be validated against the same external_id we store;
            # otherwise a valid token for one tenant could install an integration
            # keyed to another tenant.
            if "external_id" in state and "metadata" in state:
                expected_external_id = state.get("external_id")
            else:
                expected_external_id = state.get("clientKey")
            if decoded_claims.get("iss") != expected_external_id:
                lifecycle.record_halt(halt_reason="JWT iss does not match clientKey")
                return self.respond(
                    {"detail": "Token issuer does not match clientKey"},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            data = JiraIntegrationProvider().build_integration(state)
            # The body isn't covered by the JWT, so only trust a clientKey that matches the
            # signed `iss`. Otherwise a token for one site could bind another site's
            # clientKey to its integration.
            client_key = state.get("clientKey")
            if client_key != decoded_claims.get("iss"):
                client_key = None
            with transaction.atomic(router.db_for_write(Integration)):
                if client_key and data["external_id"] == client_key:
                    # A site already rekeyed to its cloud ID still installs with its clientKey
                    # (the verified `iss` above), so update that integration instead of
                    # creating a second one keyed by clientKey.
                    existing = jira_integration_for_client_key(client_key)
                    if existing is not None:
                        # Guards against the rekey job committing between this lookup and
                        # ensure_integration: we'd still hold the clientKey, get_or_create would
                        # make a second, empty integration, and the mapping would move to it.
                        # The rekey job locks the same row, so re-reading under the lock gets
                        # the current key.
                        locked = Integration.objects.select_for_update().get(id=existing.id)
                        data["external_id"] = locked.external_id
                integration = ensure_integration(self.provider, data, merge_metadata=True)
                if client_key:
                    JiraConnectClientKey.objects.update_or_create(
                        client_key=client_key, defaults={"integration": integration}
                    )

            # Note: Unlike in all other Jira webhooks, we don't call `bind_org_context_from_integration`
            # here, because at this point the integration hasn't yet been bound to an organization. The
            # best we can do at this point is to record the integration's id.
            sentry_sdk.set_tag("integration_id", integration.id)
            sentry_sdk.set_attribute("integration_id", integration.id)

            # Sync integration metadata from Jira. This must be executed *after*
            # the integration has been installed on Jira as the access tokens will
            # not work until then.
            transaction.on_commit(
                lambda: sync_metadata.delay(integration_id=integration.id),
                using=router.db_for_write(integration.__class__),
            )

            return self.respond()
