from collections import defaultdict
from collections.abc import Mapping, MutableMapping, Sequence
from datetime import datetime
from typing import Any, TypedDict

from django.contrib.auth.models import AnonymousUser

from sentry.api.serializers import Serializer, register
from sentry.models.deploy import Deploy
from sentry.models.environment import Environment
from sentry.models.project import Project
from sentry.models.release import Release
from sentry.models.releases.release_project import ReleaseProject
from sentry.users.models.user import User
from sentry.users.services.user.model import RpcUser


class DeploySerializerResponse(TypedDict):
    id: str
    environment: str | None
    dateStarted: datetime | None
    dateFinished: datetime
    name: str | None
    url: str | None


class DeployProjectResponse(TypedDict):
    id: str
    slug: str


class OrganizationDeploySerializerResponse(DeploySerializerResponse):
    release: str
    projects: list[DeployProjectResponse]


@register(Deploy)
class DeploySerializer(Serializer):
    def get_attrs(
        self, item_list: Sequence[Deploy], user: User | RpcUser | AnonymousUser, **kwargs: Any
    ) -> MutableMapping[Any, Any]:
        environments = {
            id: name
            for id, name in Environment.objects.filter(
                id__in=[d.environment_id for d in item_list]
            ).values_list("id", "name")
        }

        result = {}
        for item in item_list:
            result[item] = {"environment": environments.get(item.environment_id)}

        return result

    def serialize(
        self,
        obj: Deploy,
        attrs: Mapping[str, Any],
        user: User | RpcUser | AnonymousUser,
        **kwargs: Any,
    ) -> DeploySerializerResponse:
        return {
            "id": str(obj.id),
            "environment": attrs.get("environment"),
            "dateStarted": obj.date_started,
            "dateFinished": obj.date_finished,
            "name": obj.name,
            "url": obj.url,
        }


class OrganizationDeploySerializer(DeploySerializer):
    """
    A deploy with the version of its release and the release's projects, for
    listing deploys across releases. Only projects in ``projects`` are included.
    """

    def __init__(self, projects: Sequence[Project]) -> None:
        self.projects = {project.id: project for project in projects}

    def get_attrs(
        self, item_list: Sequence[Deploy], user: User | RpcUser | AnonymousUser, **kwargs: Any
    ) -> MutableMapping[Any, Any]:
        result = super().get_attrs(item_list, user, **kwargs)

        release_ids = {deploy.release_id for deploy in item_list}
        versions = dict(Release.objects.filter(id__in=release_ids).values_list("id", "version"))
        project_ids_by_release: defaultdict[int, list[int]] = defaultdict(list)
        for release_id, project_id in ReleaseProject.objects.filter(
            release_id__in=release_ids, project_id__in=self.projects.keys()
        ).values_list("release_id", "project_id"):
            project_ids_by_release[release_id].append(project_id)

        for item in item_list:
            projects = sorted(
                (
                    self.projects[project_id]
                    for project_id in project_ids_by_release[item.release_id]
                ),
                key=lambda project: project.slug,
            )
            result[item]["release"] = versions[item.release_id]
            result[item]["projects"] = [
                {"id": str(project.id), "slug": project.slug} for project in projects
            ]

        return result

    def serialize(
        self,
        obj: Deploy,
        attrs: Mapping[str, Any],
        user: User | RpcUser | AnonymousUser,
        **kwargs: Any,
    ) -> OrganizationDeploySerializerResponse:
        return {
            **super().serialize(obj, attrs, user, **kwargs),
            "release": attrs["release"],
            "projects": attrs["projects"],
        }
