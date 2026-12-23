from __future__ import annotations

from datetime import timedelta
from unittest.mock import Mock

import pytest

from sentry.api.client import ApiError
from sentry.seer.anomaly_context.changes import NearbyChanges
from sentry.seer.anomaly_context.reader import SentryReader
from tests.sentry.seer.anomaly_context.test_helpers import START, WINDOWS, minute


@pytest.fixture
def reader() -> Mock:
    return Mock(spec=SentryReader, environment="production", windows=WINDOWS)


def test_deploys_put_this_environment_first_and_name_the_others(reader: Mock) -> None:
    reader.deploys.return_value = [
        _deploy("after", "production", 1),
        _deploy("before", "production", -5),
        _deploy("other", "vercel-production", -2),
        _deploy("older-other", "vercel-production", -9),
    ]

    summary, deploys = NearbyChanges(reader).deploys()

    assert [(d["release"], d["environment"]) for d in deploys] == [
        ("before", "production"),
        ("after", "production"),
        ("other", "vercel-production"),
    ]
    assert "before to production at 2025-01-02T11:55:00 (5.0 min before the start)" in summary
    assert "other to vercel-production" in summary


def test_a_deploy_only_elsewhere_is_said_to_have_another_name(reader: Mock) -> None:
    reader.deploys.return_value = [_deploy("1.0", "staging", -5)]

    summary, _ = NearbyChanges(reader).deploys()

    assert summary.startswith(
        "No deploy recorded under the environment name production. "
        "Nearest to other environments: 1.0 to staging"
    )


def test_an_old_release_counts_from_its_deploy_here(reader: Mock) -> None:
    def release(version: str, deployed_to: str) -> dict[str, object]:
        return {
            "version": version,
            "dateCreated": START - timedelta(days=9),
            "dateReleased": None,
            "deployCount": 1,
            "lastDeploy": {"environment": deployed_to, "dateFinished": minute(-5)},
        }

    reader.releases.return_value = [release("elsewhere", "staging"), release("here", "production")]

    _, releases = NearbyChanges(reader).releases()

    assert releases == {
        "near": [
            {
                "version": "here",
                "at": "2025-01-02T11:55:00",
                "deploys": 1,
                "minutesBeforeStart": 5.0,
            }
        ],
        "latest": "elsewhere",
    }


def test_flag_changes_for_another_environment_are_left_out(reader: Mock) -> None:
    reader.flag_changes.return_value = [
        _log("unknown", {}),
        _log("staging", {"environment": "staging"}),
        _log("listed", {"environments": "staging, production"}),
    ]
    reader.flag_counts.return_value = [{"key": "listed", "totalValues": 4}]

    _, flags = NearbyChanges(reader).feature_flags()

    assert [(c["flag"], c["incidentErrorsWithFlag"]) for c in flags] == [
        ("listed", 4),
        ("unknown", None),
    ]


def test_flag_changes_survive_unavailable_error_counts(reader: Mock) -> None:
    reader.flag_changes.return_value = [_log("beta", {})]
    reader.flag_counts.side_effect = ApiError(503, "unavailable")

    _, [flag] = NearbyChanges(reader).feature_flags()

    assert flag["flag"] == "beta"
    assert flag["incidentErrorsWithFlag"] is None


def _deploy(release: str, environment: str, offset: int) -> dict[str, object]:
    return {
        "release": release,
        "environment": environment,
        "dateFinished": minute(offset),
        "projects": [{"slug": "web"}],
    }


def _log(flag: str, tags: dict[str, object]) -> dict[str, object]:
    return {
        "flag": flag,
        "action": "updated",
        "createdAt": minute(-1).isoformat(),
        "createdBy": None,
        "tags": tags,
    }
