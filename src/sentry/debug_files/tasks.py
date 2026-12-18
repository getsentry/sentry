from taskbroker_client.retry import Retry

from sentry import options
from sentry.silo.base import SiloMode
from sentry.tasks.base import instrumented_task
from sentry.taskworker.namespaces import attachments_tasks


@instrumented_task(
    name="sentry.debug_files.tasks.backfill_artifact_bundle_db_indexing",
    namespace=attachments_tasks,
    processing_deadline_duration=20,
)
def backfill_artifact_bundle_db_indexing(organization_id: int, release: str, dist: str) -> None:
    from .artifact_bundles import backfill_artifact_bundle_db_indexing as do_backfill

    do_backfill(organization_id, release, dist)


@instrumented_task(
    name="sentry.debug_files.tasks.write_artifact_bundle_debug_ids",
    namespace=attachments_tasks,
    # Retries are a minute apart, so together they outlast a short outage of the KV store.
    retry=Retry(times=5, delay=60, on=(Exception,)),
    processing_deadline_duration=60 * 5,
    silo_mode=SiloMode.CELL,
)
def write_artifact_bundle_debug_ids(artifact_bundle_id: int, **kwargs: object) -> None:
    """
    Writes a bundle's debug IDs to the artifact index after the write during
    assembly failed. The assemble task no longer has the archive, so this
    reads the debug IDs from the stored bundle.
    """
    from sentry.debug_files.artifact_index import write_debug_ids
    from sentry.models.artifactbundle import ArtifactBundle, ArtifactBundleArchive

    if not options.get("sourcemaps.artifact-bundles.kv-write-debug-ids"):
        return

    try:
        artifact_bundle = ArtifactBundle.objects.get(id=artifact_bundle_id)
    except ArtifactBundle.DoesNotExist:
        return

    with ArtifactBundleArchive(artifact_bundle.get_file()) as archive:
        write_debug_ids(artifact_bundle, archive.get_all_debug_ids())
