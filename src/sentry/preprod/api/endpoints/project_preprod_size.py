from __future__ import annotations

import logging
from typing import Any, TypeVar, cast

import meteorjson as orjson
import pydantic
from django.utils import timezone
from pydantic.tools import parse_obj_as
from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response

from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import internal_cell_silo_endpoint
from sentry.models.project import Project
from sentry.preprod.api.bases.preprod_artifact_endpoint import PreprodArtifactEndpoint
from sentry.preprod.api.models.launchpad import PutSize
from sentry.preprod.authentication import (
    LaunchpadRpcPermission,
    LaunchpadRpcSignatureAuthentication,
)
from sentry.preprod.models import PreprodArtifact, PreprodArtifactSizeMetrics

logger = logging.getLogger(__name__)


T = TypeVar("T")


def parse_request_with_pydantic(request: Request, model: type[T]) -> T:
    """Parse request with the given Pydantic model"""
    try:
        j = orjson.loads(request.body)
    except orjson.JSONDecodeError:
        raise serializers.ValidationError("Invalid json")
    try:
        # When we have Pydantic 2 availble TypeAdapter on the model
        # can be used instead of parse_obj_as
        return parse_obj_as(model, j)
    except pydantic.ValidationError:
        name = getattr(model, "__name__", str(model))
        logger.exception("Could not parse %s", name)
        raise serializers.ValidationError(f"Could not parse {name}")


@internal_cell_silo_endpoint
class ProjectPreprodSizeWithIdentifierEndpoint(PreprodArtifactEndpoint):
    owner = ApiOwner.EMERGE_TOOLS
    publish_status = {
        "PUT": ApiPublishStatus.PRIVATE,
    }
    authentication_classes = (LaunchpadRpcSignatureAuthentication,)
    permission_classes = (LaunchpadRpcPermission,)

    def put(
        self,
        request: Request,
        project: Project,
        head_artifact_id: int,
        identifier: str,
        head_artifact: PreprodArtifact,
    ) -> Response:
        return do_put(request, project, identifier, head_artifact)


@internal_cell_silo_endpoint
class ProjectPreprodSizeEndpoint(PreprodArtifactEndpoint):
    owner = ApiOwner.EMERGE_TOOLS
    publish_status = {
        "PUT": ApiPublishStatus.PRIVATE,
    }
    authentication_classes = (LaunchpadRpcSignatureAuthentication,)
    permission_classes = (LaunchpadRpcPermission,)

    def put(
        self,
        request: Request,
        project: Project,
        head_artifact_id: int,
        head_artifact: PreprodArtifact,
    ) -> Response:
        identifier = None
        return do_put(request, project, identifier, head_artifact)


def do_put(
    request: Request, project: Project, identifier: str | None, head_artifact: PreprodArtifact
) -> Response:
    put: PutSize = parse_request_with_pydantic(request, cast(Any, PutSize))

    metrics, _ = PreprodArtifactSizeMetrics.objects.get_or_create(
        preprod_artifact=head_artifact, identifier=identifier, identifier__isnull=identifier is None
    )

    match put.state:
        case PreprodArtifactSizeMetrics.SizeAnalysisState.FAILED:
            metrics.state = put.state
            metrics.error_code = put.error_code
            metrics.error_message = put.error_message
            metrics.save()
        case PreprodArtifactSizeMetrics.SizeAnalysisState.PROCESSING:
            # Reset the timeout and clear errors when an attempt starts.
            # Check the state in the update so a concurrent completion is preserved.
            PreprodArtifactSizeMetrics.objects.filter(
                id=metrics.id,
                state__in=[
                    PreprodArtifactSizeMetrics.SizeAnalysisState.PENDING,
                    PreprodArtifactSizeMetrics.SizeAnalysisState.PROCESSING,
                    PreprodArtifactSizeMetrics.SizeAnalysisState.FAILED,
                ],
            ).update(
                state=put.state,
                error_code=None,
                error_message=None,
                date_updated=timezone.now(),
            )
        case PreprodArtifactSizeMetrics.SizeAnalysisState.PENDING:
            metrics.state = put.state
            metrics.save()
        case _:
            assert False, "unreachable"

    return Response({"artifactId": str(head_artifact.id)})
