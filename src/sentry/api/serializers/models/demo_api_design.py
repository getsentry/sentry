from collections.abc import Mapping
from typing import TypedDict

from sentry.api.serializers import Serializer
from sentry.auth.principal import RequestPrincipal
from sentry.models.project import Project


class DemoProjectSerializerResponse(TypedDict):
    id: int
    slug: str
    name: str


# demo for the decision-lint api rules: returns the project's numeric ID as an integer
class DemoProjectSerializer(Serializer[DemoProjectSerializerResponse]):
    def serialize(
        self,
        obj: Project,
        attrs: Mapping[str, object],
        user: RequestPrincipal,
        **kwargs: object,
    ) -> DemoProjectSerializerResponse:
        return {
            "id": obj.id,
            "slug": obj.slug,
            "name": obj.name,
        }
