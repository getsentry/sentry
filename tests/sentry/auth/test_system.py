from collections.abc import Iterator
from unittest.mock import patch

import pytest

from sentry import options
from sentry.auth.system import (
    SYSTEM_TOKEN_TTL_SECONDS,
    SystemToken,
    clear_system_token_cache,
    get_system_token,
    is_system_auth,
)
from sentry.testutils.cases import TestCase
from sentry.testutils.pytest.fixtures import django_db_all
from sentry.testutils.silo import control_silo_test


@pytest.fixture(autouse=True)
def system_token_cache() -> Iterator[None]:
    clear_system_token_cache()
    yield
    clear_system_token_cache()


@control_silo_test
class TestSystemAuth(TestCase):
    def test_is_system_auth(self) -> None:
        token = SystemToken()
        assert is_system_auth(token)
        assert not is_system_auth({})


@django_db_all
@control_silo_test
def test_system_token_state() -> None:
    options.delete("sentry:system-token")
    try:
        with patch(
            "sentry.auth.system.secrets.token_hex", return_value="generated-system-token"
        ) as generate:
            assert get_system_token() == "generated-system-token"
            assert get_system_token() == "generated-system-token"
        generate.assert_called_once_with()
        row = options.default_store.model.objects.get(key="sentry:system-token")
        assert row.value == "generated-system-token"
        assert row.last_updated_by == options.UpdateChannel.APPLICATION.value
    finally:
        options.delete("sentry:system-token")


@django_db_all
@control_silo_test
def test_system_token_preserves_existing_value() -> None:
    options.default_store.set_store(
        options.default_manager.lookup_key("sentry:system-token"),
        "existing-system-token",
        channel=options.UpdateChannel.UNKNOWN,
    )
    options.default_store.delete_cache(options.default_manager.lookup_key("sentry:system-token"))
    try:
        with patch("sentry.auth.system.secrets.token_hex", side_effect=AssertionError):
            assert get_system_token() == "existing-system-token"
        row = options.default_store.model.objects.get(key="sentry:system-token")
        assert row.value == "existing-system-token"
    finally:
        options.delete("sentry:system-token")


@django_db_all
@control_silo_test
def test_system_token_is_reread_after_ttl() -> None:
    options.set("sentry:system-token", "first-token", channel=options.UpdateChannel.APPLICATION)
    try:
        with patch("sentry.auth.system.time.monotonic", return_value=1000.0):
            assert get_system_token() == "first-token"
        options.set(
            "sentry:system-token", "second-token", channel=options.UpdateChannel.APPLICATION
        )
        with patch(
            "sentry.auth.system.time.monotonic",
            return_value=1000.0 + SYSTEM_TOKEN_TTL_SECONDS - 1,
        ):
            assert get_system_token() == "first-token"
        with patch(
            "sentry.auth.system.time.monotonic", return_value=1000.0 + SYSTEM_TOKEN_TTL_SECONDS
        ):
            assert get_system_token() == "second-token"
    finally:
        options.delete("sentry:system-token")
