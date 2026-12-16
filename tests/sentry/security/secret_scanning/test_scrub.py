from sentry.security.secret_scanning.scrub import scrub_tokens_from_event


def test_scrub_drops_request_body_and_frame_vars() -> None:
    event = {
        "request": {"url": "https://example", "data": "sntrys_secret"},
        "exception": {
            "values": [{"stacktrace": {"frames": [{"function": "post", "vars": {"token": "s"}}]}}]
        },
        "threads": {"values": [{"stacktrace": {"frames": [{"vars": {"token": "s"}}]}}]},
    }
    scrubbed = scrub_tokens_from_event(event, {})  # type: ignore[arg-type]
    assert "data" not in scrubbed["request"]
    assert scrubbed["request"]["url"] == "https://example"
    for interface in ("exception", "threads"):
        for value in scrubbed[interface]["values"]:
            for frame in value["stacktrace"]["frames"]:
                assert "vars" not in frame


def test_scrub_tolerates_missing_interfaces() -> None:
    assert scrub_tokens_from_event({}, {}) == {}  # type: ignore[arg-type]
