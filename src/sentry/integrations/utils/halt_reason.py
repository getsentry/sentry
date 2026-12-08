from __future__ import annotations

from sentry.integrations.base import IntegrationInstallation
from sentry.integrations.types import HaltReason
from sentry.shared_integrations.exceptions import (
    ApiError,
    IntegrationConfigurationError,
    IntegrationError,
)


def integration_error_halt_reason(
    installation: IntegrationInstallation | None, exc: Exception
) -> HaltReason | None:
    """Return a halt reason if the customer has to fix this error, or None if it's ours."""
    if installation is not None:
        halt_reason = installation.is_broken_integration_error(exc)
        if halt_reason is not None:
            return halt_reason
    if isinstance(exc, IntegrationConfigurationError):
        return "configuration_error"
    # The provider has nothing at the id we were given, or our installation can't see it.
    # Both are fixed on the customer's side.
    cause = exc.__context__ if isinstance(exc, IntegrationError) else exc
    if isinstance(cause, ApiError) and cause.code == 404:
        return "not_found"
    return None
