from __future__ import annotations

import logging

from pydantic import BaseModel, ConstrainedStr, StrictStr, ValidationError
from rest_framework.request import Request
from rest_framework.response import Response

from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import Endpoint, cell_silo_endpoint
from sentry.constants import ObjectStatus
from sentry.integrations.atlassian_forge.invocation_token import workspace_id_from_claims
from sentry.integrations.bitbucket.forge.invocation import braced_uuid, forge_installation_id
from sentry.integrations.bitbucket.tasks import MAX_PUSH_COMMITS, store_forge_push_commits
from sentry.integrations.services.integration import integration_service
from sentry.integrations.types import IntegrationProviderSlug
from sentry.models.repository import Repository
from sentry.silo.util import WEBHOOK_DELIVERY_SIGNATURE_HEADER, verify_webhook_delivery_signature
from sentry.utils import jwt, metrics

logger = logging.getLogger(__name__)

REPOSITORY_PROVIDER = "integrations:bitbucket"


class _ForgeEntity(BaseModel):
    uuid: StrictStr


class _CommitHash(ConstrainedStr):
    # Hashes go into API paths, so only full hex hashes are accepted.
    strict = True
    regex = r"^[0-9a-f]{40}$"


class _ForgeCommit(BaseModel):
    hash: _CommitHash


class _ForgePush(BaseModel):
    # A tag push has no commits, and a deleted branch no `after`.
    before: _CommitHash | None = None
    after: _CommitHash | None = None
    # Newest first.
    commits: list[_ForgeCommit] = []
    truncated: bool = False


class _ForgePushEvent(BaseModel):
    # https://developer.atlassian.com/platform/forge/events-reference/bitbucket/
    repository: _ForgeEntity
    push: _ForgePush


def _record(outcome: str) -> None:
    metrics.incr("integrations.bitbucket.forge.push", tags={"outcome": outcome})


@cell_silo_endpoint
class BitbucketForgePushEndpoint(Endpoint):
    """
    Receives Forge `avi:bitbucket:push:repository` events. Control verifies each event's
    Forge invocation token on arrival, signs the event and queues it in WebhookPayload
    for the cells of the integration's organizations. The token expires long before a
    retry, so this trusts control's signature instead of checking the token again.
    Without a control silo (monolith), nothing signs events and they're rejected.

    Push events cover the whole workspace, so pushes to repositories no organization
    has linked are dropped here.
    """

    owner = ApiOwner.CODING_WORKFLOWS
    publish_status = {
        "POST": ApiPublishStatus.PRIVATE,
    }
    authentication_classes = ()
    permission_classes = ()

    def post(self, request: Request) -> Response:
        authorization = request.headers.get("Authorization")
        if not verify_webhook_delivery_signature(
            request.get_full_path(),
            authorization,
            request.body,
            request.headers.get(WEBHOOK_DELIVERY_SIGNATURE_HEADER),
        ):
            return self.respond({"detail": "Invalid delivery signature"}, status=401)
        _, _, token = (authorization or "").partition(" ")
        # Control verified these claims. The event's body isn't signed by Forge, so the
        # workspace comes from here too.
        claims = jwt.peek_claims(token)
        installation_id = (claims.get("app") or {}).get("installationId")
        workspace_uuid = braced_uuid(workspace_id_from_claims(claims))

        try:
            event = _ForgePushEvent.parse_obj(request.data)
        except ValidationError as e:
            # Field paths only: the values are customer data.
            logger.info(
                "bitbucket.forge.push.invalid_payload",
                extra={"fields": [".".join(map(str, error["loc"])) for error in e.errors()]},
            )
            _record("invalid_payload")
            return self.respond(status=202)
        repository_uuid = braced_uuid(event.repository.uuid)
        if workspace_uuid is None or repository_uuid is None:
            logger.info("bitbucket.forge.push.invalid_payload", extra={"fields": ["uuid"]})
            _record("invalid_payload")
            return self.respond(status=202)

        integration = integration_service.get_integration(
            provider=IntegrationProviderSlug.BITBUCKET.value,
            external_id=workspace_uuid,
            status=ObjectStatus.ACTIVE,
        )
        if integration is None or forge_installation_id(integration) != installation_id:
            # Uninstalled or reinstalled since control queued it.
            _record("unknown_installation")
            return self.respond(status=202)

        repositories = list(
            Repository.objects.filter(
                provider=REPOSITORY_PROVIDER,
                external_id=repository_uuid,
                integration_id=integration.id,
                status=ObjectStatus.ACTIVE,
            )
        )
        if not repositories:
            _record("unlinked_repository")
            return self.respond(status=202)

        push = event.push
        if push.after is None or not push.commits:
            _record("no_commits")
            return self.respond(status=202)

        # Forge payloads lack the authors' names and emails, so the task reads the
        # commits from the API.
        store_forge_push_commits.delay(
            integration_id=integration.id,
            repository_ids=[repository.id for repository in repositories],
            workspace_uuid=workspace_uuid,
            repository_uuid=repository_uuid,
            after=push.after,
            before=push.before,
            commit_hashes=[commit.hash for commit in push.commits[:MAX_PUSH_COMMITS]],
            truncated=push.truncated or len(push.commits) > MAX_PUSH_COMMITS,
        )
        _record("queued")
        return self.respond(status=202)
