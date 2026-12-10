import hashlib
import hmac
import ipaddress
import logging
import time
from abc import ABC
from collections.abc import Mapping
from datetime import timezone
from typing import Any, cast

import meteorjson as orjson
from dateutil.parser import parse as parse_date
from django.conf import settings
from django.db import IntegrityError, router, transaction
from django.http import Http404, HttpRequest, HttpResponse
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_exempt

from sentry import options
from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import Endpoint, cell_silo_endpoint
from sentry.api.exceptions import SentryAPIException
from sentry.api.utils import to_valid_int_id
from sentry.integrations.base import IntegrationDomain
from sentry.integrations.bitbucket.constants import BITBUCKET_IP_RANGES, BITBUCKET_IPS
from sentry.integrations.services.integration.service import integration_service
from sentry.integrations.source_code_management.webhook import SCMWebhook
from sentry.integrations.types import IntegrationProviderSlug
from sentry.integrations.utils.metrics import IntegrationWebhookEvent, IntegrationWebhookEventType
from sentry.integrations.utils.webhook_viewer_context import webhook_viewer_context
from sentry.issues.action_log import ActionSource, GroupActionActor, action_context_scope
from sentry.models.commit import Commit
from sentry.models.commitauthor import COMMIT_AUTHOR_EMAIL_LENGTH, CommitAuthor
from sentry.models.organization import Organization
from sentry.models.repository import Repository
from sentry.plugins.providers import IntegrationRepositoryProvider
from sentry.scm.factory import uses_scm_platform
from sentry.scm.private.stream_producer import produce_event_to_scm_stream
from sentry.utils.email import parse_email

logger = logging.getLogger("sentry.webhooks")

PROVIDER_NAME = "integrations:bitbucket"


def is_valid_signature(body: bytes, secret: str, signature: str) -> bool:
    hash_object = hmac.new(
        secret.encode("utf-8"),
        msg=body,
        digestmod=hashlib.sha256,
    )
    expected_signature = hash_object.hexdigest()

    if not hmac.compare_digest(expected_signature, signature):
        logger.info("integrations:bitbucket.webhook.invalid-signature")
        return False
    return True


class WebhookMissingSignatureException(SentryAPIException):
    status_code = 400
    code = f"{PROVIDER_NAME}.webhook.missing-signature"
    message = "Missing webhook signature"


class WebhookUnsupportedSignatureMethodException(SentryAPIException):
    status_code = 400
    code = f"{PROVIDER_NAME}.webhook.unsupported-signature-method"
    message = "Signature method is not supported"


class WebhookInvalidSignatureException(SentryAPIException):
    status_code = 400
    code = f"{PROVIDER_NAME}.webhook.invalid-signature"
    message = "Webhook signature is invalid"


class WebhookRejected(Exception):
    def __init__(self, status: int) -> None:
        self.status = status


class BitbucketWebhook(SCMWebhook, ABC):
    @property
    def provider(self) -> str:
        return IntegrationProviderSlug.BITBUCKET.value

    def update_repo_data(self, repo: Repository, event: Mapping[str, Any]) -> None:
        """
        Given a webhook payload, update stored repo data if needed.

        NB: Assumes event['repository']['full_name'] is defined. Rework this if
        that stops being a safe assumption.
        """

        name_from_event = event["repository"]["full_name"]
        # build the URL manually since it doesn't come back from the API in
        # the form that we need
        # see https://confluence.atlassian.com/bitbucket/event-payloads-740262817.html#EventPayloads-entity_repository
        # and click on 'Repository property' underneath the table for example data
        # (all entries are from the `api` subdomain, rather than bitbucket.org)
        url_from_event = f"https://bitbucket.org/{name_from_event}"

        if (
            repo.name != name_from_event
            or repo.config.get("name") != name_from_event
            or repo.url != url_from_event
        ):
            repo.update(
                name=name_from_event,
                url=url_from_event,
                config=dict(repo.config, name=name_from_event),
            )


class PushEventWebhook(BitbucketWebhook):
    # https://confluence.atlassian.com/bitbucket/event-payloads-740262817.html#EventPayloads-Push

    @property
    def event_type(self) -> IntegrationWebhookEventType:
        return IntegrationWebhookEventType.PUSH

    def __call__(self, event: Mapping[str, Any], **kwargs: object) -> None:
        authors = {}

        repo = cast(Repository, kwargs.get("repo"))
        if not repo:
            raise ValueError("Missing repo")
        organization = cast(Organization, kwargs.get("organization"))
        if not organization:
            raise ValueError("Missing organization")

        # while we're here, make sure repo data is up to date
        self.update_repo_data(repo, event)

        for change in event["push"]["changes"]:
            for commit in change.get("commits", []):
                if IntegrationRepositoryProvider.should_ignore_commit(commit["message"]):
                    continue

                author_email = parse_email(commit["author"]["raw"])

                # TODO(dcramer): we need to deal with bad values here, but since
                # its optional, lets just throw it out for now
                if author_email is None or len(author_email) > COMMIT_AUTHOR_EMAIL_LENGTH:
                    author = None
                elif author_email not in authors:
                    authors[author_email] = author = CommitAuthor.objects.get_or_create(
                        organization_id=organization.id,
                        email=author_email,
                        defaults={"name": commit["author"]["raw"].split("<")[0].strip()},
                    )[0]
                else:
                    author = authors[author_email]
                try:
                    with transaction.atomic(router.db_for_write(Commit)):
                        Commit.objects.create(
                            repository_id=repo.id,
                            organization_id=organization.id,
                            key=commit["hash"],
                            message=commit["message"],
                            author=author,
                            date_added=parse_date(commit["date"]).astimezone(timezone.utc),
                        )

                except IntegrityError:
                    pass


@cell_silo_endpoint
class BitbucketWebhookEndpoint(Endpoint):
    owner = ApiOwner.CODING_WORKFLOWS
    publish_status = {
        "POST": ApiPublishStatus.PRIVATE,
    }
    permission_classes = ()
    _handlers: dict[str, type[BitbucketWebhook]] = {"repo:push": PushEventWebhook}

    def get_handler(self, event_type: str) -> type[BitbucketWebhook] | None:
        return self._handlers.get(event_type)

    @method_decorator(csrf_exempt)
    def dispatch(self, request: HttpRequest, *args: object, **kwargs: object) -> HttpResponse:
        if request.method != "POST":
            return HttpResponse(status=405)

        return super().dispatch(request, *args, **kwargs)

    def post(self, request: HttpRequest, organization_id: str) -> HttpResponse:
        org_id = to_valid_int_id("organization_id", organization_id, raise_404=True)
        try:
            organization = Organization.objects.get_from_cache(id=org_id)
        except Organization.DoesNotExist:
            logger.info(
                "%s.webhook.invalid-organization",
                PROVIDER_NAME,
                extra={"organization_id": org_id},
            )
            return HttpResponse(status=400)

        body = bytes(request.body)
        if not body:
            logger.warning(
                "%s.webhook.missing-body", PROVIDER_NAME, extra={"organization_id": organization.id}
            )
            return HttpResponse(status=400)

        try:
            event_key = str(request.META["HTTP_X_EVENT_KEY"])
        except KeyError:
            logger.warning(
                "%s.webhook.missing-event",
                PROVIDER_NAME,
                extra={"organization_id": organization.id},
            )
            return HttpResponse(status=400)

        handler = self.get_handler(event_key)
        publish_to_scm_stream = uses_scm_platform(
            organization, IntegrationProviderSlug.BITBUCKET.value
        )
        if not handler and not publish_to_scm_stream:
            return HttpResponse(status=204)

        # Events without a legacy handler get a 204 even when these checks fail; they just
        # aren't published.
        try:
            event, repo, skipped_authentication = self.verify(request, organization, body)
        except WebhookRejected as e:
            return HttpResponse(status=e.status if handler else 204)
        except (Http404, SentryAPIException):
            if handler:
                raise
            return HttpResponse(status=204)

        if handler:
            event_handler = handler()
            with (
                webhook_viewer_context(organization.id),
                IntegrationWebhookEvent(
                    interaction_type=event_handler.event_type,
                    domain=IntegrationDomain.SOURCE_CODE_MANAGEMENT,
                    provider_key=event_handler.provider,
                ).capture(),
                action_context_scope(ActionSource.BITBUCKET, GroupActionActor.org(organization.id)),
            ):
                event_handler(event, repo=repo, organization=organization)

        if publish_to_scm_stream:
            produce_event_to_scm_stream(
                {
                    "event_type_hint": event_key,
                    "event": body.decode("utf-8"),
                    "extra": {
                        "repository_id": repo.external_id,
                        "skipped-authentication": skipped_authentication,
                    },
                    "received_at": int(time.time()),
                    "sentry_meta": [
                        {
                            "id": None,
                            "integration_id": repo.integration_id,
                            "organization_id": organization.id,
                        }
                    ],
                    "type": "bitbucket",
                },
                silo="region",
                is_dev=settings.IS_DEV,
            )

        return HttpResponse(status=204)

    def verify(
        self, request: HttpRequest, organization: Organization, body: bytes
    ) -> tuple[Any, Repository, bool]:
        """Check the event came from Bitbucket and find its repository."""
        address_string = str(request.META["REMOTE_ADDR"])
        ip = ipaddress.ip_address(address_string)
        valid_ip = False
        for ip_range in BITBUCKET_IP_RANGES:
            if ip in ip_range:
                valid_ip = True
                break

        if not valid_ip and address_string not in BITBUCKET_IPS:
            logger.warning(
                "%s.webhook.invalid-ip-range",
                PROVIDER_NAME,
                extra={"organization_id": organization.id},
            )
            raise WebhookRejected(401)

        try:
            event = orjson.loads(body)
        except orjson.JSONDecodeError:
            logger.warning(
                "%s.webhook.invalid-json",
                PROVIDER_NAME,
                extra={"organization_id": organization.id},
            )
            raise WebhookRejected(400)

        try:
            external_id = str(event["repository"]["uuid"])
        except (KeyError, TypeError):
            raise Http404()

        try:
            repo = Repository.objects.get(
                organization_id=organization.id,
                provider=PROVIDER_NAME,
                external_id=external_id,
                # Repositories whose integration was removed keep their row with a
                # null integration_id; deliveries for them are not processed.
                integration_id__isnull=False,
            )
        except Repository.DoesNotExist:
            raise Http404()

        integration = integration_service.get_integration(
            integration_id=repo.integration_id,
            using_replica=options.get("integration_service.get_integration.using_replica"),
        )
        if integration is None:
            raise Http404()

        skipped_authentication = "webhook_secret" not in integration.metadata
        if not skipped_authentication:
            secret = integration.metadata["webhook_secret"]
            try:
                method, signature = request.META["HTTP_X_HUB_SIGNATURE"].split("=", 1)
            except (IndexError, KeyError, ValueError):
                raise WebhookMissingSignatureException()

            if method != "sha256":
                raise WebhookUnsupportedSignatureMethodException()

            if not is_valid_signature(request.body, secret, signature):
                raise WebhookInvalidSignatureException()
        else:
            logger.info(
                "integrations:bitbucket.webhook.no-secret",
                extra={"organization_id": organization.id, "integration_id": integration.id},
            )

        return event, repo, skipped_authentication
