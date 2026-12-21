from typing import Any

import pytest

from sentry.event_manager import EventManager, get_event_type, materialize_metadata
from sentry.grouping.api import get_default_grouping_config_dict, load_grouping_config
from sentry.security import csp
from sentry.services import eventstore
from sentry.services.eventstore.models import Event
from sentry.testutils.pytest.fixtures import InstaSnapshotter, django_db_all
from tests.sentry.event_manager.interfaces import CustomSnapshotter as CustomSnapshotterBase

SnapshotInput = dict[str, Any]
CustomSnapshotter = CustomSnapshotterBase[SnapshotInput]


@pytest.fixture
def make_csp_snapshot(insta_snapshot: InstaSnapshotter) -> CustomSnapshotter:
    def inner(data: SnapshotInput) -> None:
        mgr = EventManager(
            data={"csp": data, "logentry": {"message": "XXX CSP MESSAGE NOT THROUGH RELAY XXX"}}
        )
        mgr.normalize()
        event_data = mgr.get_data()
        event_type = get_event_type(event_data)
        event_metadata = event_type.get_metadata(event_data)
        event_data.update(materialize_metadata(event_data, event_type, event_metadata))
        evt = eventstore.backend.create_event(project_id=1, data=event_data)
        interface = evt.interfaces.get("csp")

        insta_snapshot(
            {
                "errors": evt.data.get("errors"),
                "to_json": interface and interface.to_json(),
                "metadata": evt.get_event_metadata(),
                "title": evt.title,
            }
        )

    return inner


def test_basic(make_csp_snapshot: CustomSnapshotter) -> None:
    make_csp_snapshot(
        dict(
            document_uri="http://example.com",
            violated_directive="style-src cdn.example.com",
            blocked_uri="http://example.com/lol.css",
            effective_directive="style-src",
        )
    )


def test_coerce_blocked_uri_if_missing(make_csp_snapshot: CustomSnapshotter) -> None:
    make_csp_snapshot(dict(document_uri="http://example.com", effective_directive="script-src"))


@pytest.mark.parametrize(
    "input",
    [
        dict(
            document_uri="http://example.com/foo",
            effective_directive="img-src",
            blocked_uri="http://google.com/foo",
        ),
        dict(
            document_uri="http://example.com/foo", effective_directive="style-src", blocked_uri=""
        ),
        dict(
            document_uri="http://example.com/foo",
            effective_directive="script-src",
            blocked_uri="",
            violated_directive="script-src 'unsafe-inline'",
        ),
        dict(
            document_uri="http://example.com/foo",
            effective_directive="script-src",
            blocked_uri="",
            violated_directive="script-src 'unsafe-eval'",
        ),
        dict(
            document_uri="http://example.com/foo",
            effective_directive="script-src",
            blocked_uri="",
            violated_directive="script-src example.com",
        ),
        dict(
            document_uri="http://example.com/foo",
            effective_directive="script-src",
            blocked_uri="data:text/plain;base64,SGVsbG8sIFdvcmxkIQ%3D%3D",
        ),
        dict(
            document_uri="http://example.com/foo",
            effective_directive="script-src",
            blocked_uri="data",
        ),
        dict(
            document_uri="http://example.com/foo",
            effective_directive="style-src-elem",
            blocked_uri="http://fonts.google.com/foo",
        ),
        dict(
            document_uri="http://example.com/foo",
            effective_directive="script-src-elem",
            blocked_uri="http://cdn.ajaxapis.com/foo",
        ),
    ],
)
def test_get_message(make_csp_snapshot: CustomSnapshotter, input: SnapshotInput) -> None:
    make_csp_snapshot(input)


def make_csp_event(data: SnapshotInput) -> Event:
    # Skips normalization, which would drop an explicit null before the interface sees it.
    return eventstore.backend.create_event(project_id=1, data={"csp": data})


@django_db_all
@pytest.mark.parametrize(
    "blocked_uri",
    [
        pytest.param({}, id="missing"),
        pytest.param({"blocked_uri": None}, id="null"),
    ],
)
@pytest.mark.parametrize(
    ("violated_directive", "local_script_violation_type"),
    [
        pytest.param("script-src example.com", None, id="not-local-script"),
        pytest.param("script-src 'unsafe-inline'", "unsafe-inline", id="unsafe-inline"),
        pytest.param("script-src 'unsafe-eval'", "unsafe-eval", id="unsafe-eval"),
    ],
)
def test_missing_blocked_uri_groups_like_empty_blocked_uri(
    blocked_uri: SnapshotInput,
    violated_directive: str,
    local_script_violation_type: str | None,
) -> None:
    report = dict(
        document_uri="http://example.com/foo",
        effective_directive="script-src",
        violated_directive=violated_directive,
    )
    grouping_config = load_grouping_config(get_default_grouping_config_dict())
    event = make_csp_event({**report, **blocked_uri})
    empty_blocked_uri_event = make_csp_event({**report, "blocked_uri": ""})

    interface = event.interfaces["csp"]
    assert interface.blocked_uri is None
    assert interface.normalized_blocked_uri == csp.LOCAL
    assert interface.local_script_violation_type == local_script_violation_type
    assert event.get_hashes(grouping_config) == empty_blocked_uri_event.get_hashes(grouping_config)
