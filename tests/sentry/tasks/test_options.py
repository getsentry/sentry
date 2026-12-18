from collections.abc import Callable
from datetime import timedelta
from unittest.mock import MagicMock, PropertyMock, patch

import pytest
from django.test import override_settings

from sentry import options
from sentry.options import UnknownOption, default_manager, default_store
from sentry.silo.base import SiloMode
from sentry.tasks.options import sync_options, sync_options_control
from sentry.testutils.cases import TestCase
from sentry.testutils.silo import all_silo_test


@pytest.mark.parametrize(
    ("silo", "sync"),
    [(SiloMode.CELL, sync_options), (SiloMode.CONTROL, sync_options_control)],
    ids=["cell", "control"],
)
@override_settings(SENTRY_SELF_HOSTED=False)
def test_saas_option_cache_repair_skips_store(silo: SiloMode, sync: Callable[[], None]) -> None:
    with (
        override_settings(SILO_MODE=silo.value),
        patch.object(
            type(default_store),
            "model",
            new_callable=PropertyMock,
            side_effect=AssertionError("SaaS cache repair accessed the legacy options model"),
        ) as model,
    ):
        sync()

    model.assert_not_called()


@all_silo_test
class SyncOptionsTest(TestCase):
    _TEST_KEY = "foo"

    def tearDown(self) -> None:
        super().tearDown()
        try:
            default_manager.unregister(self._TEST_KEY)
        except UnknownOption:
            pass

    def test_task_persistent_name(self) -> None:
        assert sync_options.name == "sentry.tasks.options.sync_options"

    @patch.object(default_store, "set_cache")
    def test_simple(self, mock_set_cache: MagicMock) -> None:
        default_manager.register(self._TEST_KEY)
        option = default_store.model.objects.create(key=self._TEST_KEY, value="bar")
        sync_options(cutoff=60)

        assert mock_set_cache.called
        mock_set_cache.reset_mock()

        option.update(last_updated=option.last_updated - timedelta(days=1))

        sync_options(cutoff=60)

        assert not mock_set_cache.called

    def test_repairs_application_state_cache(self) -> None:
        options.set("sentry:system-token", "existing-system-token")
        key = options.default_manager.lookup_key("sentry:system-token")
        default_store.delete_cache(key)

        sync_options(cutoff=60)

        with patch.object(default_store, "get_store", side_effect=AssertionError):
            assert options.get("sentry:system-token") == "existing-system-token"
        assert default_store.cache is not None
        assert default_store.cache.get(key.cache_key) == "existing-system-token"
