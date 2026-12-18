import threading
import zlib
from collections.abc import Generator
from unittest import mock

import pytest

from sentry.replays.lib.storage import RecordingSegmentStorageMeta
from sentry.replays.usecases import reader
from sentry.replays.usecases.pack import pack
from sentry.testutils.helpers.options import override_options


@pytest.fixture(autouse=True)
def max_size() -> Generator[None]:
    with override_options({"replay.reader.max-segment-decompressed-size": 1024}):
        yield


def _meta(segment_id: int) -> RecordingSegmentStorageMeta:
    return RecordingSegmentStorageMeta(
        project_id=1, replay_id="a" * 32, segment_id=segment_id, retention_days=30, file_id=None
    )


def test_decompress_within_limit() -> None:
    assert reader.decompress(zlib.compress(b"x" * 1024), bounded=True) == b"x" * 1024


@pytest.mark.parametrize(
    "buffer",
    [
        pytest.param(zlib.compress(b"\x00" * (64 * 1024 * 1024)), id="over_limit"),
        pytest.param(zlib.compress(b"x" * 1024)[:10], id="truncated"),
        pytest.param(b"\x78\x9cnot-zlib", id="invalid"),
    ],
)
def test_decompress_rejected(buffer: bytes) -> None:
    assert reader.decompress(buffer, bounded=True) is None


def test_download_oversized_segment_is_empty() -> None:
    blob = zlib.compress(pack(b"x" * 2048, None))
    with mock.patch("sentry.replays.usecases.reader.storage.get", return_value=blob):
        assert reader.download_segment(_meta(0), span=None, bounded=True) == b"[]"
        assert reader.download_video(_meta(0), bounded=True) is None


def test_download_video_segment_over_ingest_limit() -> None:
    # Ingest caps only the rrweb payload, so a stored video segment can exceed that limit.
    rrweb, video = b"[" + b"x" * 510 + b"]", b"v" * 400
    blob = zlib.compress(pack(rrweb, video))
    with (
        override_options({"replay.consumer.max-segment-decompressed-size": 512}),
        mock.patch("sentry.replays.usecases.reader.storage.get", return_value=blob),
    ):
        assert reader.download_segment(_meta(0), span=None, bounded=True) == rrweb
        assert reader.download_video(_meta(0), bounded=True) == video


def test_iter_segment_data_is_ordered_and_windowed() -> None:
    segments = [_meta(i) for i in range(reader.SEGMENT_DOWNLOAD_WINDOW * 3)]
    lock = threading.Lock()
    started = consumed = max_ahead = 0

    def fake_download(
        segment: RecordingSegmentStorageMeta, *, bounded: bool
    ) -> tuple[memoryview | None, memoryview] | None:
        nonlocal started, max_ahead
        with lock:
            started += 1
            max_ahead = max(max_ahead, started - consumed)
        if segment.segment_id == 3:
            return None
        return None, memoryview(str(segment.segment_id).encode())

    results = []
    with mock.patch.object(reader, "_download_segment", side_effect=fake_download):
        for i, data in reader.iter_segment_data(segments, bounded=True):
            results.append((i, bytes(data)))
            with lock:
                consumed += 1

    assert results == [(i, b"[]" if i == 3 else str(i).encode()) for i in range(len(segments))]
    assert max_ahead <= reader.SEGMENT_DOWNLOAD_WINDOW


def _fake_download(
    segment: RecordingSegmentStorageMeta, *, bounded: bool
) -> tuple[memoryview | None, memoryview] | None:
    if segment.segment_id == 1:
        return None
    return None, memoryview(str(segment.segment_id).encode())


def test_decompress_unbounded_reader_has_no_cap() -> None:
    assert reader.decompress(zlib.compress(b"x" * 2048), bounded=False) == b"x" * 2048
    with pytest.raises(zlib.error):
        reader.decompress(b"\x78\x9cnot-zlib", bounded=False)


@pytest.mark.parametrize("bounded", [True, False])
def test_iter_segment_data_is_ordered_for_both_readers(bounded: bool) -> None:
    segments = [_meta(i) for i in range(3)]
    with mock.patch.object(reader, "_download_segment", side_effect=_fake_download):
        results = [
            (i, bytes(data)) for i, data in reader.iter_segment_data(segments, bounded=bounded)
        ]

    assert results == [(0, b"0"), (1, b"[]"), (2, b"2")]


@pytest.mark.parametrize("bounded", [True, False])
def test_iter_segment_data_reports_duration_by_reader(bounded: bool) -> None:
    segments = [_meta(i) for i in range(3)]
    with (
        mock.patch.object(reader, "_download_segment", side_effect=_fake_download),
        mock.patch("sentry_sdk.metrics.distribution") as distribution,
    ):
        list(reader.iter_segment_data(segments, bounded=bounded))

    distribution.assert_called_once_with(
        "replays.reader.iter_segment_data.duration",
        mock.ANY,
        unit="second",
        attributes={"bounded": bounded},
    )
