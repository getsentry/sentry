"""Fail tests that put a pydantic model into the Django cache.

The Django cache pickles its values. A pydantic model pickled under one major version does not
load under another, which made the 2024 pydantic upgrade impossible to roll back (INC-835).
Cache plain data (dicts, JSON, ids) instead and rebuild the model on read.
"""

from __future__ import annotations

import io
import pickle
from typing import Any

import pydantic
from django.core.cache.backends.locmem import LocMemCache

# Collected as well as raised, because code under test may swallow exceptions around cache calls.
violations: list[str] = []


class _Pickler(pickle.Pickler):
    def reducer_override(self, obj: Any) -> Any:
        if isinstance(obj, pydantic.BaseModel):
            raise TypeError(f"{type(obj).__module__}.{type(obj).__qualname__}")
        return NotImplemented


def check_value(key: Any, value: Any) -> None:
    try:
        _Pickler(io.BytesIO(), protocol=pickle.HIGHEST_PROTOCOL).dump(value)
    except TypeError as e:
        # Ignore values that cannot be pickled for other reasons; the cache raises for those.
        if not any(isinstance(arg, str) and "." in arg for arg in e.args):
            return
        message = (
            f"pydantic model {e.args[0]} was cached under key {key!r}. Cache plain data and "
            "rebuild the model on read, since pickled models do not survive a pydantic upgrade."
        )
        violations.append(message)
        raise AssertionError(message) from e
    except Exception:
        return


class PydanticGuardLocMemCache(LocMemCache):
    def set(self, key: Any, value: Any, *args: Any, **kwargs: Any) -> Any:
        check_value(key, value)
        return super().set(key, value, *args, **kwargs)

    def add(self, key: Any, value: Any, *args: Any, **kwargs: Any) -> Any:
        check_value(key, value)
        return super().add(key, value, *args, **kwargs)
