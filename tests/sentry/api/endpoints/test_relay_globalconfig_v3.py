from collections.abc import Callable
from copy import deepcopy
from typing import Any
from unittest.mock import patch

import meteorjson as orjson
import pytest
from django.test import override_settings
from django.urls import reverse
from sentry_relay.auth import SecretKey
from sentry_relay.processing import normalize_global_config

from sentry.relay.globalconfig import get_global_config
from sentry.testutils.helpers.options import override_options
from sentry.testutils.pytest.fixtures import django_db_all


@pytest.fixture
def call_endpoint(client: Any, relay: Any, private_key: SecretKey) -> Any:
    def inner(version: str, global_: Any) -> Any:
        path = reverse("sentry-api-0-relay-projectconfigs") + f"?version={version}"

        body = {"global": True} if global_ else {}
        raw_json, signature = private_key.pack(body)

        resp = client.post(
            path,
            data=raw_json,
            content_type="application/json",
            HTTP_X_SENTRY_RELAY_ID=relay.relay_id,
            HTTP_X_SENTRY_RELAY_SIGNATURE=signature,
        )

        return orjson.loads(resp.content), resp.status_code

    return inner


@pytest.mark.django_db
@pytest.mark.parametrize(
    "inbound_filters_custom_error_values", [[], [("MyError", "Mixed CASE message *")]]
)
@override_options(
    {
        # Set options to Relay's non-default values to avoid Relay skipping deserialization
        "profiling.profile_metrics.unsampled_profiles.enabled": True,
        "profiling.profile_metrics.unsampled_profiles.platforms": ["fake-platform"],
        "profiling.profile_metrics.unsampled_profiles.sample_rate": 1.0,
        "relay.span-usage-metric": True,
        "relay.sessions-eap.rollout-rate": 1.0,
        "relay.objectstore-attachments.sample-rate": 1.0,
        "relay.kafka.span-v2.sample-rate": 1.0,
        "relay.metric-bucket-distribution-encodings": {
            "profiles": "array",
            "spans": "array",
            "transactions": "array",
        },
        "relay.metric-bucket-set-encodings": {
            "profiles": "base64",
            "spans": "base64",
            "transactions": "base64",
        },
        "relay.attachment-inline.limit": 123,
        "relay.upload-max-chunk.size": 123,
        "relay.otel-metrics.max-histogram-buckets": 16,
    }
)
def test_global_config(inbound_filters_custom_error_values: list[str]) -> None:
    # Nest the settings override inside `override_options`: the `settings` fixture
    # is torn down after the decorator exits, which leaks the options into later tests.
    with override_settings(SENTRY_INBOUND_FILTER_CUSTOM_VALUES=inbound_filters_custom_error_values):
        config = get_global_config()

    normalized = normalize_global_config(config)
    expected = deepcopy(config)
    # Relay serializes case-insensitive glob patterns lowercased.
    _lowercase_glob_values(expected["filters"])

    # It is not allowed to specify `None` as default for an option.
    if not expected["options"]["relay.span-normalization.allowed_hosts"]:
        del expected["options"]["relay.span-normalization.allowed_hosts"]

    assert normalized == expected


def _lowercase_glob_values(node: object) -> None:
    if isinstance(node, dict):
        if node.get("op") == "glob":
            node["value"] = [value.lower() for value in node["value"]]
        for child in node.values():
            _lowercase_glob_values(child)
    elif isinstance(node, list):
        for child in node:
            _lowercase_glob_values(child)


@patch(
    "sentry.api.endpoints.relay.project_configs.get_global_config",
    lambda *args, **kargs: {"global_mock_config": True},
)
@pytest.mark.parametrize(
    ("version, request_global_config, expect_global_config"),
    [
        *((version, False, False) for version in (1, 2)),
        *((version, True, False) for version in (1, 2)),
        *((version, False, False) for version in (3,)),
        *((version, True, True) for version in (3,)),
    ],
)
@django_db_all
def test_return_global_config_on_right_version(
    call_endpoint: Callable[..., tuple[dict[str, Any], int]],
    version: int,
    request_global_config: bool,
    expect_global_config: bool,
) -> None:
    result, status_code = call_endpoint(version, request_global_config)
    assert status_code < 400
    if not expect_global_config:
        assert "global" not in result
    else:
        assert result.get("global") == {"global_mock_config": True}


@patch(
    "sentry.relay.globalconfig.get_global_generic_filters",
    lambda *args, **kwargs: {
        "version": 1,
        "filters": [
            {
                "id": "test-id",
                "isEnabled": False,
                "condition": {
                    "op": "not",
                    "inner": {
                        "op": "eq",
                        "name": "event.contexts.browser.name",
                        "value": "Firefox",
                    },
                },
            }
        ],
    },
)
@patch("sentry.relay.globalconfig.RELAY_OPTIONS", [])
@django_db_all
def test_global_config_valid_with_generic_filters() -> None:
    config = get_global_config()
    assert config == normalize_global_config(config)
