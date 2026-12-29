from unittest.mock import MagicMock, patch

import pytest

from sentry.lang.native.utils import (
    Backoff,
    get_os_from_event,
    is_gpu_crash_event,
    is_minidump_event,
)


def test_get_os_from_event() -> None:
    os = get_os_from_event(
        {
            "debug_meta": {
                "sdk_info": {
                    "sdk_name": "iOS",
                    "version_major": 9,
                    "version_minor": 3,
                    "version_patchlevel": 0,
                }
            }
        }
    )
    assert os == "ios"

    os = get_os_from_event(
        {"contexts": {"os": {"type": "os", "name": "iOS", "version": "9.3.1.1234"}}}
    )
    assert os == "ios"


def test_is_minidump() -> None:
    assert is_minidump_event({"exception": {"values": [{"mechanism": {"type": "minidump"}}]}})
    assert not is_minidump_event({"exception": {"values": [{"mechanism": {"type": "other"}}]}})
    assert not is_minidump_event({"exception": {"values": [{"mechanism": {"type": None}}]}})
    assert not is_minidump_event({"exception": {"values": [{"mechanism": None}]}})
    assert not is_minidump_event({"exception": {"values": [None]}})
    assert not is_minidump_event({"exception": {"values": []}})
    assert not is_minidump_event({"exception": {"values": None}})
    assert not is_minidump_event({"exception": None})


class _Att:
    def __init__(self, type: str, name: str = "") -> None:
        self.type = type
        self.name = name


@pytest.mark.parametrize(
    "attachments,expected",
    [
        # A pure GPU event (dump, no CPU crash report) — Relay split it off → teapot.
        ([_Att("event.nv_gpudmp", "d.nv-gpudmp")], True),
        # A combined upload (dump + minidump) is the CPU crash → leave it to symbolicator.
        ([_Att("event.nv_gpudmp", "d.nv-gpudmp"), _Att("event.minidump", "m")], False),
        # Same when the dump rides an apple crash report event.
        ([_Att("event.nv_gpudmp", "d.nv-gpudmp"), _Att("event.applecrashreport", "a")], False),
        # An untyped `event.attachment` is not a GPU dump (no filename fallback).
        ([_Att("event.attachment", "d.nv-gpudmp")], False),
        # Same rules for a CUDA core dump.
        ([_Att("event.nv_cudmp", "cuda_fault_1.nvcudmp")], True),
        ([_Att("event.nv_cudmp", "cuda_fault_1.nvcudmp"), _Att("event.minidump", "m")], False),
        ([_Att("event.attachment", "cuda_fault_1.nvcudmp")], False),
    ],
)
def test_is_gpu_crash_event(attachments: list[_Att], expected: bool) -> None:
    with patch("sentry.lang.native.utils.get_attachments_for_event", return_value=attachments):
        assert is_gpu_crash_event({}) is expected


# Patch the module's own `time` reference. Patching `time.sleep` would also record the sleeps of
# every other thread in the test process.
@patch("sentry.lang.native.utils.time")
def test_backoff(mock_time: MagicMock) -> None:
    mock_sleep = mock_time.sleep
    backoff = Backoff(0.1, 5)

    for _ in range(3):
        backoff.reset()
        mock_sleep.assert_not_called()

        backoff.sleep_failure()  # 0 second sleep
        mock_sleep.assert_not_called()

        backoff.sleep_failure()
        mock_sleep.assert_called_with(0.1)
        backoff.sleep_failure()
        mock_sleep.assert_called_with(0.2)
        backoff.sleep_failure()
        mock_sleep.assert_called_with(0.4)
        backoff.sleep_failure()
        mock_sleep.assert_called_with(0.8)
        backoff.sleep_failure()
        mock_sleep.assert_called_with(1.6)
        backoff.sleep_failure()
        mock_sleep.assert_called_with(3.2)
        backoff.sleep_failure()
        mock_sleep.assert_called_with(5)
        backoff.sleep_failure()
        mock_sleep.assert_called_with(5)
        mock_sleep.reset_mock()
