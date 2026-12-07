from sentry.api.base import Endpoint
from sentry.dashboards.endpoints.organization_dashboard_details import (
    OrganizationDashboardVisitEndpoint,
)
from sentry.dashboards.endpoints.organization_dashboard_generate import (
    OrganizationDashboardGenerateEndpoint,
)
from sentry.discover.endpoints.discover_saved_query_detail import DiscoverSavedQueryVisitEndpoint
from sentry.explore.endpoints.explore_saved_query_detail import ExploreSavedQueryVisitEndpoint
from sentry.issues.endpoints.organization_group_search_view_visit import (
    OrganizationGroupSearchViewVisitEndpoint,
)
from sentry.replays.endpoints.project_replay_viewed_by import ProjectReplayViewedByEndpoint
from sentry.seer.endpoints.issue_view_title_generate import IssueViewTitleGenerateEndpoint

# Endpoint methods that may accept a read scope even though they aren't GET, HEAD, or OPTIONS.
# They don't write to the org; they only write some metadata under the hood. Visits record
# when the user last opened something, viewed-by records who watched a replay, and dashboard and
# issue view title generation start a Seer run that returns a draft without saving anything.
READ_SCOPE_WRITE_EXCEPTIONS: frozenset[tuple[type[Endpoint], str]] = frozenset(
    {
        (OrganizationDashboardVisitEndpoint, "POST"),
        (OrganizationDashboardGenerateEndpoint, "POST"),
        (DiscoverSavedQueryVisitEndpoint, "POST"),
        (ExploreSavedQueryVisitEndpoint, "POST"),
        (OrganizationGroupSearchViewVisitEndpoint, "POST"),
        (ProjectReplayViewedByEndpoint, "POST"),
        (IssueViewTitleGenerateEndpoint, "POST"),
    }
)
