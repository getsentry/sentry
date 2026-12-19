from collections.abc import Collection, Mapping, Sequence
from datetime import datetime
from typing import Annotated, Any, TypedDict, cast

from django.contrib.auth.models import AnonymousUser

from sentry.api.serializers import Serializer, register
from sentry.apidocs.descriptions import ApiDescription
from sentry.constants import ObjectStatusName
from sentry.integrations.models.repository_project_path_config import RepositoryProjectPathConfig
from sentry.models.projectrepository import (
    SOURCE_PRIORITY,
    ProjectRepository,
    ProjectRepositorySource,
)
from sentry.models.repository import Repository
from sentry.models.repositorysettings import RepositorySettings
from sentry.users.models.user import User
from sentry.users.services.user.model import RpcUser


class RepositorySettingsSerializerResponse(TypedDict):
    enabledCodeReview: Annotated[
        bool, ApiDescription("Whether AI code review is on for the repository")
    ]
    codeReviewTriggers: Annotated[
        list[str],
        ApiDescription(
            "Pull request events that start a code review: on_new_commit or on_ready_for_review"
        ),
    ]


class RepositoryProjectSerializerResponse(TypedDict):
    id: Annotated[str, ApiDescription("ID of the project")]
    slug: Annotated[str, ApiDescription("Slug of the project")]
    source: Annotated[
        str,
        ApiDescription(
            "How the link was made: manual, scm_onboarding, auto_event, auto_name_match, seer_preference or cli"
        ),
    ]
    sourceRoots: Annotated[
        list[str],
        ApiDescription(
            "Source roots of the project's code mappings for the repository, such as packages/web/. An empty string is the repository root. Empty when the project has no code mapping"
        ),
    ]


class RepositorySerializerResponseOptional(TypedDict, total=False):
    url: Annotated[str | None, ApiDescription("URL of the repository")]
    provider: Annotated[
        dict[str, str], ApiDescription("Provider of the repository, with its id and name")
    ]
    status: Annotated[ObjectStatusName, ApiDescription("Status of the repository")]
    integrationId: Annotated[
        str | None,
        ApiDescription(
            "ID of the repository's integration. Null for repositories added without an integration"
        ),
    ]
    externalSlug: Annotated[
        str | int | None,
        ApiDescription(
            "Identifier of the repository in the provider, such as owner/name. GitLab gives its numeric project ID"
        ),
    ]
    externalId: Annotated[str | None, ApiDescription("ID of the repository in the provider")]
    settings: Annotated[
        RepositorySettingsSerializerResponse | None,
        ApiDescription(
            "Settings of the repository. Only set when expand includes settings. Null when it has none"
        ),
    ]
    projects: Annotated[
        list[RepositoryProjectSerializerResponse],
        ApiDescription(
            "Projects linked to the repository that the caller can access, strongest link first. Only set when expand includes projects"
        ),
    ]


class RepositorySerializerResponse(RepositorySerializerResponseOptional):
    id: Annotated[str, ApiDescription("ID of the repository")]
    name: Annotated[str, ApiDescription("Name of the repository, such as owner/name")]
    dateCreated: Annotated[
        datetime, ApiDescription("When the repository was added to Sentry (ISO 8601)")
    ]


@register(RepositorySettings)
class RepositorySettingsSerializer(Serializer[RepositorySettingsSerializerResponse]):
    def serialize(
        self,
        obj: RepositorySettings,
        attrs: Mapping[str, object],
        user: User | RpcUser | AnonymousUser,
        **kwargs: object,
    ) -> RepositorySettingsSerializerResponse:
        return {
            "enabledCodeReview": obj.enabled_code_review,
            "codeReviewTriggers": list(obj.code_review_triggers),
        }


@register(Repository)
class RepositorySerializer(Serializer[RepositorySerializerResponse]):
    def __init__(
        self,
        expand: Sequence[str] | None = None,
        visible_project_ids: Collection[int] = (),
    ) -> None:
        """
        :param visible_project_ids: Projects that `expand=projects` may list, such as the
            active projects the caller can access. Others are left out.
        """
        super().__init__()
        self.expand = expand or []
        self.visible_project_ids = visible_project_ids

    def _expand(self, key: str) -> bool:
        return key in self.expand

    def get_attrs(
        self,
        item_list: Sequence[Repository],
        user: User | RpcUser | AnonymousUser,
        **kwargs: object,
    ) -> dict[Repository, dict[str, Any]]:
        result: dict[Repository, dict[str, Any]] = {repo: {} for repo in item_list}

        if self._expand("settings"):
            repo_ids = [repo.id for repo in item_list]
            settings_by_repo = {
                setting.repository_id: setting
                for setting in RepositorySettings.objects.filter(repository_id__in=repo_ids)
            }
            for repo in item_list:
                result[repo]["settings"] = settings_by_repo.get(repo.id)

        if self._expand("projects"):
            links = list(
                ProjectRepository.objects.filter(
                    repository_id__in=[repo.id for repo in item_list],
                    project_id__in=self.visible_project_ids,
                ).select_related("project")
            )
            projects_by_repo: dict[int, list[ProjectRepository]] = {}
            for link in links:
                projects_by_repo.setdefault(link.repository_id, []).append(link)
            source_roots: dict[int, set[str]] = {}
            for link_id, source_root in RepositoryProjectPathConfig.objects.filter(
                project_repository__in=links
            ).values_list("project_repository_id", "source_root"):
                source_roots.setdefault(link_id, set()).add(source_root)
            for repo in item_list:
                result[repo]["source_roots"] = source_roots
                result[repo]["projects"] = sorted(
                    projects_by_repo.get(repo.id, []),
                    key=lambda link: (
                        -SOURCE_PRIORITY.get(ProjectRepositorySource(link.source), 0),
                        link.project.slug,
                    ),
                )

        return result

    def serialize(
        self,
        obj: Repository,
        attrs: Mapping[str, object],
        user: User | RpcUser | AnonymousUser,
        **kwargs: object,
    ) -> RepositorySerializerResponse:
        external_slug = None
        integration_id = None
        if obj.integration_id:
            integration_id = str(obj.integration_id)
        repo_provider = obj.get_provider() if obj.provider else None
        if repo_provider is not None and obj.provider is not None:
            provider = {"id": obj.provider, "name": repo_provider.name}
            external_slug = repo_provider.repository_external_slug(obj)
        else:
            provider = {"id": obj.provider or "unknown", "name": obj.provider or "Unknown Provider"}

        data: RepositorySerializerResponse = {
            "id": str(obj.id),
            "name": obj.config.get("pending_deletion_name", obj.name),
            "url": obj.url,
            "provider": provider,
            "status": cast(ObjectStatusName, obj.get_status_display()),
            "dateCreated": obj.date_added,
            "integrationId": integration_id,
            "externalSlug": external_slug,
            "externalId": obj.external_id,
        }

        if self._expand("settings"):
            settings = cast(RepositorySettings | None, attrs.get("settings"))
            if settings:
                data["settings"] = RepositorySettingsSerializer().serialize(settings, {}, user)
            else:
                data["settings"] = None

        if self._expand("projects"):
            links = cast(list[ProjectRepository], attrs["projects"])
            source_roots = cast(dict[int, set[str]], attrs["source_roots"])
            data["projects"] = [
                {
                    "id": str(link.project_id),
                    "slug": link.project.slug,
                    "source": link.get_source_display(),
                    "sourceRoots": sorted(source_roots.get(link.id, ())),
                }
                for link in links
            ]

        return data
