from collections.abc import Mapping
from typing import TypedDict

from sentry.api.serializers import Serializer
from sentry.auth.principal import RequestPrincipal
from sentry.models.project import Project


class DemoProjectSerializerResponse(TypedDict):
    id: str
    slug: str
    name: str


# demo for the decision-lint api rules
class DemoProjectSerializer(Serializer[DemoProjectSerializerResponse]):
    def serialize(
        self,
        obj: Project,
        attrs: Mapping[str, object],
        user: RequestPrincipal,
        **kwargs: object,
    ) -> DemoProjectSerializerResponse:
        return {
            "id": str(obj.id),
            "slug": obj.slug,
            "name": obj.name,
        }
