import pydantic
import pytest

from sentry.testutils import pydantic_cache_guard
from sentry.utils.cache import cache


class _Model(pydantic.BaseModel):
    a: int = 1


def test_plain_data_is_allowed() -> None:
    cache.set("guard-plain", {"a": [1, "x", None]}, 60)
    assert cache.get("guard-plain") == {"a": [1, "x", None]}


def test_a_pydantic_model_is_rejected_even_when_nested() -> None:
    with pytest.raises(AssertionError, match="Cache plain data"):
        cache.set("guard-model", {"nested": [_Model()]}, 60)
    with pytest.raises(AssertionError, match="Cache plain data"):
        cache.add("guard-model-add", _Model(), 60)
    # The autouse fixture would fail this test at teardown, so acknowledge the violations here.
    assert len(pydantic_cache_guard.violations) == 2
    pydantic_cache_guard.violations.clear()
