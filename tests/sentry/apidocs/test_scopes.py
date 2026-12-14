from django.conf import settings

from sentry.apidocs.scopes import sentry_api_scope_schema


def test_publishes_every_scope_sorted() -> None:
    schema = sentry_api_scope_schema()
    assert schema["type"] == "string"
    assert schema["enum"] == sorted(settings.SENTRY_SCOPES)


def test_includes_scopes_that_operations_leave_out() -> None:
    # Operations drop granular scopes from their security requirements, and no
    # endpoint requires token-only scopes such as org:tokens.
    enum = sentry_api_scope_schema()["enum"]
    assert settings.GRANULAR_SCOPES <= set(enum)
    assert settings.SENTRY_TOKEN_ONLY_SCOPES <= set(enum)
