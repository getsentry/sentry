from __future__ import annotations

from datetime import timedelta
from unittest.mock import Mock

from sentry.api.client import ApiError
from sentry.seer.anomaly_context.changes import NearbyChanges
from sentry.seer.anomaly_context.reader import SentryReader
from tests.sentry.seer.anomaly_context.test_helpers import START, WINDOWS, minute


def test_deploys_put_this_environment_first_and_name_the_others() -> None:
    changes = _changes(
        [
            _deploy("after", "production", 1),
            _deploy("before", "production", -5),
            _deploy("other", "vercel-production", -2),
            _deploy("older-other", "vercel-production", -9),
        ]
    )

    summary, deploys = changes.deploys()

    assert [(d["release"], d["environment"]) for d in deploys] == [
        ("before", "production"),
        ("after", "production"),
        ("other", "vercel-production"),
    ]
    assert "before to production at 2025-01-02T11:55:00 (5.0 min before the start)" in summary
    assert "other to vercel-production" in summary


def test_a_deploy_only_elsewhere_is_said_to_have_another_name() -> None:
    summary, _ = _changes([_deploy("1.0", "staging", -5)]).deploys()

    assert summary.startswith(
        "No deploy recorded under the environment name production. "
        "Nearest to other environments: 1.0 to staging"
    )


def test_an_old_release_counts_from_its_deploy_here() -> None:
    def release(version: str, deployed_to: str) -> dict[str, object]:
        return {
            "version": version,
            "dateCreated": (START - timedelta(days=9)).isoformat(),
            "dateReleased": None,
            "deployCount": 1,
            "lastDeploy": {"environment": deployed_to, "dateFinished": minute(-5).isoformat()},
        }

    _, releases = _changes(
        [release("elsewhere", "staging"), release("here", "production")]
    ).releases()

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


def test_flag_changes_for_another_environment_are_left_out() -> None:
    changes = _changes(
        {
            "data": [
                _log("unknown", {}),
                _log("staging", {"environment": "staging"}),
                _log("listed", {"environments": "staging, production"}),
            ]
        },
        [{"key": "listed", "totalValues": 4}],
    )

    _, flags = changes.feature_flags()

    assert [(c["flag"], c["incidentErrorsWithFlag"]) for c in flags] == [
        ("listed", 4),
        ("unknown", None),
    ]


def test_flag_changes_survive_unavailable_error_counts() -> None:
    changes = _changes({"data": [_log("beta", {})]}, ApiError(503, "unavailable"))

    _, [flag] = changes.feature_flags()

    assert flag["flag"] == "beta"
    assert flag["incidentErrorsWithFlag"] is None


def _changes(*responses: object) -> NearbyChanges:
    reader = Mock(spec=SentryReader, environment="production", windows=WINDOWS, project_ids=[1])
    reader.get.side_effect = responses
    reader.scope.return_value = {"environment": ["production"], "project": [1]}
    return NearbyChanges(reader)


def _deploy(release: str, environment: str, offset: int) -> dict[str, object]:
    return {
        "release": release,
        "environment": environment,
        "dateFinished": minute(offset).isoformat(),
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
