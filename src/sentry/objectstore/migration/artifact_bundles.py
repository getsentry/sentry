from __future__ import annotations

import logging
import random
from dataclasses import dataclass

from django.db import router, transaction

from sentry.models.artifactbundle import ArtifactBundle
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

        try:
            metadata = upload_and_verify(bundle)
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
        commit(bundle.id, metadata, source_file_id=source_file_id)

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


def upload_and_verify(bundle: ArtifactBundle) -> PostMigrationMetadata:
    """Read the File, write it to Objectstore, and verify the stored object.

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
        storage_path = session.put(
            tmp,
            # Retries overwrite the same object. The File ID keeps the key distinct from the one of
            # a previous payload, which is deleted when a re-upload replaces it.
            key=f"legacy.{bundle.id}.{file.id}",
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


def commit(bundle_id: int, metadata: PostMigrationMetadata, *, source_file_id: int) -> None:
    """Point the bundle to its Objectstore payload, and delete the legacy File once committed.

    Does nothing if the bundle's payload changed since it was read, as a re-upload replaces it.
    """
    database = router.db_for_write(ArtifactBundle)
    with atomic_transaction(using=database):
        updated = ArtifactBundle.objects.filter(
            id=bundle_id,
            file_id=source_file_id,
            storage_path__isnull=True,
        ).update(
            storage_path=metadata.storage_path,
            checksum=metadata.checksum,
            file_size=metadata.file_size,
            file_id=None,
        )
        if not updated:
            logger.warning(
                "artifact_bundles.objectstore_migration.cutover_skipped",
                extra={"artifact_bundle_id": bundle_id, "file_id": source_file_id},
            )
            return

        transaction.on_commit(lambda: delete_legacy_file(source_file_id), using=database)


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
