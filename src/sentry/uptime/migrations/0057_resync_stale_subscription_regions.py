from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps
from django.db.models import Exists, OuterRef, Q

from sentry.new_migrations.migrations import CheckedMigration
from sentry.uptime.config_producer import produce_config_removal
from sentry.uptime.subscriptions.regions import get_active_regions, get_region_config

STATUS_ACTIVE = 0
STATUS_UPDATING = 2


def _store(region_slug: str) -> tuple[str, str] | None:
    config = get_region_config(region_slug)
    if config is None:
        return None
    return (config.config_redis_cluster, config.config_redis_key_prefix)


def resync_stale_subscription_regions(
    apps: StateApps, schema_editor: BaseDatabaseSchemaEditor
) -> None:
    """
    Region changes only sync when a result comes in, so an active subscription whose regions
    all stopped running never gets synced. Sync those here, and let subscription_checker
    publish the new configs.
    """
    UptimeSubscription = apps.get_model("uptime", "UptimeSubscription")
    UptimeSubscriptionRegion = apps.get_model("uptime", "UptimeSubscriptionRegion")

    active_modes = {r.slug: str(r.mode) for r in get_active_regions()}
    if not active_modes:
        return
    active_stores = {_store(slug) for slug in active_modes}

    active_regions = UptimeSubscriptionRegion.objects.filter(
        uptime_subscription__status=STATUS_ACTIVE
    )
    stale = Q()
    for slug, mode in active_modes.items():
        stale |= Q(region_slug=slug) & ~Q(mode=mode)
    stale_ids = set(
        active_regions.filter(stale | ~Q(region_slug__in=active_modes)).values_list(
            "uptime_subscription_id", flat=True
        )
    )
    for slug in active_modes:
        stale_ids.update(
            UptimeSubscription.objects.filter(status=STATUS_ACTIVE)
            .exclude(
                Exists(
                    UptimeSubscriptionRegion.objects.filter(
                        uptime_subscription_id=OuterRef("id"), region_slug=slug
                    )
                )
            )
            .values_list("id", flat=True)
        )

    for subscription in UptimeSubscription.objects.filter(
        id__in=stale_ids, status=STATUS_ACTIVE
    ).only("id", "subscription_id"):
        for region in UptimeSubscriptionRegion.objects.filter(
            uptime_subscription_id=subscription.id
        ).exclude(region_slug__in=active_modes):
            store = _store(region.region_slug)
            # An active region on the same store overwrites this config when it's published.
            if subscription.subscription_id and store is not None and store not in active_stores:
                produce_config_removal(region.region_slug, subscription.subscription_id)
            region.delete()
        for slug, mode in active_modes.items():
            UptimeSubscriptionRegion.objects.update_or_create(
                uptime_subscription_id=subscription.id,
                region_slug=slug,
                defaults={"mode": mode},
            )
        UptimeSubscription.objects.filter(id=subscription.id, status=STATUS_ACTIVE).update(
            status=STATUS_UPDATING
        )


class Migration(CheckedMigration):
    # This flag is used to mark that a migration shouldn't be automatically run in production.
    # This should only be used for operations where it's safe to run the migration after your
    # code has deployed. So this should not be used for most operations that alter the schema
    # of a table.
    # Here are some things that make sense to mark as post deployment:
    # - Large data migrations. Typically we want these to be run manually so that they can be
    #   monitored and not block the deploy for a long period of time while they run.
    # - Adding indexes to large tables. Since this can take a long time, we'd generally prefer to
    #   run this outside deployments so that we don't block them. Note that while adding an index
    #   is a schema change, it's completely safe to run the operation after the code has deployed.
    # Once deployed, run these manually via: https://develop.sentry.dev/database-migrations/#migration-deployment

    is_post_deployment = True

    dependencies = [
        ("uptime", "0056_encrypt_uptime_subscription_headers_body"),
    ]

    operations = [
        migrations.RunPython(
            resync_stale_subscription_regions,
            migrations.RunPython.noop,
            hints={"tables": ["uptime_uptimesubscription", "uptime_uptimesubscriptionregion"]},
        ),
    ]
