from collections.abc import Mapping
from unittest import mock

import pytest
from django.test import override_settings

from sentry.eventstream.types import EventStreamEventType
from sentry.outage_detector import collect, errors
from sentry.outage_detector.collect import CountFlusher
from sentry.outage_detector.errors import failed_host
from sentry.outage_detector.keys import bucket_key, bucket_start
from sentry.services.eventstore.models import Event
from sentry.tasks.post_process import count_dependency_errors, post_process_group
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.datetime import before_now
from sentry.testutils.helpers.options import override_options
from sentry.utils import redis


def _exc(module: str | None, type: str, value: str) -> dict[str, object]:
    exception: dict[str, object] = {"type": type, "value": value}
    if module is not None:
        exception["module"] = module
    return exception


# Chains list the oldest cause first, like they're stored on the event. The messages come from
# urllib3 2.x before 2.8 (which shows the connection as `<... object at 0x...>`) and from 2.8.
_NEW_CONNECTION = (
    "NewConnectionError('<urllib3.connection.HTTPSConnection object at 0x7f3c2a1b5e50>: "
    "Failed to establish a new connection: [Errno 111] Connection refused')"
)
_MAX_RETRIES = (
    "HTTPSConnectionPool(host='api.stripe.com', port=443): Max retries exceeded with url: "
    "/v1/charges (Caused by {cause})"
)
REQUESTS_CONNECT_CHAIN = [
    _exc(None, "ConnectionRefusedError", "[Errno 111] Connection refused"),
    _exc(
        "urllib3.exceptions",
        "NewConnectionError",
        "<urllib3.connection.HTTPSConnection object at 0x7f3c2a1b5e50>: Failed to establish a "
        "new connection: [Errno 111] Connection refused",
    ),
    _exc("urllib3.exceptions", "MaxRetryError", _MAX_RETRIES.format(cause=_NEW_CONNECTION)),
    _exc("requests.exceptions", "ConnectionError", _MAX_RETRIES.format(cause=_NEW_CONNECTION)),
]


def _requests_chain(type: str, cause: str) -> list[dict[str, object]]:
    """What requests stores when urllib3's retries give up with `cause`."""
    message = _MAX_RETRIES.format(cause=cause)
    return [
        _exc("urllib3.exceptions", "MaxRetryError", message),
        _exc("requests.exceptions", type, message),
    ]


@pytest.mark.parametrize(
    "platform,exceptions,host",
    [
        ("python", REQUESTS_CONNECT_CHAIN, "api.stripe.com"),
        # The MaxRetryError alone is enough, since it's the one that names the host.
        ("python", REQUESTS_CONNECT_CHAIN[2:3], "api.stripe.com"),
        (
            "python",
            _requests_chain(
                "ConnectTimeout",
                "ConnectTimeoutError(<urllib3.connection.HTTPSConnection object at 0x7f3c2a1b5e50>, "
                "'Connection to api.stripe.com timed out. (connect timeout=5)')",
            ),
            "api.stripe.com",
        ),
        (
            "python",
            _requests_chain(
                "ConnectionError",
                'NameResolutionError("<urllib3.connection.HTTPSConnection object at '
                "0x7f3c2a1b5e50>: Failed to resolve 'api.stripe.com' ([Errno -3] Temporary "
                'failure in name resolution)")',
            ),
            "api.stripe.com",
        ),
        (
            "python",
            _requests_chain(
                "ConnectionError",
                "ProtocolError('Connection aborted.', ConnectionResetError(104, "
                "'Connection reset by peer'))",
            ),
            "api.stripe.com",
        ),
        (
            "python",
            _requests_chain(
                "ConnectionError",
                "ProtocolError('Connection aborted.', RemoteDisconnected('Remote end closed "
                "connection without response'))",
            ),
            "api.stripe.com",
        ),
        (
            "python",
            _requests_chain(
                "ConnectionError",
                "NewConnectionError(\"HTTPSConnection(host='api.stripe.com', port=443): Failed to "
                'establish a new connection: [Errno 111] Connection refused")',
            ),
            "api.stripe.com",
        ),
        (
            "python",
            _requests_chain(
                "ConnectionError",
                "NameResolutionError(\"HTTPSConnection(host='api.stripe.com', port=443): Failed "
                "to resolve 'api.stripe.com' ([Errno -3] Temporary failure in name "
                'resolution)")',
            ),
            "api.stripe.com",
        ),
        (
            "python",
            _requests_chain(
                "ProxyError",
                "ProxyError('Unable to connect to proxy', NewConnectionError(\"HTTPSConnection("
                "host='proxy.internal', port=8080): Failed to establish a new connection: "
                '[Errno 111] Connection refused"))',
            ),
            None,
        ),
        # Retries on 429 or 5xx, TLS failures and proxy failures are the caller's problem.
        (
            "python",
            _requests_chain("RetryError", "ResponseError('too many 429 error responses')"),
            None,
        ),
        (
            "python",
            _requests_chain("RetryError", "ResponseError('too many 503 error responses')"),
            None,
        ),
        (
            "python",
            [
                _exc(
                    "urllib3.exceptions",
                    "SSLError",
                    "[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed: unable to get "
                    "local issuer certificate (_ssl.c:1006)",
                ),
                *_requests_chain(
                    "SSLError",
                    "SSLError(SSLCertVerificationError(1, '[SSL: CERTIFICATE_VERIFY_FAILED] "
                    "certificate verify failed: unable to get local issuer certificate "
                    "(_ssl.c:1006)'))",
                ),
            ],
            None,
        ),
        (
            "python",
            _requests_chain(
                "ProxyError",
                "ProxyError('Unable to connect to proxy', NewConnectionError('<urllib3.connection."
                "HTTPSConnection object at 0x7f3c2a1b5e50>: Failed to establish a new connection: "
                "[Errno 111] Connection refused'))",
            ),
            None,
        ),
        (
            "python",
            [
                _exc(
                    "urllib3.exceptions",
                    "ReadTimeoutError",
                    "HTTPSConnectionPool(host='api.openai.com', port=443): Read timed out. "
                    "(read timeout=10)",
                )
            ],
            "api.openai.com",
        ),
        # The app wraps the client error in its own exception.
        (
            "python",
            [*REQUESTS_CONNECT_CHAIN, _exc("myapp.errors", "PaymentError", "charge failed")],
            "api.stripe.com",
        ),
        (
            "python",
            [
                _exc(
                    "requests.exceptions",
                    "ReadTimeout",
                    "HTTPSConnectionPool(host='API.OpenAI.com', port=443): Read timed out. "
                    "(read timeout=10)",
                )
            ],
            "api.openai.com",
        ),
        (
            "python",
            [
                _exc(
                    "requests.exceptions",
                    "HTTPError",
                    "503 Server Error: Service Unavailable for url: https://api.stripe.com/v1/x",
                )
            ],
            "api.stripe.com",
        ),
        (
            "python",
            [
                _exc(
                    "requests.exceptions",
                    "HTTPError",
                    "502 Server Error: Bad Gateway for url: https://sk_test:x@api.stripe.com/v1/x",
                )
            ],
            "api.stripe.com",
        ),
        (
            "python",
            [
                _exc(
                    "requests.exceptions",
                    "HTTPError",
                    "429 Client Error: Too Many Requests for url: https://api.stripe.com/v1/x",
                )
            ],
            None,
        ),
        (
            "python",
            [
                _exc(
                    "httpx",
                    "HTTPStatusError",
                    "Server error '502 Bad Gateway' for url 'https://api.anthropic.com/v1/messages'"
                    "\nFor more information check: https://developer.mozilla.org/502",
                )
            ],
            "api.anthropic.com",
        ),
        (
            "python",
            [
                _exc(
                    "httpx",
                    "HTTPStatusError",
                    "Client error '404 Not Found' for url 'https://api.anthropic.com/v1/x'",
                )
            ],
            None,
        ),
        # An `@` after the host isn't user info.
        (
            "python",
            [
                _exc(
                    "httpx",
                    "HTTPStatusError",
                    "Server error '503 Service Unavailable' for url "
                    "'https://api.example.com?email=a@api.stripe.com'",
                )
            ],
            "api.example.com",
        ),
        # httpx connect errors don't name the host.
        ("python", [_exc("httpx", "ConnectError", "[Errno 111] Connection refused")], None),
        # Same type name from a module we don't list.
        (
            "python",
            [_exc("myapp.errors", "ConnectionError", "HTTPSConnectionPool(host='api.stripe.com')")],
            None,
        ),
        # requests errors without urllib3's host in the message.
        (
            "python",
            [
                _exc(
                    "requests.exceptions",
                    "ConnectionError",
                    "('Connection aborted.', RemoteDisconnected('Remote end closed connection'))",
                )
            ],
            None,
        ),
        (
            "ruby",
            [
                _exc(
                    "Errno",
                    "Errno::ECONNREFUSED",
                    "Failed to open TCP connection to api.stripe.com:443 (Connection refused - "
                    'connect(2) for "api.stripe.com" port 443)',
                )
            ],
            "api.stripe.com",
        ),
        (
            "ruby",
            [
                _exc(
                    "Net",
                    "Net::OpenTimeout",
                    "Failed to open TCP connection to api.twilio.com:443 (execution expired)",
                )
            ],
            "api.twilio.com",
        ),
        ("ruby", [_exc("Net", "Net::ReadTimeout", "Net::ReadTimeout with #<TCPSocket>")], None),
        # Don't match a Python chain on a Ruby event, or the other way round.
        ("ruby", REQUESTS_CONNECT_CHAIN, None),
        ("javascript", REQUESTS_CONNECT_CHAIN, None),
        ("python", [{"type": "ConnectionError", "value": None}], None),
        (
            "python",
            [
                _exc(
                    "requests.exceptions",
                    "ReadTimeout",
                    f"HTTPSConnectionPool(host='{'a.' * 200}api.stripe.com', port=443): "
                    "Read timed out. (read timeout=10)",
                )
            ],
            None,
        ),
        ("python", [], None),
    ],
)
def test_failed_host(
    platform: str, exceptions: list[Mapping[str, object]], host: str | None
) -> None:
    assert failed_host(platform, exceptions) == host


COLLECT_OPTIONS = {
    "outage_detector.collect": True,
    "outage_detector.collect.rollout": 1.0,
    "outage_detector.window_seconds": 30,
}


class CountErrorEventTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.flusher = CountFlusher(background=False)
        patcher = mock.patch.object(errors, "count_flusher", self.flusher)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _store(
        self,
        exceptions: list[dict[str, object]],
        sdk_name: str = "sentry.python.django",
        age_seconds: int = 5,
    ) -> Event:
        event = self.store_event(
            data={
                "platform": "python",
                "sdk": {"name": sdk_name, "version": "2.0.0"},
                "timestamp": before_now(seconds=age_seconds).isoformat(),
                "exception": {"values": exceptions},
            },
            project_id=self.project.id,
        )
        event.data.save()
        return event

    def _post_process(self, event: Event) -> None:
        post_process_group(
            is_new=True,
            is_regression=False,
            is_new_group_environment=True,
            group_id=event.group_id,
            event_id=event.event_id,
            project_id=event.project_id,
            eventstream_type=EventStreamEventType.Error.value,
        )

    def _key(self, event: Event, client_class: str = "backend") -> str:
        return bucket_key(30, client_class, "stripe", bucket_start(event.datetime.timestamp(), 30))

    def _stored(self, key: str) -> dict[str, str]:
        assert self.flusher.flush()
        return redis.redis_clusters.get("default").hgetall(key)

    def test_counts_connection_error(self) -> None:
        event = self._store(REQUESTS_CONNECT_CHAIN)
        with override_options(COLLECT_OPTIONS):
            self._post_process(event)
        key = self._key(event)
        assert self._stored(key) == {f"{self.organization.id}:{self.project.id}:error:1": "1"}
        assert redis.redis_clusters.get("default").ttl(key) > 0

    def test_emits_the_counted_call(self) -> None:
        event = self._store(REQUESTS_CONNECT_CHAIN)
        with override_options(COLLECT_OPTIONS):
            self._post_process(event)
        with mock.patch.object(collect, "metrics") as metrics:
            assert self.flusher.flush()
        metrics.incr.assert_any_call(
            "outage_detector.collect.calls",
            amount=1,
            tags={"class": "backend", "outcome": "error", "vendor": "stripe"},
        )

    def test_github_web_hosts_are_apart_from_the_api(self) -> None:
        events = [
            self._store(
                [
                    _exc(
                        "requests.exceptions",
                        "HTTPError",
                        f"502 Server Error: Bad Gateway for url: https://{host}/{path}",
                    )
                ]
            )
            for host, path in [
                ("api.github.com", "repos/org/repo"),
                ("github.com", "login/oauth/access_token"),
                ("codeload.github.com", "org/repo/tar.gz/main"),
            ]
        ]
        with override_options(COLLECT_OPTIONS):
            for event in events:
                self._post_process(event)
        with mock.patch.object(collect, "metrics") as metrics:
            assert self.flusher.flush()
        metrics.incr.assert_any_call(
            "outage_detector.collect.calls",
            amount=1,
            tags={"class": "backend", "outcome": "error", "vendor": "github"},
        )
        metrics.incr.assert_any_call(
            "outage_detector.collect.calls",
            amount=2,
            tags={"class": "backend", "outcome": "error", "vendor": "github-web"},
        )

    def test_classifies_by_sdk_name(self) -> None:
        event = self._store(REQUESTS_CONNECT_CHAIN, sdk_name="sentry.java.android")
        with override_options(COLLECT_OPTIONS):
            self._post_process(event)
        assert self._stored(self._key(event, "mobile")) == {
            f"{self.organization.id}:{self.project.id}:error:1": "1"
        }
        assert self._stored(self._key(event)) == {}

    def test_skips_unlisted_errors(self) -> None:
        event = self._store([_exc(None, "ValueError", "bad")])
        with override_options(COLLECT_OPTIONS):
            self._post_process(event)
        assert self._stored(self._key(event)) == {}

    def test_skips_when_collect_is_off(self) -> None:
        event = self._store(REQUESTS_CONNECT_CHAIN)
        with override_options({**COLLECT_OPTIONS, "outage_detector.collect": False}):
            self._post_process(event)
        assert self._stored(self._key(event)) == {}

    def test_skips_orgs_outside_rollout(self) -> None:
        event = self._store(REQUESTS_CONNECT_CHAIN)
        with override_options({**COLLECT_OPTIONS, "outage_detector.collect.rollout": 0.0}):
            self._post_process(event)
        assert self._stored(self._key(event)) == {}

    def test_skips_reprocessed_events(self) -> None:
        event = self._store(REQUESTS_CONNECT_CHAIN)
        assert event.group is not None
        with override_options(COLLECT_OPTIONS):
            count_dependency_errors({"event": event.for_group(event.group), "is_reprocessed": True})
        assert self._stored(self._key(event)) == {}

    def test_skips_old_events(self) -> None:
        event = self._store(REQUESTS_CONNECT_CHAIN, age_seconds=16 * 60)
        with override_options(COLLECT_OPTIONS):
            self._post_process(event)
        assert self.flusher._pending.skipped == {"too_old": 1}
        assert self._stored(self._key(event)) == {}

    def test_counts_late_events(self) -> None:
        event = self._store(REQUESTS_CONNECT_CHAIN, age_seconds=4 * 60)
        with override_options(COLLECT_OPTIONS):
            self._post_process(event)
        assert self.flusher._pending.late == 1
        assert self._stored(self._key(event)) == {
            f"{self.organization.id}:{self.project.id}:error:1": "1"
        }

    def test_missing_cluster_doesnt_fail_post_process(self) -> None:
        event = self._store(REQUESTS_CONNECT_CHAIN)
        with (
            override_options(COLLECT_OPTIONS),
            override_settings(SENTRY_OUTAGE_DETECTOR_REDIS_CLUSTER="missing"),
        ):
            self._post_process(event)
            assert not self.flusher.flush()
