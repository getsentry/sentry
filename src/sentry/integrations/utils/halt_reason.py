from __future__ import annotations

from typing import TYPE_CHECKING

from sentry.integrations.base import IntegrationInstallation
from sentry.integrations.types import HaltReason
from sentry.shared_integrations.exceptions import (
    ApiError,
    IntegrationConfigurationError,
    IntegrationError,
)

if TYPE_CHECKING:
    from sentry.integrations.utils.metrics import EventLifecycle


def integration_error_halt_reason(
    installation: IntegrationInstallation | None, exc: Exception, *, not_found_halts: bool
) -> HaltReason | None:
    """Return a halt reason if the customer has to fix this error, or None if it's ours.

    Set `not_found_halts` only where the provider 404s on an id that the customer gave us,
    such as a commit a release names or an issue number they typed. Elsewhere a 404 is
    more likely our bug.
    """
    if installation is not None:
        halt_reason = installation.is_broken_integration_error(exc)
        if halt_reason is not None:
            return halt_reason
    if isinstance(exc, IntegrationConfigurationError):
        return "configuration_error"
    if not not_found_halts:
        return None
    cause = exc.__context__ if isinstance(exc, IntegrationError) else exc
    if isinstance(cause, ApiError) and cause.code == 404:
        return "not_found"
    return None


def halt_if_integration_error(
    lifecycle: EventLifecycle,
    installation: IntegrationInstallation | None,
    exc: Exception,
    *,
    not_found_halts: bool,
) -> bool:
    """Halt the lifecycle if the error is one the customer has to fix."""
    halt_reason = integration_error_halt_reason(installation, exc, not_found_halts=not_found_halts)
    if halt_reason is None:
        return False
    lifecycle.record_halt(exc, extra={"broken_integration_reason": halt_reason})
    return True
