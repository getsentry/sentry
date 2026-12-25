"""Guard against pydantic models being pickled into stores that outlive a deploy.

Objects pickled under pydantic 1 do not load under pydantic 2 and the reverse (INC-835),
which makes a pydantic upgrade impossible to roll back. Anything pickled and stored (digests,
the Django cache, buffers) must therefore not contain a pydantic model anywhere in its graph.
"""

from __future__ import annotations

import io
import pickle
from datetime import UTC, datetime
from typing import Any
from unittest.mock import patch

import pydantic
import pytest

from sentry.digests.codecs import CompressedPickleCodec
from sentry.digests.types import Notification, Record
from sentry.issues.derived.heal_state import (
    CURRENT_STATE_VERSION,
    HealSchedulerState,
    _plain_state_cache,
    _state_cache,
    load_state,
    save_state,
)
from sentry.services.eventstore.models import Event, GroupEvent
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.options import override_options
from sentry.utils.cache import cache


class PydanticInPickleError(AssertionError):
    pass


class _PydanticDetectingPickler(pickle.Pickler):
    def reducer_override(self, obj: Any) -> Any:
        if isinstance(obj, pydantic.BaseModel):
            raise PydanticInPickleError(
                f"{type(obj).__module__}.{type(obj).__qualname__} is a pydantic model; "
                "store plain data (dict/JSON/ids) and rebuild it on read"
            )
        return NotImplemented


def assert_no_pydantic_in_pickle(obj: Any, protocol: int = 5) -> None:
    _PydanticDetectingPickler(io.BytesIO(), protocol=protocol).dump(obj)


def test_detector_flags_pydantic_models() -> None:
    class M(pydantic.BaseModel):
        a: int = 1

    with pytest.raises(PydanticInPickleError):
        assert_no_pydantic_in_pickle({"nested": [M()]})
    assert_no_pydantic_in_pickle({"nested": [1, "a", None]})


class DigestPickleTest(TestCase):
    def _event(self) -> Event:
        return Event(
            project_id=self.project.id,
            event_id="a" * 32,
            data={"message": "hello", "timestamp": 1700000000.0},
        )

    def test_digest_record_with_event(self) -> None:
        record = Record("key", Notification(self._event(), [1, 2], "uuid"), 1700000000.0)
        assert_no_pydantic_in_pickle(record)
        CompressedPickleCodec().encode(record)

    def test_digest_record_with_group_event(self) -> None:
        group = self.create_group(project=self.project)
        group_event = GroupEvent.from_event(self._event(), group)
        record = Record("key", Notification(group_event, [1], None), 1700000000.0)
        assert_no_pydantic_in_pickle(record)
        CompressedPickleCodec().encode(record)


WRITE = "issues.derived.heal-state.write-plain"
READ = "issues.derived.heal-state.read-plain"


class HealSchedulerStateStorageTest(TestCase):
    """Stored via CacheMapping, i.e. the Django cache, which pickles its values."""

    def setUp(self) -> None:
        super().setUp()
        cache.delete(_state_cache.key("state"))
        cache.delete(_plain_state_cache.key("state"))

    def _legacy(self) -> Any:
        return cache.get(_state_cache.key("state"))

    def _plain(self) -> Any:
        return cache.get(_plain_state_cache.key("state"))

    def _state(self) -> HealSchedulerState:
        return HealSchedulerState(
            head_hash="abc",
            stale={"h1": 5},
            discovered_at=datetime(2026, 1, 1, tzinfo=UTC),
        )

    def test_options_off_only_writes_the_legacy_entry(self) -> None:
        save_state(self._state())
        assert isinstance(self._legacy(), HealSchedulerState)
        assert self._plain() is None
        assert load_state() == self._state()

    def test_write_plain_dual_writes_a_pydantic_free_entry(self) -> None:
        with override_options({WRITE: True}):
            save_state(self._state())
        assert isinstance(self._legacy(), HealSchedulerState)
        assert isinstance(self._plain(), dict)
        assert_no_pydantic_in_pickle(self._plain())

    def test_read_plain_rebuilds_the_model_from_plain_data(self) -> None:
        with override_options({WRITE: True}):
            save_state(self._state())
        cache.delete(_state_cache.key("state"))
        assert load_state() is None
        with override_options({READ: True}):
            assert load_state() == self._state()

    def test_read_plain_falls_back_to_the_legacy_entry(self) -> None:
        save_state(self._state())
        with override_options({READ: True}):
            assert load_state() == self._state()

    def test_an_invalid_or_stale_entry_is_a_miss(self) -> None:
        with override_options({READ: True}):
            cache.set(_plain_state_cache.key("state"), {"stale": "not-a-dict"}, 60)
            assert load_state() is None
            cache.set(_plain_state_cache.key("state"), {"version": CURRENT_STATE_VERSION + 1}, 60)
            assert load_state() is None

    def test_an_unreadable_cache_entry_is_a_miss(self) -> None:
        with patch.object(cache, "get", side_effect=pickle.UnpicklingError("boom")):
            assert load_state() is None
            with override_options({READ: True}):
                assert load_state() is None
