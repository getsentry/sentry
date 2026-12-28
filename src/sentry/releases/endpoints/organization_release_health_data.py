import logging
from typing import Any

from rest_framework.exceptions import ParseError
from rest_framework.request import Request
from rest_framework.response import Response

from sentry import features
from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases import OrganizationEndpoint
from sentry.api.bases.organization import OrganizationTelemetryAndStaffPermission
from sentry.api.paginator import GenericOffsetPaginator
from sentry.exceptions import InvalidParams
from sentry.models.organization import Organization
from sentry.ratelimits.config import RateLimitConfig
from sentry.sentry_metrics.use_case_utils import get_use_case_id
from sentry.snuba.metrics import DerivedMetricException, QueryDefinition, get_series
from sentry.snuba.metrics.naming_layer import SessionMetricKey
from sentry.snuba.metrics.query import DeprecatingMetricsQuery
from sentry.snuba.metrics.query_builder import parse_field
from sentry.types.ratelimit import RateLimit, RateLimitCategory
from sentry.utils import metrics
from sentry.utils.cursors import Cursor, CursorResult

logger = logging.getLogger(__name__)


@cell_silo_endpoint
class OrganizationReleaseHealthDataEndpoint(OrganizationEndpoint):
    publish_status = {
        "GET": ApiPublishStatus.PRIVATE,
    }
    owner = ApiOwner.COMMUNITY
    permission_classes = (OrganizationTelemetryAndStaffPermission,)

    """
    @deprecated This endpoint is not actively maintained
    and its usages should be replaced with queries to a
    span-based system backed by `eap_spans`


    Get the time series data for one or more metrics.

    The data can be filtered and grouped by tags.
    Based on `OrganizationSessionsEndpoint`.
    """

    # 60 req/s to allow for metric dashboard loading
    default_rate_limit = RateLimit(limit=60, window=1)

    rate_limits = RateLimitConfig(
        limit_overrides={
            "GET": {
                RateLimitCategory.IP: default_rate_limit,
                RateLimitCategory.USER: default_rate_limit,
                RateLimitCategory.ORGANIZATION: default_rate_limit,
            },
        }
    )

    # Number of groups returned for each page (applies to old endpoint).
    default_per_page = 50

    def _validate_fields(self, request: Request) -> None:
        """
        Validates fields request parameter.
        Checks if metric field is public (InvalidParams exception is raised if it is not),
        and checks if every generic metric that is requested has operation assigned, because
        it is not possible to query generic metrics without assigned operation.

        NOTE 'd:sessions/duration.exited@second' is a derived metric but for unknown
        reason entity is not 'e', so we do extra check just for that metric.
        """
        fields = request.GET.getlist("field", [])
        for field in fields:
            metric_field = parse_field(field, allow_mri=True)
            if (
                metric_field.op is None
                and not metric_field.metric_mri.startswith("e:")
                and metric_field.metric_mri
                != "d:sessions/duration.exited@second"  # this is special case, derived metric without 'e' as entity
            ):
                raise ParseError(
                    detail="You can not use generic metric public field without operation"
                )

    def _get_series_from_eap(
        self, organization: Organization, metrics_query: DeprecatingMetricsQuery
    ) -> dict[str, Any] | None:
        """With `organizations:sessions-v2`, session metrics come from EAP. None when the
        feature is off or EAP cannot answer the query, so metrics answer it."""
        from sentry.release_health.eap_sessions_rollout import (
            get_series_eap,
            is_session_metrics_query,
        )

        if not features.has("organizations:sessions-v2", organization):
            return None
        if not is_session_metrics_query(metrics_query):
            return None
        result = get_series_eap(metrics_query, organization.id)
        return dict(result) if result is not None else None

    def get(self, request: Request, organization: Organization) -> Response:
        projects = self.get_projects(request, organization)
        self._validate_fields(request)

        def data_fn(offset: int, limit: int) -> dict[str, Any]:
            try:
                query = QueryDefinition(
                    projects,
                    request.GET,
                    allow_mri=True,
                    paginator_kwargs={"limit": limit, "offset": offset},
                )
                metrics_query = query.to_metrics_query()
                if (eap_data := self._get_series_from_eap(organization, metrics_query)) is not None:
                    eap_data["groups"] = list(eap_data["groups"])[offset : offset + limit]
                    eap_data["query"] = query.query
                    return eap_data
                data = get_series(
                    projects,
                    metrics_query=metrics_query,
                    use_case_id=get_use_case_id(request),
                    tenant_ids={"organization_id": organization.id},
                )
                # due to possible data corruption crash free value can be less than 0 or greater than 1,
                # which is not valid behavior, so those values have to be capped
                metrics.ensure_crash_rate_in_bounds(
                    data, request, organization, SessionMetricKey.CRASH_RATE.value
                )
                metrics.ensure_crash_rate_in_bounds(
                    data, request, organization, SessionMetricKey.CRASH_FREE_RATE.value
                )

                data["query"] = query.query

                # EAP shadow read for session metrics
                try:
                    from sentry.release_health.eap_sessions_rollout import (
                        compare_get_series_results,
                        get_series_eap,
                        is_session_metrics_query,
                    )

                    if features.has(
                        "organizations:session-health-eap", organization
                    ) and is_session_metrics_query(metrics_query):
                        eap_result = get_series_eap(metrics_query, organization.id)
                        if eap_result is not None:
                            compare_get_series_results(data, eap_result)
                except Exception:
                    logger.exception("eap_sessions.get_series_double_read_failed")

            except (
                InvalidParams,
                DerivedMetricException,
            ) as exc:
                raise (ParseError(detail=str(exc)))
            return data

        return self.paginate(
            request,
            paginator=MetricsDataSeriesPaginator(data_fn=data_fn),
            default_per_page=self.default_per_page,
            max_per_page=100,
        )


class MetricsDataSeriesPaginator(GenericOffsetPaginator):
    def get_result(self, limit: int, cursor: Cursor | None = None) -> CursorResult[Any]:
        assert limit > 0
        offset = cursor.offset if cursor is not None else 0
        data = self.data_fn(offset=offset, limit=limit + 1)

        if isinstance(data.get("groups"), list):
            has_more = len(data["groups"]) == limit + 1
            if has_more:
                data["groups"].pop()
        else:
            raise NotImplementedError

        return CursorResult(
            data,
            prev=Cursor(0, max(0, offset - limit), True, offset > 0),
            next=Cursor(0, max(0, offset + limit), False, has_more),
        )
