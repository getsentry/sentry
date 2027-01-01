from collections.abc import Mapping
from datetime import datetime
from typing import Annotated, Any, TypedDict

from sentry.api.serializers import Serializer, register
from sentry.apidocs.descriptions import ApiDescription
from sentry.integrations.models.integration_health import IntegrationHealth


class IntegrationHealthResponse(TypedDict):
    integrationId: Annotated[str, ApiDescription("ID of the integration")]
    requirement: Annotated[
        str,
        ApiDescription(
            "What the integration needs to work. `access` means that Sentry can reach the provider and log in to it. More may be added"
        ),
    ]
    reason: Annotated[
        str | None,
        ApiDescription(
            "Why the integration doesn't meet the requirement, such as `ip_allow_list` or `installation_suspended`. Null when it does. More may be added, so treat an unknown reason as a problem too"
        ),
    ]
    firstFailedAt: Annotated[
        datetime | None,
        ApiDescription("When the current problem started. Null when there is none"),
    ]
    lastFailedAt: Annotated[
        datetime | None,
        ApiDescription(
            "When a check last found a problem that the customer can fix, even if it's solved since. Other failures, such as an outage at GitHub, aren't recorded"
        ),
    ]
    lastSuccessAt: Annotated[datetime | None, ApiDescription("When a check last succeeded")]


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
