from __future__ import annotations

import hashlib
import hmac
import logging
import re
import time
from collections.abc import Mapping
from typing import Any, cast

import meteorjson as orjson
import sentry_sdk
from django.conf import settings
from django.http import HttpRequest, HttpResponse
from django.utils.crypto import constant_time_compare
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_exempt
from sentry_sdk import traces

from sentry import options
from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.constants import ObjectStatus
from sentry.integrations.base import IntegrationDomain
from sentry.integrations.github.client import GitHubBaseClient
from sentry.integrations.github.webhook import (
    CheckRunEventWebhook,
    CheckSuiteWebhook,
    GitHubWebhook,
    InstallationEventWebhook,
    InstallationRepositoriesEventWebhook,
    IssueCommentEventWebhook,
    IssuesEventWebhook,
    PullRequestEventWebhook,
    PullRequestReviewCommentEventWebhook,
    PullRequestReviewEventWebhook,
    PullRequestReviewThreadEventWebhook,
    PushEventWebhook,
    get_github_external_id,
    get_scm_stream_extra,
)
from sentry.integrations.github.webhook_types import GithubWebhookType
from sentry.integrations.github_enterprise.client import GitHubEnterpriseApiClient
from sentry.integrations.utils.metrics import IntegrationWebhookEvent
from sentry.integrations.utils.scope import clear_organization_info
from sentry.issues.action_log import ActionSource, action_context_scope
from sentry.issues.action_log.request import resolve_action_actor
from sentry.scm.private.stream_producer import produce_event_to_scm_stream
from sentry.utils import metrics

logger = logging.getLogger("sentry.webhooks")
from sentry.api.base import Endpoint, all_silo_endpoint
from sentry.integrations.services.integration import integration_service
from sentry.integrations.services.integration.model import RpcIntegration
from sentry.integrations.types import IntegrationProviderSlug
from sentry.silo.base import SiloMode

SHA1_PATTERN = r"^sha1=[0-9a-fA-F]{40}$"
SHA256_PATTERN = r"^sha256=[0-9a-fA-F]{64}$"

INVALID_SIGNATURE_ERROR = "Provided signature does not match the computed body signature"
MALFORMED_SIGNATURE_ERROR = "Signature value does not match the expected format"
UNSUPPORTED_SIGNATURE_ALGORITHM_ERROR = "Signature algorithm is unsupported"
MISSING_WEBHOOK_PAYLOAD_ERROR = "Webhook payload not found"
MISSING_GITHUB_ENTERPRISE_HOST_ERROR = "Missing X-GitHub-Enterprise-Host header (GitHub Enterprise Server) or X-Github-Tenant header (GitHub Enterprise Cloud)"
MISSING_GITHUB_EVENT_HEADER_ERROR = "Missing X-GitHub-Event header"
MISSING_SIGNATURE_HEADERS_ERROR = "Missing headers X-Hub-Signature-256 or X-Hub-Signature"


class MissingRequiredHeaderError(Exception):
    pass


class MissingWebhookPayloadError(Exception):
    """Webhook payload not found"""


class InvalidSignatureError(Exception):
    """Provided signature does not match the computed body signature"""


class MalformedSignatureError(Exception):
    """Signature value does not match the expected format"""


class UnsupportedSignatureAlgorithmError(Exception):
    """Signature algorithm is unsupported"""


def get_host(request: HttpRequest) -> str | None:
    # XXX: There's lots of customers that are giving us an IP rather than a host name
    # Use HTTP_X_REAL_IP in a follow up PR (#42405)
    host = request.headers.get("x-github-enterprise-host")
    if host:
        return host
    tenant = request.headers.get("x-github-tenant")
    if tenant:
        return f"{tenant}.ghe.com"
    return None


def get_installation_metadata(
    event: Mapping[str, object], host: str | None
) -> Mapping[str, object] | None:
    if not host:
        return None
    external_id = get_github_external_id(event=event, host=host)
    integration = integration_service.get_integration(
        external_id=external_id,
        provider=IntegrationProviderSlug.GITHUB_ENTERPRISE.value,
        status=ObjectStatus.ACTIVE,
        using_replica=options.get("integration_service.get_integration.using_replica"),
    )
    if integration is None:
        metrics.incr("integrations.github_enterprise.does_not_exist")
        return None
    installation = integration.metadata["installation"]
    return installation


class GitHubEnterpriseWebhook:
    @property
    def provider(self) -> str:
        return IntegrationProviderSlug.GITHUB_ENTERPRISE.value

    def get_external_id(self, username: str) -> str:
        return f"github_enterprise:{username}"

    def get_idp_external_id(self, integration: RpcIntegration, host: str | None = None) -> str:
        return "{}:{}".format(host, integration.metadata["installation"]["id"])


class GitHubEnterpriseInstallationEventWebhook(GitHubEnterpriseWebhook, InstallationEventWebhook):
    def __call__(self, event: Mapping[str, Any], **kwargs: Any) -> None:
        if event.get("action") == "created":
            # GHE integrations are created by the setup pipeline, which has the
            # installation config and OAuth state needed to build them. The github.com
            # implementation would fetch the installation from github.com and create a
            # github.com integration instead.
            logger.debug(
                "github_enterprise.webhook.installation_created",
                extra={"installation_id": event["installation"]["id"]},
            )
            return

        super().__call__(event, **kwargs)

    def _get_token_refresh_client(self, integration: RpcIntegration) -> GitHubBaseClient:
        metadata = integration.metadata
        installation = metadata["installation"]
        return GitHubEnterpriseApiClient(
            base_url=metadata["domain_name"].split("/")[0],
            integration=integration,
            app_id=installation["id"],
            private_key=installation["private_key"],
            verify_ssl=installation["verify_ssl"],
            org_integration_id=None,
        )


class GitHubEnterpriseInstallationRepositoriesEventWebhook(
    GitHubEnterpriseWebhook, InstallationRepositoriesEventWebhook
):
    pass


class GitHubEnterprisePushEventWebhook(GitHubEnterpriseWebhook, PushEventWebhook):
    pass


class GitHubEnterprisePullRequestEventWebhook(GitHubEnterpriseWebhook, PullRequestEventWebhook):
    pass


class GitHubEnterpriseIssuesEventWebhook(GitHubEnterpriseWebhook, IssuesEventWebhook):
    pass


class GitHubEnterpriseIssueCommentEventWebhook(GitHubEnterpriseWebhook, IssueCommentEventWebhook):
    pass


class GitHubEnterpriseCheckRunEventWebhook(GitHubEnterpriseWebhook, CheckRunEventWebhook):
    pass


class GitHubEnterpriseCheckSuiteWebhook(GitHubEnterpriseWebhook, CheckSuiteWebhook):
    pass


class GitHubEnterprisePullRequestReviewEventWebhook(
    GitHubEnterpriseWebhook, PullRequestReviewEventWebhook
):
    pass


class GitHubEnterprisePullRequestReviewCommentEventWebhook(
    GitHubEnterpriseWebhook, PullRequestReviewCommentEventWebhook
):
    pass


class GitHubEnterprisePullRequestReviewThreadEventWebhook(
    GitHubEnterpriseWebhook, PullRequestReviewThreadEventWebhook
):
    pass


class GitHubEnterpriseWebhookBase(Endpoint):
    authentication_classes = ()
    permission_classes = ()

    _handlers: dict[str, type[GitHubWebhook]] = {
        "push": GitHubEnterprisePushEventWebhook,
        "pull_request": GitHubEnterprisePullRequestEventWebhook,
        "installation": GitHubEnterpriseInstallationEventWebhook,
        "installation_repositories": GitHubEnterpriseInstallationRepositoriesEventWebhook,
        "issues": GitHubEnterpriseIssuesEventWebhook,
        "issue_comment": GitHubEnterpriseIssueCommentEventWebhook,
        "check_run": GitHubEnterpriseCheckRunEventWebhook,
        "check_suite": GitHubEnterpriseCheckSuiteWebhook,
        "pull_request_review": GitHubEnterprisePullRequestReviewEventWebhook,
        "pull_request_review_comment": GitHubEnterprisePullRequestReviewCommentEventWebhook,
        "pull_request_review_thread": GitHubEnterprisePullRequestReviewThreadEventWebhook,
    }

    def _get_host(self, request: HttpRequest) -> str | None:
        """Resolve the host this webhook belongs to. Default: header-based (GHES + GHE Cloud)."""
        return get_host(request)

    # https://developer.github.com/webhooks/
    def get_handler(self, event_type: str) -> type[GitHubWebhook] | None:
        return self._handlers.get(event_type)

    def is_valid_signature(self, method: str, body: bytes, secret: str, signature: str) -> bool:
        if method != "sha1" and method != "sha256":
            raise UnsupportedSignatureAlgorithmError()

        if method == "sha256":
            expected = hmac.new(
                key=secret.encode("utf-8"), msg=body, digestmod=hashlib.sha256
            ).hexdigest()
        else:
            expected = hmac.new(
                key=secret.encode("utf-8"), msg=body, digestmod=hashlib.sha1
            ).hexdigest()

        return constant_time_compare(expected, signature)

    @method_decorator(csrf_exempt)
    def dispatch(self, request: HttpRequest, *args: object, **kwargs: object) -> HttpResponse:
        if request.method != "POST":
            return HttpResponse(status=405)

        return super().dispatch(request, *args, **kwargs)

    def get_secret(self, event: Mapping[str, object], host: str | None) -> str | None:
        metadata = get_installation_metadata(event, host)
        if metadata:
            return cast("str | None", metadata.get("webhook_secret"))
        else:
            return None

    @method_decorator(csrf_exempt)
    def post(self, request: HttpRequest) -> HttpResponse:
        with action_context_scope(ActionSource.GITHUB_ENTERPRISE, resolve_action_actor(request)):
            return self._handle(request)

    def _handle(self, request: HttpRequest) -> HttpResponse:
        clear_organization_info()
        scope = sentry_sdk.get_isolation_scope()

        try:
            host = self._get_host(request)
            if not host:
                raise MissingRequiredHeaderError()
        except MissingRequiredHeaderError as e:
            logger.warning("github_enterprise.webhook.missing-enterprise-host")
            sentry_sdk.capture_exception(e)
            return HttpResponse(MISSING_GITHUB_ENTERPRISE_HOST_ERROR, status=400)

        extra: dict[str, str | None] = {"host": host}
        # If we do tag the host early we can't even investigate
        scope.set_tag("host", host)
        scope.set_attribute("host", host)

        try:
            body = bytes(request.body)
            if len(body) == 0:
                raise MissingWebhookPayloadError()
        except MissingWebhookPayloadError as e:
            logger.warning("github_enterprise.webhook.missing-body", extra=extra)
            sentry_sdk.capture_exception(e)
            return HttpResponse(MISSING_WEBHOOK_PAYLOAD_ERROR, status=400)

        try:
            github_event = request.headers.get("x-github-event")
            if not github_event:
                raise MissingRequiredHeaderError()

            handler = self.get_handler(github_event)
        except MissingRequiredHeaderError:
            logger.warning("github_enterprise.webhook.missing-event", extra=extra)
            return HttpResponse(MISSING_GITHUB_EVENT_HEADER_ERROR, status=400)

        if not handler:
            return HttpResponse(status=204)

        try:
            # XXX: Sometimes they send us this b'payload=%7B%22ref%22 Support this
            # See https://sentry.io/organizations/sentry/issues/2565421410
            event = orjson.loads(body)
        except orjson.JSONDecodeError:
            logger.warning(
                "github_enterprise.webhook.invalid-json",
                extra=extra,
                exc_info=True,
            )
            return HttpResponse(status=400)

        secret = self.get_secret(event, host)
        if not secret:
            logger.warning("github_enterprise.webhook.missing-integration", extra=extra)
            return HttpResponse(status=400)

        skipped_authentication = False

        try:
            sha256_signature = request.headers.get("x-hub-signature-256")
            sha1_signature = request.headers.get("x-hub-signature")

            if not sha256_signature and not sha1_signature:
                raise MissingRequiredHeaderError()

            if sha256_signature:
                if not re.match(SHA256_PATTERN, sha256_signature):
                    # before we try to parse the parts of the signature, make sure it
                    # looks as expected to avoid any IndexErrors when we split it
                    raise MalformedSignatureError()

                _, signature = sha256_signature.split("=", 1)
                extra["signature_algorithm"] = "sha256"
                is_valid = self.is_valid_signature("sha256", body, secret, signature)
                if not is_valid:
                    raise InvalidSignatureError()

            if sha1_signature:
                if not re.match(SHA1_PATTERN, sha1_signature):
                    # before we try to parse the parts of the signature, make sure it
                    # looks as expected to avoid any IndexErrors when we split it
                    raise MalformedSignatureError()

                _, signature = sha1_signature.split("=", 1)
                is_valid = self.is_valid_signature("sha1", body, secret, signature)
                extra["signature_algorithm"] = "sha1"
                if not is_valid:
                    raise InvalidSignatureError()

        except InvalidSignatureError as e:
            logger.warning("github_enterprise.webhook.invalid-signature", extra=extra)
            sentry_sdk.capture_exception(e)

            return HttpResponse(INVALID_SIGNATURE_ERROR, status=401)
        except UnsupportedSignatureAlgorithmError as e:
            # we should never end up here with the regex checks above on the signature format,
            # but just in case
            logger.warning(
                "github-enterprise-app.webhook.unsupported-signature-algorithm",
                extra=extra,
            )
            sentry_sdk.capture_exception(e)
            return HttpResponse(UNSUPPORTED_SIGNATURE_ALGORITHM_ERROR, 400)

        except MissingRequiredHeaderError as e:
            # older versions of GitHub 2.14.0 and older do not always send signature headers
            # Setting a signature secret is optional in GitHub, but we require it on Sentry
            # Only a small subset of legacy hosts are allowed to skip the signature verification
            # at the moment.

            allowed_legacy_hosts = options.get(
                "github-enterprise-app.allowed-hosts-legacy-webhooks"
            )

            if host not in allowed_legacy_hosts:
                # the host is not allowed to skip signature verification by omitting the headers
                logger.warning("github_enterprise.webhook.missing-signature", extra=extra)
                sentry_sdk.capture_exception(e)
                return HttpResponse(MISSING_SIGNATURE_HEADERS_ERROR, status=400)
            else:
                skipped_authentication = True
                # the host is allowed to skip signature verification
                # log it, and continue on.
                extra["github_enterprise_version"] = request.headers.get(
                    "x-github-enterprise-version"
                )
                extra["ip_address"] = request.headers.get("x-real-ip")
                logger.info("github_enterprise.webhook.allowed-missing-signature", extra=extra)
                sentry_sdk.capture_message("Allowed missing signature")

        except (MalformedSignatureError, IndexError) as e:
            logger.warning("github_enterprise.webhook.malformed-signature", extra=extra)
            sentry_sdk.capture_exception(e)
            return HttpResponse(MALFORMED_SIGNATURE_ERROR, status=400)

        try:
            webhook_type = GithubWebhookType(github_event)
        except ValueError:
            return HttpResponse(status=204)

        event_handler = handler()

        # Create a new transaction for each webhook event to ensure separate traces
        transaction_name = f"github_enterprise.webhook.{github_event}"
        traces.new_trace()
        with traces.start_span(
            name=transaction_name,
            attributes={
                "sentry.op": "webhook",
                "sentry.span.source": "component",
                "github_event": github_event,
            },
            parent_span=None,
        ):
            with IntegrationWebhookEvent(
                interaction_type=event_handler.event_type,
                domain=IntegrationDomain.SOURCE_CODE_MANAGEMENT,
                provider_key=event_handler.provider,
            ).capture():
                event_handler(event, host=host, github_event=webhook_type)

        # Publish the request to the unified SCM event stream, which normalizes the event
        # and dispatches a Taskbroker task for each registered listener. New handlers should
        # register with scm_event_stream and be imported in sentry/scm/stream.py.
        #
        # NOTE: Publication of the event assumes the event has been properly authorized (as it has
        #       been above).
        # NOTE: We are in the correct cell silo at this stage. The IntegrationControlMiddleware
        #       middleware has handled routing.
        produce_event_to_scm_stream(
            {
                "event_type_hint": request.headers.get("X-GitHub-Event"),
                "event": request.body.decode("utf-8"),
                "extra": {
                    **get_scm_stream_extra(event),
                    "host": host,
                    "skipped-authentication": skipped_authentication,
                    "enterprise-version": request.headers.get("x-github-enterprise-version"),
                    "ip-address": request.headers.get("x-real-ip"),
                },
                "received_at": int(time.time()),
                "sentry_meta": None,
                "type": IntegrationProviderSlug.GITHUB_ENTERPRISE.value,
            },
            silo="region" if SiloMode.get_current_mode() == SiloMode.CELL else "control",
            is_dev=settings.IS_DEV,
        )

        return HttpResponse(status=204)


@all_silo_endpoint
class GitHubEnterpriseWebhookEndpoint(GitHubEnterpriseWebhookBase):
    owner = ApiOwner.CODING_WORKFLOWS
    publish_status = {
        "POST": ApiPublishStatus.PRIVATE,
    }

    @method_decorator(csrf_exempt)
    def dispatch(self, request: HttpRequest, *args: object, **kwargs: object) -> HttpResponse:
        if request.method != "POST":
            return HttpResponse(status=405)

        return super().dispatch(request, *args, **kwargs)


@all_silo_endpoint
class GitHubEnterpriseGitHubComWebhookEndpoint(GitHubEnterpriseWebhookBase):
    owner = ApiOwner.CODING_WORKFLOWS
    publish_status = {
        "POST": ApiPublishStatus.PRIVATE,
    }

    def _get_host(self, request: HttpRequest) -> str:
        return "github.com"

    @method_decorator(csrf_exempt)
    def dispatch(self, request: HttpRequest, *args: object, **kwargs: object) -> HttpResponse:
        if request.method != "POST":
            return HttpResponse(status=405)
        return super().dispatch(request, *args, **kwargs)

    @method_decorator(csrf_exempt)
    def post(self, request: HttpRequest) -> HttpResponse:
        metrics.incr(
            "integrations.github_enterprise.webhook.routed",
            tags={"variant": "github_com"},
        )
        return super().post(request)
