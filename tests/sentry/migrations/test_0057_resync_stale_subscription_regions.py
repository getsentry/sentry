from uuid import UUID, uuid4

from django.db.migrations.state import StateApps
from django.test import override_settings

from sentry.conf.types.uptime import UptimeRegionConfig
from sentry.testutils.cases import TestMigrations
from sentry.testutils.helpers.options import override_options
from sentry.uptime.config_producer import get_partition_keys
from sentry.uptime.subscriptions.regions import get_region_config
from sentry.utils import redis

REGIONS = [
    UptimeRegionConfig(slug="old-a", name="Old A", config_redis_key_prefix="a"),
    UptimeRegionConfig(slug="old-b", name="Old B", config_redis_key_prefix="old-b"),
    UptimeRegionConfig(slug="new-a", name="New A", config_redis_key_prefix="a"),
    UptimeRegionConfig(slug="new-b", name="New B", config_redis_key_prefix="b"),
]
CONFIGS = redis.redis_clusters.get_binary("default")


@override_settings(UPTIME_REGIONS=REGIONS)
class ResyncStaleSubscriptionRegionsTest(TestMigrations):
    app = "uptime"
    migrate_from = "0056_encrypt_uptime_subscription_headers_body"
    migrate_to = "0057_resync_stale_subscription_regions"

    def setUp(self) -> None:
        self.enterContext(
            override_options(
                {
                    "uptime.checker-regions-mode-override": {
                        "old-a": "inactive",
                        "old-b": "inactive",
                        "new-b": "shadow",
                    }
                }
            )
        )
        super().setUp()

    def setup_before_migration(self, apps: StateApps) -> None:
        UptimeSubscription = apps.get_model("uptime", "UptimeSubscription")
        UptimeSubscriptionRegion = apps.get_model("uptime", "UptimeSubscriptionRegion")

        def create(status: int, regions: dict[str, str]) -> int:
            subscription = UptimeSubscription.objects.create(
                url="https://example.com",
                url_domain="example",
                url_domain_suffix="com",
                interval_seconds=60,
                timeout_ms=1000,
                type="uptime_monitor",
                status=status,
                subscription_id=uuid4().hex,
            )
            for slug, mode in regions.items():
                UptimeSubscriptionRegion.objects.create(
                    uptime_subscription=subscription, region_slug=slug, mode=mode
                )
            return subscription.id

        self.stuck = create(0, {"old-a": "active", "old-b": "active"})
        self.partial = create(0, {"new-a": "active", "new-b": "active"})
        self.synced = create(0, {"new-a": "active", "new-b": "shadow"})
        self.disabled = create(4, {"old-a": "active", "old-b": "active"})

        stuck = UptimeSubscription.objects.get(id=self.stuck)
        self.stuck_subscription_id = stuck.subscription_id
        for slug in ("old-a", "old-b"):
            CONFIGS.hset(*self._config_field(slug), b"config")

    def _config_field(self, slug: str) -> tuple[str, str]:
        config = get_region_config(slug)
        assert config is not None
        subscription_id = UUID(self.stuck_subscription_id)
        config_key, _ = get_partition_keys(subscription_id, config)
        return config_key, subscription_id.hex

    def test_resyncs_regions(self) -> None:
        UptimeSubscription = self.apps.get_model("uptime", "UptimeSubscription")
        UptimeSubscriptionRegion = self.apps.get_model("uptime", "UptimeSubscriptionRegion")

        def state(subscription_id: int) -> tuple[int, dict[str, str]]:
            status = UptimeSubscription.objects.get(id=subscription_id).status
            regions = dict(
                UptimeSubscriptionRegion.objects.filter(
                    uptime_subscription_id=subscription_id
                ).values_list("region_slug", "mode")
            )
            return status, regions

        synced_regions = {"new-a": "active", "new-b": "shadow"}
        with self.subTest("stuck"):
            assert state(self.stuck) == (2, synced_regions)
        with self.subTest("partial"):
            assert state(self.partial) == (2, synced_regions)
        with self.subTest("synced"):
            assert state(self.synced) == (0, synced_regions)
        with self.subTest("disabled"):
            assert state(self.disabled) == (4, {"old-a": "active", "old-b": "active"})
        with self.subTest("configs"):
            # old-a shares new-a's store, so its config stays for new-a to overwrite.
            assert CONFIGS.hexists(*self._config_field("old-a"))
            assert not CONFIGS.hexists(*self._config_field("old-b"))
