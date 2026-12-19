from sentry.anomaly_detection.streaming.observation import Progress, Source
from sentry.anomaly_detection.streaming.watermark import Sources


def _progress(topic: str, partition: int, through_ms: int, partitions: int = 1) -> Progress:
    source = Source(topic=topic, partition=partition)
    return Progress(source=source, through_ms=through_ms, source_partitions=partitions)


def test_watermark_is_the_slowest_source_once_all_have_reported() -> None:
    sources = Sources(topics=["events", "snuba-items"])
    sources.apply(_progress("events", 0, 100))
    assert sources.watermark_ms() is None

    sources.apply(_progress("snuba-items", 1, 90, partitions=2))
    assert sources.watermark_ms() is None
    assert sources.furthest_ms() is None

    sources.apply(_progress("snuba-items", 0, 80, partitions=2))
    assert sources.watermark_ms() == 80
    assert sources.furthest_ms() == 100


def test_progress_never_moves_back() -> None:
    sources = Sources(topics=["events"])
    sources.apply(_progress("events", 0, 80))
    sources.apply(_progress("events", 0, 70))

    assert sources.watermark_ms() == 80
