import logging
from collections import Counter
from typing import Any

from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response

from sentry import options
from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import Endpoint, internal_control_silo_endpoint
from sentry.api.permissions import StaffPermission
from sentry.models.organizationmapping import OrganizationMapping
from sentry.security.exposed_token_notices import send_exposed_token_notices
from sentry.security.exposed_tokens import ExposedToken, revoke_exposed_tokens
from sentry.security.models.exposedtokenrevocation import REFERENCE_MAX_LENGTH

logger = logging.getLogger(__name__)

# Keeps each request well inside the request timeout. The admin page sends a
# larger file in chunks of this size.
MAX_TOKENS_PER_REQUEST = 100


class ExposedTokenAdminPermission(StaffPermission):
    """Active staff, and listed in security.exposed-tokens.admin-user-ids."""

    def has_permission(self, request: Request, view: object) -> bool:
        return super().has_permission(request, view) and _user_id(request) in options.get(
            "security.exposed-tokens.admin-user-ids"
        )


def _user_id(request: Request) -> int | None:
    return getattr(request.user, "id", None)


class HashedTokenSerializer(serializers.Serializer[dict[str, Any]]):
    type = serializers.CharField()
    hashes = serializers.ListField(child=serializers.CharField(), min_length=1, max_length=2)

    def validate(self, attrs: dict[str, Any]) -> ExposedToken:
        try:
            return ExposedToken.from_hashes(attrs["type"], attrs["hashes"])
        except ValueError as e:
            raise serializers.ValidationError(str(e))


class RevokeSerializer(serializers.Serializer[dict[str, Any]]):
    reference = serializers.CharField(max_length=REFERENCE_MAX_LENGTH)
    # Internal note on where the tokens were found. Stored, never emailed.
    source_note = serializers.CharField(required=False, allow_blank=True, default="")
    dry_run = serializers.BooleanField(default=True)
    tokens = serializers.ListField(
        child=HashedTokenSerializer(), min_length=1, max_length=MAX_TOKENS_PER_REQUEST
    )


class NoticesSerializer(serializers.Serializer[dict[str, Any]]):
    reference = serializers.CharField(max_length=REFERENCE_MAX_LENGTH)
    dry_run = serializers.BooleanField(default=True)


@internal_control_silo_endpoint
class AdminExposedTokensRevokeEndpoint(Endpoint):
    """
    Revoke exposed tokens given as sha256 hashes, so the plaintext never reaches
    the server. The same token in either form is revoked once; re-sending a chunk
    reports its tokens as already inactive (personal tokens as not found).
    """

    owner = ApiOwner.SECURITY
    permission_classes = (ExposedTokenAdminPermission,)
    publish_status = {"POST": ApiPublishStatus.PRIVATE}

    def post(self, request: Request) -> Response:
        serializer = RevokeSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=400)
        data = serializer.validated_data
        tokens: list[ExposedToken] = list(dict.fromkeys(data["tokens"]))

        results = revoke_exposed_tokens(
            tokens,
            reference=data["reference"],
            source=data["source_note"] or None,
            dry_run=data["dry_run"],
        )
        cells = dict(
            OrganizationMapping.objects.filter(
                organization_id__in={r.organization_id for r in results if r.organization_id}
            ).values_list("organization_id", "cell_name")
        )
        logger.info(
            "exposed_tokens.admin.revoke",
            extra={
                "user_id": _user_id(request),
                "reference": data["reference"],
                "dry_run": data["dry_run"],
                "outcomes": dict(Counter(r.outcome.value for r in results)),
            },
        )
        return Response(
            {
                "results": [
                    {
                        "outcome": r.outcome.value,
                        "tokenType": r.token_type,
                        "organizationId": r.organization_id,
                        "cell": cells.get(r.organization_id) if r.organization_id else None,
                    }
                    for r in results
                ]
            }
        )


@internal_control_silo_endpoint
class AdminExposedTokensNoticesEndpoint(Endpoint):
    """Send the notices still pending under a reference. Re-running only sends what's left."""

    owner = ApiOwner.SECURITY
    permission_classes = (ExposedTokenAdminPermission,)
    publish_status = {"POST": ApiPublishStatus.PRIVATE}

    def post(self, request: Request) -> Response:
        serializer = NoticesSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=400)
        data = serializer.validated_data

        summary = send_exposed_token_notices(data["reference"], dry_run=data["dry_run"])
        logger.info(
            "exposed_tokens.admin.notices",
            extra={
                "user_id": _user_id(request),
                "reference": data["reference"],
                "dry_run": data["dry_run"],
                "sent": summary.sent,
                "failed": summary.failed,
            },
        )
        return Response(
            {
                "sent": summary.sent,
                "noRecipients": summary.no_recipients,
                "failed": summary.failed,
            }
        )
