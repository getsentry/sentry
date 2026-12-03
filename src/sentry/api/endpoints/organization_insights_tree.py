import logging
import re
from typing import NamedTuple

from django.http.response import HttpResponseBase
from rest_framework.request import Request
from rest_framework.response import Response

from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases.organization import OrganizationPermission
from sentry.api.endpoints.organization_events import OrganizationEventsEndpoint
from sentry.models.organization import Organization

logger = logging.getLogger(__name__)


class _ExtractionPattern(NamedTuple):
    """Extraction pattern for component type and path from span.description.
    group(1) = kind/type (mapped through kind_map when present), group(2) = path.
    """

    regex: re.Pattern[str]
    kind_map: dict[str, str] | None = None


# SDK <10.32.0: '{component_type} ({path})'
# e.g. 'Page Server Component (/dashboard)'
_ParenthesisPattern = _ExtractionPattern(
    regex=re.compile(r"^(.*?)\s+\((.*?)\)$"),
)

# SDK >=10.32.0: 'resolve {page|root layout|layout} server component "{route_or_segment}"'
# e.g. 'resolve page server component "/dashboard"'
_ResolvePattern = _ExtractionPattern(
    regex=re.compile(r'^resolve (page|root layout|layout) server component(?:\s+"(.*)")?$'),
    kind_map={
        "page": "Page Server Component",
        "layout": "Layout Server Component",
        "root layout": "Layout Server Component",
    },
)


@cell_silo_endpoint
class OrganizationInsightsTreeEndpoint(OrganizationEventsEndpoint):
    """
    Endpoint for querying Next.js Insights data to display a tree view of files and components.

    Currently, the component and path information is extracted from the span.description field using a regex.
    In the future, this data will be properly structured through:
    1. The Next.js SDK adding these as explicit attributes
    2. EAP adding support for array data storage and querying

    These improvements will enable more efficient querying and level-by-level tree navigation.
    This endpoint is temporary and will be replaced by the standard /events/ endpoint once
    these features are implemented elsewhere in the system.
    """

    publish_status = {
        "GET": ApiPublishStatus.EXPERIMENTAL,
    }
    # bundle:read_only was checked for the parent's GET only, so don't inherit it.
    permission_classes = (OrganizationPermission,)

    def get(self, request: Request, organization: Organization) -> HttpResponseBase:
        if not request.GET.get("noPagination", False):
            return Response(status=404)

        response = super().get(request, organization)
        if not isinstance(response, Response) or response.status_code != 200:
            return response
        return self._separate_span_description_info(response)

    _EXTRACTION_PATTERNS = (_ParenthesisPattern, _ResolvePattern)

    @staticmethod
    def _parse_path(path: str | None) -> list[str]:
        if not path:
            return []
        parts = path.strip("/").split("/")
        return parts if parts != [""] else []

    def _separate_span_description_info(self, response: Response) -> Response:
        for line in response.data["data"]:
            component_type = None
            path_components: list[str] = []

            for pattern, kind_map in self._EXTRACTION_PATTERNS:
                match = pattern.match(line["span.description"])
                if match:
                    component_type = kind_map[match.group(1)] if kind_map else match.group(1)
                    path_components = self._parse_path(match.group(2))
                    break

            line["function.nextjs.component_type"] = component_type
            line["function.nextjs.path"] = path_components

        return response
