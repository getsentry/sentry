from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime

from sentry.integrations.services.repository.model import RpcRepositoryActivity
from sentry.integrations.services.repository.service import repository_service
from sentry.utils.iterators import chunked

BATCH_SIZE = 500


def record_last_pushes(
    *,
    organization_id: int,
    integration_id: int,
    provider: str,
    pushed_at_by_external_id: Mapping[str, str | None],
) -> None:
    activity = [
        RpcRepositoryActivity(
            external_id=external_id, last_pushed_at=datetime.fromisoformat(pushed_at)
        )
        for external_id, pushed_at in pushed_at_by_external_id.items()
        if pushed_at
    ]
    for batch in chunked(activity, BATCH_SIZE):
        repository_service.record_repository_activity(
            organization_id=organization_id,
            integration_id=integration_id,
            provider=provider,
            activity=batch,
        )
