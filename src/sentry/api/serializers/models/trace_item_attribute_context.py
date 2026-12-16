from collections.abc import Mapping
from datetime import datetime
from typing import Annotated, TypedDict

from django.contrib.auth.models import AnonymousUser

from sentry.api.serializers import Serializer, register
from sentry.apidocs.descriptions import ApiDescription
from sentry.explore.models import (
    TraceItemAttributeContext,
    TraceItemAttributeTypes,
    TraceItemTypes,
)
from sentry.users.models.user import User
from sentry.users.services.user.model import RpcUser


class TraceItemAttributeContextResponse(TypedDict):
    id: Annotated[str, ApiDescription("The ID of the saved context")]
    attributeKey: Annotated[
        str,
        ApiDescription("The name of the attribute the context describes."),
    ]
    dataset: Annotated[
        str | None, ApiDescription("The trace item dataset the context belongs to, such as `spans`")
    ]
    attributeType: Annotated[
        str | None,
        ApiDescription("The stored type of the attribute, such as `string` or `number`"),
    ]
    project: Annotated[
        str | None,
        ApiDescription(
            "The ID of the project the context is scoped to, or null for organization-wide context"
        ),
    ]
    brief: Annotated[
        str | None, ApiDescription("A short description of what the attribute represents")
    ]
    additionalContext: Annotated[
        str | None,
        ApiDescription("Longer free-form notes about the attribute, or null if there are none"),
    ]
    examples: Annotated[list[str], ApiDescription("Example values of the attribute")]
    dateCreated: Annotated[datetime, ApiDescription("When the context was first saved")]
    dateUpdated: Annotated[datetime, ApiDescription("When the context was last saved")]


class TraceItemAttributeContextListResponse(TypedDict):
    contexts: Annotated[
        list[TraceItemAttributeContextResponse],
        ApiDescription("The saved context for each requested dataset, in request order"),
    ]


class TraceItemAttributeContextDeleteResponse(TypedDict):
    deletedDatasets: Annotated[
        list[str], ApiDescription("The requested datasets that had context, which was deleted")
    ]
    missingDatasets: Annotated[
        list[str], ApiDescription("The requested datasets that had no context to delete")
    ]


@register(TraceItemAttributeContext)
class TraceItemAttributeContextSerializer(Serializer):
    def serialize(
        self,
        obj: TraceItemAttributeContext,
        attrs: Mapping[str, object],
        user: User | RpcUser | AnonymousUser,
        **kwargs: object,
    ) -> TraceItemAttributeContextResponse:
        return {
            "id": str(obj.id),
            "attributeKey": obj.attribute_key,
            "dataset": TraceItemTypes.get_type_name(obj.item_type),
            "attributeType": TraceItemAttributeTypes.get_type_name(obj.attribute_type),
            "project": str(obj.project_id) if obj.project_id else None,
            "brief": obj.brief,
            "additionalContext": obj.additional_context,
            "examples": obj.examples,
            "dateCreated": obj.date_added,
            "dateUpdated": obj.date_updated,
        }
