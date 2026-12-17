from __future__ import annotations

import logging
from io import BytesIO
from typing import Any, cast

import jsonschema
import meteorjson as orjson
import pydantic
import zstandard
from django.db import IntegrityError, router, transaction
from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.request import Request
from rest_framework.response import Response
from sentry_sdk import traces

from sentry import analytics, features
from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases.organization import (
    OrganizationArtifactPermission,
    OrganizationEndpoint,
)
from sentry.api.bases.project import ProjectArtifactPermission, ProjectEndpoint
from sentry.api.endpoints.chunk import ChunkTooLarge, _read_bounded
from sentry.apidocs.constants import RESPONSE_BAD_REQUEST, RESPONSE_FORBIDDEN, RESPONSE_NOT_FOUND
from sentry.apidocs.examples.preprod_examples import PreprodExamples
from sentry.apidocs.formats import absolute_url, iso_datetime
from sentry.apidocs.parameters import GlobalParams
from sentry.apidocs.response_types import DetailResponse
from sentry.apidocs.utils import inline_sentry_response_serializer
from sentry.auth.principal import acting_user_id
from sentry.auth.staff import is_active_staff
from sentry.constants import DataCategory
from sentry.issues.action_log.request import resolve_action_source
from sentry.models.commitcomparison import CommitComparison
from sentry.models.organization import Organization
from sentry.models.project import Project
from sentry.notifications.utils.avatar import get_user_avatar_url
from sentry.preprod.analytics import (
    PreprodArtifactApiDeleteEvent,
    PreprodArtifactApiGetSnapshotDetailsEvent,
)
from sentry.preprod.api.models.project_preprod_build_details_models import (
    BuildDetailsVcsInfo,
)
from sentry.preprod.api.models.public.size_analysis import SizeStatusName
from sentry.preprod.api.models.public.snapshots import (
    SnapshotApproverResponseDict,
    SnapshotCreateResponseDict,
    SnapshotDetailsResponseDict,
    SnapshotImageResponseDict,
    VcsInfoResponseDict,
)
from sentry.preprod.api.models.snapshots.project_preprod_snapshot_models import (
    SnapshotApprover,
)
from sentry.preprod.api.models.snapshots.snapshot_status import (
    SnapshotStatusInput,
    derive_snapshot_status,
)
from sentry.preprod.api.schemas import VCS_ERROR_MESSAGES, VCS_SCHEMA_PROPERTIES
from sentry.preprod.approvals import approval_matches, snapshot_approval_result
from sentry.preprod.helpers.deletion import delete_artifacts_and_eap_data
from sentry.preprod.models import PreprodArtifact, PreprodComparisonApproval
from sentry.preprod.retention import get_snapshot_expiry
from sentry.preprod.snapshots.comparison_categorizer import (
    CategorizedComparison,
    categorize_comparison_images,
)
from sentry.preprod.snapshots.constants import (
    MISSING_BASE_GRACE_PERIOD_SECONDS,
    SNAPSHOT_ARCHIVE_MANIFEST_FILENAME,
)
from sentry.preprod.snapshots.image_serialization import build_head_image_list
from sentry.preprod.snapshots.manifest import SnapshotManifest
from sentry.preprod.snapshots.models import (
    PreprodSnapshotComparison,
    PreprodSnapshotMetrics,
)
from sentry.preprod.snapshots.precompute import (
    build_head_images_payload,
    head_images_key,
    load_precomputed_head_images,
    refresh_manifest_expiration,
)
from sentry.preprod.snapshots.status import get_snapshot_status
from sentry.preprod.snapshots.storage import get_snapshot_storage
from sentry.preprod.snapshots.tasks import compare_snapshots
from sentry.preprod.snapshots.utils import (
    find_base_snapshot_artifact,
    find_head_snapshot_artifacts_awaiting_base,
)
from sentry.preprod.url_utils import get_preprod_artifact_url
from sentry.preprod.vcs.tasks import update_preprod_snapshot_vcs
from sentry.ratelimits.config import RateLimitConfig
from sentry.types.ratelimit import RateLimit, RateLimitCategory
from sentry.users.services.user import RpcUser
from sentry.users.services.user.service import user_service
from sentry.utils import metrics
from sentry.utils.avatar import get_gravatar_url
from sentry.utils.outcomes import Outcome, track_outcome

logger = logging.getLogger(__name__)

SNAPSHOT_POST_REQUEST_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "app_id": {
            "type": "string",
            "maxLength": 255,
            "description": "ID of the app the snapshot belongs to, such as `com.example.app`.",
        },
        "images": {
            "type": "object",
            "additionalProperties": True,
            "maxProperties": 100000,
            "description": "Metadata of the snapshot's images, keyed by image file name.",
        },
        "diff_threshold": {
            "type": "number",
            "minimum": 0.0,
            "exclusiveMaximum": 1.0,
            "description": "Fraction of changed pixels, from 0 up to but not including 1, above which an image counts as changed. Images can override it.",
        },
        "selective": {
            "type": "boolean",
            "description": "Whether the snapshot holds only some of the app's images. Requires `base_sha`.",
        },
        "all_image_file_names": {
            "type": "array",
            "items": {"type": "string"},
            "maxItems": 100000,
            "description": "File names of all the app's images, including the ones a selective snapshot leaves out. Requires `selective`, and must include every key of `images`.",
        },
        **VCS_SCHEMA_PROPERTIES,
    },
    "required": ["app_id", "images"],
    "additionalProperties": True,
}

# The request body in the API docs. It describes what ImageMetadata checks for each
# image after SNAPSHOT_POST_REQUEST_SCHEMA, and uses the OpenAPI 3.0 boolean form of
# exclusiveMaximum.
_IMAGE_METADATA_OPENAPI_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "content_hash": {
            "type": "string",
            "description": "Hash of the uploaded image file, which identifies the image.",
        },
        "display_name": {
            "type": "string",
            "nullable": True,
            "description": "Name to show for the image.",
        },
        "group": {
            "type": "string",
            "nullable": True,
            "description": "Group to show the image in, such as a device name.",
        },
        "width": {"type": "integer", "minimum": 0, "description": "Width in pixels."},
        "height": {"type": "integer", "minimum": 0, "description": "Height in pixels."},
        "diff_threshold": {
            "type": "number",
            "minimum": 0.0,
            "maximum": 1.0,
            "exclusiveMaximum": True,
            "nullable": True,
            "description": "Overrides the snapshot's `diff_threshold` for this image.",
        },
        "description": {
            "type": "string",
            "nullable": True,
            "description": "Description of the image.",
        },
        "tags": {
            "oneOf": [
                {"type": "object", "additionalProperties": {"type": "string"}},
                {"type": "array", "items": {"type": "string"}},
            ],
            "nullable": True,
            "description": "Tags of the image, as an object of names to values or a list of names.",
        },
        "canvas_theme": {
            "type": "string",
            "enum": ["light", "dark"],
            "nullable": True,
            "description": "Theme the image was rendered in. Other values count as not set.",
        },
    },
    "required": ["content_hash", "width", "height"],
    "additionalProperties": True,
}

SNAPSHOT_POST_REQUEST_OPENAPI_SCHEMA: dict[str, Any] = {
    **SNAPSHOT_POST_REQUEST_SCHEMA,
    "properties": {
        **SNAPSHOT_POST_REQUEST_SCHEMA["properties"],
        "images": {
            **SNAPSHOT_POST_REQUEST_SCHEMA["properties"]["images"],
            "additionalProperties": _IMAGE_METADATA_OPENAPI_SCHEMA,
        },
        "diff_threshold": {
            **SNAPSHOT_POST_REQUEST_SCHEMA["properties"]["diff_threshold"],
            "maximum": 1.0,
            "exclusiveMaximum": True,
        },
    },
}

SNAPSHOT_POST_REQUEST_ERROR_MESSAGES: dict[str, str] = {
    "app_id": "The app_id field is required and must be a string with maximum length of 255 characters.",
    "images": "The images field is required and must be an object mapping image names to image metadata.",
    "selective": "The selective field must be a boolean.",
    "all_image_file_names": "The all_image_file_names field must be an array of strings with at most 100000 entries.",
    **VCS_ERROR_MESSAGES,
}

_COMPACT_FIELDS = {"display_name", "image_file_name", "group", "description"}
_COMPACT_IMAGE_LIST_KEYS = ("images", "added", "removed", "unchanged", "skipped")
_COMPACT_PAIR_LIST_KEYS = ("changed", "renamed", "errored")


def _strip_to_compact(img: dict[str, Any]) -> dict[str, Any]:
    return {k: img[k] for k in _COMPACT_FIELDS if k in img}


def _sentry_user_avatar_url(user: RpcUser) -> str | None:
    avatar_type = user.get_avatar_type()
    if avatar_type == "upload":
        return get_user_avatar_url(user, size=0) or None
    if avatar_type == "gravatar" and user.email:
        # 404 instead of a default image, so the frontend falls back to initials
        # when the email has no gravatar.
        return get_gravatar_url(user.email, default="404")
    return None


MAX_SNAPSHOT_REQUEST_BODY_SIZE = 256 * 1024 * 1024


def decode_preprod_snapshot_request_body(request: Request) -> tuple[bytes | None, str | None]:
    encoding = request.headers.get("Content-Encoding", "").strip().lower()
    if encoding in ("", "identity"):
        return request.body, None
    if encoding != "zstd":
        return None, "Unsupported Content-Encoding"
    try:
        reader = zstandard.ZstdDecompressor().stream_reader(
            BytesIO(request.body), read_across_frames=True
        )
        return _read_bounded(reader, MAX_SNAPSHOT_REQUEST_BODY_SIZE), None
    except ChunkTooLarge:
        return None, "Decompressed request body too large"
    except zstandard.ZstdError:
        return None, "Invalid zstd payload"


def validate_preprod_snapshot_post_schema(
    request_body: bytes,
) -> tuple[dict[str, Any], str | None]:
    try:
        data = orjson.loads(request_body)
        jsonschema.validate(data, SNAPSHOT_POST_REQUEST_SCHEMA)
        return data, None
    except jsonschema.ValidationError as e:
        return {}, _format_validation_error(e)
    except (orjson.JSONDecodeError, TypeError):
        return {}, "Invalid json body"


def _format_validation_error(e: jsonschema.ValidationError) -> str:
    path = list(e.absolute_path)

    if len(path) >= 2 and path[0] == "images":
        image_key = path[1]
        if rest := path[2:]:
            field_path = ".".join(str(p) for p in rest)
            return f'Validation error in image "{image_key}", field "{field_path}": {e.message}'
        return f'Validation error in image "{image_key}": {e.message}'

    if path:
        field = str(path[0])
        if friendly := SNAPSHOT_POST_REQUEST_ERROR_MESSAGES.get(field):
            return friendly

    return e.message


def _format_pydantic_error(e: pydantic.ValidationError) -> str:
    err = e.errors()[0]
    loc = err.get("loc", ())
    msg = err["msg"]

    if len(loc) >= 2 and loc[0] == "images":
        image_key = loc[1]
        if rest := loc[2:]:
            field_path = ".".join(str(p) for p in rest)
            return f'Validation error in image "{image_key}", field "{field_path}": {msg}'
        return f'Validation error in image "{image_key}": {msg}'

    return f"Invalid image metadata: {msg}"


@extend_schema(tags=["Snapshots"])
@cell_silo_endpoint
class OrganizationPreprodSnapshotEndpoint(OrganizationEndpoint):
    owner = ApiOwner.EMERGE_TOOLS
    publish_status = {
        "GET": ApiPublishStatus.PUBLIC,
        "DELETE": ApiPublishStatus.PUBLIC,
    }
    idempotent_methods = frozenset()
    permission_classes = (OrganizationArtifactPermission,)

    @extend_schema(
        operation_id="deleteOrganizationPreprodArtifactSnapshot",
        summary="Delete a Snapshot",
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
            OpenApiParameter(
                name="snapshot_id",
                type=str,
                location="path",
                required=True,
                description="The ID of the snapshot to delete.",
            ),
        ],
        request=None,
        responses={
            204: None,
            400: RESPONSE_BAD_REQUEST,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
    )
    def delete(
        self, request: Request, organization: Organization, snapshot_id: str
    ) -> Response[None] | Response[DetailResponse]:
        """
        Delete a snapshot and all associated data (images, comparisons, metrics).

        This is a permanent, irreversible operation. The snapshot and its images
        will no longer be accessible after deletion.

        This endpoint requires a bearer token with `project:write` access.
        """
        try:
            artifact = PreprodArtifact.objects.select_related("project").get(
                id=snapshot_id, project__organization_id=organization.id
            )
        except (PreprodArtifact.DoesNotExist, ValueError):
            return Response({"detail": "Snapshot not found"}, status=404)

        if not is_active_staff(request) and not request.access.has_project_access(artifact.project):
            return Response({"detail": "Snapshot not found"}, status=404)

        try:
            artifact.preprodsnapshotmetrics
        except PreprodSnapshotMetrics.DoesNotExist:
            return Response({"detail": "Artifact is not a snapshot"}, status=400)

        try:
            result = delete_artifacts_and_eap_data([artifact])
        except Exception:
            logger.exception(
                "preprod_snapshot.delete_failed",
                extra={"preprod_artifact_id": artifact.id},
            )
            return Response(
                {"detail": "Internal error deleting snapshot."},
                status=500,
            )

        analytics.record(
            PreprodArtifactApiDeleteEvent(
                organization_id=organization.id,
                project_id=artifact.project_id,
                user_id=acting_user_id(request.user),
                artifact_id=str(artifact.id),
            )
        )

        logger.info(
            "preprod_snapshot.deleted",
            extra={
                "preprod_artifact_id": artifact.id,
                "user_id": acting_user_id(request.user),
                "files_deleted": result.files_deleted,
                "size_metrics_deleted": result.size_metrics_deleted,
                "artifacts_deleted": result.artifacts_deleted,
            },
        )

        return Response(status=204)

    @extend_schema(
        operation_id="getOrganizationPreprodArtifactSnapshot",
        summary="Retrieve Snapshot details",
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
            OpenApiParameter(
                name="snapshot_id",
                type=str,
                location="path",
                required=True,
                description="The ID of the snapshot.",
            ),
            OpenApiParameter(
                name="compact_metadata",
                type=str,
                location="query",
                required=False,
                description="Set to '1' or 'true' to strip image metadata to display_name, image_file_name, group, and description only.",
            ),
        ],
        request=None,
        responses={
            200: inline_sentry_response_serializer(
                "SnapshotDetailsResponse", SnapshotDetailsResponseDict
            ),
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
        examples=PreprodExamples.GET_SNAPSHOT_DETAILS,
    )
    def get(
        self, request: Request, organization: Organization, snapshot_id: str
    ) -> Response[SnapshotDetailsResponseDict] | Response[DetailResponse]:
        """
        Retrieve full details for a snapshot, including categorized image lists
        and comparison status.

        When a comparison exists (`comparison_type` is `diff`), images are
        categorized into `changed`, `added`, `removed`, `renamed`, `unchanged`,
        `errored`, and `skipped` lists with counts, and the top-level `images`
        array is empty because those images are already present in the
        categorized lists. For `solo` and `waiting_for_base` snapshots the
        categorized lists are empty and `images` is the only populated source.
        `image_count` is accurate in all modes.

        Use `compact_metadata=1` to strip image objects down to `display_name`,
        `image_file_name`, `group`, and `description` only.

        This endpoint requires a bearer token with `project:read` access.
        """
        compact = request.GET.get("compact_metadata", "0") in ("1", "true")

        try:
            artifact = PreprodArtifact.objects.select_related("commit_comparison", "project").get(
                id=snapshot_id, project__organization_id=organization.id
            )
        except (PreprodArtifact.DoesNotExist, ValueError):
            return Response({"detail": "Snapshot not found"}, status=404)

        if not is_active_staff(request) and not request.access.has_project_access(artifact.project):
            return Response({"detail": "Snapshot not found"}, status=404)

        try:
            snapshot_metrics = artifact.preprodsnapshotmetrics
        except PreprodSnapshotMetrics.DoesNotExist:
            return Response({"detail": "Snapshot metrics not found"}, status=404)

        extras = snapshot_metrics.extras or {}
        session = get_snapshot_storage(artifact.project)

        image_list: list[SnapshotImageResponseDict]
        precomputed = load_precomputed_head_images(session, extras.get("head_images_key"))
        if precomputed is not None:
            image_list, head_diff_threshold = precomputed
            refresh_manifest_expiration(session, extras.get("manifest_key"))
        else:
            manifest_key = extras.get("manifest_key")
            if not manifest_key:
                return Response({"detail": "Manifest key not found"}, status=404)

            try:
                get_response = session.get(manifest_key)
                if get_response is None:
                    logger.info(
                        "preprod.snapshot.manifest_missing",
                        extra={"preprod_artifact_id": artifact.id, "manifest_key": manifest_key},
                    )
                    return Response({"detail": "Snapshot manifest not found"}, status=404)
                with traces.start_span(
                    name="read_head_manifest",
                    attributes={"sentry.op": "preprod.snapshot.read_manifest"},
                ):
                    raw_manifest = get_response.payload.read()
                with traces.start_span(
                    name="parse_head_manifest",
                    attributes={"sentry.op": "preprod.snapshot.parse_manifest"},
                ) as span:
                    head_manifest = orjson.loads(raw_manifest)
                    head_images: dict[str, Any] = head_manifest.get("images", {})
                    head_diff_threshold = head_manifest.get("diff_threshold")
                    span.set_attribute("image_count", len(head_images))
            except Exception:
                logger.exception(
                    "Failed to retrieve snapshot manifest",
                    extra={
                        "preprod_artifact_id": artifact.id,
                        "manifest_key": manifest_key,
                    },
                )
                return Response({"detail": "Internal server error"}, status=500)

            with traces.start_span(
                name="serialize_head_images",
                attributes={
                    "sentry.op": "preprod.snapshot.serialize_images",
                    "image_count": len(head_images),
                },
            ):
                image_list = build_head_image_list(head_images, head_diff_threshold)

        # Build VCS info from commit_comparison
        commit_comparison = artifact.commit_comparison
        if commit_comparison:
            vcs_info = BuildDetailsVcsInfo(
                head_sha=commit_comparison.head_sha,
                base_sha=commit_comparison.base_sha,
                provider=commit_comparison.provider,
                head_repo_name=commit_comparison.head_repo_name,
                base_repo_name=commit_comparison.base_repo_name,
                head_ref=commit_comparison.head_ref,
                base_ref=commit_comparison.base_ref,
                pr_number=commit_comparison.pr_number,
            )
        else:
            vcs_info = BuildDetailsVcsInfo()

        comparison_manifest: dict[str, Any] | None = None
        base_manifest: dict[str, Any] | None = None
        all_comparisons = list(
            PreprodSnapshotComparison.objects.select_related("base_snapshot_metrics")
            .filter(head_snapshot_metrics=snapshot_metrics)
            .order_by("-id")
        )
        latest_comparison = all_comparisons[0] if all_comparisons else None
        comparison = next(
            (c for c in all_comparisons if c.state == PreprodSnapshotComparison.State.SUCCESS),
            None,
        )
        if comparison:
            comparison_key = (comparison.extras or {}).get("comparison_key")
            if comparison_key:
                try:
                    response = session.get(comparison_key)
                    if response is None:
                        raise FileNotFoundError("Comparison manifest does not exist in objectstore")
                    with traces.start_span(
                        name="read_comparison_manifest",
                        attributes={"sentry.op": "preprod.snapshot.read_manifest"},
                    ):
                        raw_comparison_manifest = response.payload.read()
                    with traces.start_span(
                        name="parse_comparison_manifest",
                        attributes={"sentry.op": "preprod.snapshot.parse_manifest"},
                    ) as span:
                        comparison_manifest = orjson.loads(raw_comparison_manifest)
                        if "base_artifact_id" not in comparison_manifest:
                            raise ValueError("comparison manifest missing base_artifact_id")
                        span.set_attribute(
                            "image_count", len(comparison_manifest.get("images", {}))
                        )
                except Exception:
                    comparison_manifest = None
                    logger.exception(
                        "Failed to fetch comparison manifest",
                        extra={
                            "preprod_artifact_id": artifact.id,
                        },
                    )

        if comparison_manifest is not None and comparison is not None:
            base_manifest_key = (comparison.base_snapshot_metrics.extras or {}).get("manifest_key")
            if base_manifest_key:
                try:
                    response = session.get(base_manifest_key)
                    if response is None:
                        raise FileNotFoundError("Base manifest does not exist in objectstore")
                    with traces.start_span(
                        name="read_base_manifest",
                        attributes={"sentry.op": "preprod.snapshot.read_manifest"},
                    ):
                        raw_base_manifest = response.payload.read()
                    with traces.start_span(
                        name="parse_base_manifest",
                        attributes={"sentry.op": "preprod.snapshot.parse_manifest"},
                    ) as span:
                        base_manifest = orjson.loads(raw_base_manifest)
                        span.set_attribute("image_count", len(base_manifest.get("images", {})))
                except Exception:
                    logger.exception(
                        "Failed to fetch base manifest",
                        extra={"preprod_artifact_id": artifact.id},
                    )

        analytics.record(
            PreprodArtifactApiGetSnapshotDetailsEvent(
                organization_id=organization.id,
                project_id=artifact.project_id,
                user_id=acting_user_id(request.user),
                artifact_id=str(artifact.id),
                client=resolve_action_source(request),
            )
        )

        has_base_sha = bool(commit_comparison and commit_comparison.base_sha)
        artifact_age_seconds = (timezone.now() - artifact.date_added).total_seconds()
        base_artifact_exists: bool | None = None
        if latest_comparison is None and has_base_sha and commit_comparison is not None:
            if artifact_age_seconds > MISSING_BASE_GRACE_PERIOD_SECONDS:
                assert commit_comparison.base_sha is not None
                base_artifact_exists = (
                    find_base_snapshot_artifact(
                        organization_id=commit_comparison.organization_id,
                        base_sha=commit_comparison.base_sha,
                        base_repo_name=commit_comparison.base_repo_name
                        or commit_comparison.head_repo_name,
                        project_id=artifact.project_id,
                        app_id=artifact.app_id,
                        artifact_type=artifact.artifact_type,
                        build_configuration=artifact.build_configuration,
                    )
                    is not None
                )

        images_by_file_name: dict[str, SnapshotImageResponseDict] = {
            img["image_file_name"]: img for img in image_list
        }

        base_artifact_id: str | None = None

        if comparison_manifest is not None:
            base_artifact_id = str(comparison_manifest["base_artifact_id"])
            comparison_images = comparison_manifest.get("images", {})
            with traces.start_span(
                name="categorize_comparison_images",
                attributes={
                    "sentry.op": "preprod.snapshot.categorize_comparison",
                    "image_count": len(comparison_images),
                },
            ):
                categorized = categorize_comparison_images(
                    comparison_images,
                    images_by_file_name,
                    base_manifest.get("images", {}) if base_manifest else None,
                )
        else:
            if comparison is not None:
                base_artifact_id = str(comparison.base_snapshot_metrics.preprod_artifact_id)
            categorized = CategorizedComparison()
            pending_or_failed_state = next(
                (
                    c.state
                    for c in all_comparisons
                    if c.state
                    in (
                        PreprodSnapshotComparison.State.PENDING,
                        PreprodSnapshotComparison.State.PROCESSING,
                        PreprodSnapshotComparison.State.FAILED,
                    )
                ),
                None,
            )
        if comparison_manifest is not None:
            comparison_type = "diff"
        elif commit_comparison and commit_comparison.base_sha and pending_or_failed_state is None:
            comparison_type = "waiting_for_base"
        else:
            comparison_type = "solo"

        approval_result = snapshot_approval_result(latest_comparison)
        all_approvals = [
            a
            for a in PreprodComparisonApproval.objects.filter(
                preprod_artifact=artifact,
                preprod_feature_type=PreprodComparisonApproval.FeatureType.SNAPSHOTS,
            )
            if a.approval_status != PreprodComparisonApproval.ApprovalStatus.APPROVED
            or approval_matches(a, approval_result)
        ]
        approved = [
            a
            for a in all_approvals
            if a.approval_status == PreprodComparisonApproval.ApprovalStatus.APPROVED
        ]

        if approved:
            sentry_user_ids = list({a.approved_by_id for a in approved if a.approved_by_id})
            users_by_id = {u.id: u for u in user_service.get_many_by_id(ids=sentry_user_ids)}

            approver_list: list[SnapshotApprover] = []
            seen_approver_keys: set[str] = set()
            for approval in approved:
                if approval.approved_by_id:
                    key = f"sentry:{approval.approved_by_id}"
                    if key in seen_approver_keys:
                        continue
                    seen_approver_keys.add(key)
                    user = users_by_id.get(approval.approved_by_id)
                    if user:
                        approver_list.append(
                            SnapshotApprover(
                                id=str(user.id),
                                name=user.get_display_name(),
                                email=user.email,
                                username=user.username,
                                avatar_url=_sentry_user_avatar_url(user),
                                approved_at=iso_datetime(approval.approved_at)
                                if approval.approved_at
                                else None,
                                source="sentry",
                            )
                        )
                elif approval.extras and "github" in approval.extras:
                    gh = approval.extras["github"]
                    gh_id = gh.get("id")
                    key = f"github:{gh_id or gh.get('login')}"
                    if key in seen_approver_keys:
                        continue
                    seen_approver_keys.add(key)
                    approver_list.append(
                        SnapshotApprover(
                            id=str(gh_id) if gh_id is not None else None,
                            name=gh.get("login"),
                            username=gh.get("login"),
                            avatar_url=absolute_url(
                                f"https://avatars.githubusercontent.com/u/{gh_id}"
                            )
                            if gh_id is not None
                            else None,
                            approved_at=iso_datetime(approval.approved_at)
                            if approval.approved_at
                            else None,
                            source="github",
                        )
                    )
        sorted_approvals = sorted(all_approvals, key=lambda a: a.id, reverse=True)
        derived_status = derive_snapshot_status(
            SnapshotStatusInput(
                latest_comparison=latest_comparison,
                latest_approval=sorted_approvals[0] if sorted_approvals else None,
                has_base_sha=has_base_sha,
                artifact_age_seconds=artifact_age_seconds,
                base_artifact_exists=base_artifact_exists,
            )
        )

        snapshot_status = get_snapshot_status(artifact)

        with traces.start_span(
            name="serialize_response_body",
            attributes={
                "sentry.op": "preprod.snapshot.serialize_response",
                "image_count": len(image_list),
            },
        ):
            response_data: SnapshotDetailsResponseDict = {
                "head_artifact_id": str(artifact.id),
                "base_artifact_id": base_artifact_id,
                "project_id": str(artifact.project_id),
                "comparison_type": comparison_type,
                "state": PreprodArtifact.ArtifactState(artifact.state).name,
                "vcs_info": cast(VcsInfoResponseDict, vcs_info.dict()),
                "app_id": artifact.app_id,
                "is_selective": snapshot_metrics.is_selective,
                "images": image_list if comparison_type != "diff" else [],
                "image_count": snapshot_metrics.image_count,
                "added": categorized.added,
                "added_count": len(categorized.added),
                "removed": categorized.removed,
                "removed_count": len(categorized.removed),
                "renamed": categorized.renamed,
                "renamed_count": len(categorized.renamed),
                "changed": categorized.changed,
                "changed_count": len(categorized.changed),
                "unchanged": categorized.unchanged,
                "unchanged_count": len(categorized.unchanged),
                "errored": categorized.errored,
                "errored_count": len(categorized.errored),
                "skipped": categorized.skipped,
                "skipped_count": len(categorized.skipped),
                "diff_threshold": head_diff_threshold,
                "comparison_state": derived_status.comparison_state,
                "approval_status": derived_status.approval_status,
                "status": cast(SizeStatusName, snapshot_status.value) if snapshot_status else None,
                "comparison_error_message": derived_status.comparison_error_message,
                "approvers": (
                    [cast(SnapshotApproverResponseDict, a.dict()) for a in approver_list]
                    if approved
                    else []
                ),
            }

            if compact:
                # Compact mode strips images to a subset of keys, producing a shape that
                # is intentionally looser than the response TypedDict; mutate via a plain
                # dict view.
                compact_data = cast(dict[str, Any], response_data)
                for key in _COMPACT_IMAGE_LIST_KEYS:
                    compact_data[key] = [_strip_to_compact(img) for img in compact_data[key]]
                for key in _COMPACT_PAIR_LIST_KEYS:
                    for pair in compact_data[key]:
                        pair["base_image"] = _strip_to_compact(pair["base_image"])
                        pair["head_image"] = _strip_to_compact(pair["head_image"])

        return Response(response_data)


@extend_schema(tags=["Snapshots"])
@cell_silo_endpoint
class ProjectPreprodSnapshotEndpoint(ProjectEndpoint):
    owner = ApiOwner.EMERGE_TOOLS
    publish_status = {
        "POST": ApiPublishStatus.PUBLIC,
    }
    idempotent_methods = frozenset()
    permission_classes = (ProjectArtifactPermission,)

    rate_limits = RateLimitConfig(
        limit_overrides={
            "POST": {
                RateLimitCategory.ORGANIZATION: RateLimit(limit=100, window=60),
            }
        }
    )

    @extend_schema(
        operation_id="uploadProjectPreprodArtifactSnapshot",
        summary="Upload a Snapshot",
        parameters=[GlobalParams.ORG_ID_OR_SLUG, GlobalParams.PROJECT_ID_OR_SLUG],
        request={"application/json": SNAPSHOT_POST_REQUEST_OPENAPI_SCHEMA},
        responses={
            200: inline_sentry_response_serializer(
                "SnapshotCreateResponse", SnapshotCreateResponseDict
            ),
            400: RESPONSE_BAD_REQUEST,
            403: RESPONSE_FORBIDDEN,
        },
        examples=PreprodExamples.CREATE_SNAPSHOT,
    )
    def post(
        self, request: Request, project: Project
    ) -> Response[SnapshotCreateResponseDict] | Response[DetailResponse]:
        """
        Upload a new snapshot with image metadata.

        The request body is a JSON object containing `app_id` (required),
        `images` (required, a mapping of filenames to image metadata objects),
        and optional VCS fields (`head_sha`, `base_sha`, `provider`,
        `head_repo_name`, `head_ref`, `base_repo_name`, `base_ref`, `pr_number`).

        The body can be compressed with zstd: send it with the header
        `Content-Encoding: zstd`. It can be up to 256 MiB after decompression.

        When VCS info with a `base_sha` is provided and a matching base snapshot
        exists, a comparison is automatically triggered.

        This endpoint requires a bearer token with `project:write` access.
        """
        request_body, decode_error = decode_preprod_snapshot_request_body(request)
        if request_body is None:
            return Response({"detail": decode_error or "Invalid request body"}, status=400)

        data, error_message = validate_preprod_snapshot_post_schema(request_body)
        if error_message:
            return Response({"detail": error_message}, status=400)

        app_id = data.get("app_id")
        images = data.get("images", {})
        diff_threshold = data.get("diff_threshold")

        if SNAPSHOT_ARCHIVE_MANIFEST_FILENAME in images:
            return Response(
                {"detail": f"The filename {SNAPSHOT_ARCHIVE_MANIFEST_FILENAME} is reserved."},
                status=400,
            )

        # VCS info
        head_sha = data.get("head_sha")
        base_sha = data.get("base_sha")
        provider = data.get("provider")
        head_repo_name = data.get("head_repo_name")
        head_ref = data.get("head_ref")
        base_repo_name = data.get("base_repo_name")
        base_ref = data.get("base_ref")
        pr_number = data.get("pr_number")

        selective = data.get("selective", False)
        all_image_file_names = data.get("all_image_file_names")

        if all_image_file_names is not None and not selective:
            return Response(
                {"detail": "all_image_file_names requires selective to be true."},
                status=400,
            )

        if selective and not base_sha:
            return Response(
                {"detail": "selective requires base_sha to be provided."},
                status=400,
            )

        if all_image_file_names is not None:
            if not all_image_file_names:
                return Response(
                    {"detail": "all_image_file_names must not be empty."},
                    status=400,
                )
            all_image_file_names_set = set(all_image_file_names)
            missing = set(images.keys()) - all_image_file_names_set
            if missing:
                return Response(
                    {"detail": "Every image name must appear in all_image_file_names."},
                    status=400,
                )

        # Validate before entering the transaction so invalid data never creates
        # orphaned DB records.
        try:
            manifest = SnapshotManifest(
                images=images,
                diff_threshold=diff_threshold,
                selective=selective,
                all_image_file_names=all_image_file_names,
            )
        except pydantic.ValidationError as e:
            return Response(
                {"detail": _format_pydantic_error(e)},
                status=400,
            )

        # has_vcs tag differentiates transactions that include a CommitComparison
        # lookup from those that skip it, so we can isolate their latency on dashboards.
        with (
            metrics.timer(
                "preprod.snapshot.transaction_duration",
                sample_rate=1.0,
                tags={
                    "has_vcs": bool(head_sha and provider and head_repo_name),
                    "organization_id_value": project.organization_id,
                },
            ),
            transaction.atomic(router.db_for_write(PreprodArtifact)),
        ):
            commit_comparison = None
            if head_sha and provider and head_repo_name:
                commit_comparison, _ = CommitComparison.objects.get_or_create(
                    organization_id=project.organization_id,
                    head_repo_name=head_repo_name,
                    head_sha=head_sha,
                    base_sha=base_sha,
                    defaults={
                        "provider": provider,
                        "base_repo_name": base_repo_name,
                        "head_ref": head_ref,
                        "base_ref": base_ref,
                        "pr_number": pr_number,
                    },
                )

            artifact = PreprodArtifact.objects.create(
                project=project,
                state=PreprodArtifact.ArtifactState.UPLOADED,
                app_id=app_id,
                commit_comparison=commit_comparison,
                date_expires=get_snapshot_expiry(project.organization, timezone.now()),
            )

            manifest_key = f"{project.organization_id}/{project.id}/{artifact.id}/manifest.json"
            head_images_key_value = head_images_key(
                project.organization_id, project.id, artifact.id
            )

            snapshot_metrics = PreprodSnapshotMetrics.objects.create(
                preprod_artifact=artifact,
                image_count=len(images),
                is_selective=selective,
                extras={
                    "manifest_key": manifest_key,
                    "head_images_key": head_images_key_value,
                },
            )

            # Write manifest inside the transaction so that a failed objectstore
            # write rolls back the DB records, ensuring both succeed or neither does.
            session = get_snapshot_storage(project)
            manifest_bytes = manifest.json(exclude_none=True).encode()
            manifest_size_bytes = len(manifest_bytes)
            session.put(manifest_bytes, key=manifest_key)

        if images:
            try:
                if features.has(
                    "organizations:preprod-snapshot-billing-outcomes", project.organization
                ):
                    track_outcome(
                        org_id=project.organization_id,
                        project_id=project.id,
                        key_id=None,
                        outcome=Outcome.ACCEPTED,
                        quantity=len(images),
                        category=DataCategory.SNAPSHOT_IMAGE,
                    )
            except Exception:
                logger.exception(
                    "Failed to track snapshot image billing outcome",
                    extra={
                        "preprod_artifact_id": artifact.id,
                        "organization_id": project.organization_id,
                        "project_id": project.id,
                        "image_count": len(images),
                    },
                )

        try:
            parsed_manifest = orjson.loads(manifest_bytes)
            session.put(
                orjson.dumps(
                    build_head_images_payload(
                        parsed_manifest.get("images", {}),
                        parsed_manifest.get("diff_threshold"),
                    )
                ),
                key=head_images_key_value,
            )
        except Exception:
            logger.exception(
                "Failed to write precomputed head images",
                extra={
                    "preprod_artifact_id": artifact.id,
                    "head_images_key": head_images_key_value,
                },
            )
        del manifest_bytes

        logger.info(
            "Created preprod artifact and stored snapshot manifest",
            extra={
                "preprod_artifact_id": artifact.id,
                "snapshot_metrics_id": snapshot_metrics.id,
                "project_id": project.id,
                "organization_slug": project.organization.slug,
                "head_sha": head_sha,
                "manifest_key": manifest_key,
                "image_count": len(images),
                "manifest_size_bytes": manifest_size_bytes,
            },
        )

        has_vcs = commit_comparison is not None

        metric_tags = {
            "org_id_temp": str(project.organization_id),
            "project_id_temp": str(project.id),
            "app_id_temp": artifact.app_id or "",
        }

        metrics.distribution(
            "preprod.snapshots.upload.image_count",
            len(images),
            sample_rate=1.0,
            tags={**metric_tags, "has_vcs": has_vcs},
        )

        if has_vcs:
            try:
                # No composite index on (commit_comparison, project) — acceptable at current
                # Snapshots customer volume (rate-limited to 100 req/min/org).
                bundle_count = PreprodArtifact.objects.filter(
                    commit_comparison=commit_comparison,
                    project=project,
                ).count()
                metrics.distribution(
                    "preprod.snapshots.upload.bundles_per_commit",
                    bundle_count,
                    sample_rate=1.0,
                    tags=metric_tags,
                )
            except Exception:
                logger.exception("Failed to record bundles_per_commit metric")

        comparison_starting = False
        lookup_base_repo_name = base_repo_name or head_repo_name
        if base_sha and lookup_base_repo_name:
            try:
                base_artifact = find_base_snapshot_artifact(
                    organization_id=project.organization_id,
                    base_sha=base_sha,
                    base_repo_name=lookup_base_repo_name,
                    project_id=project.id,
                    app_id=artifact.app_id,
                    artifact_type=artifact.artifact_type,
                    build_configuration=artifact.build_configuration,
                )
                if base_artifact:
                    logger.info(
                        "Found matching base artifact, triggering snapshot comparison",
                        extra={
                            "head_artifact_id": artifact.id,
                            "base_artifact_id": base_artifact.id,
                            "base_sha": base_sha,
                        },
                    )

                    base_metrics = PreprodSnapshotMetrics.objects.get_or_none(
                        preprod_artifact=base_artifact
                    )
                    if base_metrics:
                        try:
                            PreprodSnapshotComparison.objects.get_or_create(
                                head_snapshot_metrics=snapshot_metrics,
                                base_snapshot_metrics=base_metrics,
                                defaults={"state": PreprodSnapshotComparison.State.PENDING},
                            )
                        except IntegrityError:
                            pass

                    compare_snapshots.apply_async(
                        kwargs={
                            "project_id": project.id,
                            "org_id": project.organization_id,
                            "head_artifact_id": artifact.id,
                            "base_artifact_id": base_artifact.id,
                        },
                    )
                    comparison_starting = True

                else:
                    logger.info(
                        "No matching base artifact found for snapshot comparison",
                        extra={
                            "head_artifact_id": artifact.id,
                            "base_sha": base_sha,
                            "base_repo_name": base_repo_name,
                            "base_ref": base_ref,
                        },
                    )
            except Exception:
                logger.exception(
                    "Failed to trigger snapshot comparison",
                    extra={
                        "head_artifact_id": artifact.id,
                        "base_sha": base_sha,
                    },
                )

        # When a comparison starts, compare_snapshots owns the status-check
        # lifecycle; posting one here too would race with it.
        update_preprod_snapshot_vcs(
            preprod_artifact_id=artifact.id,
            caller="upload_completion",
            update_status_check=not comparison_starting,
        )

        # Trigger comparisons for any head artifacts that were uploaded before this base.
        # Handles possible out-of-order uploads where heads arrive before their base build.
        if commit_comparison is not None:
            try:
                waiting_heads = find_head_snapshot_artifacts_awaiting_base(
                    organization_id=project.organization_id,
                    base_sha=commit_comparison.head_sha,
                    base_repo_name=commit_comparison.head_repo_name,
                    project_id=project.id,
                    app_id=artifact.app_id,
                    build_configuration=artifact.build_configuration,
                )
                for head_artifact in waiting_heads:
                    head_metrics = head_artifact.preprodsnapshotmetrics
                    logger.info(
                        "Found head artifact awaiting base, triggering snapshot comparison",
                        extra={
                            "head_artifact_id": head_artifact.id,
                            "base_artifact_id": artifact.id,
                            "base_sha": commit_comparison.head_sha,
                        },
                    )
                    try:
                        PreprodSnapshotComparison.objects.get_or_create(
                            head_snapshot_metrics=head_metrics,
                            base_snapshot_metrics=snapshot_metrics,
                            defaults={"state": PreprodSnapshotComparison.State.PENDING},
                        )
                    except IntegrityError:
                        pass

                    compare_snapshots.apply_async(
                        kwargs={
                            "project_id": project.id,
                            "org_id": project.organization_id,
                            "head_artifact_id": head_artifact.id,
                            "base_artifact_id": artifact.id,
                        },
                    )
            except Exception:
                logger.exception(
                    "Failed to trigger comparisons for head artifacts awaiting base",
                    extra={"base_artifact_id": artifact.id},
                )

        return Response(
            {
                "artifactId": str(artifact.id),
                "snapshotMetricsId": str(snapshot_metrics.id),
                "imageCount": snapshot_metrics.image_count,
                "snapshotUrl": absolute_url(
                    get_preprod_artifact_url(artifact, view_type="snapshots")
                ),
            },
            status=200,
        )
