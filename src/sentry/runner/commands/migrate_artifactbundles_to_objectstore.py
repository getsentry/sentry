from __future__ import annotations

import click

from sentry.runner.decorators import configuration


@click.command("migrate_artifactbundles_to_objectstore")
@configuration
def migrate_artifactbundles_to_objectstore() -> None:
    """Migrate legacy File-backed artifact bundles to Objectstore.

    Offline, single-process walk used by self-hosted installs (e.g. from
    ``install.sh``). SaaS uses the sharded taskworker migration instead.
    """
    from sentry.debug_files.artifact_bundle_objectstore_migration.utils import (
        migrate_artifact_bundle,
    )
    from sentry.models.artifactbundle import ArtifactBundle

    click.echo("Migrating artifact bundles from Filestore to Objectstore...")

    total = 0
    queryset = (
        ArtifactBundle.objects.filter(file_id__isnull=False).select_related("file").order_by("-id")
    )
    for bundle in queryset.iterator():
        click.echo(f"Migrating artifact bundle {bundle.id}...")
        migrate_artifact_bundle(bundle)
        total += 1

    click.echo(f"Migrated {total} artifact bundle(s).")
