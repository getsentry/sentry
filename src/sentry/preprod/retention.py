from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from django.db.models import Q
from django.utils import timezone

from sentry import quotas
from sentry.constants import DataCategory
from sentry.models.organization import Organization

if TYPE_CHECKING:
    from sentry.preprod.models import PreprodArtifact

logger = logging.getLogger(__name__)

# Thirteen months. Retention overrides have no upper bound, so longer ones are cut to
# this and logged as an error.
# If an organization needs longer retention, just update this value and the Objectstore cap
# defined in the `getsentry/ops` repo in `k8s/services/objectstore/_values.yaml`.
MAX_RETENTION_DAYS = 396

# Used when no retention is configured, which only happens on self-hosted.
DEFAULT_RETENTION_DAYS = 90


def get_retention_days(organization: Organization, category: DataCategory) -> int:
    """The organization's current retention for a preprod data category, in days."""
    days = (
        quotas.backend.get_event_retention(organization=organization, category=category)
        or DEFAULT_RETENTION_DAYS
    )
    if days > MAX_RETENTION_DAYS:
        logger.error(
            "preprod.retention.exceeds_max",
            extra={
                "organization_id": organization.id,
                "category": category.api_name(),
                "retention_days": days,
                "max_retention_days": MAX_RETENTION_DAYS,
            },
        )
        return MAX_RETENTION_DAYS
    return days


@dataclass(frozen=True)
class ArtifactExpiry:
    """The expiry columns of a build `PreprodArtifact`."""

    date_expires: datetime
    date_size_analysis_expires: datetime


def get_artifact_retention_days(organization: Organization) -> int:
    """
    The organization's current retention for a whole build, in days: the longest one of
    Size Analysis and Build Distribution, because a build is analyzed for size and
    distributed from the same row and the same files.
    """
    return max(
        get_retention_days(organization, DataCategory.SIZE_ANALYSIS),
        get_retention_days(organization, DataCategory.INSTALLABLE_BUILD),
    )


def get_artifact_expiry(organization: Organization, date_added: datetime) -> ArtifactExpiry:
    """
    The expiry of a build created at `date_added` under the organization's current
    retention. Snapshots use `get_snapshot_expiry`.
    """
    return ArtifactExpiry(
        date_expires=date_added + timedelta(days=get_artifact_retention_days(organization)),
        date_size_analysis_expires=date_added
        + timedelta(days=get_retention_days(organization, DataCategory.SIZE_ANALYSIS)),
    )


def get_snapshot_retention_days(organization: Organization) -> int:
    """
    The organization's current retention for snapshots, in days.

    Snapshots have their own data category, `SNAPSHOT_IMAGE`, but no retention is
    configured for it yet. Until then the Size Analysis retention stands in for it, as it
    matches the snapshot retention intended on every plan.
    """
    return get_retention_days(organization, DataCategory.SIZE_ANALYSIS)


def get_snapshot_expiry(organization: Organization, date_added: datetime) -> datetime:
    """
    The `date_expires` of a snapshot created at `date_added` under the organization's
    current retention. A snapshot has no size analysis, so it has no
    `date_size_analysis_expires`.

    It covers only the snapshot's row and its manifests. Its images are shared with other
    snapshots and expire on their own in Objectstore.
    """
    return date_added + timedelta(days=get_snapshot_retention_days(organization))


def is_expired(artifact: PreprodArtifact) -> bool:
    """
    Whether the artifact is past its `date_expires` and must no longer be served.

    An artifact without one predates the column on a self-hosted install, which has no
    backfill. It is deleted by age instead, by the `--days` of the `cleanup` command.
    """
    return artifact.date_expires is not None and artifact.date_expires <= timezone.now()


def is_size_analysis_expired(artifact: PreprodArtifact, organization: Organization) -> bool:
    """
    Whether the artifact's size analysis is past its retention and must no longer be
    served.

    This is decided by the date stamped on the artifact when it was created. An
    artifact without one falls back to what applied before the column existed: the
    organization's current retention, counted from `date_added`. That is a build that
    predates the column on a self-hosted install, which has no backfill, or a snapshot,
    which never has one.
    """
    now = timezone.now()
    if artifact.date_size_analysis_expires is not None:
        return artifact.date_size_analysis_expires <= now

    days = get_retention_days(organization, DataCategory.SIZE_ANALYSIS)
    return artifact.date_added < now - timedelta(days=days)


def unexpired_artifacts() -> Q:
    """A filter for the artifacts for which `is_expired` does not hold."""
    return Q(date_expires__isnull=True) | Q(date_expires__gt=timezone.now())


def unexpired_size_analysis(organization: Organization) -> Q:
    """
    A filter for the organization's artifacts for which `is_size_analysis_expired` does
    not hold.
    """
    now = timezone.now()
    days = get_retention_days(organization, DataCategory.SIZE_ANALYSIS)
    return Q(date_size_analysis_expires__gt=now) | Q(
        date_size_analysis_expires__isnull=True,
        date_added__gte=now - timedelta(days=days),
    )
