from __future__ import annotations

from collections.abc import Sequence

import meteorjson as orjson

from sentry.models.organization import Organization
from sentry.seer.models import SeerApiError
from sentry.seer.signed_seer_api import (
    SeerViewerContext,
    SupergroupsByGroupIdsResponse,
    make_supergroups_get_by_group_ids_request,
)


def get_supergroups_by_group_ids(
    organization: Organization,
    group_ids: Sequence[int],
    *,
    user_id: int | None = None,
    timeout: float = 10,
) -> SupergroupsByGroupIdsResponse:
    response = make_supergroups_get_by_group_ids_request(
        {
            "organization_id": organization.id,
            "group_ids": list(group_ids),
        },
        SeerViewerContext(organization_id=organization.id, user_id=user_id),
        timeout=timeout,
    )
    if response.status >= 400:
        raise SeerApiError("Seer request failed", response.status)
    data = orjson.loads(response.data)
    return data
