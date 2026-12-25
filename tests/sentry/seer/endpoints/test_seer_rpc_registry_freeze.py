"""Freezes the deprecated Sentry<>Seer RPC registries.

The RPC surface is being removed (see `src/sentry/seer/endpoints/registry.py`).
Each registry may only shrink. Adding a method fails, and so does removing one
without dropping its name from the lists below, so a removed name can't stay
listed and let the method come back unnoticed.
"""

import pytest

from sentry.seer.endpoints.organization_seer_rpc import (
    public_org_seer_method_registry,
    public_project_seer_method_registry,
)
from sentry.seer.endpoints.registry import SeerRpcMethod
from sentry.seer.endpoints.seer_rpc import seer_method_registry

SEER_METHODS = frozenset(
    {
        "call_on_completion_hook",
        "create_issue_occurrence",
        "deliver_feature_result",
        "execute_issues_query",
        "execute_table_query",
        "execute_timeseries_query",
        "execute_trace_table_query",
        "find_referenced_fix_statements",
        "get_attribute_names",
        "get_attribute_values_with_substring",
        "get_attributes_for_span",
        "get_baseline_tag_distribution",
        "get_commit_author",
        "get_error_event_details",
        "get_event_details",
        "get_event_filter_key_values",
        "get_event_filter_keys",
        "get_filter_key_values",
        "get_group_assignees",
        "get_issue_committers",
        "get_issue_details",
        "get_issue_filter_keys",
        "get_issue_ownership",
        "get_issues_by_function_name",
        "get_issues_by_raw_query",
        "get_issues_for_transaction",
        "get_issues_related_to_exception_type",
        "get_issues_stats",
        "get_latest_issue_event",
        "get_log_attributes_for_trace",
        "get_metric_attributes_for_trace",
        "get_metric_metadata",
        "get_monitoring_provider_connections",
        "get_organization_features",
        "get_organization_projects",
        "get_organization_slug",
        "get_profile_details",
        "get_profile_flamegraph",
        "get_profiles_for_trace",
        "get_project_members",
        "get_project_preferences",
        "get_replay_metadata",
        "get_replay_summary_logs",
        "get_repo_installation_id",
        "get_repository_definition",
        "get_team_members",
        "get_trace_for_transaction",
        "get_trace_waterfall",
        "get_transactions_for_project",
        "has_repo_code_mappings",
        "notify_seer_pr_created",
        "refresh_monitoring_provider_token",
        "refresh_org_monitoring_provider_token",
        "update_pr_metrics",
    }
)

PUBLIC_ORG_SEER_METHODS = frozenset(
    {
        "execute_issues_query",
        "execute_table_query",
        "execute_timeseries_query",
        "execute_trace_table_query",
        "export_explorer_indexes",
        "get_attribute_names",
        "get_attribute_values_with_substring",
        "get_baseline_tag_distribution",
        "get_dsn",
        "get_event_details",
        "get_event_filter_key_values",
        "get_event_filter_keys",
        "get_filter_key_values",
        "get_issue_committers",
        "get_issue_details",
        "get_issue_filter_keys",
        "get_issue_ownership",
        "get_issues_by_function_name",
        "get_issues_by_raw_query",
        "get_issues_related_to_exception_type",
        "get_issues_stats",
        "get_latest_issue_event",
        "get_log_attributes_for_trace",
        "get_metric_attributes_for_trace",
        "get_metric_metadata",
        "get_organization_features",
        "get_organization_projects",
        "get_organization_slug",
        "get_profile_flamegraph",
        "get_replay_metadata",
        "get_repository_definition",
        "get_team_members",
        "get_trace_waterfall",
        "has_repo_code_mappings",
    }
)

PUBLIC_PROJECT_SEER_METHODS = frozenset(
    {
        "get_attributes_for_span",
        "get_error_event_details",
        "get_issues_for_transaction",
        "get_profile_details",
        "get_profiles_for_trace",
        "get_project_members",
        "get_replay_summary_logs",
        "get_trace_for_transaction",
        "get_transactions_for_project",
    }
)


REGISTRIES = pytest.mark.parametrize(
    ("name", "registry", "allowed"),
    [
        pytest.param(
            "seer_method_registry", seer_method_registry, SEER_METHODS, id="seer_method_registry"
        ),
        pytest.param(
            "public_org_seer_method_registry",
            public_org_seer_method_registry,
            PUBLIC_ORG_SEER_METHODS,
            id="public_org_seer_method_registry",
        ),
        pytest.param(
            "public_project_seer_method_registry",
            public_project_seer_method_registry,
            PUBLIC_PROJECT_SEER_METHODS,
            id="public_project_seer_method_registry",
        ),
    ],
)


@REGISTRIES
def test_no_new_seer_rpc_methods(
    name: str, registry: dict[str, SeerRpcMethod], allowed: frozenset[str]
) -> None:
    added = sorted(registry.keys() - allowed)
    assert not added, (
        f"{name} gained {added}. The Sentry<>Seer RPC surface is deprecated and being "
        "removed (see src/sentry/seer/endpoints/registry.py). Do not add RPC methods; "
        "add or extend a public API endpoint instead."
    )


@REGISTRIES
def test_no_removed_seer_rpc_methods_listed(
    name: str, registry: dict[str, SeerRpcMethod], allowed: frozenset[str]
) -> None:
    removed = sorted(allowed - registry.keys())
    assert not removed, (
        f"{name} no longer has {removed}. Drop them from the frozen list in this file, "
        "so they can't be added back without failing test_no_new_seer_rpc_methods."
    )
