from django.utils.functional import lazy
from drf_spectacular.plumbing import build_array_type, build_basic_type
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter

from sentry import constants
from sentry.api.helpers.projects import PROJECT_ID_OR_SLUG_SCHEMA
from sentry.snuba.sessions import STATS_PERIODS
from sentry.workflow_engine.endpoints.utils.workflow_filters import get_queryable_workflow_types

# NOTE: Please add new params by path vs query, then in alphabetical order

# Some Sentry IDs are 32-char hex, rather than the UUID dashed form.
# Those cases match this pattern with OpenApiTypes.STR
SENTRY_HEX_ID_PATTERN = r"^[0-9a-f]{32}$"

# Prepended to a parameter description. The docs badge `x-sentry-experimental` only on
# a whole operation, so this notice is what a reader sees on the parameter itself.
EXPERIMENTAL_PARAMETER_NOTICE = (
    "**Experimental:** This parameter is under active development and may change."
)


def mark_parameter_experimental(parameter: OpenApiParameter) -> OpenApiParameter:
    """Flag one parameter as experimental without marking the whole operation.

    Sets ``x-sentry-experimental`` and prepends ``EXPERIMENTAL_PARAMETER_NOTICE``
    to the description.
    """
    extensions = dict(parameter.extensions or {})
    extensions["x-sentry-experimental"] = True
    parameter.extensions = extensions

    description = parameter.description
    text = description if isinstance(description, str) else str(description or "")
    parameter.description = (
        f"{EXPERIMENTAL_PARAMETER_NOTICE}\n\n{text}" if text else EXPERIMENTAL_PARAMETER_NOTICE
    )
    return parameter


def build_typed_list(type: OpenApiTypes) -> dict[str, object]:
    """
    drf-spectacular doesn't support a list type in it's OpenApiTypes, so we manually build
    a typed list using this workaround. build_basic_type will dynamically check the type
    and pass a warning if it can't recognize it, failing any build command in the process as well.
    """
    basic_type = build_basic_type(type)
    if basic_type is None:
        raise ValueError("'None' type lists are not supported.")
    return build_array_type(schema=basic_type)


class GlobalParams:
    USER_ID = OpenApiParameter(
        name="user_id",
        description="The ID of the user the resource belongs to.",
        required=True,
        type=str,
        location="path",
    )
    ORG_ID_OR_SLUG = OpenApiParameter(
        name="organization_id_or_slug",
        description="The ID or slug of the organization the resource belongs to.",
        required=True,
        type=str,
        location="path",
    )
    PROJECT_ID_OR_SLUG = OpenApiParameter(
        name="project_id_or_slug",
        description="The ID or slug of the project the resource belongs to. Project slugs are unique within each organization.",
        required=True,
        type=str,
        location="path",
    )
    TEAM_ID_OR_SLUG = OpenApiParameter(
        name="team_id_or_slug",
        description="The ID or slug of the team the resource belongs to.",
        required=True,
        type=str,
        location="path",
    )
    INTEGRATION_ID = OpenApiParameter(
        name="integration_id",
        description="The ID of the integration installed on the organization.",
        required=True,
        type=str,
        location="path",
    )
    STATS_PERIOD = OpenApiParameter(
        name="statsPeriod",
        location="query",
        required=False,
        type=str,
        description="""The period of time for the query, will override the start & end parameters, a number followed by one of:
- `d` for days
- `h` for hours
- `m` for minutes
- `s` for seconds
- `w` for weeks

For example, `24h`, to mean query data starting from 24 hours ago to now.""",
    )
    START = OpenApiParameter(
        name="start",
        location="query",
        required=False,
        type=OpenApiTypes.DATETIME,
        description="The start of the period of time for the query, expected in ISO-8601 format. For example, `2001-12-14T12:34:56.7890`.",
    )
    END = OpenApiParameter(
        name="end",
        location="query",
        required=False,
        type=OpenApiTypes.DATETIME,
        description="The end of the period of time for the query, expected in ISO-8601 format. For example, `2001-12-14T12:34:56.7890`.",
    )
    STATS_PERIOD_START = OpenApiParameter(
        name="statsPeriodStart",
        location="query",
        required=False,
        type=str,
        description="""How long ago the query period starts, in the same format as `statsPeriod`. Must be sent with `statsPeriodEnd`, and is ignored when `statsPeriod` is sent.""",
    )
    STATS_PERIOD_END = OpenApiParameter(
        name="statsPeriodEnd",
        location="query",
        required=False,
        type=str,
        description="""How long ago the query period ends, in the same format as `statsPeriod`. Must be sent with `statsPeriodStart`, and is ignored when `statsPeriod` is sent.""",
    )
    ENVIRONMENT = OpenApiParameter(
        name="environment",
        location="query",
        required=False,
        many=True,
        type=str,
        description="The name of environments to filter by.",
    )
    REFERRER = OpenApiParameter(
        name="referrer",
        location="query",
        required=False,
        type=str,
        description="Internal referrer identifier used for query tracing. Most clients can omit this.",
    )
    EVENT_ID = OpenApiParameter(
        name="event_id",
        location="path",
        required=True,
        type=str,
        description="The event ID to look up.",
    )

    @staticmethod
    def member_id(description: str) -> OpenApiParameter:
        return OpenApiParameter(
            name="member_id",
            location="path",
            required=True,
            type=str,
            description=description,
        )


class EnvironmentParams:
    ENVIRONMENT = OpenApiParameter(
        name="environment",
        location="path",
        required=True,
        type=str,
        description="The name of the environment.",
    )


class OrganizationParams:
    PROJECT_ID_OR_SLUG = OpenApiParameter(
        name="project_id_or_slug",
        location="query",
        required=False,
        many=True,
        type=str,
        description="""The legacy project slug filter. Prefer `project`, which accepts project IDs or slugs. Use `$all` to include all available projects. For example, the following are valid parameters:
- `/?projectSlug=$all`
- `/?projectSlug=android&projectSlug=javascript-react`
""",
    )
    PROJECT_SLUG = OpenApiParameter(
        name="projectSlug",
        location="query",
        required=False,
        many=True,
        type=str,
        description="""The project slugs to filter by. This legacy parameter takes precedence over `project` if both are provided. Prefer `project`, which accepts project IDs or slugs. Use `$all` to include all available projects. For example, the following are valid parameters:
- `/?projectSlug=$all`
- `/?projectSlug=android&projectSlug=javascript-react`
""",
    )
    PROJECT = OpenApiParameter(
        name="project",
        location="query",
        required=False,
        type={"type": "array", "items": PROJECT_ID_OR_SLUG_SCHEMA},
        description="""The IDs or slugs of projects to filter by. Project slugs are unique within each organization. Omit this parameter to include all accessible projects. `-1` is also accepted to include all accessible projects.
For example, the following are valid parameters:
- `/?project=1234&project=56789`
- `/?project=android&project=javascript-react`
- `/?project=-1`
""",
    )
    DETAILED = OpenApiParameter(
        name="detailed",
        location="query",
        required=False,
        type=str,
        description="""
Specify `"0"` to return organization details that do not include projects or teams.
""",
    )
    OWNER = OpenApiParameter(
        name="owner",
        location="query",
        required=False,
        type=bool,
        description="""Specify `true` to restrict results to organizations in which you are an owner.""",
    )
    QUERY = OpenApiParameter(
        name="query",
        location="query",
        required=False,
        type=str,
        description="""Filters results by using [query syntax](/product/sentry-basics/search/).

Valid query fields include:
- `id`: The organization ID
- `slug`: The organization slug
- `status`: The organization's current status (one of `active`, `pending_deletion`, or `deletion_in_progress`)
- `email` or `member_id`: Filter your organizations by the emails or [organization member IDs](/api/organizations/list-an-organizations-members/) of specific members included
- `query`: Filter your organizations by name, slug, and members that contain this substring

Example: `query=(slug:foo AND status:active) OR (email:[thing-one@example.com,thing-two@example.com] AND query:bar)`
""",
    )
    SORT_BY = OpenApiParameter(
        name="sortBy",
        location="query",
        required=False,
        type=str,
        description="""The field to sort results by, in descending order. If not specified the results are sorted by the date they were created.

Valid fields include:
- `members`: By number of members
- `events`: By number of events in the past 24 hours
""",
    )

    MEMBER_QUERY = OpenApiParameter(
        name="query",
        location="query",
        required=False,
        type=str,
        description=(
            "Limit results to members matching the given query. `id, `user.id`, ... are supported prefixes "
            "match on: `id`, `user.id`, `email`, `role`, `scope`, `isInvited`, `ssoLinked`, "
            "`has2fa`, `hasExternalUsers`. For example, `query=user.id:1234`. An unrecognized "
            "field returns no results."
        ),
    )

    PROJECT_QUERY = OpenApiParameter(
        name="query",
        location="query",
        required=False,
        type=str,
        description="Filter projects by name or slug.",
    )

    PROJECT_COLLAPSE = OpenApiParameter(
        name="collapse",
        location="query",
        required=False,
        type=str,
        many=True,
        enum=["latestDeploys", "unusedFeatures"],
        description=(
            "Parts of the response to skip computing. Specify `latestDeploys` to omit "
            "`latestDeploys`, and `unusedFeatures` to leave out feature flags that the Sentry "
            "web UI does not use from `features`. Unknown values are ignored."
        ),
    )

    EXTERNAL_USER_ID = OpenApiParameter(
        name="external_user_id",
        location="path",
        required=True,
        type=int,
        description="The ID of the external user object. This is returned when creating an external user.",
    )

    EXTERNAL_TEAM_ID = OpenApiParameter(
        name="external_team_id",
        location="path",
        required=True,
        type=int,
        description="The ID of the external team object. This is returned when creating an external team.",
    )


class ReleaseParams:
    VERSION = OpenApiParameter(
        name="version",
        location="path",
        required=True,
        type=str,
        description="The version identifier of the release",
    )
    FILE_ID = OpenApiParameter(
        name="file_id",
        location="path",
        required=True,
        type=str,
        description="The ID of the release file.",
    )
    QUERY = OpenApiParameter(
        name="query",
        location="query",
        required=False,
        type=OpenApiTypes.STR,
        description="Case-insensitive substring match against the release version.",
    )
    LIST_QUERY = OpenApiParameter(
        name="query",
        location="query",
        required=False,
        type=OpenApiTypes.STR,
        description="""Only return releases that match this search, such as `release:1.2.*` or `environment:production`. Text without a key is a case-insensitive substring match against the release version.

An `environment:` term also selects environments the way the `environment` parameter does, so the issue counts, first and last seen times, adoption and `healthData` of the returned releases, and the `sort` values based on sessions or adoption, cover the environments it names. A negated term, such as `!environment:staging`, only filters releases. If you send both, `environment:` terms narrow the environments selected by the parameter. If they have none in common, the parameter decides. `release.stage` terms need exactly one selected environment.""",
    )
    PROJECT_ID = OpenApiParameter(
        name="project_id",
        location="query",
        required=False,
        type=str,
        description="The project ID to filter by.",
    )
    START = OpenApiParameter(
        name="start",
        location="query",
        required=False,
        type=OpenApiTypes.DATETIME,
        description="Only return releases created at or after this time, expected in ISO-8601 format. For example, `2001-12-14T12:34:56Z`. Must be sent together with `end`, and be earlier than it.",
    )
    END = OpenApiParameter(
        name="end",
        location="query",
        required=False,
        type=OpenApiTypes.DATETIME,
        description="Only return releases created at or before this time, expected in ISO-8601 format. For example, `2001-12-15T12:34:56Z`. Must be sent together with `start`, and be later than it.",
    )
    LIST_SORT = OpenApiParameter(
        name="sort",
        location="query",
        required=False,
        type=str,
        default="date",
        enum=[
            "date",
            "build",
            "semver",
            "adoption",
            "sessions",
            "users",
            "crash_free_sessions",
            "crash_free_users",
            "sessions_24h",
            "users_24h",
        ],
        description="""The order to return releases in. By default, this is `date`.
- `date`: most recently created first.
- `build`: highest build number first. Only releases with a numeric build number are returned, which needs a version of the form `package@version+build`.
- `semver`: highest semantic version first. Releases whose version is not semver of the form `package@version` come last.
- `adoption`: most recently adopted first, never adopted last. A release can be returned more than once unless you select exactly one `project` and one environment.
- `sessions`, `users`: most sessions or users in the last 14 days first.
- `crash_free_sessions`, `crash_free_users`: highest session or user crash rate in the last 14 days first.
- `sessions_24h`, `users_24h`: most sessions or users in the last 24 hours first.

The six session-based values only work with `flatten=1`, and return a 400 without it. They do not return every release. Releases with session data in that period come first, one item per release and project. After them come releases with no session data in the last 90 days, most recently created first, one item per release with all of its projects. A release that has session data in the last 90 days but is not in the ranking is left out, for example when its sessions are older than that period or in another environment. Do not combine a session-based value with `start` and `end`, or `statsPeriod`: the session ranking ignores that time window, so more releases can be left out and some can appear twice.""",
    )
    FLATTEN = OpenApiParameter(
        name="flatten",
        location="query",
        required=False,
        type=str,
        enum=["0", "1"],
        description="Set to `1` to return one item per release and project instead of one item per release. A release in two projects is then returned twice, each time with a single entry in `projects`. Only `1` turns it on. Required by the session-based `sort` values, which do not split every release this way. See `sort`.",
    )
    HEALTH = OpenApiParameter(
        name="health",
        location="query",
        required=False,
        type=str,
        enum=["0", "1"],
        description="Set to `1` to include release health in `projects[].healthData`, such as crash-free sessions and users, session and user counts, and adoption. Only `1` turns it on; `true` is ignored. `crashFreeSessions`, `crashFreeUsers`, `totalSessions`, `totalUsers`, `sessionsCrashed` and `sessionsErrored` cover `summaryStatsPeriod`. `adoption`, `sessionsAdoption` and the `*24h` totals always cover the last 24 hours.",
    )
    ADOPTION_STAGES = OpenApiParameter(
        name="adoptionStages",
        location="query",
        required=False,
        type=str,
        enum=["0", "1"],
        description="Set to `1` to include the adoption stage of the release in each project. Only `1` turns it on; `true` is ignored.",
    )
    SUMMARY_STATS_PERIOD = OpenApiParameter(
        name="summaryStatsPeriod",
        location="query",
        required=False,
        type=str,
        description="The period of time used to query summary stats for the release, such as the crash-free rates and totals in `healthData`, but not adoption or the `*24h` totals. It also sets the window and resolution of the `healthData.stats` series. By default, this is 14d.",
        enum=list(STATS_PERIODS.keys()),
    )
    HEALTH_STATS_PERIOD = OpenApiParameter(
        name="healthStatsPeriod",
        location="query",
        required=False,
        type=str,
        description='Set to include the `healthData.stats` time series, keyed by this value. The series covers `summaryStatsPeriod`, not this period: with `summaryStatsPeriod=14d&healthStatsPeriod=1h`, `stats["1h"]` holds 14 days of data. By default, this is 24h if health is enabled.',
        enum=list(STATS_PERIODS.keys()),
    )
    HEALTH_STAT = OpenApiParameter(
        name="healthStat",
        location="query",
        required=False,
        type=str,
        default="sessions",
        enum=["sessions", "users"],
        description="Whether the time series in `healthData.stats` counts sessions or users. By default, this is `sessions`.",
    )
    SORT = OpenApiParameter(
        name="sort",
        location="query",
        required=False,
        type=str,
        description="The field used to sort results by. By default, this is `date`.",
        enum=["date"],
    )
    STATUS_FILTER = OpenApiParameter(
        name="status",
        location="query",
        required=False,
        type=str,
        description="Release statuses that you can filter by.",
        enum=["open", "archived"],
    )


class DeployParams:
    START = OpenApiParameter(
        name="start",
        location="query",
        required=False,
        type=OpenApiTypes.DATETIME,
        description="Only return deploys that finished at or after this time, expected in ISO-8601 format. For example, `2001-12-14T12:34:56Z`. Must be sent together with `end`, and be earlier than it.",
    )
    END = OpenApiParameter(
        name="end",
        location="query",
        required=False,
        type=OpenApiTypes.DATETIME,
        description="Only return deploys that finished before this time, expected in ISO-8601 format. For example, `2001-12-15T12:34:56Z`. Must be sent together with `start`, and be later than it.",
    )
    STATS_PERIOD = OpenApiParameter(
        name="statsPeriod",
        location="query",
        required=False,
        type=str,
        description="""Only return deploys that finished in this period of time up to now. Overrides `start` and `end`. A number followed by one of:
- `d` for days
- `h` for hours
- `m` for minutes
- `s` for seconds
- `w` for weeks

For example, `24h` returns deploys that finished in the last 24 hours. Defaults to `90d` when neither `statsPeriod` nor `start` and `end` are sent.""",
    )


class IssueParams:
    KEY = OpenApiParameter(
        name="key",
        location=OpenApiParameter.PATH,
        type=OpenApiTypes.STR,
        description="The tag key to look the values up for.",
        required=True,
    )

    ISSUES_OR_GROUPS = OpenApiParameter(
        name="var",
        location="path",
        required=False,
        type=str,
        description="Issue URLs may be accessed with either `issues` or `groups`. This parameter is will be removed when building the API docs.",
    )
    ISSUE_ID = OpenApiParameter(
        name="issue_id",
        location="path",
        required=True,
        type=str,
        description="The ID of the issue you'd like to query.",
    )

    SORT = OpenApiParameter(
        name="sort",
        location="query",
        required=False,
        type=str,
        description="Sort order of the resulting tag values. Default is `id`.",
        enum=["id", "date", "age", "count"],
    )

    GROUP_STATS_PERIOD = OpenApiParameter(
        name="groupStatsPeriod",
        description="The timeline on which stats for the groups should be presented.",
        enum=["", "24h", "14d", "auto"],
        location=OpenApiParameter.QUERY,
        type=OpenApiTypes.STR,
        required=False,
    )
    PROJECT_GROUP_STATS_PERIOD = OpenApiParameter(
        name="statsPeriod",
        description=(
            "The timeline on which stats for the groups should be presented. "
            'Defaults to `"24h"`. Pass `""` to omit stats entirely. Unlike the '
            "organization-wide issues endpoint, this does not filter the query "
            "window and does not accept arbitrary periods."
        ),
        enum=["", "24h", "14d"],
        location=OpenApiParameter.QUERY,
        type=OpenApiTypes.STR,
        required=False,
    )

    SHORT_ID_LOOKUP = OpenApiParameter(
        name="shortIdLookup",
        description="If this is set to `1` then the query will be parsed for issue short IDs. These may ignore other filters (e.g. projects), which is why it is an opt-in.",
        enum=["1", "0"],
        location=OpenApiParameter.QUERY,
        type=OpenApiTypes.STR,
        required=False,
    )

    DEFAULT_QUERY = OpenApiParameter(
        name="query",
        description="An optional search query for filtering issues. A default query will apply if no query is set. For all results use this parameter with an empty string.",
        default="is:unresolved",
        location=OpenApiParameter.QUERY,
        type=OpenApiTypes.STR,
        required=False,
    )

    ORGANIZATION_VIEW_SORT = OpenApiParameter(
        name="sort",
        description="The sort order of the view. Options include 'Last Seen' (`date`), 'First Seen' (`new`), 'Trends' (`trends`), 'Events' (`freq`), 'Users' (`user`), and 'Recommended' (`recommended`).",
        default="date",
        enum=["date", "new", "trends", "freq", "user", "recommended"],
        location=OpenApiParameter.QUERY,
        type=OpenApiTypes.STR,
        required=False,
    )

    PROJECT_VIEW_SORT = OpenApiParameter(
        name="sort",
        description="The sort order of the view. Options include 'Last Seen' (`date`), 'First Seen' (`new`), 'Trends' (`trends`), 'Events' (`freq`), 'Users' (`user`), and 'Recommended' (`recommended`).",
        default="date",
        enum=["date", "new", "trends", "freq", "user", "recommended"],
        location=OpenApiParameter.QUERY,
        type=OpenApiTypes.STR,
        required=False,
    )

    LIMIT = OpenApiParameter(
        name="limit",
        description="The maximum number of issues to return. The maximum is 100.",
        default=100,
        location=OpenApiParameter.QUERY,
        type=OpenApiTypes.INT,
        required=False,
    )

    GROUP_INDEX_EXPAND = OpenApiParameter(
        name="expand",
        description="Additional data to include in the response.",
        enum=[
            "inbox",
            "owners",
            "sessions",
            "integrationIssues",
            "sentryAppIssues",
            "latestEventHasAttachments",
        ],
        location=OpenApiParameter.QUERY,
        type=OpenApiTypes.STR,
        required=False,
        many=True,
    )

    GROUP_INDEX_COLLAPSE = OpenApiParameter(
        name="collapse",
        description="Fields to remove from the response to improve query performance.",
        enum=["stats", "lifetime", "base", "unhandled", "filtered"],
        location=OpenApiParameter.QUERY,
        type=OpenApiTypes.STR,
        required=False,
        many=True,
    )

    STATS_GROUPS = OpenApiParameter(
        name="groups",
        description="The IDs of the issues to return stats for, up to 100.",
        location=OpenApiParameter.QUERY,
        type=OpenApiTypes.INT,
        required=True,
        many=True,
    )

    STATS_COLLAPSE = OpenApiParameter(
        name="collapse",
        description=(
            "Fields to remove from the response. Defaults to `base`, which leaves the ID, counts, "
            "first and last seen, the unhandled flag and stats. Passing any value replaces the "
            "default."
        ),
        enum=["stats", "lifetime", "base", "unhandled", "filtered"],
        location=OpenApiParameter.QUERY,
        type=OpenApiTypes.STR,
        required=False,
        many=True,
    )

    GROUP_DETAILS_EXPAND = OpenApiParameter(
        name="expand",
        description="Additional data to include in the response.",
        enum=[
            "inbox",
            "owners",
            "forecast",
            "integrationIssues",
            "sentryAppIssues",
            "latestEventHasAttachments",
        ],
        location=OpenApiParameter.QUERY,
        type=OpenApiTypes.STR,
        required=False,
        many=True,
    )

    GROUP_DETAILS_COLLAPSE = OpenApiParameter(
        name="collapse",
        description="Fields to remove from the response to improve query performance.",
        enum=["release", "tags", "stats"],
        location=OpenApiParameter.QUERY,
        type=OpenApiTypes.STR,
        required=False,
        many=True,
    )
    MUTATE_ISSUE_ID_LIST = OpenApiParameter(
        name="id",
        description="The list of issue IDs to mutate. It is optional for status updates, in which an implicit `update all` is assumed.",
        location=OpenApiParameter.QUERY,
        type=OpenApiTypes.INT,
        required=False,
        many=True,
    )
    DELETE_ISSUE_ID_LIST = OpenApiParameter(
        name="id",
        description="The list of issue IDs to be removed. If not provided, it will attempt to remove the first 1000 issues.",
        location=OpenApiParameter.QUERY,
        type=OpenApiTypes.INT,
        required=False,
        many=True,
    )
    STATS_CATEGORY = OpenApiParameter(
        name="category",
        description="The category of issues to count. `issue` counts every issue except user feedback, `feedback` counts only user feedback.",
        default="issue",
        enum=["issue", "feedback"],
        location=OpenApiParameter.QUERY,
        type=OpenApiTypes.STR,
        required=False,
    )
    METRICS_INTERVAL = OpenApiParameter(
        name="interval",
        description="The size of each time bucket in milliseconds. Must be at least `1000`, and the queried period may contain at most 200 buckets. Defaults to one hour.",
        location=OpenApiParameter.QUERY,
        type=OpenApiTypes.INT,
        required=False,
    )
    TIMESERIES_INTERVAL = OpenApiParameter(
        name="interval",
        description="The size of each time bucket, given in the same format as `statsPeriod` (for example, `1h`). The queried period may contain at most 10,000 buckets. Defaults to `1h`.",
        location=OpenApiParameter.QUERY,
        type=OpenApiTypes.STR,
        required=False,
    )
    TIMESERIES_GROUP_BY = OpenApiParameter(
        name="groupBy",
        description="Split each series by this field. Only `release` (the issue's first release) is supported. When set, every axis is bucketed by the issue's first seen time.",
        enum=["release"],
        location=OpenApiParameter.QUERY,
        type=OpenApiTypes.STR,
        required=False,
        many=True,
    )
    TIMESERIES_Y_AXIS = OpenApiParameter(
        name="yAxis",
        description="""The series to return. Defaults to `count(new_issues)`.
- `count(new_issues)` - Number of issues first seen in each bucket.
- `count(resolved_issues)` - Number of currently resolved issues, by the time they were resolved.
""",
        enum=["count(new_issues)", "count(resolved_issues)"],
        location=OpenApiParameter.QUERY,
        type=OpenApiTypes.STR,
        required=False,
        many=True,
    )


class DetectorParams:
    DETECTOR_ID = OpenApiParameter(
        name="detector_id",
        location="path",
        required=True,
        type=int,
        description="The ID of the monitor you'd like to query.",
    )

    QUERY = OpenApiParameter(
        name="query",
        location="query",
        required=False,
        type=str,
        description="""An optional search query for filtering monitors.

Available fields are:
- `name`
- `type`: e.g. `error`, `metric_issue`, `issue_stream`
- `assignee`: email, username, #team, me, none
        """,
    )

    SORT = OpenApiParameter(
        name="sortBy",
        location="query",
        required=False,
        type=str,
        description="""The property to sort results by. If not specified, the results are sorted by id.

Available fields are:
- `name`
- `id`
- `type`
- `connectedWorkflows`
- `latestGroup`
- `openIssues`

Prefix with `-` to sort in descending order.
        """,
    )
    ID = OpenApiParameter(
        name="id",
        location="query",
        required=False,
        type=int,
        description="The ID of the monitor you'd like to query.",
        many=True,
    )

    TYPE = OpenApiParameter(
        name="type",
        location="query",
        required=False,
        type=str,
        many=True,
        description="Filter by monitor type(s). Can be specified multiple times.",
    )

    ENABLED = OpenApiParameter(
        name="enabled",
        location="query",
        required=False,
        type=bool,
        description="Filter by whether monitors are enabled.",
    )


# The WorkflowSettingsRegistry is initially empty and populated after this module is imported
# We must call `get_queryable_workflow_types` lazily or its return value will be empty
get_queryable_workflow_types_lazily = lazy(get_queryable_workflow_types, list)


class WorkflowParams:
    WORKFLOW_ID = OpenApiParameter(
        name="workflow_id",
        location="path",
        required=True,
        type=int,
        description="The ID of the alert you'd like to query.",
    )

    DETECTOR = OpenApiParameter(
        name="detector",
        location="query",
        required=False,
        type=int,
        many=True,
        description="The IDs of monitors connected to the alerts you'd like to query.",
    )

    TYPE = OpenApiParameter(
        name="type",
        location="query",
        required=False,
        type=str,
        many=True,
        enum=get_queryable_workflow_types_lazily(),
        description="The type of workflow you'd like to query. If not specified, all types are returned.",
    )

    QUERY = OpenApiParameter(
        name="query",
        location="query",
        required=False,
        type=str,
        description="An optional search query for filtering alerts.",
    )

    SORT_BY = OpenApiParameter(
        name="sortBy",
        location="query",
        required=False,
        type=str,
        description="""The field to sort results by. If not specified, the results are sorted by id.

Available fields are:
- `name`
- `id`
- `dateCreated`
- `dateUpdated`
- `connectedDetectors`
- `actions`
- `priorityDetector`

Prefix with `-` to sort in descending order.
    """,
    )
    ID = OpenApiParameter(
        name="id",
        location="query",
        required=False,
        type=int,
        description="The ID of the alert you'd like to query.",
        many=True,
    )

    PROJECT = OpenApiParameter(
        name="project",
        location="query",
        required=False,
        type={"type": "array", "items": PROJECT_ID_OR_SLUG_SCHEMA},
        description="""The IDs or slugs of projects to filter by. Project slugs are unique within each organization. Pass `-1` to include all projects you have access to, plus alerts that aren't connected to any monitor. If you omit this parameter, only alerts on projects owned by teams you're a member of are included, unless the request also filters by `id` or `detector`.
For example, the following are valid parameters:
- `/?project=1234&project=56789`
- `/?project=android&project=javascript-react`
- `/?project=-1`
""",
    )


class DetectorWorkflowParams:
    DETECTOR_WORKFLOW_ID = OpenApiParameter(
        name="detector_workflow_id",
        location="path",
        required=True,
        type=int,
        description="The ID of the DetectorWorkflow you'd like to query.",
    )


class DataForwarderParams:
    DATA_FORWARDER_ID = OpenApiParameter(
        name="data_forwarder_id",
        location="path",
        required=True,
        type=int,
        description="The ID of the data forwarder you'd like to query.",
    )


class FlagParams:
    FLAG_LOG_ID = OpenApiParameter(
        name="flag_log_id",
        location="path",
        required=True,
        type=int,
        description="The ID of the flag log entry you'd like to retrieve.",
    )
    FLAG = OpenApiParameter(
        name="flag",
        location="query",
        required=False,
        type=str,
        many=True,
        description="The name of a feature flag to filter by. Repeat the parameter to match multiple flags.",
    )
    PROVIDER = OpenApiParameter(
        name="provider",
        location="query",
        required=False,
        type=str,
        many=True,
        enum=["generic", "flagpole", "launchdarkly", "unleash", "statsig", "unknown"],
        description="The flag provider to filter by. Use `unknown` to match logs without a provider. Repeat the parameter to match multiple providers.",
    )
    SORT = OpenApiParameter(
        name="sort",
        location="query",
        required=False,
        type=str,
        description="""The field to sort results by.

Available fields are:
- `action`
- `createdAt`
- `createdBy`
- `createdByType`
- `flag`
- `provider`

Prefix with `-` to sort in descending order.
""",
    )


class SentryAppParams:
    SENTRY_APP_ID_OR_SLUG = OpenApiParameter(
        name="sentry_app_id_or_slug",
        location="path",
        required=True,
        many=False,
        type=str,
        description="The ID or slug of the custom integration.",
    )
    INSTALLATION_UUID = OpenApiParameter(
        name="uuid",
        location="path",
        required=True,
        type=str,
        description="The UUID of the Sentry App installation.",
    )


class SentryAppStatusParams:
    SENTRY_APP_STATUS = OpenApiParameter(
        name="sentry_app_status",
        location="query",
        required=False,
        many=False,
        type=int,
        description=f"The status of the custom integration, values translate to the following: {constants.SentryAppStatus.as_choices()}",
        enum=constants.SentryAppStatus.as_int_choices(),
    )


def _cross_trace_query_param(name: str, item: str, example: str) -> OpenApiParameter:
    """A filter on other items in the same trace, read by `get_additional_queries`."""
    return OpenApiParameter(
        name=name,
        location="query",
        required=False,
        type=str,
        many=True,
        description=f"""Only return results from traces that also contain {item} matching this [query](/concepts/search/).
Pass the parameter more than once to require more matches: a trace must match every `spanQuery`, `logQuery`, and `metricQuery`, each with any of its items.
Aggregate conditions aren't supported. Ignored by the `errors` dataset.

Example: `{name}={example}`
""",
    )


class VisibilityParams:
    ALLOW_AGGREGATE_CONDITIONS = OpenApiParameter(
        name="allowAggregateConditions",
        location="query",
        required=False,
        type=OpenApiTypes.BOOL,
        description="If false, aggregate conditions in the query string are disallowed. Defaults to true.",
    )
    QUERY = OpenApiParameter(
        name="query",
        location="query",
        required=False,
        type=str,
        description="""Filters results by using [query syntax](/product/sentry-basics/search/).

Example: `query=(transaction:foo AND release:abc) OR (transaction:[bar,baz] AND release:def)`
""",
    )
    EXPLORE_QUERY = OpenApiParameter(
        name="query",
        location="query",
        required=False,
        type=str,
        description="""Filters results by using [query syntax](/concepts/search/).

Example: `query=(transaction:foo AND release:abc) OR (transaction:[bar,baz] AND release:def)`

With the `logs` dataset, a string attribute can also be matched against a regular expression written as `key://pattern//`, and excluded with `!key://pattern//`.
Patterns use [RE2 syntax](https://github.com/google/re2/wiki/Syntax), match anywhere in the value unless anchored with `^` or `$`, are case sensitive unless they start with `(?i)`, and are limited to 256 characters. A query can contain up to 16 regular expressions.
To search for a literal value that starts with `//`, quote it: `key:"//value"`.
See [regular expressions](/concepts/search/#regular-expressions-logs-only) for more details.

Example: `query=message://^Timeout after \\d+ms//`
""",
    )
    SPAN_QUERY = _cross_trace_query_param("spanQuery", "a span", "span.op:db span.duration:>1s")
    LOG_QUERY = _cross_trace_query_param("logQuery", "a log", "severity:error")
    METRIC_QUERY = _cross_trace_query_param(
        "metricQuery", "a metric sample", "metric.name:checkout.failed"
    )
    FIELD = OpenApiParameter(
        name="field",
        location="query",
        required=True,
        type=str,
        many=True,
        description="""The fields, functions, or equations to request for the query. At most 20 fields can be selected per request. Each field can be one of the following types:
- A built-in key field. See possible fields in the [properties table](/concepts/search/searchable-properties/), under any field that matches the dataset passed to the dataset parameter
    - example: `field=transaction`
- A tag. Tags should use the `tag[{name}, {type}]` formatting to avoid ambiguity with any fields,
    - example: `field=tag[isEnterprise, string]`
    - example: `field=tag[numberOfBytes, number]`
- A function which will be in the format of `function_name(parameters,...)`. See possible functions in the [query builder documentation](/product/discover-queries/query-builder/#stacking-functions).
    - when a function is included, Discover will group by any tags or fields
    - example: `field=count_if(transaction.duration,greater,300)`
- An equation when prefixed with `equation|`. Read more about [equations here](/product/discover-queries/query-builder/query-equations/).
    - example: `field=equation|count_if(transaction.duration,greater,300) / count() * 100`
""",
    )
    SORT = OpenApiParameter(
        name="sort",
        location="query",
        required=False,
        type=str,
        description="What to order the results of the query by. Must be something in the `field` list, excluding equations.",
    )
    PER_PAGE = OpenApiParameter(
        name="per_page",
        location="query",
        required=False,
        type=int,
        description="Limit the number of rows to return in the result. Default and maximum allowed is 100.",
    )
    TOP_EVENTS = OpenApiParameter(
        name="topEvents",
        location="query",
        required=False,
        type=int,
        description=f"""The number of top event results to return, must be between 1 and {constants.MAX_TOP_EVENTS}.
When TopEvents is passed, both sort and groupBy are required parameters""",
    )
    COMPARISON_DELTA = OpenApiParameter(
        name="comparisonDelta",
        location="query",
        required=False,
        type=int,
        description="The delta in seconds to return additional offset timeseries by",
    )
    DATASET = OpenApiParameter(
        name="dataset",
        location="query",
        required=True,
        type=str,
        enum=[
            "errors",
            "logs",
            "profile_functions",
            "spans",
            "tracemetrics",
            "uptime_results",
        ],
        # Not every key in DATASET_OPTIONS is listed here — internal,
        # metrics-layer, and deprecated aliases (e.g. "ourlogs",
        # "metricsEnhanced") are intentionally omitted so
        # the public API surface stays stable as backends migrate to EAP.
        description="""Which dataset to query. The chosen dataset determines which fields are queryable.
- `errors` - Error events.
- `logs` - Structured log events.
- `profile_functions` - Function-level Profiling data.
- `spans` - Distributed tracing span events.
- `tracemetrics` - Application Metrics.
- `uptime_results` - Uptime monitoring check results.
""",
    )
    INTERVAL = OpenApiParameter(
        name="interval",
        location="query",
        required=False,
        type={
            "anyOf": [
                {"type": "integer"},
                {"type": "string", "pattern": r"^\d+[smhdw]?$"},
            ]
        },
        description="""The size of the bucket for the timeseries to have, must be a value smaller than the window being
queried. Either a number of seconds, or a number with a unit suffix of `s`, `m`, `h`, `d`, or `w`, such as `5m` or
`1h`. If the interval is invalid a default interval will be selected instead""",
    )
    GROUP_BY = OpenApiParameter(
        name="groupBy",
        location="query",
        required=False,
        type=str,
        many=True,
        description="""List of fields to group by, *Required* for topEvents queries as this and sort determine what the
top events are""",
    )
    Y_AXIS = OpenApiParameter(
        name="yAxis",
        location="query",
        required=False,
        type=str,
        many=True,
        description="""The aggregate fields to create timeseries for, defaults to `count()` when
        not included. Pass the parameter more than once to get a timeseries for each aggregate, for
        example `?yAxis=count()&yAxis=p95(span.duration)`.
- `count()` - Total count of events over the period.
- `avg(field)` - Average value of the field over the period.
- `pXX(field)` - Percentile value of the field over the period. One of: `p50`, `p75`, `p90`, `p95`, `p99`, `p100`.
- `sum(field)` - Sum of all values for the field over the period.
- `min(field)` - Lowest value observed for the field over the period.
- `max(field)` - Highest value observed for the field over the period.
- `count_unique(field)` - Count of unique values observed for the field over the period. See *Note:* regarding accuracy on sampled data.
- `epm` - Average number of events received per minute.
- `eps` - Average number of events received per second.
- `failure_rate()` - Percentage of events whose `status` indicates failure.
- `failure_count()` - Total count of events with an error `status` over period.
- `performance_score(field)` - Web Vitals performance score for the selected measurement.
- `opportunity_score(field)` - Web Vitals opportunity score for the selected measurement.
""",
    )
    TRANSFORMATIONS = OpenApiParameter(
        name="transformations[0]",
        location="query",
        required=False,
        type=str,
        many=True,
        style="form",
        explode=True,
        description="""Ordered transformations for a zero-based `yAxis` position. Replace `0` with the target axis index.
Repeat the indexed key for each operation, for example
`transformations[0]=fill(locf)&transformations[0]=smooth(sma,3)`.
Each axis accepts at most one fill and one smooth operation, in execution order.
Fill modes are `locf`, `zero`, and `linear`. Smoothing modes are `sma`, `ema`, and `asap`.
Omit the indexed key to leave that axis unchanged. Requires the interpolation and smoothing feature.""",
    )
    DISABLE_AGGREGATE_EXTRAPOLATION = OpenApiParameter(
        name="disableAggregateExtrapolation",
        location="query",
        required=False,
        type=str,
        description="""Whether to disable the use of extrapolation and return the sampled values, due to sampling the
number returned may be less than the actual values sent to Sentry""",
        enum=["0", "1"],
    )
    PREVENT_METRIC_AGGREGATES = OpenApiParameter(
        name="preventMetricAggregates",
        location="query",
        required=False,
        type=str,
        deprecated=True,
        description="The API ignores this parameter.",
        enum=["0", "1"],
    )
    EXCLUDE_OTHER = OpenApiParameter(
        name="excludeOther",
        location="query",
        required=False,
        type=str,
        description="""Only applicable with TopEvents, whether to include the 'other' timeseries which represents all the
events that aren't in the top groups.""",
        enum=["0", "1"],
    )


CursorQueryParam = OpenApiParameter(
    name="cursor",
    location="query",
    required=False,
    type=str,
    allow_blank=False,
    description="A pointer to the last object fetched and its sort order; used to retrieve the next or previous results.",
    extensions={"x-learn-more": "https://docs.sentry.io/api/pagination/"},
)


class MonitorParams:
    MONITOR_ID_OR_SLUG = OpenApiParameter(
        name="monitor_id_or_slug",
        location="path",
        required=True,
        type=str,
        description="The ID or slug of the monitor.",
    )
    CHECKIN_ID = OpenApiParameter(
        name="checkin_id",
        location="path",
        required=True,
        type=OpenApiTypes.UUID,
        description="The ID of the check-in.",
    )
    ENVIRONMENT = OpenApiParameter(
        name="environment",
        location="path",
        required=False,
        type=str,
        description="The name of environment for the monitor environment.",
    )
    OWNER = OpenApiParameter(
        name="owner",
        location="query",
        required=False,
        type=str,
        description="The owner of the monitor, in the format `user:id` or `team:id`. May be specified multiple times.",
    )
    STATS_MONITOR = OpenApiParameter(
        name="monitor",
        location="query",
        required=False,
        many=True,
        type=str,
        description="The GUIDs of the monitors to return stats for, up to 20. Monitors you can't access are left out.",
    )
    STATS_RESOLUTION = OpenApiParameter(
        name="resolution",
        location="query",
        required=False,
        type=str,
        description="Size of each bucket, as a number followed by `s`, `m`, `h` or `d`, such as `30m`. Defaults to a size picked for the time range. At most 2,500 buckets are allowed.",
    )
    PROCESSING_ERROR_ID = OpenApiParameter(
        name="processing_error_id",
        location="path",
        required=False,
        type=OpenApiTypes.STR,
        pattern=SENTRY_HEX_ID_PATTERN,
        description="The ID of the processing error. It is a 32-character hexadecimal string.",
    )


class StatsRangeParams:
    SINCE = OpenApiParameter(
        name="since",
        location="query",
        required=False,
        type=float,
        description="Start of the time range, as a Unix timestamp in seconds. Defaults to one day before `until`.",
    )
    UNTIL = OpenApiParameter(
        name="until",
        location="query",
        required=False,
        type=float,
        description="End of the time range, as a Unix timestamp in seconds. Defaults to now.",
    )


class UptimeParams:
    UPTIME_ALERT_ID = OpenApiParameter(
        name="uptime_detector_id",
        location="path",
        required=True,
        type=int,
        description="The ID of the uptime alert rule you'd like to query.",
    )
    OWNER = OpenApiParameter(
        name="owner",
        location="query",
        required=False,
        type=str,
        description="The owner of the uptime alert, in the format `user:id` or `team:id`. May be specified multiple times.",
    )
    STATS_DETECTOR_ID = OpenApiParameter(
        name="uptimeDetectorId",
        location="query",
        required=True,
        many=True,
        type=int,
        description="The IDs of the uptime monitors to return stats for, up to 100. The request fails if any of them is missing or you can't access it.",
    )
    STATS_RESOLUTION = OpenApiParameter(
        name="resolution",
        location="query",
        required=False,
        type=str,
        description="Size of each bucket, as a number followed by `s`, `m`, `h` or `d`. Must be one of 15s, 30s, 1m, 2m, 5m, 10m, 15m, 30m, 1h, 2h, 3h, 4h, 6h, 12h or 24h, and no longer than the time range. At most 10,100 buckets are allowed. Defaults to the smallest of these that is at least the size picked for the time range.",
    )


class EventParams:
    EVENT_ID = OpenApiParameter(
        name="event_id",
        location="path",
        required=True,
        type=OpenApiTypes.STR,
        pattern=SENTRY_HEX_ID_PATTERN,
        description="The ID of the event. It is a 32-character hexadecimal string as reported by the client.",
    )

    FRAME_IDX = OpenApiParameter(
        name="frame_idx",
        location="query",
        required=True,  # TODO: make not required
        type=int,
        description="Index of the frame that should be used for source map resolution.",
    )

    EXCEPTION_IDX = OpenApiParameter(
        name="exception_idx",
        location="query",
        required=True,
        type=int,
        description="Index of the exception that should be used for source map resolution.",
    )

    EVENT_ID_EXTENDED = OpenApiParameter(
        name="event_id",
        type=OpenApiTypes.STR,
        location=OpenApiParameter.PATH,
        description="The ID of the event to retrieve, or 'latest', 'oldest', or 'recommended'.",
        required=True,
    )

    EVENT_DETAILS_COLLAPSE = OpenApiParameter(
        name="collapse",
        location=OpenApiParameter.QUERY,
        required=False,
        type=OpenApiTypes.STR,
        many=True,
        enum=["adjacentEvents"],
        description=(
            "Parts of the response to skip computing. Specify `adjacentEvents` to skip looking up "
            "the neighboring events in the issue; `nextEventID` and `previousEventID` are then "
            "always `null`. Unknown values are ignored."
        ),
    )

    FULL_PAYLOAD = OpenApiParameter(
        name="full",
        type=OpenApiTypes.BOOL,
        location=OpenApiParameter.QUERY,
        description="Specify true to include the full event body, including the stacktrace, in the event payload. When true, the page size is capped at 10.",
        required=False,
        default=False,
    )

    SAMPLE = OpenApiParameter(
        name="sample",
        type=OpenApiTypes.BOOL,
        location=OpenApiParameter.QUERY,
        description="Return events in pseudo-random order. This is deterministic so an identical query will always return the same events in the same order.",
        required=False,
        default=False,
    )

    QUERY = OpenApiParameter(
        name="query",
        location=OpenApiParameter.QUERY,
        type=OpenApiTypes.STR,
        description=(
            "An optional search query for filtering events. "
            "See [search syntax](https://docs.sentry.io/concepts/search/) and queryable event properties at "
            "[Sentry Search Documentation](https://docs.sentry.io/concepts/search/searchable-properties/events/) for more information. An example query might be `query=transaction:foo AND release:abc`"
        ),
        required=False,
    )


class TraceParams:
    TRACE_ID = OpenApiParameter(
        name="trace_id",
        location="path",
        required=True,
        type=str,
        description="The ID of the trace, a 32-character hexadecimal string.",
    )
    TIMESTAMP = OpenApiParameter(
        name="timestamp",
        location="query",
        required=False,
        type=str,
        description="""The timestamp of an event in the trace, as an ISO 8601 string or Unix timestamp in
seconds. When passed, the query is narrowed to a window around this time, which is faster than
searching the full time range.""",
    )


class ProjectParams:
    CUSTOM_INBOUND_FILTER_ID = OpenApiParameter(
        name="filter_id",
        location="path",
        required=True,
        type=str,
        description="The ID of the custom inbound filter.",
    )

    FILTER_ID = OpenApiParameter(
        name="filter_id",
        location="path",
        required=True,
        type=str,
        description="""The type of filter toggle to update. The options are:
- `browser-extensions` - Filter out errors known to be caused by browser extensions.
- `localhost` - Filter out events coming from localhost. This applies to both IPv4 (``127.0.0.1``)
and IPv6 (``::1``) addresses.
- `filtered-transaction` - Filter out transactions for healthcheck and ping endpoints.
- `web-crawlers` - Filter out known web crawlers. Some crawlers may execute pages in incompatible
ways which cause errors that are unlikely to be seen by a normal user.
- `legacy-browser` - Filter out known errors from legacy browsers. Older browsers often give less
accurate information, and while they may report valid issues, the context to understand them is
incorrect or missing.
""",
    )

    STATUS = OpenApiParameter(
        name="status",
        location="query",
        required=False,
        type=str,
        description="""
Filter client keys by `active` or `inactive`. Defaults to returning all
keys if not specified.
""",
    )

    @staticmethod
    def key_id(description: str) -> OpenApiParameter:
        return OpenApiParameter(
            name="key_id",
            location="path",
            required=True,
            type=str,
            description=description,
        )

    @staticmethod
    def source_id(description: str, required: bool) -> OpenApiParameter:
        return OpenApiParameter(
            name="id",
            location="query",
            required=required,
            type=str,
            description=description,
        )


class TeamParams:
    QUERY = OpenApiParameter(
        name="query",
        location="query",
        required=False,
        type=str,
        description="Filter teams by name or slug.",
    )
    DETAILED = OpenApiParameter(
        name="detailed",
        location="query",
        required=False,
        type=str,
        description="""
Specify `"0"` to return team details that do not include projects.
""",
    )
    COLLAPSE = OpenApiParameter(
        name="collapse",
        location="query",
        required=False,
        type=str,
        description="""
List of strings to opt out of certain pieces of data. Supports `organization`.
""",
    )

    EXPAND = OpenApiParameter(
        name="expand",
        location="query",
        required=False,
        type=str,
        description="""
List of strings to opt in to additional data. Supports `projects`, `externalTeams`.
""",
    )


class ReplayParams:
    REPLAY_ID = OpenApiParameter(
        name="replay_id",
        location="path",
        required=True,
        type=OpenApiTypes.STR,
        pattern=SENTRY_HEX_ID_PATTERN,
        description="""The ID of the replay you'd like to retrieve. It is a 32-character hexadecimal string.""",
    )

    SEGMENT_ID = OpenApiParameter(
        name="segment_id",
        location="path",
        required=True,
        type=OpenApiTypes.INT,
        description="""The ID of the segment you'd like to retrieve.""",
    )

    JOB_ID = OpenApiParameter(
        name="job_id",
        location="path",
        required=True,
        type=OpenApiTypes.INT,
        description="""The ID of the replay deletion job you'd like to retrieve.""",
    )

    FIELD = OpenApiParameter(
        name="field",
        location="query",
        required=False,
        many=True,
        type=str,
        description="""A field to include in the response. Repeat to include several fields. Omit to return all fields.""",
    )


class NotificationParams:
    TRIGGER_TYPE = OpenApiParameter(
        name="triggerType",
        location="query",
        required=False,
        type=str,
        description="Type of the trigger that causes the notification. The only supported value right now is: `spike-protection`",
    )
    ACTION_ID = OpenApiParameter(
        name="action_id",
        location="path",
        required=True,
        type=int,
        description="ID of the notification action to retrieve",
    )


class IntegrationParams:
    INTEGRATION_ID = OpenApiParameter(
        name="integrationId",
        location="query",
        required=False,
        type=str,
        description="The ID of the integration to filter by.",
    )
    PROVIDER_KEY = OpenApiParameter(
        name="providerKey",
        location="query",
        required=False,
        type=str,
        description="""Specific integration provider to filter by such as `slack`. See our [Integrations Documentation](/product/integrations/) for an updated list of providers.""",
    )
    FEATURES = OpenApiParameter(
        name="features",
        location="query",
        required=False,
        type=str,
        many=True,
        description="""Integration features to filter by. See our [Integrations Documentation](/product/integrations/) for an updated list of features. Current available ones are:
- `alert-rule`
- `chat-unfurl`
- `codeowners`
- `commits`
- `data-forwarding`
- `deployment`
- `enterprise-alert-rule`
- `enterprise-incident-management`
- `incident-management`
- `issue-basic`
- `issue-sync`
- `mobile`
- `serverless`
- `session-replay`
- `stacktrace-link`
- `ticket-rules`
    """,
    )
    INCLUDE_CONFIG = OpenApiParameter(
        name="includeConfig",
        location="query",
        required=False,
        type=bool,
        description="""Specify `True` to fetch third-party integration configurations. Note that this can add several seconds to the response time.""",
    )


class SessionsParams:
    FIELD = OpenApiParameter(
        name="field",
        location="query",
        required=True,
        type=str,
        many=True,
        description="""The list of fields to query.

The available fields are
- `sum(session)`
- `count_unique(user)`
- `avg`, `p50`, `p75`, `p90`, `p95`, `p99`, `max` applied to `session.duration`. For example, `p99(session.duration)`. Session duration is [no longer being recorded](https://github.com/getsentry/sentry/discussions/42716) as of on Jan 12, 2023. Returned data may be incomplete.
- `crash_rate`, `crash_free_rate` applied to `user` or `session`. For example, `crash_free_rate(user)`
""",
    )
    INTERVAL = OpenApiParameter(
        name="interval",
        location="query",
        required=False,
        type=str,
        description="""Resolution of the time series, given in the same format as `statsPeriod`.\n\nThe default and
        the minimum interval is `1h`.""",
    )
    PER_PAGE = OpenApiParameter(
        name="per_page",
        location="query",
        required=False,
        type=int,
        description="""The number of groups to return per request.""",
    )
    GROUP_BY = OpenApiParameter(
        name="groupBy",
        location="query",
        required=False,
        type=str,
        many=True,
        description="""The list of properties to group by.\n\nThe available groupBy conditions are `project`,
        `release`, `environment` and `session.status`.""",
    )
    ORDER_BY = OpenApiParameter(
        name="orderBy",
        location="query",
        required=False,
        type=str,
        description="""An optional field to order by, which must be one of the fields provided in `field`. Use `-`
        for descending order, for example, `-sum(session)`""",
    )
    INCLUDE_TOTALS = OpenApiParameter(
        name="includeTotals",
        location="query",
        required=False,
        type=int,
        description="""Specify `0` to exclude totals from the response. The default is `1`""",
    )
    INCLUDE_SERIES = OpenApiParameter(
        name="includeSeries",
        location="query",
        required=False,
        type=int,
        description="""Specify `0` to exclude series from the response. The default is `1`""",
    )


class DashboardParams:
    DASHBOARD_ID = OpenApiParameter(
        name="dashboard_id",
        location="path",
        required=True,
        type=int,
        description="""The ID of the dashboard you'd like to retrieve.""",
    )

    REVISION_ID = OpenApiParameter(
        name="revision_id",
        location="path",
        required=True,
        type=int,
        description="The ID of the dashboard revision, from the dashboard's revision list.",
    )

    FILTER = OpenApiParameter(
        name="filter",
        location="query",
        required=False,
        many=True,
        type=str,
        enum=[
            "excludeFavorites",
            "excludePrebuilt",
            "onlyFavorites",
            "onlyPrebuilt",
            "owned",
            "shared",
            "showHidden",
        ],
        description="Filter the dashboards returned. Repeat this parameter to apply multiple filters.",
    )

    PIN = OpenApiParameter(
        name="pin",
        location="query",
        required=False,
        type=str,
        enum=["favorites"],
        description="Pin favorited dashboards to the top of the results.",
    )

    QUERY = OpenApiParameter(
        name="query",
        location="query",
        required=False,
        type=str,
        description="Filter dashboards by title.",
    )

    SORT = OpenApiParameter(
        name="sort",
        location="query",
        required=False,
        type=str,
        description="""The property to sort results by. Prefix the value with `-` to sort in descending order.

Available fields are:
- `title`
- `dateCreated`
- `mostPopular`
- `recentlyViewed`
- `mydashboards`
- `myDashboardsAndRecentlyViewed`
""",
    )


class DiscoverSavedQueryParams:
    DISCOVER_SAVED_QUERY_ID = OpenApiParameter(
        name="query_id",
        location="path",
        required=True,
        type=int,
        description="""The ID of the Discover query you'd like to retrieve.""",
    )


class DiscoverSavedQueriesParams:
    QUERY = OpenApiParameter(
        name="query",
        location="query",
        required=False,
        type=str,
        description="""The name of the Discover query you'd like to filter by.""",
    )

    SORT = OpenApiParameter(
        name="sortBy",
        location="query",
        required=False,
        type=str,
        description="""The property to sort results by. If not specified, the results are sorted by query name.

Available fields are:
- `name`
- `dateCreated`
- `dateUpdated`
- `mostPopular`
- `recentlyViewed`
- `myqueries`
        """,
    )


class ExploreSavedQueryParams:
    EXPLORE_SAVED_QUERY_ID = OpenApiParameter(
        name="id",
        location="path",
        required=True,
        type=int,
        description="""The ID of the Explore query you'd like to retrieve.""",
    )


class ExploreSavedQueriesParams:
    QUERY = OpenApiParameter(
        name="query",
        location="query",
        required=False,
        type=str,
        description="""The name of the Explore query you'd like to filter by.""",
    )

    SORT = OpenApiParameter(
        name="sortBy",
        location="query",
        required=False,
        type=str,
        many=True,
        description="""The property to sort results by. Repeat the parameter to sort by more than one. If not specified, the results are sorted by query name.

Available fields are:
- `name`
- `dateAdded`
- `dateUpdated`
- `mostPopular`
- `recentlyViewed`
- `myqueries`
- `mostStarred`
- `starred`

Prefix `name`, `dateAdded`, `dateUpdated`, `mostPopular` or `recentlyViewed` with `-` to reverse the order.
        """,
    )

    EXCLUDE = OpenApiParameter(
        name="exclude",
        location="query",
        required=False,
        type=str,
        enum=["owned", "shared"],
        description="Leave out the queries you created (`owned`) or the queries others created (`shared`).",
    )

    STARRED = OpenApiParameter(
        name="starred",
        location="query",
        required=False,
        type=str,
        enum=["1"],
        description="Pass `1` to return only the queries you starred, in your starred order.",
    )


class NotebookParams:
    BLOCK_ID = OpenApiParameter(
        name="block_id",
        location="path",
        required=True,
        type=str,
        description="The ID of an active block in this investigation.",
    )
    COMMENT_ID = OpenApiParameter(
        name="comment_id",
        location="path",
        required=True,
        type=str,
        description="The ID of a comment in this investigation.",
    )
    EXECUTION_ID = OpenApiParameter(
        name="execution_id",
        location="path",
        required=True,
        type=str,
        description="The ID of an execution belonging to this block.",
    )
    NOTEBOOK_ID = OpenApiParameter(
        name="notebook_id",
        location="path",
        required=True,
        type=str,
        description="The ID of an investigation in this organization.",
    )
    ACTION_REQUEST_ID = OpenApiParameter(
        name="action_request_id",
        location="path",
        required=True,
        type=str,
        description="The ID of an action request in this investigation.",
    )
    CURSOR = OpenApiParameter(
        name="cursor",
        location="query",
        type=str,
        description="Pagination cursor from the previous response's Link header.",
    )
    PER_PAGE = OpenApiParameter(
        name="per_page",
        location="query",
        type=int,
        description="Maximum results per page, up to 100. Defaults to 100.",
    )
    QUERY = OpenApiParameter(
        name="query",
        location="query",
        type=str,
        description="Case-insensitive substring to match against investigation titles.",
    )
    STATUS = OpenApiParameter(
        name="status",
        location="query",
        type=str,
        enum=["active", "archived"],
        default="active",
        description="Return investigations with this status. Defaults to active.",
    )
    TRIGGER = OpenApiParameter(
        name="trigger",
        location="query",
        type=str,
        enum=["me", "user", "automation", "detector"],
        description=(
            "Return investigations started this way: me (created by the requesting user), "
            "user (created by any user), automation (started by a Seer automation run), or "
            "detector (started by a detector's trigger, such as an anomaly)."
        ),
    )
    STRATEGY = OpenApiParameter(
        name="strategy",
        location="query",
        type=str,
        description=(
            "Return investigations started by an automation with this strategy, for example "
            "breached_metric_investigation. Can only be combined with trigger=automation."
        ),
    )
    RUN_STATUS = OpenApiParameter(
        name="runStatus",
        location="query",
        type=str,
        many=True,
        enum=["pending", "processing", "awaiting_input", "completed", "failed", "cancelled"],
        description=(
            "Return investigations whose agentic run has one of these statuses. Repeat to match "
            "several. Investigations without a run never match."
        ),
    )
    SORT = OpenApiParameter(
        name="sort",
        location="query",
        type=str,
        enum=["dateUpdated", "dateCreated"],
        default="dateUpdated",
        description="Newest first by last update or by creation. Defaults to dateUpdated.",
    )
