import pytest

from sentry.api.event_search import SearchFilter, SearchKey, SearchValue
from sentry.exceptions import InvalidSearchQuery
from sentry.seer.models.run import SeerRun
from sentry.seer.runs_search import apply_filters
from sentry.testutils.cases import TestCase


class ApplyFiltersTest(TestCase):
    def test_rejects_keys_without_a_field_mapping(self) -> None:
        for key in ("organization__slug", "agent__title", "has"):
            search_filter = SearchFilter(key=SearchKey(key), operator="=", value=SearchValue("a*"))

            with pytest.raises(InvalidSearchQuery, match="Invalid key for this search"):
                apply_filters(SeerRun.objects.all(), [search_filter], self.user.id)
