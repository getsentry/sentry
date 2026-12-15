from sentry.investigations.types import (
    parse_investigation_participant,
    parse_participants_artifact,
)


def test_parse_investigation_participant() -> None:
    assert parse_investigation_participant({"name": "Helly R.", "email": "helly@example.com"}) == {
        "name": "Helly R.",
        "email": "helly@example.com",
    }
    assert parse_investigation_participant({"name": "Helly R.", "email": None}) == {
        "name": "Helly R."
    }
    assert parse_investigation_participant({"name": "Helly R.", "email": ""}) == {
        "name": "Helly R."
    }
    assert parse_investigation_participant({"name": " Helly R. "}) == {"name": "Helly R."}
    assert parse_investigation_participant({"name": " ", "email": "helly@example.com"}) is None
    assert parse_investigation_participant({"email": "helly@example.com"}) is None
    assert parse_investigation_participant({"name": 5}) is None
    assert parse_investigation_participant("Helly R.") is None


def test_parse_participants_artifact() -> None:
    assert parse_participants_artifact(
        {"participants": [{"name": "Helly R."}, {"email": "nameless@example.com"}, "Mark S."]}
    ) == {"participants": [{"name": "Helly R."}]}
    assert parse_participants_artifact({"participants": []}) == {"participants": []}
    assert parse_participants_artifact({"participants": "Helly R."}) is None
    assert parse_participants_artifact({}) is None
    assert parse_participants_artifact(None) is None
