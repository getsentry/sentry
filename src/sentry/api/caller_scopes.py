"""Classify the scopes a caller holds.

Deprecated scopes are the broad read scopes we want to retire
(`settings.DEPRECATED_SCOPES`); granular scopes are the ones they translate to
(`settings.DEPRECATED_SCOPE_TRANSLATIONS`). Reported per request on the
`api.attribution` metrics (`sentry.api.client_kind`).
"""

from __future__ import annotations

from collections.abc import Iterable

from django.conf import settings

GRANULAR_SCOPES = (
    frozenset().union(*settings.DEPRECATED_SCOPE_TRANSLATIONS.values()) - settings.DEPRECATED_SCOPES
)


def has_deprecated_scopes(scopes: Iterable[str]) -> bool:
    return not settings.DEPRECATED_SCOPES.isdisjoint(scopes)


def has_granular_scopes(scopes: Iterable[str]) -> bool:
    return not GRANULAR_SCOPES.isdisjoint(scopes)
