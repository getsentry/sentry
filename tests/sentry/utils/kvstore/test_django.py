from datetime import UTC, datetime, timedelta

import pytest

from sentry.testutils.pytest.fixtures import django_db_all
from sentry.utils.kvstore.django import DjangoKVStorage, _prefix_upper_bound, delete_expired_entries
from sentry.utils.kvstore.models import KVEntry

TTL = timedelta(hours=1)
# Postgres evaluates now() at the start of the test transaction, so expired
# rows need a timestamp that is in the past for any transaction.
EXPIRED_AT = datetime(2000, 1, 1, tzinfo=UTC)


def expire(namespace: str, *keys: str) -> None:
    KVEntry.objects.filter(namespace=namespace, key__in=keys).update(expires_at=EXPIRED_AT)


@pytest.mark.parametrize(
    ("prefix", "upper"),
    [
        ("", None),
        ("a/", "a0"),
        ("a\U0010ffff", "b"),
        ("\U0010ffff", None),
        ("a\ud7ff", "a\ue000"),
    ],
)
def test_prefix_upper_bound(prefix: str, upper: str | None) -> None:
    assert _prefix_upper_bound(prefix) == upper


@django_db_all
def test_scan_in_byte_order() -> None:
    store = DjangoKVStorage("test")
    store.set_many(
        [("a/z", b"1"), ("a/\u00e9", b"2"), ("a/b", b"3"), ("a0", b"4"), ("a", b"5")], ttl=TTL
    )

    # UTF-8 byte order puts "é" after "z", unlike most locale collations.
    assert list(store.scan("a/")) == [("a/b", b"3"), ("a/z", b"1"), ("a/\u00e9", b"2")]
    assert list(store.scan("a/", limit=2)) == [("a/b", b"3"), ("a/z", b"1")]
    assert [key for key, _ in store.scan("")] == ["a", "a/b", "a/z", "a/\u00e9", "a0"]


@django_db_all
def test_scan_many() -> None:
    store = DjangoKVStorage("test")
    store.set_many([("a/1", b""), ("a/2", b""), ("a/3", b""), ("b/1", b""), ("c", b"")], ttl=TTL)

    assert sorted(store.scan_many(["a/", "b/", "x/"], limit=2)) == [
        ("a/", "a/1", b""),
        ("a/", "a/2", b""),
        ("b/", "b/1", b""),
    ]
    assert sorted(store.scan_many(["", "b/"], limit=1)) == [("", "a/1", b""), ("b/", "b/1", b"")]


@django_db_all
def test_reads_skip_expired_entries() -> None:
    store = DjangoKVStorage("test")
    store.set_many([("a/1", b"1"), ("a/2", b"2")], ttl=TTL)
    expire("test", "a/1")

    assert store.get("a/1") is None
    assert dict(store.get_many(["a/1", "a/2"])) == {"a/2": b"2"}
    assert list(store.scan("a/")) == [("a/2", b"2")]
    assert list(store.scan_many(["a/"])) == [("a/", "a/2", b"2")]


@django_db_all
def test_set_refreshes_expiry() -> None:
    store = DjangoKVStorage("test")
    store.set("a", b"1", ttl=TTL)
    expire("test", "a")
    store.set("a", b"2", ttl=TTL)

    assert store.get("a") == b"2"


@django_db_all
def test_set_many_keeps_last_value_of_duplicate_keys() -> None:
    store = DjangoKVStorage("test")
    store.set_many([("a", b"1"), ("a", b"2")], ttl=TTL)

    assert store.get("a") == b"2"


@django_db_all
def test_set_requires_ttl() -> None:
    with pytest.raises(ValueError):
        DjangoKVStorage("test").set("a", b"1")

    store = DjangoKVStorage("test", default_ttl=TTL)
    store.set("a", b"1")
    assert store.get("a") == b"1"


@django_db_all
def test_namespaces_are_isolated() -> None:
    first = DjangoKVStorage("first")
    second = DjangoKVStorage("second")
    first.set("a", b"1", ttl=TTL)
    second.set("a", b"2", ttl=TTL)

    first.destroy()

    assert first.get("a") is None
    assert second.get("a") == b"2"


@django_db_all
def test_delete_expired_entries() -> None:
    first = DjangoKVStorage("first")
    second = DjangoKVStorage("second")
    first.set_many([("a", b""), ("b", b""), ("c", b"")], ttl=TTL)
    second.set_many([("a", b""), ("b", b"")], ttl=TTL)
    expire("first", "a", "b")
    expire("second", "a")

    assert delete_expired_entries(batch_size=2) == 3
    assert set(KVEntry.objects.values_list("namespace", "key")) == {
        ("first", "c"),
        ("second", "b"),
    }
