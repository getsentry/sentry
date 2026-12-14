"""Every scope a Sentry token can hold, as an OpenAPI component.

Operations list only the scopes their permission classes accept, minus the granular
ones, so collecting them misses scopes. This component publishes `SENTRY_SCOPES`
itself, so API clients don't keep their own copy.
"""

from __future__ import annotations

from typing import Any

from django.conf import settings

SENTRY_API_SCOPE_COMPONENT = "SentryApiScope"


def sentry_api_scope_schema() -> dict[str, Any]:
    return {
        "type": "string",
        "description": (
            "A scope that a Sentry token can hold. Sentry rejects a token request "
            "for any other scope."
        ),
        "enum": sorted(settings.SENTRY_SCOPES),
    }
