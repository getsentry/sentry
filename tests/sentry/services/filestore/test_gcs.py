from unittest import mock

import pytest
from google.api_core.exceptions import (
    BadGateway,
    Forbidden,
    InternalServerError,
    ServiceUnavailable,
)

_ServiceUnavailable = ServiceUnavailable
_InternalServerError = InternalServerError
_BadGateway = BadGateway
_Forbidden = Forbidden

from sentry.services.filestore.gcs import (
    GCS_RETRIES,
    GCS_RETRY_MAX_DELAY,
    GoogleCloudStorageWithReplayUploadPolicy,
    try_repeated,
)

# These tests patch the modules' own `time` references. Patching `time.sleep` would also count the
# sleeps of every other thread in the test process.


def test_try_repeated_succeeds_without_sleeping() -> None:
    func = mock.Mock(return_value="ok")

    with mock.patch("sentry.services.filestore.gcs.time") as mock_time:
        assert try_repeated(func) == "ok"

    assert func.call_count == 1
    assert mock_time.sleep.call_count == 0


def test_try_repeated_sleeps_between_retries_then_succeeds() -> None:
    func = mock.Mock(side_effect=[_ServiceUnavailable("503"), "ok"])

    with mock.patch("sentry.services.filestore.gcs.time") as mock_time:
        assert try_repeated(func) == "ok"

    assert func.call_count == 2
    # One backoff between the failed attempt and the successful retry.
    assert mock_time.sleep.call_count == 1
    assert mock_time.sleep.call_args[0][0] >= 0


def test_try_repeated_backs_off_on_every_retry_before_raising() -> None:
    func = mock.Mock(side_effect=_ServiceUnavailable("503"))

    with mock.patch("sentry.services.filestore.gcs.time") as mock_time:
        with pytest.raises(ServiceUnavailable):
            try_repeated(func)

    # Initial attempt + GCS_RETRIES retries, with a backoff before each retry.
    assert func.call_count == GCS_RETRIES + 1
    assert mock_time.sleep.call_count == GCS_RETRIES
    # Full jitter keeps every backoff within [0, GCS_RETRY_MAX_DELAY].
    for call in mock_time.sleep.call_args_list:
        assert 0 <= call.args[0] <= GCS_RETRY_MAX_DELAY


def test_try_repeated_does_not_retry_bad_gateway() -> None:
    func = mock.Mock(side_effect=_BadGateway("502"))

    with mock.patch("sentry.services.filestore.gcs.time") as mock_time:
        with pytest.raises(BadGateway):
            try_repeated(func)

    assert func.call_count == 1
    assert mock_time.sleep.call_count == 0


@pytest.mark.parametrize(
    "error",
    [
        _InternalServerError("500"),
        _BadGateway("502"),
        _Forbidden(
            'POST https://storage.googleapis.com/upload/storage/v1/b/bucket/o?uploadType=multipart: {"error": {"code": 403, "message": "Request had invalid authentication credentials. Expected OAuth 2 access token, login cookie or other valid authentication credential."}}'
        ),
    ],
)
def test_replay_upload_policy_retries_transient_server_errors(error: Exception) -> None:
    func = mock.Mock(side_effect=[error, None])

    with mock.patch("sentry.utils.retries.time") as mock_time:
        GoogleCloudStorageWithReplayUploadPolicy().try_set(func)

    assert func.call_count == 2
    assert mock_time.sleep.call_count == 1


def test_replay_upload_policy_does_not_retry_permission_denied() -> None:
    func = mock.Mock(side_effect=_Forbidden("does not have storage.objects.create access"))

    with mock.patch("sentry.utils.retries.time") as mock_time:
        with pytest.raises(Forbidden):
            GoogleCloudStorageWithReplayUploadPolicy().try_set(func)

    assert func.call_count == 1
    assert mock_time.sleep.call_count == 0
