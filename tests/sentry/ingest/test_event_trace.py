from unittest import mock

import sentry_sdk
from sentry_sdk import traces

from sentry.ingest.event_trace import continue_event_trace, event_trace_headers

EVENT_ID = "1b10a621377c4c8782adba329379d61c"


def test_headers_carry_the_event_id_as_trace_id() -> None:
    traces.new_trace()

    headers = event_trace_headers(EVENT_ID)

    assert headers["sentry-trace"] == EVENT_ID
    assert f"sentry-trace_id={EVENT_ID}" in headers["baggage"]


def test_headers_accept_an_event_id_with_dashes() -> None:
    traces.new_trace()

    headers = event_trace_headers("1b10a621-377c-4c87-82ad-ba329379d61c")

    assert headers["sentry-trace"] == EVENT_ID


def test_sample_rand_is_the_scaled_prefix_of_the_event_id() -> None:
    traces.new_trace()

    # 0x1b10a621 / 2**32 = 0.105722..., cut to six decimals as Relay does.
    assert "sentry-sample_rand=0.105722" in event_trace_headers(EVENT_ID)["baggage"]
    assert "sentry-sample_rand=0.000000" in event_trace_headers("0" * 32)["baggage"]
    assert "sentry-sample_rand=0.999999" in event_trace_headers("f" * 32)["baggage"]


def test_headers_are_empty_for_an_event_id_that_is_not_a_uuid() -> None:
    assert event_trace_headers("not-an-event-id") == {}


def test_headers_name_the_current_span_as_parent_inside_the_event_trace() -> None:
    span = mock.Mock(trace_id=EVENT_ID)
    traceparent = f"{EVENT_ID}-a889ec1655356469-1"

    with (
        mock.patch.object(traces, "get_current_span", return_value=span),
        mock.patch.object(sentry_sdk, "get_traceparent", return_value=traceparent),
    ):
        assert event_trace_headers(EVENT_ID) == {"sentry-trace": traceparent}


def test_headers_ignore_a_current_span_of_another_trace() -> None:
    span = mock.Mock(trace_id="f" * 32)

    with (
        mock.patch.object(traces, "get_current_span", return_value=span),
        mock.patch.object(
            sentry_sdk, "get_traceparent", return_value=f"{'f' * 32}-a889ec1655356469-1"
        ),
    ):
        assert event_trace_headers(EVENT_ID)["sentry-trace"] == EVENT_ID


def test_continue_event_trace_sets_the_trace_and_the_sample_rand() -> None:
    with sentry_sdk.isolation_scope(), sentry_sdk.new_scope() as scope:
        traces.new_trace()

        continue_event_trace(EVENT_ID)

        context = scope.get_active_propagation_context()
        assert context.trace_id == EVENT_ID
        assert context.parent_span_id is None
        assert context.baggage is not None
        assert context.baggage._sample_rand() == 0.105722
