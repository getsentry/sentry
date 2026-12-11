from typing import Any

import pytest

from sentry.integrations.manager import default_manager as integrations
from sentry.integrations.seer_context.integration import (
    SeerContextIntegrationProvider,
    SeerContextOrgMonitoringProvider,
)
from sentry.seer.agent.monitoring_providers import org_monitoring_provider_registry
from tests.sentry.integrations.seer_context.test_base import SPECS
from tests.sentry.integrations.seer_context.test_integration import PipelineCases, ProviderCases
from tests.sentry.integrations.seer_context.test_monitoring import MonitoringConnectionCases
from tests.sentry.integrations.seer_context.test_oauth import TokenRefreshCases

# The shared cases run only for providers wired into them, and skip the rest silently.


def all_subclasses(cls: type[Any]) -> set[type[Any]]:
    direct = set(cls.__subclasses__())
    return direct.union(*(all_subclasses(subclass) for subclass in direct))


def registered_provider_keys() -> set[str]:
    integration_keys = {
        provider.key
        for provider in integrations.all()
        if isinstance(provider, SeerContextIntegrationProvider)
    }
    monitoring_keys = {
        key
        for key, provider_cls in org_monitoring_provider_registry.registrations.items()
        if issubclass(provider_cls, SeerContextOrgMonitoringProvider)
    }
    assert integration_keys == monitoring_keys
    return integration_keys


def test_finds_registered_providers() -> None:
    assert {"linear", "supabase"} <= registered_provider_keys()


def test_every_provider_has_a_spec() -> None:
    assert {spec.key for spec in SPECS} == registered_provider_keys()


@pytest.mark.parametrize(
    "cases", [TokenRefreshCases, ProviderCases, PipelineCases, MonitoringConnectionCases]
)
def test_every_provider_runs_the_shared_cases(cases: type[Any]) -> None:
    covered = {
        subclass.spec.key
        for subclass in all_subclasses(cases)
        if getattr(subclass, "__test__", False)
    }
    assert covered == registered_provider_keys()
