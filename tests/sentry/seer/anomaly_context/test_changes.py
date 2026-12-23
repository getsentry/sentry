from __future__ import annotations

from datetime import timedelta

from sentry.seer.anomaly_context.changes import (
    Deploy,
    DeployProject,
    FlagLog,
    LastDeploy,
    Release,
    deploys_lookup,
    flags_lookup,
    releases_lookup,
)
from tests.sentry.seer.anomaly_context.test_helpers import START, WINDOWS, minute


def _deploy(release: str, environment: str, offset: int) -> Deploy:
    return Deploy(
        release=release,
        environment=environment,
        dateFinished=minute(offset),
        projects=[DeployProject(slug="web")],
    )


def test_deploys_put_this_environment_first_and_name_the_others() -> None:
    lookup = deploys_lookup(
        [
            _deploy("after", "production", 1),
            _deploy("before", "production", -5),
            _deploy("other", "vercel-production", -2),
            _deploy("older-other", "vercel-production", -9),
        ],
        WINDOWS,
        "production",
    )

    assert isinstance(lookup["result"], list)
    assert [(d["release"], d["environment"]) for d in lookup["result"]] == [
        ("before", "production"),
        ("after", "production"),
        ("other", "vercel-production"),
    ]
    assert (
        "before to production at 2025-01-02T11:55:00 (5.0 min before the start)"
        in (lookup["summary"])
    )
    assert "other to vercel-production" in lookup["summary"]


def test_a_deploy_only_elsewhere_is_said_to_have_another_name() -> None:
    lookup = deploys_lookup([_deploy("1.0", "staging", -5)], WINDOWS, "production")

    assert lookup["summary"].startswith(
        "No deploy recorded under the environment name production. "
        "Nearest to other environments: 1.0 to staging"
    )


def test_an_old_release_counts_from_its_deploy_here() -> None:
    def release(version: str, deployed_to: str) -> Release:
        return Release(
            version=version,
            dateCreated=START - timedelta(days=9),
            dateReleased=None,
            deployCount=1,
            lastDeploy=LastDeploy(environment=deployed_to, dateFinished=minute(-5)),
        )

    lookup = releases_lookup(
        [release("elsewhere", "staging"), release("here", "production")], WINDOWS, "production"
    )

    assert lookup["result"] == {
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
    def log(flag: str, tags: dict[str, object]) -> FlagLog:
        return FlagLog(flag=flag, action="updated", createdAt=minute(-1), createdBy=None, tags=tags)

    lookup = flags_lookup(
        [
            log("unknown", {}),
            log("staging", {"environment": "staging"}),
            log("listed", {"environments": "staging, production"}),
        ],
        {"listed": 4},
        "production",
    )

    assert isinstance(lookup["result"], list)
    assert [(c["flag"], c["incidentErrorsWithFlag"]) for c in lookup["result"]] == [
        ("listed", 4),
        ("unknown", None),
    ]
