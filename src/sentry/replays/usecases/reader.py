from __future__ import annotations

import functools
import time
import uuid
import zlib
from collections import deque
from collections.abc import Generator, Iterator
from datetime import datetime, timedelta
from itertools import islice
from typing import Any, TypedDict

import sentry_sdk
from django.conf import settings
from django.db.models import Prefetch
from sentry_sdk import traces
from snuba_sdk import (
    Column,
    Condition,
    Direction,
    Entity,
    Granularity,
    Limit,
    Offset,
    Op,
    OrderBy,
    Query,
    Request,
)

from sentry import features, options
from sentry.models.files.file import File
from sentry.models.files.fileblobindex import FileBlobIndex
from sentry.models.organization import Organization
from sentry.replays.lib.storage import RecordingSegmentStorageMeta, filestore, storage
from sentry.replays.models import ReplayRecordingSegment
from sentry.replays.usecases.pack import unpack
from sentry.utils.concurrent import ContextPropagatingThreadPoolExecutor
from sentry.utils.snuba import raw_snql_query

# Max number of decompressed segments held in memory at once per request.
SEGMENT_DOWNLOAD_WINDOW = 4

# METADATA QUERY BEHAVIOR.


class _SegmentRow(TypedDict):
    segment_id: int
    retention_days: int
    timestamp: str


@traces.trace
def fetch_segments_metadata(
    project_id: int,
    replay_id: str,
    offset: int,
    limit: int,
) -> list[RecordingSegmentStorageMeta]:
    """Return a list of recording segment storage metadata."""
    if settings.SENTRY_REPLAYS_ATTEMPT_LEGACY_FILESTORE_LOOKUP:
        segments = fetch_filestore_segments_meta(project_id, replay_id, offset, limit)
        if segments:
            return segments

    # If the setting wasn't enabled or no segments were found attempt to lookup using
    # the default storage method.
    return fetch_direct_storage_segments_meta(project_id, replay_id, offset, limit)


def fetch_segment_metadata(
    project_id: int,
    replay_id: str,
    segment_id: int,
) -> RecordingSegmentStorageMeta | None:
    """Return a recording segment storage metadata instance."""
    if settings.SENTRY_REPLAYS_ATTEMPT_LEGACY_FILESTORE_LOOKUP:
        segment = fetch_filestore_segment_meta(project_id, replay_id, segment_id)
        if segment:
            return segment

    # If the setting wasn't enabled or no segments were found attempt to lookup using
    # the default storage method.
    return fetch_direct_storage_segment_meta(project_id, replay_id, segment_id)


@traces.trace
def fetch_filestore_segments_meta(
    project_id: int,
    replay_id: str,
    offset: int,
    limit: int,
) -> list[RecordingSegmentStorageMeta]:
    """Return filestore metadata derived from our Postgres table."""
    segments = (
        ReplayRecordingSegment.objects.filter(project_id=project_id, replay_id=replay_id)
        .order_by("segment_id")
        .all()[offset : limit + offset]
    )
    if not segments:
        return []

    files = File.objects.filter(id__in=[segment.file_id for segment in segments]).prefetch_related(
        Prefetch(
            "blobs",
            queryset=FileBlobIndex.objects.select_related("blob").order_by("offset"),
            to_attr="file_blob_indexes",
        )
    )
    file_map = {file.id: file for file in files}

    return [
        RecordingSegmentStorageMeta(
            project_id=project_id,
            replay_id=replay_id,
            segment_id=segment.segment_id,
            retention_days=None,
            date_added=segment.date_added,
            file_id=segment.file_id,
            file=file_map[segment.file_id],
        )
        for segment in segments
    ]


def fetch_filestore_segment_meta(
    project_id: int,
    replay_id: str,
    segment_id: int,
) -> RecordingSegmentStorageMeta | None:
    """Return filestore metadata derived from our Postgres table."""
    segment = ReplayRecordingSegment.objects.get_or_none(
        project_id=project_id,
        replay_id=replay_id,
        segment_id=segment_id,
    )
    if segment is None:
        return None

    return RecordingSegmentStorageMeta(
        project_id=project_id,
        replay_id=replay_id,
        segment_id=segment.segment_id,
        retention_days=None,
        date_added=segment.date_added,
        file_id=segment.file_id,
    )


@traces.trace
def fetch_direct_storage_segments_meta(
    project_id: int,
    replay_id: str,
    offset: int,
    limit: int,
) -> list[RecordingSegmentStorageMeta]:
    """Return direct-storage metadata derived from our Clickhouse table."""
    if not has_archived_segment(project_id, replay_id):
        return _fetch_segments_from_snuba(project_id, replay_id, offset, limit)
    return []


def fetch_direct_storage_segment_meta(
    project_id: int,
    replay_id: str,
    segment_id: int,
) -> RecordingSegmentStorageMeta | None:
    """Return direct-storage metadata derived from our Clickhouse table."""
    if has_archived_segment(project_id, replay_id):
        return None

    results = _fetch_segments_from_snuba(
        project_id=project_id,
        replay_id=replay_id,
        offset=0,
        limit=1,
        segment_id=segment_id,
    )
    if len(results) == 0:
        return None
    else:
        return results[0]


@traces.trace
def has_archived_segment(project_id: int, replay_id: str) -> bool:
    """Return true if an archive row exists for this replay."""
    snuba_request = Request(
        dataset="replays",
        app_id="replay-backend-web",
        query=Query(
            match=Entity("replays"),
            select=[Column("is_archived")],
            where=[
                Condition(Column("is_archived"), Op.EQ, 1),
                Condition(Column("project_id"), Op.EQ, project_id),
                Condition(Column("replay_id"), Op.EQ, str(uuid.UUID(replay_id))),
                # We request the full 90 day range. This is effectively an unbounded timestamp
                # range.
                Condition(Column("timestamp"), Op.LT, datetime.now()),
                Condition(Column("timestamp"), Op.GTE, datetime.now() - timedelta(days=90)),
            ],
            granularity=Granularity(3600),
        ),
    )
    response = raw_snql_query(snuba_request, "replays.query.download_replay_segments")
    return len(response["data"]) > 0


def _fetch_segments_from_snuba(
    project_id: int,
    replay_id: str,
    offset: int,
    limit: int,
    segment_id: int | None = None,
) -> list[RecordingSegmentStorageMeta]:
    conditions = []
    if segment_id:
        conditions.append(Condition(Column("segment_id"), Op.EQ, segment_id))
    else:
        conditions.append(Condition(Column("segment_id"), Op.IS_NOT_NULL, None))

    snuba_request = Request(
        dataset="replays",
        app_id="replay-backend-web",
        query=Query(
            match=Entity("replays"),
            select=[Column("segment_id"), Column("retention_days"), Column("timestamp")],
            where=[
                Condition(Column("project_id"), Op.EQ, project_id),
                Condition(Column("replay_id"), Op.EQ, str(uuid.UUID(replay_id))),
                # We request the full 90 day range. This is effectively an unbounded timestamp
                # range.
                Condition(Column("timestamp"), Op.LT, datetime.now()),
                Condition(Column("timestamp"), Op.GTE, datetime.now() - timedelta(days=90)),
                # Used to dynamically pass the "segment_id" condition for details requests.
                *conditions,
            ],
            orderby=[OrderBy(Column("segment_id"), Direction.ASC)],
            granularity=Granularity(3600),
            limit=Limit(limit),
            offset=Offset(offset),
        ),
    )
    response = raw_snql_query(snuba_request, "replays.query.download_replay_segments")

    return [segment_row_to_storage_meta(project_id, replay_id, item) for item in response["data"]]


def segment_row_to_storage_meta(
    project_id: int,
    replay_id: str,
    row: _SegmentRow,
) -> RecordingSegmentStorageMeta:
    return RecordingSegmentStorageMeta(
        project_id=project_id,
        replay_id=replay_id,
        segment_id=row["segment_id"],
        retention_days=row["retention_days"],
        date_added=datetime.fromisoformat(row["timestamp"]),
        file_id=None,
    )


# BLOB DOWNLOAD BEHAVIOR.


def has_bounded_segment_reads(organization: Organization) -> bool:
    return features.has("organizations:replay-bounded-segment-reads", organization)


@traces.trace
def download_segments(
    segments: list[RecordingSegmentStorageMeta], *, bounded: bool
) -> Iterator[bytes]:
    """Download segment data from remote storage."""
    yield b"["

    for i, segment in iter_segment_data(segments, bounded=bounded):
        yield segment.tobytes()
        if i < len(segments) - 1:
            yield b","

    yield b"]"


def iter_segment_data(
    segments: list[RecordingSegmentStorageMeta], *, bounded: bool
) -> Generator[tuple[int, memoryview]]:
    rrweb_segments = (
        _iter_segment_data_windowed(segments) if bounded else _iter_segment_data_all(segments)
    )

    # Only time spent waiting on the reader counts, not time the consumer spends between
    # segments, so the two readers can be compared across endpoints with different consumers.
    waited = 0.0
    try:
        while True:
            start = time.monotonic()
            item = next(rrweb_segments, None)
            waited += time.monotonic() - start
            if item is None:
                return
            yield item
    finally:
        rrweb_segments.close()
        sentry_sdk.metrics.distribution(
            "replays.reader.iter_segment_data.wait",
            waited,
            unit="second",
            attributes={"bounded": bounded},
        )


def _iter_segment_data_all(
    segments: list[RecordingSegmentStorageMeta],
) -> Generator[tuple[int, memoryview]]:
    with ContextPropagatingThreadPoolExecutor(max_workers=10) as pool:
        segment_data = pool.map(functools.partial(_download_segment, bounded=False), segments)

    for i, result in enumerate(segment_data):
        yield i, _segment_rrweb(result)


def _iter_segment_data_windowed(
    segments: list[RecordingSegmentStorageMeta],
) -> Generator[tuple[int, memoryview]]:
    # Keep a sliding window of downloads in flight so a slow segment only delays its own
    # position, not the start of the next batch.
    remaining = iter(segments)
    with ContextPropagatingThreadPoolExecutor(max_workers=SEGMENT_DOWNLOAD_WINDOW) as pool:
        pending = deque(
            pool.submit(_download_segment, segment, bounded=True)
            for segment in islice(remaining, SEGMENT_DOWNLOAD_WINDOW)
        )
        index = 0
        while pending:
            yield index, _segment_rrweb(pending.popleft().result())
            index += 1

            # Refill only after the consumer releases the yielded segment, so no more than
            # SEGMENT_DOWNLOAD_WINDOW segments are held at once.
            next_segment = next(remaining, None)
            if next_segment is not None:
                pending.append(pool.submit(_download_segment, next_segment, bounded=True))


def _segment_rrweb(result: tuple[memoryview | None, memoryview] | None) -> memoryview:
    return memoryview(b"[]") if result is None else result[1]


def download_segment(segment: RecordingSegmentStorageMeta, span: Any, *, bounded: bool) -> bytes:
    results = _download_segment(segment, bounded=bounded)
    return results[1].tobytes() if results is not None else b"[]"


def download_video(segment: RecordingSegmentStorageMeta, *, bounded: bool) -> bytes | None:
    result = _download_segment(segment, bounded=bounded)
    if result is not None:
        video, _ = result
        return video.tobytes() if video is not None else None
    return None


def _download_segment(
    segment: RecordingSegmentStorageMeta, *, bounded: bool
) -> tuple[memoryview | None, memoryview] | None:
    driver = filestore if segment.file_id else storage

    result = driver.get(segment)
    if result is None:
        return None

    decompressed = decompress(result, bounded=bounded)
    if decompressed is None:
        return None
    return unpack(decompressed)


@traces.trace
def decompress(buffer: bytes, *, bounded: bool) -> bytes | None:
    """Return decompressed output, or None if it is malformed or exceeds the read size limit."""
    # If the file starts with a valid JSON character we assume its uncompressed.
    #
    # Going forward all replays are compressed by Relay regardless of their SDK compression
    # state.  This condition will be redundant in the near-future.
    if buffer.startswith(b"["):
        return buffer

    if not bounded:
        return zlib.decompress(buffer, zlib.MAX_WBITS | 32)

    max_size = options.get("replay.reader.max-segment-decompressed-size")
    decompressor = zlib.decompressobj(zlib.MAX_WBITS | 32)
    try:
        # One byte past the limit is enough to detect an oversized segment.
        decompressed = decompressor.decompress(buffer, max_size + 1)
    except zlib.error:
        decompressed = b""

    # `eof` is false for truncated or invalid streams, matching `zlib.decompress` raising.
    if len(decompressed) > max_size or not decompressor.eof:
        sentry_sdk.metrics.count("replays.reader.segment_dropped", 1)
        return None
    return decompressed
