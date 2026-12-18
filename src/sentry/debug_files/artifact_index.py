"""
Index of artifact bundles in a KV store, which replaces the debug ID mapping
in Postgres (`DebugIdArtifactBundle`).

Every row is one bundle that contains a debug ID in a project, with an empty
value. Keys sort newest bundle first, so a prefix scan with a limit returns
the newest candidates. Rows are never deleted. They expire, and a newer upload
or renewal writes fresh ones.
"""

from __future__ import annotations

import functools
import uuid
from collections.abc import Collection
from datetime import UTC, datetime, timedelta

from django.conf import settings
from django.utils.module_loading import import_string

from sentry.models.artifactbundle import (
    ArtifactBundle,
    ProjectArtifactBundle,
    artifact_bundle_retention,
)
from sentry.utils.kvstore.abstract import KVStorage

# Every key in the shared KV table starts with "{use_case}/". The KV store does
# not enforce it yet. A central KV abstraction will require and add the prefix
# itself, so keys written now stay valid and this constant goes away then.
USE_CASE_PREFIX = "artifact_index/"
DEBUG_IDS = USE_CASE_PREFIX + "d/"

_U64_MAX = 2**64 - 1
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


@functools.cache
def get_store() -> KVStorage[str, bytes]:
    config = settings.SENTRY_ARTIFACT_INDEX_STORE
    return import_string(config["path"])(**config.get("options", {}))


def _inverted(value: int) -> str:
    # Keys sort ascending, so inverting puts the largest value first. The
    # padding keeps string order equal to numeric order.
    return f"{_U64_MAX - value:016x}"


def debug_id_key(
    organization_id: int,
    project_id: int,
    debug_id: str,
    date_last_modified: datetime,
    artifact_bundle_id: int,
) -> str:
    micros = (date_last_modified - _EPOCH) // timedelta(microseconds=1)
    return (
        f"{DEBUG_IDS}{organization_id}/{project_id}/{uuid.UUID(debug_id).hex}/"
        f"{_inverted(micros)}/{_inverted(artifact_bundle_id)}"
    )


def write_debug_ids(artifact_bundle: ArtifactBundle, debug_ids: Collection[str]) -> None:
    """
    Write a row for each debug ID in every project the bundle is linked to, at
    the bundle's current `date_last_modified`. Rows of older dates and removed
    links are left to expire.
    """
    date_last_modified = artifact_bundle.date_last_modified
    if date_last_modified is None:
        raise ValueError("artifact bundle has no date_last_modified")

    project_ids = list(
        ProjectArtifactBundle.objects.filter(artifact_bundle=artifact_bundle).values_list(
            "project_id", flat=True
        )
    )
    get_store().set_many(
        (
            (
                debug_id_key(
                    artifact_bundle.organization_id,
                    project_id,
                    debug_id,
                    date_last_modified,
                    artifact_bundle.id,
                ),
                b"",
            )
            for project_id in project_ids
            for debug_id in debug_ids
        ),
        ttl=artifact_bundle_retention(),
    )
