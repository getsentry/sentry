import io
from collections.abc import Generator
from pathlib import Path
from typing import Any
from unittest import mock

import pytest
import vroomrs
from django.http import HttpResponse
from django.test import override_settings

from sentry.models.files.utils import get_profiles_storage
from sentry.profiles.raw_read_shadow import (
    MAX_REPORTED_PATHS,
    diff_paths,
    shadow_compare_raw_chunk,
    shadow_compare_raw_profile,
)
from sentry.utils import json

ORGANIZATION_ID = 1
PROJECT_ID = 2
PROFILER_ID = "76e564243495495da5bb90152d3afdef"
CHUNK_ID = "11cde81c68384f67afd587b3766f1285"


def _chunk_payload() -> dict[str, Any]:
    return {
        "chunk_id": CHUNK_ID,
        "profiler_id": PROFILER_ID,
        "client_sdk": {"name": "sentry.python", "version": "2.13.0"},
        "environment": "production",
        "platform": "python",
        "release": "1.0",
        "version": "2",
        "organization_id": ORGANIZATION_ID,
        "project_id": PROJECT_ID,
        "received": 1710805688.237,
        "retention_days": 90,
        "profile": {
            "frames": [{"function": "main", "module": "app", "lineno": 1, "in_app": True}],
            "stacks": [[0]],
            "samples": [{"timestamp": 1710805688.0, "thread_id": "1", "stack_id": 0}],
            "thread_metadata": {"1": {"name": "MainThread"}},
        },
    }


@pytest.fixture
def stored_chunk(tmp_path: Path) -> Generator[vroomrs.ProfileChunk]:
    """A chunk written to profiles storage the way the ingest task writes it."""
    with override_settings(SENTRY_PROFILES_FILE_STORAGE_CONFIG={"location": str(tmp_path)}):
        chunk = vroomrs.profile_chunk_from_json_str_and_version(json.dumps(_chunk_payload()), "2")
        get_profiles_storage().save(chunk.storage_path(), io.BytesIO(chunk.compress()))
        yield chunk


def _results(mock_metrics: mock.MagicMock) -> list[str]:
    return [c.kwargs["tags"]["result"] for c in mock_metrics.incr.call_args_list]


@mock.patch("sentry.profiles.raw_read_shadow.metrics")
def test_chunk_match(mock_metrics: mock.MagicMock, stored_chunk: vroomrs.ProfileChunk) -> None:
    vroom_response = HttpResponse(stored_chunk.to_json_bytes(), status=200)

    shadow_compare_raw_chunk(vroom_response, ORGANIZATION_ID, PROJECT_ID, PROFILER_ID, CHUNK_ID)

    assert _results(mock_metrics) == ["match"]


@mock.patch("sentry.profiles.raw_read_shadow.logger")
@mock.patch("sentry.profiles.raw_read_shadow.metrics")
def test_chunk_mismatch_logs_paths(
    mock_metrics: mock.MagicMock, mock_logger: mock.MagicMock, stored_chunk: vroomrs.ProfileChunk
) -> None:
    payload = json.loads(stored_chunk.to_json_bytes())
    payload["environment"] = "staging"
    payload["profile"]["frames"][0]["only_vroom_sends_this"] = True
    vroom_response = HttpResponse(json.dumps(payload), status=200)

    shadow_compare_raw_chunk(vroom_response, ORGANIZATION_ID, PROJECT_ID, PROFILER_ID, CHUNK_ID)

    assert _results(mock_metrics) == ["mismatch"]
    mock_logger.warning.assert_called_once()
    assert mock_logger.warning.call_args.kwargs["extra"]["paths"] == [
        "$.environment",
        "$.profile.frames[].only_vroom_sends_this (only in vroom)",
    ]


@mock.patch("sentry.profiles.raw_read_shadow.metrics")
def test_missing_blob_is_an_error(mock_metrics: mock.MagicMock, tmp_path: Path) -> None:
    vroom_response = HttpResponse(json.dumps(_chunk_payload()), status=200)

    with override_settings(SENTRY_PROFILES_FILE_STORAGE_CONFIG={"location": str(tmp_path)}):
        shadow_compare_raw_chunk(vroom_response, ORGANIZATION_ID, PROJECT_ID, PROFILER_ID, CHUNK_ID)

    assert _results(mock_metrics) == ["error"]


@mock.patch("sentry.profiles.raw_read_shadow.get_profiles_storage")
@mock.patch("sentry.profiles.raw_read_shadow.metrics")
def test_skips_vroom_errors(mock_metrics: mock.MagicMock, mock_storage: mock.MagicMock) -> None:
    shadow_compare_raw_chunk(
        HttpResponse(status=404), ORGANIZATION_ID, PROJECT_ID, PROFILER_ID, CHUNK_ID
    )

    mock_storage.assert_not_called()
    mock_metrics.incr.assert_not_called()


@mock.patch("sentry.profiles.raw_read_shadow.get_profiles_storage")
@mock.patch("sentry.profiles.raw_read_shadow.metrics")
def test_profile_reads_vroom_storage_path(
    mock_metrics: mock.MagicMock, mock_storage: mock.MagicMock
) -> None:
    mock_storage.return_value.open.side_effect = FileNotFoundError

    shadow_compare_raw_profile(
        HttpResponse(b"{}", status=200),
        ORGANIZATION_ID,
        PROJECT_ID,
        "ba06cbd5-2dfe-4d56-9995-8cbe1cb0acc8",
    )

    mock_storage.return_value.open.assert_called_once_with(
        f"{ORGANIZATION_ID}/{PROJECT_ID}/ba06cbd52dfe4d5699958cbe1cb0acc8"
    )
    assert _results(mock_metrics) == ["error"]


def test_diff_paths() -> None:
    assert diff_paths({"a": 1, "b": [1, 2]}, {"a": 1.0, "b": [1, 2]}) == []
    assert diff_paths({"a": [1, 2]}, {"a": [1]}) == ["$.a (length)"]
    assert diff_paths({"a": 1}, {"b": 1}) == ["$.a (only in vroom)", "$.b (only in vroomrs)"]


def test_diff_paths_is_capped() -> None:
    from_vroom = {f"k{i}": i for i in range(MAX_REPORTED_PATHS * 2)}

    assert len(diff_paths(from_vroom, {})) == MAX_REPORTED_PATHS
