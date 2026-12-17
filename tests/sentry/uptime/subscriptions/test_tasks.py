from __future__ import annotations

import abc
import uuid
from collections.abc import Iterator, Mapping
from datetime import datetime, timedelta
from unittest import mock
from unittest.mock import patch
from uuid import UUID, uuid4

import msgpack
import pytest
from django.conf import settings
from django.test import override_settings
from django.utils import timezone
from redis import StrictRedis
from sentry_redis_tools.clients import RedisCluster

from sentry.conf.types.uptime import UptimeRegionConfig
from sentry.constants import ObjectStatus
from sentry.testutils.abstract import Abstract
from sentry.testutils.cases import UptimeTestCase
from sentry.testutils.helpers import override_options
from sentry.testutils.skips import requires_kafka
from sentry.uptime.config_drift import ConfigStore
from sentry.uptime.config_producer import get_partition_keys
from sentry.uptime.models import (
    SupportedHTTPMethodsLiteral,
    UptimeSubscription,
    UptimeSubscriptionRegion,
)
from sentry.uptime.subscriptions.regions import get_region_config
from sentry.uptime.subscriptions.tasks import (
    SUBSCRIPTION_STATUS_MAX_AGE,
    broken_monitor_checker,
    create_remote_uptime_subscription,
    delete_remote_uptime_subscription,
    repair_missing_configs,
    send_uptime_config_deletion,
    subscription_checker,
    sync_stale_subscription_regions,
    update_remote_uptime_subscription,
    uptime_subscription_to_check_config,
)
from sentry.uptime.types import UptimeMonitorMode
from sentry.utils import redis
from sentry.workflow_engine.types import DetectorPriorityLevel

pytestmark = [requires_kafka]


class ConfigPusherTestMixin(UptimeTestCase):
    __test__ = Abstract(__module__, __qualname__)

    def assert_redis_config(
        self,
        region: str,
        sub: UptimeSubscription,
        action: str | None,
        region_mode: UptimeSubscriptionRegion.RegionMode | None,
    ) -> None:
        region_config = get_region_config(region)
        assert region_config is not None
        cluster: RedisCluster[bytes] | StrictRedis[bytes] = redis.redis_clusters.get_binary(
            region_config.config_redis_cluster
        )

        assert sub.subscription_id is not None
        config_key, update_key = get_partition_keys(UUID(sub.subscription_id), region_config)
        if action == "upsert":
            config_bytes = cluster.hget(config_key, sub.subscription_id)
            assert config_bytes is not None
            assert region_mode is not None
            assert msgpack.unpackb(config_bytes) == uptime_subscription_to_check_config(
                sub, sub.subscription_id, region_mode
            )
        else:
            assert not cluster.hexists(config_key, sub.subscription_id)

        if action is None:
            assert not cluster.hexists(update_key, sub.subscription_id)
        else:
            update_bytes = cluster.hget(update_key, sub.subscription_id)
            assert update_bytes is not None
            assert msgpack.unpackb(update_bytes) == {
                "action": action,
                "subscription_id": sub.subscription_id,
            }


class BaseUptimeSubscriptionTaskTest(ConfigPusherTestMixin, metaclass=abc.ABCMeta):
    __test__ = Abstract(__module__, __qualname__)

    status_translations = {
        UptimeSubscription.Status.CREATING: "create",
        UptimeSubscription.Status.UPDATING: "update",
        UptimeSubscription.Status.DELETING: "delete",
    }

    @pytest.fixture(autouse=True)
    def _setup_metrics(self) -> Iterator[None]:
        with patch("sentry.uptime.subscriptions.tasks.metrics") as self.metrics:
            yield

    @abc.abstractproperty
    def expected_status(self) -> UptimeSubscription.Status:
        pass

    @abc.abstractmethod
    def task(self, uptime_subscription_id: int) -> None:
        pass

    def create_subscription(
        self, status: UptimeSubscription.Status, subscription_id: str | None = None
    ) -> UptimeSubscription:
        return self.create_uptime_subscription(
            status=status,
            type="something",
            subscription_id=subscription_id,
            url="http://sentry.io",
            interval_seconds=300,
            timeout_ms=500,
            region_slugs=["default"],
        )

    def test_no_subscription(self) -> None:
        self.task(12345)
        self.metrics.incr.assert_called_once_with(
            f"uptime.subscriptions.{self.status_translations[self.expected_status]}.subscription_does_not_exist",
            sample_rate=1.0,
        )

    def test_invalid_status(self) -> None:
        sub = self.create_subscription(
            UptimeSubscription.Status.ACTIVE, subscription_id=uuid.uuid4().hex
        )
        self.task(sub.id)
        self.metrics.incr.assert_called_once_with(
            f"uptime.subscriptions.{self.status_translations[self.expected_status]}.incorrect_status",
            sample_rate=1.0,
        )
        self.assert_redis_config("default", sub, None, None)


class CreateUptimeSubscriptionTaskTest(BaseUptimeSubscriptionTaskTest):
    expected_status = UptimeSubscription.Status.CREATING
    task = create_remote_uptime_subscription

    def test(self) -> None:
        sub = self.create_subscription(UptimeSubscription.Status.CREATING)
        create_remote_uptime_subscription(sub.id)
        sub.refresh_from_db()
        assert sub.status == UptimeSubscription.Status.ACTIVE.value
        assert sub.subscription_id is not None
        self.assert_redis_config(
            "default", sub, "upsert", UptimeSubscriptionRegion.RegionMode.ACTIVE
        )

    def test_with_regions(self) -> None:
        sub = self.create_uptime_subscription(
            status=UptimeSubscription.Status.CREATING, region_slugs=["default"]
        )
        create_remote_uptime_subscription(sub.id)
        sub.refresh_from_db()
        assert sub.status == UptimeSubscription.Status.ACTIVE.value
        assert sub.subscription_id is not None
        self.assert_redis_config(
            "default", sub, "upsert", UptimeSubscriptionRegion.RegionMode.ACTIVE
        )

    def test_multi_overlapping_regions(self) -> None:
        regions = [
            UptimeRegionConfig(
                slug="region1",
                name="Region 1",
                config_redis_cluster=settings.SENTRY_UPTIME_DETECTOR_CLUSTER,
                config_redis_key_prefix="r1",
            ),
            UptimeRegionConfig(
                slug="region2",
                name="Region 2",
                config_redis_cluster=settings.SENTRY_UPTIME_DETECTOR_CLUSTER,
                config_redis_key_prefix="r2",
            ),
            UptimeRegionConfig(
                slug="region3",
                name="Region 3",
                config_redis_cluster=settings.SENTRY_UPTIME_DETECTOR_CLUSTER,
                config_redis_key_prefix="r3",
            ),
        ]
        with override_settings(UPTIME_REGIONS=regions):
            # First subscription with regions 1 and 2
            sub1 = self.create_uptime_subscription(
                status=UptimeSubscription.Status.CREATING, region_slugs=["region1", "region2"]
            )
            create_remote_uptime_subscription(sub1.id)
            sub1.refresh_from_db()

            # Second subscription with regions 2 and 3
            sub2 = self.create_uptime_subscription(
                status=UptimeSubscription.Status.CREATING, region_slugs=["region2", "region3"]
            )
            create_remote_uptime_subscription(sub2.id)
            sub2.refresh_from_db()
            self.assert_redis_config(
                "region1", sub1, "upsert", UptimeSubscriptionRegion.RegionMode.ACTIVE
            )
            self.assert_redis_config(
                "region2", sub1, "upsert", UptimeSubscriptionRegion.RegionMode.ACTIVE
            )
            self.assert_redis_config(
                "region2", sub2, "upsert", UptimeSubscriptionRegion.RegionMode.ACTIVE
            )
            self.assert_redis_config(
                "region3", sub2, "upsert", UptimeSubscriptionRegion.RegionMode.ACTIVE
            )

    def test_active_shadow_regions(self) -> None:
        regions = [
            UptimeRegionConfig(
                slug="region1",
                name="Region 1",
                config_redis_cluster=settings.SENTRY_UPTIME_DETECTOR_CLUSTER,
                config_redis_key_prefix="r1",
            ),
            UptimeRegionConfig(
                slug="region2",
                name="Region 2",
                config_redis_cluster=settings.SENTRY_UPTIME_DETECTOR_CLUSTER,
                config_redis_key_prefix="r2",
            ),
            UptimeRegionConfig(
                slug="region3",
                name="Region 3",
                config_redis_cluster=settings.SENTRY_UPTIME_DETECTOR_CLUSTER,
                config_redis_key_prefix="r3",
            ),
        ]
        with (
            override_settings(UPTIME_REGIONS=regions),
            override_options(
                {
                    "uptime.checker-regions-mode-override": {
                        "region1": UptimeSubscriptionRegion.RegionMode.ACTIVE.value,
                        "region2": UptimeSubscriptionRegion.RegionMode.SHADOW.value,
                        "region3": UptimeSubscriptionRegion.RegionMode.ACTIVE.value,
                    }
                }
            ),
        ):
            # First subscription with regions 1 and 2
            sub1 = self.create_uptime_subscription(
                status=UptimeSubscription.Status.CREATING, region_slugs=["region1"]
            )
            self.create_uptime_subscription_region(
                sub1, "region2", UptimeSubscriptionRegion.RegionMode.SHADOW
            )
            create_remote_uptime_subscription(sub1.id)
            sub1.refresh_from_db()

            # Second subscription with regions 2 and 3
            sub2 = self.create_uptime_subscription(
                status=UptimeSubscription.Status.CREATING, region_slugs=["region3"]
            )
            self.create_uptime_subscription_region(
                sub2, "region2", UptimeSubscriptionRegion.RegionMode.SHADOW
            )
            create_remote_uptime_subscription(sub2.id)
            sub2.refresh_from_db()
            self.assert_redis_config(
                "region1", sub1, "upsert", UptimeSubscriptionRegion.RegionMode.ACTIVE
            )
            self.assert_redis_config(
                "region2", sub1, "upsert", UptimeSubscriptionRegion.RegionMode.SHADOW
            )
            self.assert_redis_config(
                "region2", sub2, "upsert", UptimeSubscriptionRegion.RegionMode.SHADOW
            )
            self.assert_redis_config(
                "region3", sub2, "upsert", UptimeSubscriptionRegion.RegionMode.ACTIVE
            )


class DeleteUptimeSubscriptionTaskTest(BaseUptimeSubscriptionTaskTest):
    expected_status = UptimeSubscription.Status.DELETING
    task = delete_remote_uptime_subscription

    def test(self) -> None:
        subscription_id = uuid4().hex
        sub = self.create_subscription(
            UptimeSubscription.Status.DELETING, subscription_id=subscription_id
        )
        delete_remote_uptime_subscription(sub.id)
        assert not UptimeSubscription.objects.filter(id=sub.id).exists()
        self.assert_redis_config("default", sub, "delete", None)

    def test_no_subscription_id(self) -> None:
        sub = self.create_subscription(UptimeSubscription.Status.DELETING)
        assert sub.subscription_id is None
        delete_remote_uptime_subscription(sub.id)
        assert not UptimeSubscription.objects.filter(id=sub.id).exists()

    def test_delete_with_regions(self) -> None:
        sub = self.create_uptime_subscription(
            status=UptimeSubscription.Status.DELETING,
            subscription_id=uuid4().hex,
            region_slugs=["default"],
        )
        delete_remote_uptime_subscription(sub.id)
        assert sub.subscription_id is not None
        self.assert_redis_config("default", sub, "delete", None)
        with pytest.raises(UptimeSubscription.DoesNotExist):
            sub.refresh_from_db()


class UptimeSubscriptionToCheckConfigTest(UptimeTestCase):
    def test_basic(self) -> None:
        sub = self.create_uptime_subscription(region_slugs=["default"])

        subscription_id = uuid4().hex
        assert uptime_subscription_to_check_config(
            sub, subscription_id, UptimeSubscriptionRegion.RegionMode.ACTIVE
        ) == {
            "subscription_id": subscription_id,
            "url": sub.url,
            "interval_seconds": sub.interval_seconds,
            "timeout_ms": sub.timeout_ms,
            "request_method": "GET",
            "request_headers": [],
            "trace_sampling": False,
            "capture_response_on_failure": True,
            "active_regions": ["default"],
            "assertion": None,
            "region_schedule_mode": "round_robin",
        }

    def test_request_fields(self) -> None:
        headers = [["hi", "bye"]]
        body = "some request body"
        method: SupportedHTTPMethodsLiteral = "POST"
        sub = self.create_uptime_subscription(
            method=method,
            headers=headers,
            body=body,
            trace_sampling=True,
            region_slugs=["default"],
        )
        sub.refresh_from_db()

        subscription_id = uuid4().hex
        assert uptime_subscription_to_check_config(
            sub, subscription_id, UptimeSubscriptionRegion.RegionMode.ACTIVE
        ) == {
            "subscription_id": subscription_id,
            "url": sub.url,
            "interval_seconds": sub.interval_seconds,
            "timeout_ms": sub.timeout_ms,
            "request_method": method,
            "request_headers": headers,
            "request_body": body,
            "trace_sampling": True,
            "capture_response_on_failure": True,
            "active_regions": ["default"],
            "assertion": None,
            "region_schedule_mode": "round_robin",
        }

    def test_no_regions(self) -> None:
        sub = self.create_uptime_subscription()
        subscription_id = uuid4().hex
        assert uptime_subscription_to_check_config(
            sub, subscription_id, UptimeSubscriptionRegion.RegionMode.ACTIVE
        ) == {
            "subscription_id": subscription_id,
            "url": sub.url,
            "interval_seconds": sub.interval_seconds,
            "timeout_ms": sub.timeout_ms,
            "request_method": "GET",
            "request_headers": [],
            "trace_sampling": False,
            "capture_response_on_failure": True,
            "active_regions": [],
            "assertion": None,
            "region_schedule_mode": "round_robin",
        }

    def test_capture_response_disabled(self) -> None:
        sub = self.create_uptime_subscription(region_slugs=["default"])
        sub.update(capture_response_on_failure=False)

        subscription_id = uuid4().hex
        assert uptime_subscription_to_check_config(
            sub, subscription_id, UptimeSubscriptionRegion.RegionMode.ACTIVE
        ) == {
            "subscription_id": subscription_id,
            "url": sub.url,
            "interval_seconds": sub.interval_seconds,
            "timeout_ms": sub.timeout_ms,
            "request_method": "GET",
            "request_headers": [],
            "trace_sampling": False,
            "capture_response_on_failure": False,
            "active_regions": ["default"],
            "region_schedule_mode": "round_robin",
            "assertion": None,
        }

    def test_region_mode(self) -> None:
        sub = self.create_uptime_subscription(region_slugs=["default"])

        subscription_id = uuid4().hex
        assert uptime_subscription_to_check_config(
            sub, subscription_id, UptimeSubscriptionRegion.RegionMode.ACTIVE
        )["active_regions"] == ["default"]

        assert (
            uptime_subscription_to_check_config(
                sub, subscription_id, UptimeSubscriptionRegion.RegionMode.SHADOW
            )["active_regions"]
            == []
        )

        self.create_uptime_subscription_region(
            sub, "shadow_slug", UptimeSubscriptionRegion.RegionMode.SHADOW
        )

        assert uptime_subscription_to_check_config(
            sub, subscription_id, UptimeSubscriptionRegion.RegionMode.ACTIVE
        )["active_regions"] == ["default"]

        assert uptime_subscription_to_check_config(
            sub, subscription_id, UptimeSubscriptionRegion.RegionMode.SHADOW
        )["active_regions"] == ["shadow_slug"]


class SendUptimeConfigDeletionTest(ConfigPusherTestMixin):
    def test_with_region(self) -> None:
        subscription_id = uuid4().hex
        region_slug = "default"
        send_uptime_config_deletion(region_slug, subscription_id)
        self.assert_redis_config(
            region_slug, UptimeSubscription(subscription_id=subscription_id), "delete", None
        )


class SubscriptionCheckerTest(UptimeTestCase):
    def test_create_update_delete(self) -> None:
        for status in (
            UptimeSubscription.Status.CREATING,
            UptimeSubscription.Status.UPDATING,
            UptimeSubscription.Status.DELETING,
        ):
            sub = self.create_uptime_subscription(
                status=status,
                date_updated=timezone.now() - (SUBSCRIPTION_STATUS_MAX_AGE * 2),
                url=f"http://sentry{status}.io",
                region_slugs=["default"],
            )
            sub_new = self.create_uptime_subscription(
                status=status, date_updated=timezone.now(), url=f"http://santry{status}.io"
            )
            with self.tasks():
                subscription_checker()
            if status == UptimeSubscription.Status.DELETING:
                with pytest.raises(UptimeSubscription.DoesNotExist):
                    sub.refresh_from_db()
                sub_new.refresh_from_db()
                assert sub_new.status == status.value
                assert sub_new.subscription_id is None
            else:
                sub.refresh_from_db()
                assert sub.status == UptimeSubscription.Status.ACTIVE.value
                assert sub.subscription_id is not None
                sub_new.refresh_from_db()
                assert sub_new.status == status.value
                assert sub_new.subscription_id is None


class SyncStaleSubscriptionRegionsTest(ConfigPusherTestMixin):
    def test_syncs_stale_regions(self) -> None:
        cluster = settings.SENTRY_UPTIME_DETECTOR_CLUSTER
        regions = [
            UptimeRegionConfig(
                slug="old", name="Old", config_redis_cluster=cluster, config_redis_key_prefix="o"
            ),
            UptimeRegionConfig(
                slug="new-a",
                name="New A",
                config_redis_cluster=cluster,
                config_redis_key_prefix="a",
            ),
            UptimeRegionConfig(
                slug="new-b",
                name="New B",
                config_redis_cluster=cluster,
                config_redis_key_prefix="b",
            ),
        ]
        active = UptimeSubscriptionRegion.RegionMode.ACTIVE
        shadow = UptimeSubscriptionRegion.RegionMode.SHADOW
        with (
            override_settings(UPTIME_REGIONS=regions),
            override_options(
                {
                    "uptime.checker-regions-mode-override": {
                        "old": UptimeSubscriptionRegion.RegionMode.INACTIVE.value,
                        "new-b": shadow.value,
                    }
                }
            ),
        ):

            def create(
                status: UptimeSubscription.Status,
                region_modes: Mapping[str, UptimeSubscriptionRegion.RegionMode],
            ) -> UptimeSubscription:
                sub = self.create_uptime_subscription(
                    status=status, subscription_id=uuid4().hex, url=f"http://{uuid4().hex}.io"
                )
                for slug, mode in region_modes.items():
                    self.create_uptime_subscription_region(sub, slug, mode)
                return sub

            synced_modes = {"new-a": active, "new-b": shadow}
            stuck = create(UptimeSubscription.Status.ACTIVE, {"old": active})
            wrong_mode = create(
                UptimeSubscription.Status.ACTIVE, {"new-a": active, "new-b": active}
            )
            missing = create(UptimeSubscription.Status.ACTIVE, {"new-a": active})
            synced = create(UptimeSubscription.Status.ACTIVE, synced_modes)
            disabled = create(UptimeSubscription.Status.DISABLED, {"old": active})

            with self.tasks():
                sync_stale_subscription_regions()

            def region_modes(sub: UptimeSubscription) -> dict[str, str]:
                return dict(sub.regions.values_list("region_slug", "mode"))

            for sub in (stuck, wrong_mode, missing):
                with self.subTest(url=sub.url):
                    sub.refresh_from_db()
                    assert sub.status == UptimeSubscription.Status.ACTIVE.value
                    assert region_modes(sub) == synced_modes
                    self.assert_redis_config("new-a", sub, "upsert", active)
                    self.assert_redis_config("new-b", sub, "upsert", shadow)
            self.assert_redis_config("old", stuck, "delete", None)

            synced.refresh_from_db()
            assert region_modes(synced) == synced_modes
            self.assert_redis_config("new-a", synced, None, None)

            disabled.refresh_from_db()
            assert disabled.status == UptimeSubscription.Status.DISABLED.value
            assert region_modes(disabled) == {"old": active}


class UpdateUptimeSubscriptionTaskTest(BaseUptimeSubscriptionTaskTest):
    task = update_remote_uptime_subscription
    expected_status = UptimeSubscription.Status.UPDATING

    def test_update(self) -> None:
        sub = self.create_uptime_subscription(
            status=UptimeSubscription.Status.UPDATING, region_slugs=["default"]
        )
        update_remote_uptime_subscription(sub.id)

        sub.refresh_from_db()
        assert sub.status == UptimeSubscription.Status.ACTIVE.value

        # Verify config was sent to the region
        self.assert_redis_config(
            "default", sub, "upsert", UptimeSubscriptionRegion.RegionMode.ACTIVE
        )

    def test_invalid_status(self) -> None:
        sub = self.create_subscription(
            UptimeSubscription.Status.DELETING, subscription_id=uuid.uuid4().hex
        )
        self.task(sub.id)
        self.metrics.incr.assert_called_once_with(
            f"uptime.subscriptions.{self.status_translations[self.expected_status]}.incorrect_status",
            sample_rate=1.0,
        )
        self.assert_redis_config("default", sub, None, None)

    def test_region_filter(self) -> None:
        regions = [
            UptimeRegionConfig(
                slug="region1",
                name="Region 1",
                config_redis_cluster=settings.SENTRY_UPTIME_DETECTOR_CLUSTER,
                config_redis_key_prefix="r1",
            ),
            UptimeRegionConfig(
                slug="region2",
                name="Region 2",
                config_redis_cluster=settings.SENTRY_UPTIME_DETECTOR_CLUSTER,
                config_redis_key_prefix="r2",
            ),
        ]
        with override_settings(UPTIME_REGIONS=regions):
            sub = self.create_uptime_subscription(
                status=UptimeSubscription.Status.ACTIVE,
                subscription_id=uuid.uuid4().hex,
                region_slugs=["region1", "region2"],
            )
            update_remote_uptime_subscription(sub.id, region_slugs=["region1"])

            sub.refresh_from_db()
            assert sub.status == UptimeSubscription.Status.ACTIVE.value
            self.assert_redis_config(
                "region1", sub, "upsert", UptimeSubscriptionRegion.RegionMode.ACTIVE
            )
            self.assert_redis_config("region2", sub, None, None)

    def test_region_filter_keeps_updating_status(self) -> None:
        sub = self.create_uptime_subscription(
            status=UptimeSubscription.Status.UPDATING,
            subscription_id=uuid.uuid4().hex,
            region_slugs=["default"],
        )
        update_remote_uptime_subscription(sub.id, region_slugs=["default"])

        sub.refresh_from_db()
        assert sub.status == UptimeSubscription.Status.UPDATING.value
        self.assert_redis_config(
            "default", sub, "upsert", UptimeSubscriptionRegion.RegionMode.ACTIVE
        )

    def test_region_filter_skips_row_without_subscription_id(self) -> None:
        # The filtered path never writes the row, so a minted id would reach Redis only.
        sub = self.create_subscription(UptimeSubscription.Status.ACTIVE, subscription_id=None)

        with patch("sentry.uptime.subscriptions.tasks.produce_config") as produce_config:
            update_remote_uptime_subscription(sub.id, region_slugs=["default"])

        produce_config.assert_not_called()
        sub.refresh_from_db()
        assert sub.subscription_id is None


REPAIR_REGIONS = [
    UptimeRegionConfig(slug="a1", name="A1", config_redis_key_prefix="a"),
    UptimeRegionConfig(slug="a2", name="A2", config_redis_key_prefix="a"),
]
STORE_A = ConfigStore(cluster="default", key_prefix="a", region_slugs=frozenset({"a1", "a2"}))


@override_settings(UPTIME_REGIONS=REPAIR_REGIONS)
class RepairMissingConfigsTest(ConfigPusherTestMixin):
    @pytest.fixture(autouse=True)
    def _setup_delay(self) -> Iterator[None]:
        with patch.object(update_remote_uptime_subscription, "delay") as self.delay:
            yield

    def test_limit(self) -> None:
        sids = [uuid4().hex for _ in range(3)]
        for sid in sids:
            self.create_uptime_subscription(subscription_id=sid, region_slugs=["a1"])

        assert repair_missing_configs(STORE_A, sids, limit=2) == 2

        assert self.delay.call_count == 2

    def test_metrics_count_republished_not_attempted(self) -> None:
        sid = uuid4().hex
        self.create_uptime_subscription(subscription_id=sid, region_slugs=["a1"])
        deleted_since_sweep = uuid4().hex

        with patch("sentry.uptime.subscriptions.tasks.metrics") as metrics:
            assert repair_missing_configs(STORE_A, {sid, deleted_since_sweep}) == 1

        assert metrics.incr.mock_calls == [
            mock.call(
                "uptime.config_repair.queued",
                amount=1,
                tags={"cluster": "default"},
                sample_rate=1.0,
            ),
            mock.call(
                "uptime.config_repair.skipped",
                amount=1,
                tags={"cluster": "default"},
                sample_rate=1.0,
            ),
        ]

    def test_disabled_at_publish_time_not_republished(self) -> None:
        # Disabled after the sweep read it as ACTIVE, so the repair sees the newer status.
        sid = uuid4().hex
        sub = self.create_uptime_subscription(
            subscription_id=sid, status=UptimeSubscription.Status.DISABLED, region_slugs=["a1"]
        )

        with patch("sentry.uptime.subscriptions.tasks.metrics") as metrics:
            repair_missing_configs(STORE_A, {sid})

        self.delay.assert_not_called()
        metrics.incr.assert_any_call(
            "uptime.config_repair.skipped", amount=1, tags={"cluster": "default"}, sample_rate=1.0
        )
        self.assert_redis_config("a1", sub, None, None)


class BrokenMonitorCheckerTest(UptimeTestCase):
    def test(self) -> None:
        self.run_test(
            mode=UptimeMonitorMode.AUTO_DETECTED_ACTIVE,
            detector_state=DetectorPriorityLevel.HIGH,
            update_date=timezone.now() - timedelta(days=8),
            expected_status=ObjectStatus.DISABLED,
            expected_priority_level=DetectorPriorityLevel.OK,
        )

    def test_manual(self) -> None:
        self.run_test(
            mode=UptimeMonitorMode.MANUAL,
            detector_state=DetectorPriorityLevel.HIGH,
            update_date=timezone.now() - timedelta(days=8),
            expected_status=ObjectStatus.ACTIVE,
            expected_priority_level=DetectorPriorityLevel.HIGH,
        )

    def test_auto_young(self) -> None:
        self.run_test(
            mode=UptimeMonitorMode.AUTO_DETECTED_ACTIVE,
            detector_state=DetectorPriorityLevel.HIGH,
            update_date=timezone.now() - timedelta(days=4),
            expected_status=ObjectStatus.ACTIVE,
            expected_priority_level=DetectorPriorityLevel.HIGH,
        )

    def test_auto_not_failed(self) -> None:
        self.run_test(
            mode=UptimeMonitorMode.AUTO_DETECTED_ACTIVE,
            detector_state=DetectorPriorityLevel.OK,
            update_date=timezone.now() - timedelta(days=8),
            expected_status=ObjectStatus.ACTIVE,
            expected_priority_level=DetectorPriorityLevel.OK,
        )

    def test_already_disabled(self) -> None:
        """Test that already disabled detectors are not processed"""
        detector = self.create_uptime_detector(
            mode=UptimeMonitorMode.AUTO_DETECTED_ACTIVE,
            detector_state=DetectorPriorityLevel.HIGH,
            enabled=False,
        )

        # Update the detector state date to simulate an old failure
        detector_state = detector.detectorstate_set.first()
        assert detector_state is not None
        detector_state.update(date_updated=timezone.now() - timedelta(days=8))

        with (
            self.tasks(),
            mock.patch(
                "sentry.uptime.subscriptions.subscriptions.disable_uptime_detector"
            ) as mock_disable,
        ):
            broken_monitor_checker()
            # Should not be called since detector is already disabled
            mock_disable.assert_not_called()

    def test_handle_disable_detector_exceptions(self) -> None:
        detector = self.create_uptime_detector(
            mode=UptimeMonitorMode.AUTO_DETECTED_ACTIVE,
            detector_state=DetectorPriorityLevel.HIGH,
        )

        # Update the detector state date to simulate an old failure
        detector_state = detector.detectorstate_set.first()
        assert detector_state is not None
        detector_state.update(date_updated=timezone.now() - timedelta(days=8))

        with (
            self.tasks(),
            mock.patch(
                "sentry.uptime.subscriptions.subscriptions.disable_uptime_detector",
                side_effect=Exception("Test exception"),
            ),
            mock.patch("sentry.uptime.subscriptions.tasks.logger") as logger,
        ):
            # Does not raise
            broken_monitor_checker()
            logger.exception.assert_called_once()

    def run_test(
        self,
        mode: UptimeMonitorMode,
        detector_state: DetectorPriorityLevel,
        update_date: datetime,
        expected_status: int,
        expected_priority_level: DetectorPriorityLevel,
    ) -> None:
        detector = self.create_uptime_detector(
            mode=mode,
            detector_state=detector_state,
        )

        # Update detector state date to match the test scenario
        state = detector.detectorstate_set.first()
        assert state is not None
        state.update(date_updated=update_date)

        with self.tasks():
            broken_monitor_checker()

        detector.refresh_from_db()
        if expected_status == ObjectStatus.ACTIVE:
            assert detector.enabled
        else:
            assert not detector.enabled

        state = detector.detectorstate_set.first()
        assert state is not None
        assert state.priority_level == expected_priority_level
        if expected_priority_level == DetectorPriorityLevel.HIGH:
            assert state.is_triggered
        else:
            assert not state.is_triggered
