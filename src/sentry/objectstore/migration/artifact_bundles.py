from __future__ import annotations

import logging
import math
import random
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import uuid4

from django.conf import settings
from django.db import router, transaction
from django.utils import timezone
from objectstore_client import TimeToIdle

from sentry.conf.types.sentry_config import SentryMode
from sentry.models.artifactbundle import ArtifactBundle, artifact_bundle_retention
from sentry.models.files.file import File
from sentry.objectstore.migration.utils import (
    FilestoreIntegrityError,
    ObjectstoreIntegrityError,
    get_object_with_retry,
    sha1_stream,
    spool_and_validate_with_retry,
)
from sentry.utils.db import atomic_transaction
from sentry.utils.retries import ConditionalRetryPolicy, exponential_delay

logger = logging.getLogger(__name__)


def migrate_artifact_bundle(bundle: ArtifactBundle, delete_corrupt: bool = False) -> None:
    """Migrate one File-backed artifact bundle to Objectstore.

    A bundle whose legacy payload doesn't match its File record is logged, and deleted if
    ``delete_corrupt`` is set. Otherwise it is left as it is.
    Any other failure is raised after a few attempts.
    """

    def attempt() -> None:
        source_file_id = bundle.file_id
        if source_file_id is None or bundle.storage_path is not None:
            return

        # Self-hosted cleanup can use an installation-specific retention period.
        source_date = bundle.date_added if settings.SENTRY_MODE == SentryMode.SAAS else None
        expires_at = source_date + artifact_bundle_retention() if source_date is not None else None
        if expires_at is not None and expires_at <= timezone.now():
            return  # Leave expired bundles for normal cleanup.

        try:
            metadata = upload_and_verify(bundle, expires_at=expires_at)
        except FilestoreIntegrityError as error:
            deleted = (
                delete_corrupt_artifact_bundle(bundle.id, source_file_id=source_file_id)
                if delete_corrupt
                else False
            )
            logger.warning(
                "artifact_bundles.objectstore_migration.filestore_integrity_mismatch",
                extra={
                    "artifact_bundle_id": bundle.id,
                    "file_id": source_file_id,
                    "checksum": error.checksum,
                    "expected_checksum": error.expected_checksum,
                    "size": error.size,
                    "expected_size": error.expected_size,
                    "deleted": deleted,
                },
            )
            return
        if metadata is None:
            return

        # A lookup can renew the File-backed bundle while we copy it. Extend the verified
        # object outside the transaction before publishing it against the newer date.
        while not commit(
            bundle.id, metadata, source_file_id=source_file_id, source_date=source_date
        ):
            renewed = ArtifactBundle.objects.using(router.db_for_write(ArtifactBundle)).get_or_none(
                id=bundle.id, file_id=source_file_id, storage_path__isnull=True
            )
            if renewed is None:
                logger.warning(
                    "artifact_bundles.objectstore_migration.cutover_skipped",
                    extra={"artifact_bundle_id": bundle.id, "file_id": source_file_id},
                )
                return
            source_date = renewed.date_added
            renewed.get_objectstore_session().extend_expiry(
                metadata.storage_path, at=source_date + artifact_bundle_retention()
            )

    base_delay = exponential_delay(2)
    policy = ConditionalRetryPolicy(
        test_function=lambda attempt_number, _: attempt_number <= 3,
        delay_function=lambda n: random.uniform(base_delay(n), base_delay(n) * 2),
    )
    policy(attempt)


@dataclass(frozen=True)
class PostMigrationMetadata:
    storage_path: str
    checksum: str
    file_size: int


def upload_and_verify(
    bundle: ArtifactBundle, *, expires_at: datetime | None
) -> PostMigrationMetadata | None:
    """Read the File, write it to Objectstore, and verify the stored object.

    Return None if the bundle is already due for cleanup.

    Raises:
        FilestoreIntegrityError: The downloaded payload doesn't match the File record.
        ObjectstoreIntegrityError: The stored object doesn't match the File.
        Exception: I/O, network, or other failures during download, upload or verification.
    """
    file = bundle.file
    assert file is not None
    session = bundle.get_objectstore_session()

    recorded_checksum = file.checksum or None
    recorded_size = file.size
    tmp, local_checksum, local_size = spool_and_validate_with_retry(
        file,
        expected_checksum=recorded_checksum,
        expected_size=recorded_size,
    )
    expected_checksum = recorded_checksum if recorded_checksum is not None else local_checksum
    expected_size = recorded_size if recorded_size is not None else local_size

    try:
        expiration_policy = None
        key = f"legacy.{bundle.id}.{file.id}"
        if expires_at is not None:
            # Keep the same idle policy as new uploads, but start with only the remaining
            # lifetime. Lookup renewals can still extend the deadline by the full retention.
            # Compute it after spooling and round up because the client sends whole seconds.
            remaining = expires_at - timezone.now()
            if remaining <= timedelta(0):
                return None
            expiration_policy = TimeToIdle(timedelta(seconds=math.ceil(remaining.total_seconds())))
            # A late retry must not overwrite an already migrated and renewed object.
            key = f"{key}.{uuid4().hex}"

        storage_path = session.put(
            tmp,
            key=key,
            expiration_policy=expiration_policy,
            content_type="application/octet-stream",
        )
    finally:
        tmp.close()

    response = get_object_with_retry(session, storage_path)
    remote_checksum, remote_size = sha1_stream(response.payload)
    if remote_checksum != expected_checksum or remote_size != expected_size:
        try:
            session.delete(storage_path)
        except Exception:
            logger.exception(
                "artifact_bundles.objectstore_migration.unverified_object_delete_failed",
                extra={"artifact_bundle_id": bundle.id, "storage_path": storage_path},
            )
        raise ObjectstoreIntegrityError(
            f"Objectstore payload does not match File "
            f"(checksum={remote_checksum!r} expected={expected_checksum!r}, "
            f"size={remote_size} expected={expected_size})"
        )

    return PostMigrationMetadata(
        storage_path=storage_path,
        checksum=expected_checksum,
        file_size=expected_size,
    )


def commit(
    bundle_id: int,
    metadata: PostMigrationMetadata,
    *,
    source_file_id: int,
    source_date: datetime | None = None,
) -> bool:
    """Point the bundle to its Objectstore payload, and delete the legacy File once committed.

    Return False if the payload or the date used to calculate expiry has changed.
    """
    database = router.db_for_write(ArtifactBundle)
    with atomic_transaction(using=database):
        source = ArtifactBundle.objects.filter(
            id=bundle_id,
            file_id=source_file_id,
            storage_path__isnull=True,
        )
        if source_date is not None:
            source = source.filter(date_added=source_date)
        updated = source.update(
            storage_path=metadata.storage_path,
            checksum=metadata.checksum,
            file_size=metadata.file_size,
            file_id=None,
        )
        if not updated:
            return False

        transaction.on_commit(lambda: delete_legacy_file(source_file_id), using=database)
        return True


def delete_corrupt_artifact_bundle(bundle_id: int, *, source_file_id: int) -> bool:
    """Delete a bundle whose legacy payload is corrupt, unless it changed since it was read.

    This is a regular bundle deletion: it cascades to the bundle's associations and indexes, and
    deletes its File.
    """
    deleted, _ = ArtifactBundle.objects.filter(
        id=bundle_id,
        file_id=source_file_id,
        storage_path__isnull=True,
    ).delete()
    return deleted > 0


def delete_legacy_file(file_id: int) -> None:
    """Delete the File with the given ID, unless a bundle still references it."""
    try:
        # Deleting a File cascades to the bundles that reference it.
        if ArtifactBundle.objects.filter(file_id=file_id).exists():
            return

        file = File.objects.get_or_none(id=file_id)
        if file is not None:
            file.delete()
    except Exception:
        logger.exception(
            "artifact_bundles.objectstore_migration.file_delete_failed",
            extra={"file_id": file_id},
        )
