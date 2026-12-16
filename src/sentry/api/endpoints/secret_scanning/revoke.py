import logging

import sentry_sdk
from django.core.exceptions import RequestDataTooBig
from django.db import DatabaseError
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response

from sentry import options, ratelimits
from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import Endpoint, control_silo_endpoint
from sentry.ratelimits.config import RateLimitConfig
from sentry.security.secret_scanning.findings import (
    MAX_FINDINGS,
    PUBLIC_PARTNER,
    parse_self_reported_tokens,
    save_findings,
)
from sentry.security.secret_scanning.scrub import scrub_tokens_from_event
from sentry.security.secret_scanning.tasks import queue_findings
from sentry.types.ratelimit import RateLimit, RateLimitCategory
from sentry.utils import metrics

logger = logging.getLogger(__name__)

# A token is a prefix plus a bounded secret. An org auth token embeds the
# installation URL and org slug, so on a self-hosted install with a long URL and
# slug it runs much longer than a personal token; this bound stays well clear of
# that while still rejecting absurd input. The raw-body cap is the real size
# bound; this is just per-token defense in depth.
TOKEN_MAX_LENGTH = 1024

# Cap the raw body before DRF reads and parses it, since the global
# DATA_UPLOAD_MAX_MEMORY_SIZE guard is disabled. This comfortably holds any
# realistic batch; a pathological batch of long tokens gets a 413 and can be
# split across requests.
MAX_BODY_BYTES = 64 * 1024


class SecretScanningRevokeSerializer(serializers.Serializer):
    tokens = serializers.ListField(
        child=serializers.CharField(max_length=TOKEN_MAX_LENGTH, trim_whitespace=True),
        allow_empty=True,
        max_length=MAX_FINDINGS,
        help_text=f"Plaintext Sentry tokens to revoke, up to {MAX_FINDINGS} per request.",
    )


@extend_schema(tags=["Secret Scanning"])
@control_silo_endpoint
class SecretScanningRevokeEndpoint(Endpoint):
    """
    Revoke Sentry tokens that were found leaked, without being the token's owner.

    Anyone who finds an exposed Sentry token can submit it here to have it
    revoked. The endpoint is unauthenticated and write-only: it always responds
    the same way whether or not a token matched, so it can't be used to test
    whether a token is valid. Submitted tokens are hashed on arrival and revoked
    asynchronously; the token's owner is notified.
    """

    owner = ApiOwner.SECURITY
    publish_status = {"POST": ApiPublishStatus.PUBLIC}
    # Resubmitting a token is safe: it dedupes to one finding and a second
    # revocation finds the token already inactive.
    idempotent_methods = frozenset({"POST"})

    # Unauthenticated: the caller is not the token's owner. An authenticated
    # request is rejected so credentials are never sent to a public endpoint.
    authentication_classes = ()
    permission_classes = ()

    enforce_rate_limit = True
    # Unauthenticated, so every caller resolves to the IP category; a user or org
    # limit would never be selected.
    rate_limits = RateLimitConfig(
        limit_overrides={"POST": {RateLimitCategory.IP: RateLimit(limit=20, window=60)}}
    )

    @extend_schema(
        operation_id="Revoke an exposed token",
        request=SecretScanningRevokeSerializer,
        responses={
            202: OpenApiResponse(
                description="Accepted. The response is the same whether or not a token matched."
            ),
            400: OpenApiResponse(description="The request body was malformed."),
            403: OpenApiResponse(description="The request was authenticated; it must not be."),
            413: OpenApiResponse(description="The request body was too large."),
            429: OpenApiResponse(description="Rate limit exceeded."),
            503: OpenApiResponse(description="The endpoint is not currently accepting reports."),
        },
    )
    def post(self, request: Request) -> Response[None]:
        """
        Submit one or more Sentry tokens that were found exposed. You do not need
        to own the tokens. Each submitted token is hashed on arrival and revoked
        asynchronously, and the token's owner is notified. The response never
        reveals whether a token was valid, so it can't be used to test tokens.
        """
        # The body and this frame's locals hold plaintext tokens, so keep both
        # out of any event sent while handling the request.
        sentry_sdk.get_current_scope().add_event_processor(scrub_tokens_from_event)

        status = self._handle(request)
        metrics.incr(
            "secret_scanning.public.requests", tags={"status": status}, skip_internal=False
        )
        # This endpoint's own responses carry no body, deliberately skipping the
        # usual `detail` error key so nothing reveals whether a token matched.
        # (DRF itself returns a `detail` body only for unparseable JSON or a
        # throttle, neither of which depends on a token.)
        return Response(status=status)

    def _handle(self, request: Request) -> int:
        if not options.get("secret-scanning.public.enabled"):
            return 503
        # The caller must not authenticate: a token owner's credentials have no
        # business on a public revocation endpoint. The auth middleware already
        # treats this path as anonymous (so a submitted credential is never a
        # validity oracle); rejecting the header here just makes that contract
        # explicit, and only looks at its presence, never its validity.
        if "HTTP_AUTHORIZATION" in request.META:
            return 403

        try:
            if int(request.META.get("CONTENT_LENGTH") or 0) > MAX_BODY_BYTES:
                return 413
            if len(request.body) > MAX_BODY_BYTES:
                return 413
        except ValueError:
            return 400
        except RequestDataTooBig:
            return 413

        serializer = SecretScanningRevokeSerializer(data=request.data)
        if not serializer.is_valid():
            return 400

        findings = parse_self_reported_tokens(serializer.validated_data["tokens"])
        if not findings:
            # Nothing recognized, so no pipeline work; don't spend the global budget.
            return 202

        # A global cap on top of the per-IP limit, so the pipeline can't be flooded
        # from many IPs at once. Checked after parsing, so junk that loads nothing
        # can't exhaust the budget reserved for real reports.
        if ratelimits.backend.is_limited(
            "secret-scanning:public",
            limit=options.get("secret-scanning.public.requests-per-minute"),
            window=60,
        ):
            return 503

        try:
            finding_ids = save_findings(PUBLIC_PARTNER, findings, pending_only=False)
        except DatabaseError:
            logger.warning("secret_scanning.public.save-failure", exc_info=True)
            return 503
        # Enqueue every submitted finding, not just the newly pending ones, so the
        # work done here doesn't depend on whether a resubmitted token previously
        # matched (a finding the worker skips) or not (a fresh pending finding).
        # Otherwise whether a task is dispatched would reveal a token's prior
        # validity on resubmission, even though the response is unchanged.
        try:
            queue_findings(finding_ids)
        except Exception:
            # The findings are saved, so the sweeper processes them later.
            logger.warning("secret_scanning.public.enqueue-failure", exc_info=True)
        return 202
