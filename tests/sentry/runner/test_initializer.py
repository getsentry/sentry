import copy
import types
from pathlib import Path
from unittest.mock import Mock, patch

import pytest
from _pytest._py.path import LocalPath
from django.core.cache import caches
from django.test import override_settings

from sentry.conf.server import DEAD, SENTRY_EMAIL_BACKEND_ALIASES
from sentry.hybridcloud.models.outbox import CellOutboxBase
from sentry.issues.models.groupactionlogoutbox import GroupActionLogOutbox
from sentry.mail.notifications import get_subject_with_prefix
from sentry.notifications.notifications.base import ProjectNotification
from sentry.options import default_store
from sentry.runner.initializer import (
    ConfigurationError,
    apply_legacy_settings,
    bind_cache_to_option_store,
    bootstrap_options,
    remove_self_hosted_only_schedules,
    validate_options,
    validate_outbox_config,
)
from sentry.utils.email.backend import get_mail_backend
from sentry.utils.warnings import DeprecatedSettingWarning


@pytest.fixture
def settings() -> types.SimpleNamespace:
    return types.SimpleNamespace(
        TIME_ZONE="UTC",
        ALLOWED_HOSTS=[],
        SENTRY_FEATURES={},
        SENTRY_OPTIONS={},
        SENTRY_DEFAULT_OPTIONS={},
        SENTRY_EMAIL_BACKEND_ALIASES={"dummy": "alias-for-dummy"},
        SENTRY_SELF_HOSTED=False,
        SENTRY_SINGLE_ORGANIZATION=False,
        SENTRY_GITHUB_APP_CLIENT_ID="",
        SENTRY_GITHUB_APP_CLIENT_SECRET="",
    )


@pytest.fixture
def config_yml(tmpdir: LocalPath) -> Path:
    return Path(tmpdir.join(Path("config.yml")))


def _assert_settings_warnings(
    warninfo: pytest.WarningsRecorder, expected: set[tuple[str, str]]
) -> None:
    actual = set()
    for w in warninfo:
        assert isinstance(w.message, DeprecatedSettingWarning)
        actual.add((w.message.setting, w.message.replacement))
    assert actual == expected


def test_bootstrap_options_simple(settings: types.SimpleNamespace, config_yml: Path) -> None:
    "Config options are specified in both places, but config.yml should prevail"
    settings.SECRET_KEY = "xxx"
    settings.EMAIL_BACKEND = "xxx"
    settings.EMAIL_HOST = "xxx"
    settings.EMAIL_PORT = 6969
    settings.EMAIL_HOST_USER = "xxx"
    settings.EMAIL_HOST_PASSWORD = "xxx"
    settings.EMAIL_USE_TLS = False
    settings.EMAIL_USE_SSL = False
    settings.SERVER_EMAIL = "xxx"
    settings.EMAIL_SUBJECT_PREFIX = "xxx"
    settings.SENTRY_OPTIONS = {"something.else": True}

    config_yml.write_text(
        """\
foo.bar: my-foo-bar
system.secret-key: my-system-secret-key
mail.backend: my-mail-backend
mail.host: my-mail-host
mail.port: 123
mail.username: my-mail-username
mail.password: my-mail-password
mail.use-tls: true
mail.use-ssl: false
mail.from: my-mail-from
mail.subject-prefix: my-mail-subject-prefix
""",
        encoding="utf-8",
    )

    bootstrap_options(settings, str(config_yml))
    assert settings.SENTRY_OPTIONS == {
        "something.else": True,
        "foo.bar": "my-foo-bar",
        "system.secret-key": "my-system-secret-key",
        "mail.backend": "my-mail-backend",
        "mail.host": "my-mail-host",
        "mail.port": 123,
        "mail.username": "my-mail-username",
        "mail.password": "my-mail-password",
        "mail.use-tls": True,
        "mail.use-ssl": False,
        "mail.from": "my-mail-from",
        "mail.subject-prefix": "my-mail-subject-prefix",
    }
    assert settings.SECRET_KEY == "my-system-secret-key"
    assert settings.EMAIL_BACKEND == "my-mail-backend"
    assert settings.EMAIL_HOST == "my-mail-host"
    assert settings.EMAIL_PORT == 123
    assert settings.EMAIL_HOST_USER == "my-mail-username"
    assert settings.EMAIL_HOST_PASSWORD == "my-mail-password"
    assert settings.EMAIL_USE_TLS is True
    assert settings.EMAIL_USE_SSL is False
    assert settings.SERVER_EMAIL == "my-mail-from"
    assert settings.EMAIL_SUBJECT_PREFIX == "my-mail-subject-prefix"


def test_bootstrap_options_malformed_yml(settings: types.SimpleNamespace, config_yml: Path) -> None:
    config_yml.write_text("1", encoding="utf-8")
    with pytest.raises(ConfigurationError):
        bootstrap_options(settings, str(config_yml))

    config_yml.write_text("{{{", encoding="utf-8")
    with pytest.raises(ConfigurationError):
        bootstrap_options(settings, str(config_yml))


def test_bootstrap_options_no_config(settings: types.SimpleNamespace) -> None:
    "No config file should gracefully extract values out of settings"
    settings.SECRET_KEY = "my-system-secret-key"
    settings.EMAIL_BACKEND = "my-mail-backend"
    settings.EMAIL_HOST = "my-mail-host"
    settings.EMAIL_PORT = 123
    settings.EMAIL_HOST_USER = "my-mail-username"
    settings.EMAIL_HOST_PASSWORD = "my-mail-password"
    settings.EMAIL_USE_TLS = True
    settings.EMAIL_USE_SSL = False
    settings.SERVER_EMAIL = "my-mail-from"
    settings.EMAIL_SUBJECT_PREFIX = "my-mail-subject-prefix"
    settings.FOO_BAR = "lol"

    with pytest.warns(DeprecatedSettingWarning) as warninfo:
        bootstrap_options(settings)
    _assert_settings_warnings(
        warninfo,
        {
            ("EMAIL_BACKEND", "SENTRY_OPTIONS['mail.backend']"),
            ("EMAIL_HOST", "SENTRY_OPTIONS['mail.host']"),
            ("EMAIL_HOST_PASSWORD", "SENTRY_OPTIONS['mail.password']"),
            ("EMAIL_HOST_USER", "SENTRY_OPTIONS['mail.username']"),
            ("EMAIL_PORT", "SENTRY_OPTIONS['mail.port']"),
            ("EMAIL_SUBJECT_PREFIX", "SENTRY_OPTIONS['mail.subject-prefix']"),
            ("EMAIL_USE_SSL", "SENTRY_OPTIONS['mail.use-ssl']"),
            ("EMAIL_USE_TLS", "SENTRY_OPTIONS['mail.use-tls']"),
            ("SECRET_KEY", "SENTRY_OPTIONS['system.secret-key']"),
            ("SERVER_EMAIL", "SENTRY_OPTIONS['mail.from']"),
        },
    )
    assert settings.SENTRY_OPTIONS == {
        "system.secret-key": "my-system-secret-key",
        "mail.backend": "my-mail-backend",
        "mail.host": "my-mail-host",
        "mail.port": 123,
        "mail.username": "my-mail-username",
        "mail.password": "my-mail-password",
        "mail.use-tls": True,
        "mail.use-ssl": False,
        "mail.from": "my-mail-from",
        "mail.subject-prefix": "my-mail-subject-prefix",
    }


def test_bootstrap_options_no_config_only_sentry_options(settings: types.SimpleNamespace) -> None:
    "SENTRY_OPTIONS is only declared, but should be promoted into settings"
    settings.SENTRY_OPTIONS = {
        "system.secret-key": "my-system-secret-key",
        "mail.backend": "my-mail-backend",
        "mail.host": "my-mail-host",
        "mail.port": 123,
        "mail.username": "my-mail-username",
        "mail.password": "my-mail-password",
        "mail.use-tls": True,
        "mail.use-ssl": False,
        "mail.from": "my-mail-from",
        "mail.subject-prefix": "my-mail-subject-prefix",
    }

    bootstrap_options(settings)
    assert settings.SECRET_KEY == "my-system-secret-key"
    assert settings.EMAIL_BACKEND == "my-mail-backend"
    assert settings.EMAIL_HOST == "my-mail-host"
    assert settings.EMAIL_PORT == 123
    assert settings.EMAIL_HOST_USER == "my-mail-username"
    assert settings.EMAIL_HOST_PASSWORD == "my-mail-password"
    assert settings.EMAIL_USE_TLS is True
    assert settings.EMAIL_USE_SSL is False
    assert settings.SERVER_EMAIL == "my-mail-from"
    assert settings.EMAIL_SUBJECT_PREFIX == "my-mail-subject-prefix"


def test_bootstrap_options_mail_aliases(settings: types.SimpleNamespace) -> None:
    settings.SENTRY_OPTIONS = {"mail.backend": "dummy"}
    bootstrap_options(settings)
    assert settings.EMAIL_BACKEND == "alias-for-dummy"


def test_bootstrap_options_mail_defaults(settings: types.SimpleNamespace) -> None:
    settings.EMAIL_BACKEND = DEAD
    settings.EMAIL_SUBJECT_PREFIX = DEAD
    settings.SENTRY_EMAIL_BACKEND_ALIASES = SENTRY_EMAIL_BACKEND_ALIASES
    notification = Mock(spec=ProjectNotification, project=Mock())
    notification.get_subject.return_value = "New issue"

    bootstrap_options(settings)

    assert settings.EMAIL_SUBJECT_PREFIX == "[Sentry]"
    assert settings.EMAIL_BACKEND == "django.core.mail.backends.smtp.EmailBackend"
    with (
        override_settings(
            EMAIL_BACKEND=settings.EMAIL_BACKEND,
            EMAIL_SUBJECT_PREFIX=settings.EMAIL_SUBJECT_PREFIX,
        ),
        patch("sentry.mail.notifications.ProjectOption.objects.get_value", return_value=None),
    ):
        assert get_subject_with_prefix(notification) == b"[Sentry] New issue"
        assert get_mail_backend() == "django.core.mail.backends.smtp.EmailBackend"
    assert settings.SENTRY_OPTIONS == {}


@pytest.mark.parametrize("prefix", ["[Custom]", ""])
def test_bootstrap_options_preserves_explicit_mail_prefix(
    settings: types.SimpleNamespace, prefix: str
) -> None:
    settings.EMAIL_SUBJECT_PREFIX = prefix

    with pytest.warns(DeprecatedSettingWarning):
        bootstrap_options(settings)

    assert settings.EMAIL_SUBJECT_PREFIX == prefix


@pytest.mark.parametrize("prefix", ["[Custom]", ""])
@pytest.mark.parametrize("source", ["SENTRY_OPTIONS", "SENTRY_DEFAULT_OPTIONS"])
def test_bootstrap_options_promotes_mail_prefix(
    settings: types.SimpleNamespace, prefix: str, source: str
) -> None:
    settings.EMAIL_SUBJECT_PREFIX = DEAD
    setattr(settings, source, {"mail.subject-prefix": prefix})

    bootstrap_options(settings)

    assert settings.EMAIL_SUBJECT_PREFIX == prefix


@pytest.mark.parametrize("prefix", ["[Custom]", ""])
def test_bootstrap_options_config_mail_prefix_precedes_settings(
    settings: types.SimpleNamespace, config_yml: Path, prefix: str
) -> None:
    settings.EMAIL_SUBJECT_PREFIX = "[Setting]"
    settings.SENTRY_OPTIONS["mail.subject-prefix"] = "[Option]"
    config_yml.write_text(f"mail.subject-prefix: '{prefix}'\n", encoding="utf-8")

    bootstrap_options(settings, str(config_yml))

    assert settings.EMAIL_SUBJECT_PREFIX == prefix


def test_bootstrap_options_missing_file(settings: types.SimpleNamespace) -> None:
    bootstrap_options(settings, "this-file-does-not-exist-xxxxxxxxxxxxxx.yml")
    assert settings.SENTRY_OPTIONS == {}


def test_bootstrap_options_empty_file(settings: types.SimpleNamespace, config_yml: Path) -> None:
    config_yml.write_text("", encoding="utf-8")
    bootstrap_options(settings, str(config_yml))
    assert settings.SENTRY_OPTIONS == {}


def test_apply_legacy_settings(settings: types.SimpleNamespace) -> None:
    settings.SENTRY_SELF_HOSTED = True
    settings.ALLOWED_HOSTS = []
    settings.SENTRY_USE_QUEUE = True
    settings.SENTRY_ALLOW_REGISTRATION = True
    settings.SENTRY_ADMIN_EMAIL = "admin-email"
    settings.SENTRY_REDIS_OPTIONS = {"foo": "bar"}
    settings.SENTRY_ENABLE_EMAIL_REPLIES = True
    settings.SENTRY_SMTP_HOSTNAME = "reply-hostname"
    settings.MAILGUN_API_KEY = "mailgun-api-key"
    settings.SENTRY_OPTIONS = {"system.secret-key": "secret-key", "mail.from": "mail-from"}
    settings.SENTRY_FILESTORE = "some-filestore"
    settings.SENTRY_FILESTORE_OPTIONS = {"filestore-foo": "filestore-bar"}
    settings.SENTRY_FILESTORE_RELOCATION = {"relocation-baz": "relocation-qux"}
    settings.SENTRY_RELOCATION_BACKEND = "some-other-filestore"
    settings.SENTRY_RELOCATION_OPTIONS = {"relocation-baz": "relocation-qux"}
    with pytest.warns(DeprecatedSettingWarning) as warninfo:
        apply_legacy_settings(settings)
    assert settings.SENTRY_FEATURES["auth:register"] is True
    assert settings.SENTRY_OPTIONS == {
        "system.admin-email": "admin-email",
        "system.secret-key": "secret-key",
        "redis.clusters": {"default": {"foo": "bar"}},
        "mail.from": "mail-from",
        "mail.enable-replies": True,
        "mail.reply-hostname": "reply-hostname",
        "mail.mailgun-api-key": "mailgun-api-key",
        "filestore.backend": "some-filestore",
        "filestore.options": {"filestore-foo": "filestore-bar"},
        "filestore.relocation-backend": "some-other-filestore",
        "filestore.relocation-options": {"relocation-baz": "relocation-qux"},
    }
    assert settings.SENTRY_MAILGUN_API_KEY == "mailgun-api-key"
    assert settings.DEFAULT_FROM_EMAIL == "mail-from"
    assert settings.ALLOWED_HOSTS == ["*"]

    _assert_settings_warnings(
        warninfo,
        {
            ("MAILGUN_API_KEY", "SENTRY_OPTIONS['mail.mailgun-api-key']"),
            ("SENTRY_ADMIN_EMAIL", "SENTRY_OPTIONS['system.admin-email']"),
            ("SENTRY_ALLOW_REGISTRATION", 'SENTRY_FEATURES["auth:register"]'),
            ("SENTRY_ENABLE_EMAIL_REPLIES", "SENTRY_OPTIONS['mail.enable-replies']"),
            ("SENTRY_FILESTORE", "SENTRY_OPTIONS['filestore.backend']"),
            ("SENTRY_FILESTORE_OPTIONS", "SENTRY_OPTIONS['filestore.options']"),
            ("SENTRY_RELOCATION_BACKEND", "SENTRY_OPTIONS['filestore.relocation-backend']"),
            (
                "SENTRY_RELOCATION_OPTIONS",
                "SENTRY_OPTIONS['filestore.relocation-options']",
            ),
            ("SENTRY_REDIS_OPTIONS", 'SENTRY_OPTIONS["redis.clusters"]'),
            ("SENTRY_SMTP_HOSTNAME", "SENTRY_OPTIONS['mail.reply-hostname']"),
        },
    )


def test_initialize_app(settings: types.SimpleNamespace) -> None:
    "Just a sanity check of the full initialization process"
    settings.SENTRY_OPTIONS = {"system.secret-key": "secret-key"}
    bootstrap_options(settings)
    apply_legacy_settings(settings)


def test_validate_outbox_config_includes_group_action_log_outbox() -> None:
    with patch.object(CellOutboxBase, "from_outbox_name") as validate_cell_outbox:
        validate_outbox_config()

    validate_cell_outbox.assert_any_call(GroupActionLogOutbox._meta.label)


def test_require_secret_key(settings: types.SimpleNamespace) -> None:
    assert "system.secret-key" not in settings.SENTRY_OPTIONS
    with pytest.raises(ConfigurationError):
        apply_legacy_settings(settings)


def test_bind_cache_to_option_store_with_options_cache() -> None:
    from django.conf import settings

    cache_config = settings.CACHES.copy()
    cache_config["options"] = {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
    }

    with override_settings(CACHES=cache_config):
        bind_cache_to_option_store()

        # Should use 'options' cache, not 'default'
        assert default_store.cache == caches["options"]


def test_self_hosted_filestore_config_yml_promoted(
    settings: types.SimpleNamespace, config_yml: Path
) -> None:
    """config.yml filestore keys are promoted to Django settings on self-hosted."""
    settings.SENTRY_SELF_HOSTED = True
    settings.SENTRY_FILE_STORAGE_BACKEND = "filesystem"
    settings.SENTRY_FILE_STORAGE_CONFIG = {}

    config_yml.write_text(
        "filestore.backend: gcs\nfilestore.options:\n  bucket_name: my-bucket\n", encoding="utf-8"
    )
    bootstrap_options(settings, str(config_yml))

    assert settings.SENTRY_FILE_STORAGE_BACKEND == "gcs"
    assert settings.SENTRY_FILE_STORAGE_CONFIG == {"bucket_name": "my-bucket"}


def test_non_self_hosted_filestore_config_yml_not_promoted(
    settings: types.SimpleNamespace, config_yml: Path
) -> None:
    """config.yml filestore keys are not promoted to Django settings on SaaS."""
    settings.SENTRY_SELF_HOSTED = False
    settings.SENTRY_FILE_STORAGE_BACKEND = "filesystem"
    settings.SENTRY_FILE_STORAGE_CONFIG = {}

    config_yml.write_text(
        "filestore.backend: gcs\nfilestore.options:\n  bucket_name: my-bucket\n", encoding="utf-8"
    )
    bootstrap_options(settings, str(config_yml))

    assert settings.SENTRY_FILE_STORAGE_BACKEND == "filesystem"
    assert settings.SENTRY_FILE_STORAGE_CONFIG == {}


def test_migrated_options_promoted(settings: types.SimpleNamespace, config_yml: Path) -> None:
    """Configured values for migrated options reach their settings in every mode."""
    settings.SENTRY_SELF_HOSTED = True
    settings.SENTRY_SLACK_SIGNING_SECRET = ""
    settings.SENTRY_GITHUB_APP_WEBHOOK_SECRET = ""
    settings.SENTRY_OPTIONS = {"github-app.webhook-secret": "webhook-secret"}

    config_yml.write_text("slack.signing-secret: signing-secret\n", encoding="utf-8")
    bootstrap_options(settings, str(config_yml))

    assert settings.SENTRY_SLACK_SIGNING_SECRET == "signing-secret"
    assert settings.SENTRY_GITHUB_APP_WEBHOOK_SECRET == "webhook-secret"


def test_migrated_options_defaults_not_promoted(settings: types.SimpleNamespace) -> None:
    """A registered option default never replaces a directly configured setting."""
    settings.SENTRY_SLACK_SIGNING_SECRET = "signing-secret"
    settings.SENTRY_DEFAULT_OPTIONS = {"slack.signing-secret": ""}

    bootstrap_options(settings)

    assert settings.SENTRY_SLACK_SIGNING_SECRET == "signing-secret"
    assert "slack.signing-secret" not in settings.SENTRY_OPTIONS


def test_single_organization_reuses_github_app_secret(settings: types.SimpleNamespace) -> None:
    """Single organization SSO uses the GitHub integration app secret setting."""
    settings.SENTRY_SINGLE_ORGANIZATION = True
    settings.SENTRY_GITHUB_APP_CLIENT_SECRET = "app-secret"
    settings.SENTRY_OPTIONS = {"github-login.client-secret": "login-secret"}

    bootstrap_options(settings)

    assert settings.GITHUB_API_SECRET == "app-secret"


def test_single_organization_keeps_option_github_secret_remap(
    settings: types.SimpleNamespace,
) -> None:
    """With the option key configured, the single organization remap decides the SSO secret."""
    settings.SENTRY_SINGLE_ORGANIZATION = True
    settings.SENTRY_SELF_HOSTED = True
    settings.SENTRY_OPTIONS = {
        "github-app.client-secret": "app-secret",
        "github-login.client-secret": "login-secret",
    }

    with patch.dict(
        "sentry.runner.initializer.options_mapper",
        {"github-app.client-id": "GITHUB_APP_ID", "github-app.client-secret": "GITHUB_API_SECRET"},
    ):
        bootstrap_options(settings)

    assert settings.GITHUB_API_SECRET == "login-secret"
    assert settings.SENTRY_GITHUB_APP_CLIENT_SECRET == "app-secret"


def test_self_hosted_validate_options_skips_migrated_keys(settings: types.SimpleNamespace) -> None:
    """validate_options does not warn about migrated option keys on self-hosted."""
    settings.SENTRY_SELF_HOSTED = True
    settings.SENTRY_OPTIONS = {
        "filestore.backend": "gcs",
        "mail.list-namespace": "example.com",
        "slack.signing-secret": "signing-secret",
    }

    # Should not raise UnknownOption or emit warnings for the migrated keys.
    import warnings as _warnings

    with _warnings.catch_warnings():
        _warnings.simplefilter("error")
        validate_options(settings)


def test_bind_cache_to_option_store_without_options_cache() -> None:
    from django.conf import settings

    cache_config = settings.CACHES.copy()
    cache_config.pop("options", None)

    with override_settings(CACHES=cache_config):
        bind_cache_to_option_store()

        # Should use 'default' cache when 'options' doesn't exist
        assert default_store.cache == caches["default"]


DEPLOYMENT_OPTION_CASES = [
    ("auth-fly.client-secret", "SENTRY_AUTH_FLY_CLIENT_SECRET", "configured-value"),
    ("auth-google.client-secret", "SENTRY_AUTH_GOOGLE_CLIENT_SECRET", "configured-value"),
    ("aws-lambda.secret-access-key", "SENTRY_AWS_LAMBDA_SECRET_ACCESS_KEY", "configured-value"),
    ("codecov.signing_secret", "SENTRY_CODECOV_SIGNING_SECRET", "configured-value"),
    ("cursor-origin-app.private-key", "SENTRY_CURSOR_ORIGIN_APP_PRIVATE_KEY", "configured-value"),
    ("discord.bot-token", "SENTRY_DISCORD_BOT_TOKEN", "configured-value"),
    ("discord.client-secret", "SENTRY_DISCORD_CLIENT_SECRET", "configured-value"),
    ("gcp.client-secret", "SENTRY_GCP_CLIENT_SECRET", "configured-value"),
    ("github-app.client-secret", "SENTRY_GITHUB_APP_CLIENT_SECRET", "configured-value"),
    ("github-app.private-key", "SENTRY_GITHUB_APP_PRIVATE_KEY", "configured-value"),
    ("github-app.webhook-secret", "SENTRY_GITHUB_APP_WEBHOOK_SECRET", "configured-value"),
    ("mail.mailgun-api-key", "SENTRY_MAILGUN_API_KEY", "configured-value"),
    ("msteams.client-secret", "SENTRY_MSTEAMS_CLIENT_SECRET", "configured-value"),
    ("slack.client-secret", "SENTRY_SLACK_CLIENT_SECRET", "configured-value"),
    ("slack.signing-secret", "SENTRY_SLACK_SIGNING_SECRET", "configured-value"),
    ("slack-staging.client-secret", "SENTRY_SLACK_STAGING_CLIENT_SECRET", "configured-value"),
    ("slack-staging.signing-secret", "SENTRY_SLACK_STAGING_SIGNING_SECRET", "configured-value"),
    ("slack.verification-token", "SENTRY_SLACK_VERIFICATION_TOKEN", "configured-value"),
    ("sms.twilio-token", "SENTRY_SMS_TWILIO_TOKEN", "configured-value"),
    ("vercel.client-secret", "SENTRY_VERCEL_CLIENT_SECRET", "configured-value"),
    ("vsts.client-secret", "SENTRY_VSTS_CLIENT_SECRET", "configured-value"),
    ("vsts-limited.client-secret", "SENTRY_VSTS_LIMITED_CLIENT_SECRET", "configured-value"),
    ("vsts_new.client-secret", "SENTRY_VSTS_NEW_CLIENT_SECRET", "configured-value"),
    ("auth-fly.client-id", "SENTRY_AUTH_FLY_CLIENT_ID", "configured-value"),
    ("auth-google.client-id", "SENTRY_AUTH_GOOGLE_CLIENT_ID", "configured-value"),
    ("msteams.app-id", "SENTRY_MSTEAMS_APP_ID", "configured-value"),
    ("sms.backend", "SENTRY_SMS_BACKEND", "configured-value"),
    ("github-app.id", "SENTRY_GITHUB_APP_ID", 42),
    ("github-app.name", "SENTRY_GITHUB_APP_NAME", "configured-value"),
    ("github-app.client-id", "SENTRY_GITHUB_APP_CLIENT_ID", "configured-value"),
    ("github-console-sdk-app.id", "SENTRY_GITHUB_CONSOLE_SDK_APP_ID", 42),
    ("slack.client-id", "SENTRY_SLACK_CLIENT_ID", "configured-value"),
    ("slack-staging.client-id", "SENTRY_SLACK_STAGING_CLIENT_ID", "configured-value"),
    ("msteams.client-id", "SENTRY_MSTEAMS_CLIENT_ID", "configured-value"),
    ("msteams.tenant-id", "SENTRY_MSTEAMS_TENANT_ID", "configured-value"),
    ("vercel.client-id", "SENTRY_VERCEL_CLIENT_ID", "configured-value"),
    ("discord.application-id", "SENTRY_DISCORD_APPLICATION_ID", "configured-value"),
    ("discord.public-key", "SENTRY_DISCORD_PUBLIC_KEY", "configured-value"),
    ("gcp.client-id", "SENTRY_GCP_CLIENT_ID", "configured-value"),
    ("vsts.client-id", "SENTRY_VSTS_CLIENT_ID", "configured-value"),
    ("vsts-limited.client-id", "SENTRY_VSTS_LIMITED_CLIENT_ID", "configured-value"),
    ("vsts_new.client-id", "SENTRY_VSTS_NEW_CLIENT_ID", "configured-value"),
    ("aws-lambda.access-key-id", "SENTRY_AWS_LAMBDA_ACCESS_KEY_ID", "configured-value"),
    ("aws-lambda.account-number", "SENTRY_AWS_LAMBDA_ACCOUNT_NUMBER", "configured-value"),
    ("aws-lambda.cloudformation-url", "SENTRY_AWS_LAMBDA_CLOUDFORMATION_URL", "configured-value"),
    ("pagerduty.app-id", "SENTRY_PAGERDUTY_APP_ID", "configured-value"),
    ("cursor-origin-app.id", "SENTRY_CURSOR_ORIGIN_APP_ID", "configured-value"),
    ("system.internal-url-prefix", "SENTRY_SYSTEM_INTERNAL_URL_PREFIX", "configured-value"),
    ("symbolicator.enabled", "SENTRY_SYMBOLICATOR_ENABLED", True),
    ("symbolicator.options", "SENTRY_SYMBOLICATOR_OPTIONS", {"url": "http://configured.invalid"}),
    ("symbolserver.enabled", "SENTRY_SYMBOLSERVER_ENABLED", True),
    ("symbolserver.options", "SENTRY_SYMBOLSERVER_OPTIONS", {"url": "http://configured.invalid"}),
    ("replay.storage.backend", "SENTRY_REPLAY_STORAGE_BACKEND", "configured-value"),
    (
        "replay.storage.options",
        "SENTRY_REPLAY_STORAGE_OPTIONS",
        {"url": "http://configured.invalid"},
    ),
    ("chart-rendering.enabled", "SENTRY_CHART_RENDERING_ENABLED", True),
    (
        "chart-rendering.chartcuterie",
        "SENTRY_CHART_RENDERING_CHARTCUTERIE",
        {"url": "http://configured.invalid"},
    ),
    (
        "chart-rendering.storage.backend",
        "SENTRY_CHART_RENDERING_STORAGE_BACKEND",
        "configured-value",
    ),
    (
        "chart-rendering.storage.options",
        "SENTRY_CHART_RENDERING_STORAGE_OPTIONS",
        {"url": "http://configured.invalid"},
    ),
    ("dsym.cache-path", "SENTRY_DSYM_CACHE_PATH", "configured-value"),
    ("releasefile.cache-path", "SENTRY_RELEASEFILE_CACHE_PATH", "configured-value"),
    ("mail.enable-replies", "SENTRY_MAIL_ENABLE_REPLIES", True),
    ("mail.reply-hostname", "SENTRY_MAIL_REPLY_HOSTNAME", "configured-value"),
    ("u2f.facets", "SENTRY_U2F_FACETS", ["configured-value"]),
    ("sms.twilio-account", "SENTRY_SMS_TWILIO_ACCOUNT", "configured-value"),
    ("sms.twilio-number", "SENTRY_SMS_TWILIO_NUMBER", "configured-value"),
]
MIGRATED_DEPLOYMENT_OPTION_CASES = tuple(DEPLOYMENT_OPTION_CASES)


DEPLOYMENT_OPTION_CASES += [
    ("system.base-hostname", "SENTRY_BASE_HOSTNAME", "host.example.invalid"),
    (
        "system.organization-base-hostname",
        "SENTRY_ORGANIZATION_BASE_HOSTNAME",
        "{slug}.example.invalid",
    ),
    ("system.organization-url-template", "SENTRY_ORGANIZATION_URL_TEMPLATE", "https://{hostname}"),
    (
        "system.region-api-url-template",
        "SENTRY_REGION_API_URL_TEMPLATE",
        "https://{region}.example.invalid",
    ),
    ("intercom.sentry-api-secret", "SENTRY_INTERCOM_API_SECRET", "test-secret"),
    ("relay.static_auth", "SENTRY_RELAY_STATIC_AUTH", {"test-relay": {"public_key": "test-key"}}),
    (
        "objectstore.config",
        "SENTRY_OBJECTSTORE_CONFIG",
        {"base_url": "http://store.example.invalid"},
    ),
    ("analytics.backend", "SENTRY_ANALYTICS_BACKEND", "noop"),
    ("analytics.options", "SENTRY_ANALYTICS_OPTIONS", {"sample": 1}),
    ("mail.list-namespace", "SENTRY_MAIL_LIST_NAMESPACE", "list.example.invalid"),
    ("filestore.backend", "SENTRY_FILE_STORAGE_BACKEND", "filesystem"),
    ("filestore.options", "SENTRY_FILE_STORAGE_CONFIG", {"location": "/tmp/test-files"}),
    ("filestore.relocation-backend", "SENTRY_RELOCATION_FILE_STORAGE_BACKEND", "filesystem"),
    (
        "filestore.relocation-options",
        "SENTRY_RELOCATION_FILE_STORAGE_CONFIG",
        {"location": "/tmp/test-relocation-files"},
    ),
    ("filestore.profiles-backend", "SENTRY_PROFILES_FILE_STORAGE_BACKEND", "filesystem"),
    (
        "filestore.profiles-options",
        "SENTRY_PROFILES_FILE_STORAGE_CONFIG",
        {"location": "/tmp/test-profiles"},
    ),
    ("filestore.control.backend", "SENTRY_CONTROL_FILE_STORAGE_BACKEND", "filesystem"),
    (
        "filestore.control.options",
        "SENTRY_CONTROL_FILE_STORAGE_CONFIG",
        {"location": "/tmp/test-control-files"},
    ),
]


@pytest.mark.parametrize("self_hosted", [True])
@pytest.mark.parametrize(
    "key, setting_name, value",
    DEPLOYMENT_OPTION_CASES,
)
def test_self_hosted_deployment_options_promote_explicit_values(
    settings: types.SimpleNamespace,
    config_yml: Path,
    self_hosted: bool,
    key: str,
    setting_name: str,
    value: object,
) -> None:
    from yaml import safe_dump

    settings.SENTRY_SELF_HOSTED = self_hosted
    config_settings = copy.copy(settings)
    settings.SENTRY_OPTIONS = {key: value}
    bootstrap_options(settings)
    assert getattr(settings, setting_name) == value

    config_yml.write_text(safe_dump({key: value}), encoding="utf-8")
    bootstrap_options(config_settings, str(config_yml))
    assert getattr(config_settings, setting_name) == value


@pytest.mark.parametrize("self_hosted", [False, True])
@pytest.mark.parametrize("key, setting_name, value", MIGRATED_DEPLOYMENT_OPTION_CASES)
def test_deployment_options_ignore_defaults_and_null(
    settings: types.SimpleNamespace, self_hosted: bool, key: str, setting_name: str, value: object
) -> None:
    settings.SENTRY_SELF_HOSTED = self_hosted
    setattr(settings, setting_name, value)
    settings.SENTRY_DEFAULT_OPTIONS = {key: "registered-default"}
    settings.SENTRY_OPTIONS = {key: None}

    bootstrap_options(settings)

    assert getattr(settings, setting_name) == value


def test_self_hosted_filestore_defaults_promote_without_explicit_options(
    settings: types.SimpleNamespace,
) -> None:
    settings.SENTRY_SELF_HOSTED = True
    settings.SENTRY_FILE_STORAGE_BACKEND = "direct-backend"
    settings.SENTRY_FILE_STORAGE_CONFIG = {"location": "direct-location"}
    settings.SENTRY_DEFAULT_OPTIONS = {
        "filestore.backend": "default-backend",
        "filestore.options": {"location": "default-location"},
    }

    bootstrap_options(settings)

    assert settings.SENTRY_FILE_STORAGE_BACKEND == "default-backend"
    assert settings.SENTRY_FILE_STORAGE_CONFIG == {"location": "default-location"}


def test_self_hosted_explicit_none_overrides_filestore_default(
    settings: types.SimpleNamespace,
) -> None:
    settings.SENTRY_SELF_HOSTED = True
    settings.SENTRY_FILE_STORAGE_BACKEND = "direct-backend"
    settings.SENTRY_DEFAULT_OPTIONS = {"filestore.backend": "default-backend"}
    settings.SENTRY_OPTIONS = {"filestore.backend": None}

    bootstrap_options(settings)

    assert settings.SENTRY_FILE_STORAGE_BACKEND is None


def test_single_organization_reuses_github_app_client_id(settings: types.SimpleNamespace) -> None:
    settings.SENTRY_SINGLE_ORGANIZATION = True
    settings.SENTRY_GITHUB_APP_CLIENT_SECRET = ""
    settings.SENTRY_GITHUB_APP_CLIENT_ID = "app-client-id"
    settings.SENTRY_OPTIONS = {"github-login.client-id": "login-client-id"}

    bootstrap_options(settings)

    assert settings.GITHUB_APP_ID == "app-client-id"
    assert settings.SENTRY_GITHUB_LOGIN_CLIENT_ID == "login-client-id"


def test_github_login_client_id_follows_login_setting(settings: types.SimpleNamespace) -> None:
    settings.GITHUB_APP_ID = "login-client-id"

    with pytest.warns(DeprecatedSettingWarning):
        bootstrap_options(settings)

    assert settings.SENTRY_GITHUB_LOGIN_CLIENT_ID == "login-client-id"


def test_single_organization_keeps_option_github_client_id_remap(
    settings: types.SimpleNamespace,
) -> None:
    settings.SENTRY_SINGLE_ORGANIZATION = True
    settings.SENTRY_SELF_HOSTED = True
    settings.SENTRY_GITHUB_APP_CLIENT_SECRET = ""
    settings.SENTRY_OPTIONS = {
        "github-app.client-id": "app-client-id",
        "github-login.client-id": "login-client-id",
    }

    with patch.dict(
        "sentry.runner.initializer.options_mapper",
        {"github-app.client-id": "GITHUB_APP_ID", "github-app.client-secret": "GITHUB_API_SECRET"},
    ):
        bootstrap_options(settings)

    assert settings.GITHUB_APP_ID == "login-client-id"
    assert settings.SENTRY_GITHUB_APP_CLIENT_ID == "app-client-id"
    assert settings.SENTRY_GITHUB_LOGIN_CLIENT_ID == "login-client-id"


@pytest.mark.parametrize(
    "key, setting_name, login_setting",
    [
        ("github-app.client-id", "SENTRY_GITHUB_APP_CLIENT_ID", "GITHUB_APP_ID"),
        ("github-app.client-secret", "SENTRY_GITHUB_APP_CLIENT_SECRET", "GITHUB_API_SECRET"),
    ],
)
def test_single_organization_direct_app_setting_survives_login_reverse_mapping(
    settings: types.SimpleNamespace, key: str, setting_name: str, login_setting: str
) -> None:
    settings.SENTRY_SINGLE_ORGANIZATION = True
    settings.SENTRY_GITHUB_APP_CLIENT_SECRET = "app-secret"
    settings.SENTRY_GITHUB_APP_CLIENT_ID = "app-client-id"
    setattr(settings, login_setting, "login-value")
    setattr(settings, setting_name, "app-value")

    with (
        pytest.warns(DeprecatedSettingWarning),
        patch.dict(
            "sentry.runner.initializer.options_mapper",
            {
                "github-app.client-id": "GITHUB_APP_ID",
                "github-app.client-secret": "GITHUB_API_SECRET",
            },
        ),
    ):
        bootstrap_options(settings)

    assert getattr(settings, setting_name) == "app-value"
    assert getattr(settings, login_setting) == "app-value"
    assert key not in settings.SENTRY_OPTIONS


@pytest.mark.parametrize(
    "modern_value, option_value, expected_app",
    [
        ("app-value", "configured-value", "configured-value"),
        ("app-value", "", ""),
        ("app-value", None, "app-value"),
        ("", "configured-value", "configured-value"),
        ("", "", ""),
        ("", None, ""),
    ],
)
@pytest.mark.parametrize(
    "key, setting_name, login_setting",
    [
        ("github-app.client-id", "SENTRY_GITHUB_APP_CLIENT_ID", "GITHUB_APP_ID"),
        ("github-app.client-secret", "SENTRY_GITHUB_APP_CLIENT_SECRET", "GITHUB_API_SECRET"),
    ],
)
def test_single_organization_config_app_key_retains_remap_precedence(
    settings: types.SimpleNamespace,
    config_yml: Path,
    modern_value: str,
    option_value: str | None,
    expected_app: str,
    key: str,
    setting_name: str,
    login_setting: str,
) -> None:
    from yaml import safe_dump

    settings.SENTRY_SINGLE_ORGANIZATION = True
    settings.SENTRY_SELF_HOSTED = True
    settings.SENTRY_GITHUB_APP_CLIENT_SECRET = ""
    setattr(settings, setting_name, modern_value)
    setattr(settings, login_setting, "login-value")
    config_yml.write_text(safe_dump({key: option_value}), encoding="utf-8")

    with (
        pytest.warns(DeprecatedSettingWarning),
        patch.dict(
            "sentry.runner.initializer.options_mapper",
            {
                "github-app.client-id": "GITHUB_APP_ID",
                "github-app.client-secret": "GITHUB_API_SECRET",
            },
        ),
    ):
        bootstrap_options(settings, str(config_yml))

    assert getattr(settings, setting_name) == expected_app
    assert getattr(settings, login_setting) == "login-value"


def test_single_organization_bootstrap_reuses_paired_direct_app_credentials(
    settings: types.SimpleNamespace,
) -> None:
    settings.SENTRY_SINGLE_ORGANIZATION = True
    settings.SENTRY_GITHUB_APP_CLIENT_ID = "app-client-id"
    settings.SENTRY_GITHUB_APP_CLIENT_SECRET = "app-client-secret"
    settings.SENTRY_OPTIONS = {
        "github-login.client-id": "login-client-id",
        "github-login.client-secret": "login-client-secret",
    }

    bootstrap_options(settings)

    assert (settings.GITHUB_APP_ID, settings.GITHUB_API_SECRET) == (
        "app-client-id",
        "app-client-secret",
    )


@pytest.mark.parametrize(
    "app_id, app_secret, expected_login",
    [
        ("app-client-id", "", ("app-client-id", "login-secret")),
        ("", "app-client-secret", ("login-client-id", "app-client-secret")),
    ],
)
def test_single_organization_modern_app_pair_preserves_empty_partner(
    settings: types.SimpleNamespace, app_id: str, app_secret: str, expected_login: tuple[str, str]
) -> None:
    settings.SENTRY_SELF_HOSTED = True
    settings.SENTRY_SINGLE_ORGANIZATION = True
    settings.SENTRY_GITHUB_APP_CLIENT_ID = app_id
    settings.SENTRY_GITHUB_APP_CLIENT_SECRET = app_secret
    settings.GITHUB_APP_ID = "login-client-id"
    settings.GITHUB_API_SECRET = "login-secret"

    with (
        pytest.warns(DeprecatedSettingWarning),
        patch.dict(
            "sentry.runner.initializer.options_mapper",
            {
                "github-app.client-id": "GITHUB_APP_ID",
                "github-app.client-secret": "GITHUB_API_SECRET",
            },
        ),
    ):
        bootstrap_options(settings)

    assert (settings.SENTRY_GITHUB_APP_CLIENT_ID, settings.SENTRY_GITHUB_APP_CLIENT_SECRET) == (
        app_id,
        app_secret,
    )
    assert (settings.GITHUB_APP_ID, settings.GITHUB_API_SECRET) == expected_login
    assert "github-app.client-id" not in settings.SENTRY_OPTIONS
    assert "github-app.client-secret" not in settings.SENTRY_OPTIONS


@pytest.mark.parametrize(
    "old_name, key, setting_name",
    [
        ("GOOGLE_CLIENT_SECRET", "auth-google.client-secret", "SENTRY_AUTH_GOOGLE_CLIENT_SECRET"),
        ("MAILGUN_API_KEY", "mail.mailgun-api-key", "SENTRY_MAILGUN_API_KEY"),
    ],
)
@pytest.mark.parametrize("value", ["", "deployment-secret"])
def test_saas_deployment_secret_is_not_replaced_by_legacy_alias(
    settings: types.SimpleNamespace,
    old_name: str,
    key: str,
    setting_name: str,
    value: object,
) -> None:
    settings.SENTRY_SELF_HOSTED = False
    settings.SENTRY_OPTIONS = {"system.secret-key": "test-system-secret"}
    setattr(settings, old_name, "legacy-secret")
    setattr(settings, setting_name, value)

    bootstrap_options(settings)
    apply_legacy_settings(settings)

    assert getattr(settings, setting_name) == value
    assert key not in settings.SENTRY_OPTIONS


@pytest.mark.parametrize(
    "old_name, key, setting_name",
    [
        ("GOOGLE_CLIENT_SECRET", "auth-google.client-secret", "SENTRY_AUTH_GOOGLE_CLIENT_SECRET"),
        ("MAILGUN_API_KEY", "mail.mailgun-api-key", "SENTRY_MAILGUN_API_KEY"),
    ],
)
def test_original_option_precedes_explicit_deployment_setting_and_alias(
    settings: types.SimpleNamespace, old_name: str, key: str, setting_name: str
) -> None:
    settings.SENTRY_SELF_HOSTED = True
    settings.SENTRY_OPTIONS = {"system.secret-key": "test-system-secret", key: "option-secret"}
    setattr(settings, old_name, "legacy-secret")
    setattr(settings, setting_name, "deployment-secret")

    bootstrap_options(settings)
    apply_legacy_settings(settings)

    assert getattr(settings, setting_name) == "option-secret"
    assert settings.SENTRY_OPTIONS[key] == "option-secret"


@pytest.mark.parametrize(
    "old_name, key, setting_name",
    [
        ("GOOGLE_CLIENT_SECRET", "auth-google.client-secret", "SENTRY_AUTH_GOOGLE_CLIENT_SECRET"),
        ("MAILGUN_API_KEY", "mail.mailgun-api-key", "SENTRY_MAILGUN_API_KEY"),
    ],
)
def test_self_hosted_legacy_secret_alias_retains_precedence(
    settings: types.SimpleNamespace, old_name: str, key: str, setting_name: str
) -> None:
    settings.SENTRY_SELF_HOSTED = True
    settings.SENTRY_OPTIONS = {"system.secret-key": "test-system-secret"}
    setattr(settings, old_name, "legacy-secret")
    setattr(settings, setting_name, "deployment-secret")

    bootstrap_options(settings)
    with pytest.warns(DeprecatedSettingWarning):
        apply_legacy_settings(settings)

    assert getattr(settings, setting_name) == "legacy-secret"
    assert settings.SENTRY_OPTIONS[key] == "legacy-secret"


def test_self_hosted_legacy_filestore_alias_promotes_none(settings: types.SimpleNamespace) -> None:
    settings.SENTRY_SELF_HOSTED = True
    settings.SENTRY_OPTIONS = {"system.secret-key": "test-system-secret"}
    settings.SENTRY_FILESTORE = None
    settings.SENTRY_FILE_STORAGE_BACKEND = "deployment-value"

    bootstrap_options(settings)
    with pytest.warns(DeprecatedSettingWarning):
        apply_legacy_settings(settings)

    assert settings.SENTRY_FILE_STORAGE_BACKEND is None


def test_self_hosted_migrated_secret_alias_does_not_promote_none(
    settings: types.SimpleNamespace,
) -> None:
    settings.SENTRY_SELF_HOSTED = True
    settings.SENTRY_OPTIONS = {"system.secret-key": "test-system-secret"}
    settings.GOOGLE_CLIENT_SECRET = None
    settings.SENTRY_AUTH_GOOGLE_CLIENT_SECRET = "deployment-value"

    bootstrap_options(settings)
    with pytest.warns(DeprecatedSettingWarning):
        apply_legacy_settings(settings)

    assert settings.SENTRY_AUTH_GOOGLE_CLIENT_SECRET == "deployment-value"


@pytest.mark.parametrize(
    "configured_options",
    [
        {"github-app.client-secret": "option-secret"},
        {"github-app.client-secret": ""},
    ],
)
def test_single_org_preserves_original_app_secret_including_empty(
    settings: types.SimpleNamespace,
    configured_options: dict[str, str],
) -> None:
    settings.SENTRY_SELF_HOSTED = True
    settings.SENTRY_SINGLE_ORGANIZATION = True
    settings.SENTRY_OPTIONS = configured_options
    settings.SENTRY_GITHUB_APP_CLIENT_SECRET = ""
    settings.GITHUB_API_SECRET = "login-secret"

    with (
        pytest.warns(DeprecatedSettingWarning),
        patch.dict(
            "sentry.runner.initializer.options_mapper",
            {
                "github-app.client-id": "GITHUB_APP_ID",
                "github-app.client-secret": "GITHUB_API_SECRET",
            },
        ),
    ):
        bootstrap_options(settings)

    assert (
        settings.SENTRY_OPTIONS.get("github-app.client-secret", "")
        == settings.SENTRY_GITHUB_APP_CLIENT_SECRET
    )
    assert settings.SENTRY_GITHUB_APP_CLIENT_SECRET != "login-secret"


@pytest.mark.parametrize(
    "old_name, key, setting_name, value, legacy_value",
    [
        (
            "GOOGLE_CLIENT_ID",
            "auth-google.client-id",
            "SENTRY_AUTH_GOOGLE_CLIENT_ID",
            "",
            "legacy-id",
        ),
        (
            "SENTRY_ENABLE_EMAIL_REPLIES",
            "mail.enable-replies",
            "SENTRY_MAIL_ENABLE_REPLIES",
            False,
            True,
        ),
        (
            "SENTRY_SMTP_HOSTNAME",
            "mail.reply-hostname",
            "SENTRY_MAIL_REPLY_HOSTNAME",
            "",
            "legacy.example.invalid",
        ),
    ],
)
def test_saas_empty_or_false_deployment_alias_target_is_preserved(
    settings: types.SimpleNamespace,
    old_name: str,
    key: str,
    setting_name: str,
    value: object,
    legacy_value: object,
) -> None:
    settings.SENTRY_SELF_HOSTED = False
    settings.SENTRY_OPTIONS = {"system.secret-key": "test-system-secret"}
    setattr(settings, old_name, legacy_value)
    setattr(settings, setting_name, value)

    bootstrap_options(settings)
    apply_legacy_settings(settings)

    assert getattr(settings, setting_name) == value
    assert key not in settings.SENTRY_OPTIONS


@pytest.mark.parametrize(
    "key, setting_name, login_setting",
    [
        ("github-app.client-id", "SENTRY_GITHUB_APP_CLIENT_ID", "GITHUB_APP_ID"),
        ("github-app.client-secret", "SENTRY_GITHUB_APP_CLIENT_SECRET", "GITHUB_API_SECRET"),
    ],
)
def test_single_org_original_app_option_keeps_self_hosted_login_precedence(
    settings: types.SimpleNamespace, key: str, setting_name: str, login_setting: str
) -> None:
    settings.SENTRY_SELF_HOSTED = True
    settings.SENTRY_SINGLE_ORGANIZATION = True
    settings.SENTRY_OPTIONS = {key: "original-option"}
    setattr(settings, setting_name, "modern-value")
    setattr(settings, login_setting, "login-value")

    with (
        pytest.warns(DeprecatedSettingWarning),
        patch.dict(
            "sentry.runner.initializer.options_mapper",
            {
                "github-app.client-id": "GITHUB_APP_ID",
                "github-app.client-secret": "GITHUB_API_SECRET",
            },
        ),
    ):
        bootstrap_options(settings)

    assert settings.SENTRY_OPTIONS[key] == "original-option"
    assert getattr(settings, setting_name) == "original-option"
    assert getattr(settings, login_setting) == "login-value"


def test_single_org_explicit_both_empty_app_pair_is_not_backfilled(
    settings: types.SimpleNamespace,
) -> None:
    settings.SENTRY_SELF_HOSTED = False
    settings.SENTRY_SINGLE_ORGANIZATION = True
    settings.GITHUB_APP_ID = "login-client-id"
    settings.GITHUB_API_SECRET = "login-secret"

    with (
        pytest.warns(DeprecatedSettingWarning),
        patch.dict(
            "sentry.runner.initializer.options_mapper",
            {
                "github-app.client-id": "GITHUB_APP_ID",
                "github-app.client-secret": "GITHUB_API_SECRET",
            },
        ),
    ):
        bootstrap_options(settings)

    assert (settings.SENTRY_GITHUB_APP_CLIENT_ID, settings.SENTRY_GITHUB_APP_CLIENT_SECRET) == (
        "",
        "",
    )
    assert "github-app.client-id" not in settings.SENTRY_OPTIONS
    assert "github-app.client-secret" not in settings.SENTRY_OPTIONS


@pytest.mark.parametrize("key, setting_name, value", DEPLOYMENT_OPTION_CASES)
def test_saas_deployment_options_do_not_override_settings(
    settings: types.SimpleNamespace, key: str, setting_name: str, value: object
) -> None:
    settings.SENTRY_SELF_HOSTED = False
    setattr(settings, setting_name, value)
    settings.SENTRY_OPTIONS = {key: "retired-option-value"}
    settings.SENTRY_DEFAULT_OPTIONS = {key: "registered-default"}

    bootstrap_options(settings)

    assert getattr(settings, setting_name) == value


@pytest.mark.parametrize(
    "setting_name, expected",
    [
        ("EMAIL_BACKEND", "smtp"),
        ("EMAIL_SUBJECT_PREFIX", "[Sentry]"),
        ("GITHUB_APP_ID", ""),
        ("GITHUB_API_SECRET", ""),
        ("GITHUB_REQUIRE_VERIFIED_EMAIL", False),
        ("GITHUB_BASE_DOMAIN", "github.com"),
        ("GITHUB_API_DOMAIN", "api.github.com"),
        ("GITHUB_EXTENDED_PERMISSIONS", []),
        ("GITHUB_ORGANIZATION", ""),
    ],
)
def test_removed_mapped_defaults_do_not_create_synthetic_option_keys(
    settings: types.SimpleNamespace, setting_name: str, expected: object
) -> None:
    bootstrap_options(settings)

    assert getattr(settings, setting_name) == expected
    assert settings.SENTRY_OPTIONS == {}


@pytest.mark.parametrize(
    "key, setting_name, configured",
    [
        ("mail.backend", "EMAIL_BACKEND", "custom.email.Backend"),
        ("mail.subject-prefix", "EMAIL_SUBJECT_PREFIX", "[Custom]"),
        ("github-login.client-id", "GITHUB_APP_ID", "direct-id"),
        ("github-login.client-secret", "GITHUB_API_SECRET", "direct-secret"),
        ("github-login.require-verified-email", "GITHUB_REQUIRE_VERIFIED_EMAIL", False),
        ("github-login.extended-permissions", "GITHUB_EXTENDED_PERMISSIONS", ["read:org"]),
    ],
)
def test_existing_mapper_defaults_do_not_overwrite_direct_settings(
    settings: types.SimpleNamespace, key: str, setting_name: str, configured: object
) -> None:
    setattr(settings, setting_name, configured)
    settings.SENTRY_DEFAULT_OPTIONS = {key: "custom-default"}

    with pytest.warns(DeprecatedSettingWarning):
        bootstrap_options(settings)

    assert getattr(settings, setting_name) == configured


def test_removed_mapped_default_preserves_backend_alias(settings: types.SimpleNamespace) -> None:
    settings.SENTRY_EMAIL_BACKEND_ALIASES = {"smtp": "django.core.mail.backends.smtp.EmailBackend"}

    bootstrap_options(settings)

    assert settings.EMAIL_BACKEND == "django.core.mail.backends.smtp.EmailBackend"


def test_existing_mapper_keeps_explicit_null_precedence(settings: types.SimpleNamespace) -> None:
    settings.SENTRY_OPTIONS = {"github-login.client-id": None}

    bootstrap_options(settings)

    assert settings.GITHUB_APP_ID is None


@pytest.mark.parametrize(
    "old_name, key, setting_name",
    [
        ("GOOGLE_CLIENT_ID", "auth-google.client-id", "SENTRY_AUTH_GOOGLE_CLIENT_ID"),
        ("GOOGLE_CLIENT_SECRET", "auth-google.client-secret", "SENTRY_AUTH_GOOGLE_CLIENT_SECRET"),
        ("SENTRY_ENABLE_EMAIL_REPLIES", "mail.enable-replies", "SENTRY_MAIL_ENABLE_REPLIES"),
        ("SENTRY_SMTP_HOSTNAME", "mail.reply-hostname", "SENTRY_MAIL_REPLY_HOSTNAME"),
        ("MAILGUN_API_KEY", "mail.mailgun-api-key", "SENTRY_MAILGUN_API_KEY"),
        ("SENTRY_FILESTORE", "filestore.backend", "SENTRY_FILE_STORAGE_BACKEND"),
    ],
)
def test_saas_retired_deployment_alias_does_not_recreate_option(
    settings: types.SimpleNamespace, old_name: str, key: str, setting_name: str
) -> None:
    settings.SENTRY_SELF_HOSTED = False
    settings.SENTRY_OPTIONS = {"system.secret-key": "test-system-secret"}
    setattr(settings, old_name, "deprecated-value")
    setattr(settings, setting_name, "deployment-value")

    bootstrap_options(settings)
    apply_legacy_settings(settings)

    assert key not in settings.SENTRY_OPTIONS
    assert getattr(settings, setting_name) == "deployment-value"


@pytest.mark.parametrize(
    "app_id, app_secret",
    [
        ("app-client-id", "app-client-secret"),
        ("app-client-id", ""),
        ("", "app-client-secret"),
        ("", ""),
    ],
)
def test_saas_single_org_direct_pair_selects_sso_including_empty(
    settings: types.SimpleNamespace, app_id: str, app_secret: str
) -> None:
    settings.SENTRY_SINGLE_ORGANIZATION = True
    settings.SENTRY_GITHUB_APP_CLIENT_ID = app_id
    settings.SENTRY_GITHUB_APP_CLIENT_SECRET = app_secret
    settings.SENTRY_OPTIONS = {
        "github-login.client-id": "login-client-id",
        "github-login.client-secret": "login-client-secret",
    }

    bootstrap_options(settings)

    assert (settings.GITHUB_APP_ID, settings.GITHUB_API_SECRET) == (app_id, app_secret)


@pytest.mark.parametrize("app_secret", ["", "app-secret"])
def test_saas_single_org_direct_secret_selects_sso_including_empty(
    settings: types.SimpleNamespace, app_secret: str
) -> None:
    settings.SENTRY_SINGLE_ORGANIZATION = True
    settings.SENTRY_GITHUB_APP_CLIENT_SECRET = app_secret
    settings.SENTRY_OPTIONS = {"github-login.client-secret": "login-secret"}

    bootstrap_options(settings)

    assert settings.GITHUB_API_SECRET == app_secret


def test_single_org_original_secret_keeps_self_hosted_login_precedence(
    settings: types.SimpleNamespace,
) -> None:
    settings.SENTRY_SELF_HOSTED = True
    settings.SENTRY_SINGLE_ORGANIZATION = True
    settings.SENTRY_GITHUB_APP_CLIENT_SECRET = "modern-secret"
    settings.SENTRY_OPTIONS = {
        "github-app.client-secret": "original-secret",
        "github-login.client-secret": "login-secret",
    }

    bootstrap_options(settings)

    assert settings.SENTRY_GITHUB_APP_CLIENT_SECRET == "original-secret"
    assert settings.GITHUB_API_SECRET == "login-secret"


@pytest.mark.parametrize(
    "app_id, app_secret",
    [
        ("app-client-id", "app-client-secret"),
        ("app-client-id", ""),
        ("", ""),
    ],
)
def test_saas_single_org_direct_pair_is_authoritative(
    settings: types.SimpleNamespace, app_id: str, app_secret: str
) -> None:
    settings.SENTRY_SELF_HOSTED = False
    settings.SENTRY_SINGLE_ORGANIZATION = True
    settings.SENTRY_GITHUB_APP_CLIENT_ID = app_id
    settings.SENTRY_GITHUB_APP_CLIENT_SECRET = app_secret
    settings.GITHUB_APP_ID = "legacy-login-id"
    settings.GITHUB_API_SECRET = "legacy-login-secret"
    settings.SENTRY_OPTIONS = {
        "github-app.client-id": "retired-option-id",
        "github-app.client-secret": "retired-option-secret",
    }

    with (
        pytest.warns(DeprecatedSettingWarning),
        patch.dict(
            "sentry.runner.initializer.options_mapper",
            {
                "github-app.client-id": "GITHUB_APP_ID",
                "github-app.client-secret": "GITHUB_API_SECRET",
            },
        ),
    ):
        bootstrap_options(settings)

    assert (settings.SENTRY_GITHUB_APP_CLIENT_ID, settings.SENTRY_GITHUB_APP_CLIENT_SECRET) == (
        app_id,
        app_secret,
    )
    assert (settings.GITHUB_APP_ID, settings.GITHUB_API_SECRET) == (app_id, app_secret)


def test_saas_single_org_does_not_reverse_map_empty_app_credentials(
    settings: types.SimpleNamespace,
) -> None:
    settings.SENTRY_SELF_HOSTED = False
    settings.SENTRY_SINGLE_ORGANIZATION = True
    settings.GITHUB_APP_ID = "legacy-login-id"
    settings.GITHUB_API_SECRET = "legacy-login-secret"

    with (
        pytest.warns(DeprecatedSettingWarning),
        patch.dict(
            "sentry.runner.initializer.options_mapper",
            {
                "github-app.client-id": "GITHUB_APP_ID",
                "github-app.client-secret": "GITHUB_API_SECRET",
            },
        ),
    ):
        bootstrap_options(settings)

    assert "github-app.client-id" not in settings.SENTRY_OPTIONS
    assert "github-app.client-secret" not in settings.SENTRY_OPTIONS
    assert (settings.GITHUB_APP_ID, settings.GITHUB_API_SECRET) == ("", "")


@pytest.mark.parametrize(
    ("self_hosted", "expected"),
    [
        (True, {"sync-options", "sync-options-control", "other"}),
        (False, {"other"}),
    ],
    ids=["self-hosted", "saas"],
)
def test_remove_self_hosted_only_schedules(
    settings: types.SimpleNamespace, self_hosted: bool, expected: set[str]
) -> None:
    settings.SENTRY_SELF_HOSTED = self_hosted
    settings.TASKWORKER_SCHEDULES = {
        "sync-options": {},
        "sync-options-control": {},
        "other": {},
    }

    remove_self_hosted_only_schedules(settings)

    assert set(settings.TASKWORKER_SCHEDULES) == expected
