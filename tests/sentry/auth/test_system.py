from unittest.mock import patch

from django.test import override_settings

from sentry import options
from sentry.auth.system import SystemToken, get_system_token, is_system_auth
from sentry.testutils.cases import TestCase
from sentry.testutils.pytest.fixtures import django_db_all
from sentry.testutils.silo import control_silo_test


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
def test_configured_system_token_replaces_stored_token() -> None:
    options.set("sentry:system-token", "stored-token", channel=options.UpdateChannel.APPLICATION)
    try:
        with override_settings(SENTRY_SYSTEM_TOKEN="configured-token"):
            assert get_system_token() == "configured-token"
    finally:
        options.delete("sentry:system-token")


@django_db_all
@control_silo_test
def test_configured_system_token_does_not_create_stored_token() -> None:
    options.delete("sentry:system-token")
    with (
        override_settings(SENTRY_SYSTEM_TOKEN="configured-token"),
        patch("sentry.auth.system.secrets.token_hex", side_effect=AssertionError),
    ):
        assert get_system_token() == "configured-token"
    assert not options.default_store.model.objects.filter(key="sentry:system-token").exists()
