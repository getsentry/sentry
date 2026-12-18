from collections.abc import Mapping
from datetime import datetime
from typing import Any, TypedDict

from sentry.api.serializers import Serializer, register
from sentry.integrations.models.integration_health import IntegrationHealth


class IntegrationHealthResponse(TypedDict):
    integrationId: str
    requirement: str
    # Why the requirement isn't met, such as "ip_allow_list". None when it is.
    reason: str | None
    firstFailedAt: datetime | None
    lastFailedAt: datetime | None
    lastSuccessAt: datetime | None


@register(IntegrationHealth)
class IntegrationHealthSerializer(Serializer[IntegrationHealthResponse]):
    def serialize(
        self, obj: IntegrationHealth, attrs: Mapping[Any, Any], user: Any, **kwargs: Any
    ) -> IntegrationHealthResponse:
        return {
            "integrationId": str(obj.integration_id),
            "requirement": obj.requirement,
            "reason": obj.reason,
            "firstFailedAt": obj.first_failed_at,
            "lastFailedAt": obj.last_failed_at,
            "lastSuccessAt": obj.last_success_at,
        }
