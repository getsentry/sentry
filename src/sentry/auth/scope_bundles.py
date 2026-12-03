"""Expand scope bundles into the scopes Sentry includes in them.

A bundle such as `bundle:read_only` is a scope whose meaning Sentry manages. Each bundle a
token holds is expanded at request time with its entry in `settings.SENTRY_SCOPE_BUNDLES`, so
tokens pick up scopes added to a bundle after they were created.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping

from django.conf import settings


def expand_scope_bundles(scopes: Iterable[str]) -> frozenset[str]:
    """Return `scopes` with the scopes of every bundle in them added."""
    scopes = frozenset(scopes)
    bundles: Mapping[str, frozenset[str]] = settings.SENTRY_SCOPE_BUNDLES
    return scopes.union(*(bundles[bundle] for bundle in scopes & bundles.keys()))


def member_scope_bundles(
    member_scopes: frozenset[str], token_scopes: frozenset[str]
) -> frozenset[str]:
    """Return the bundles in `token_scopes` that the member's role scopes allow them to use."""
    role_scopes: Mapping[str, frozenset[str]] = settings.SENTRY_SCOPE_BUNDLE_ROLE_SCOPES
    return frozenset(
        bundle
        for bundle in token_scopes & settings.SENTRY_SCOPE_BUNDLES.keys()
        if role_scopes[bundle] <= member_scopes
    )
