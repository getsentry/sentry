from typing import Annotated, Any, TypedDict

from drf_spectacular.utils import extend_schema_serializer
from rest_framework import serializers

from sentry.api.helpers.group_index.validators.error_codes import (
    COMMIT_NOT_FOUND,
    REPOSITORY_NOT_FOUND,
)
from sentry.apidocs.descriptions import ApiDescription
from sentry.models.commit import Commit
from sentry.models.repository import Repository


class InCommitResult(TypedDict):
    commit: Annotated[str, ApiDescription("SHA of the resolving commit")]
    repository: Annotated[
        str, ApiDescription("Name of the repository the commit belongs to, as it appears in Sentry")
    ]


@extend_schema_serializer()
class InCommitValidator(serializers.Serializer[InCommitResult]):
    commit = serializers.CharField(required=True, help_text="The SHA of the resolving commit.")
    repository = serializers.CharField(
        required=True, help_text="The name of the repository (as it appears in Sentry)."
    )

    def validate(self, attrs: dict[str, Any]) -> Commit:
        attrs = super().validate(attrs)
        repository = attrs.get("repository")
        commit = attrs.get("commit")
        if not repository:
            raise serializers.ValidationError(
                {"repository": ["Unable to find the given repository."]}, code=REPOSITORY_NOT_FOUND
            )
        if not commit:
            raise serializers.ValidationError(
                {"commit": ["Unable to find the given commit."]}, code=COMMIT_NOT_FOUND
            )

        project = self.context["project"]
        repositories = Repository.objects.filter(
            organization_id=project.organization_id, name=repository
        )
        if not repositories.exists():
            raise serializers.ValidationError(
                {"repository": ["Unable to find the given repository."]}, code=REPOSITORY_NOT_FOUND
            )

        try:
            return Commit.objects.get(
                repository_id__in=repositories.values("id"),
                key=commit,
            )
        except Commit.DoesNotExist:
            raise serializers.ValidationError(
                {"commit": ["Unable to find the given commit."]}, code=COMMIT_NOT_FOUND
            )
        except Commit.MultipleObjectsReturned:
            raise serializers.ValidationError(
                {"commit": ["Multiple repositories contain the given commit."]}
            )
