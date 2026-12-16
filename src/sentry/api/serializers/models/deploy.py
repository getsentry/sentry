from collections import defaultdict
from collections.abc import Mapping, MutableMapping, Sequence
from datetime import datetime
from typing import Annotated, Any, TypedDict

from django.contrib.auth.models import AnonymousUser

from sentry.api.serializers import Serializer, register
from sentry.apidocs.descriptions import ApiDescription
from sentry.models.deploy import Deploy
from sentry.models.environment import Environment
from sentry.models.project import Project
from sentry.models.releases.release_project import ReleaseProject
from sentry.users.models.user import User
from sentry.users.services.user.model import RpcUser


class DeploySerializerResponse(TypedDict):
    id: Annotated[str, ApiDescription("ID of the deploy")]
    environment: Annotated[
        str | None,
        ApiDescription(
            "Name of the environment the release was deployed to. "
            "`null` if the environment no longer exists"
        ),
    ]
    dateStarted: Annotated[
        datetime | None, ApiDescription("When the deploy started, if that was reported")
    ]
    dateFinished: Annotated[
        datetime,
        ApiDescription(
            "When the deploy finished. If no time was reported, this is when the deploy was created"
        ),
    ]
    name: Annotated[str | None, ApiDescription("Name of the deploy, if one was given")]
    url: Annotated[str | None, ApiDescription("URL that points to the deploy, if one was given")]


class DeployProjectResponse(TypedDict):
    id: Annotated[str, ApiDescription("ID of the project")]
    slug: Annotated[str, ApiDescription("Slug of the project")]


class OrganizationDeploySerializerResponse(DeploySerializerResponse):
    release: Annotated[str, ApiDescription("Version of the release that was deployed")]
    projects: Annotated[
        list[DeployProjectResponse],
        ApiDescription(
            "The projects of the deployed release that the request covers: the release's "
            "projects that the requesting user can access, narrowed to the `project` filter "
            "if one was sent. A deploy that was created for only some of its release's "
            "projects still lists all of them"
        ),
    ]
    userAgent: Annotated[
        str | None,
        ApiDescription(
            "The `User-Agent` header of the request that created the deploy, which names "
            "the client that reported it. Cut to 256 characters. An empty string if the "
            "request sent no header, and `null` if it was not recorded"
        ),
    ]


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

    Reads ``deploy.release_version``, so annotate the deploys with
    ``release_version=F("release__version")``.
    """

    def __init__(self, projects: Sequence[Project]) -> None:
        self.projects = {project.id: project for project in projects}

    def get_attrs(
        self, item_list: Sequence[Deploy], user: User | RpcUser | AnonymousUser, **kwargs: Any
    ) -> MutableMapping[Any, Any]:
        result = super().get_attrs(item_list, user, **kwargs)

        project_ids_by_release: defaultdict[int, list[int]] = defaultdict(list)
        for release_id, project_id in ReleaseProject.objects.filter(
            release_id__in={deploy.release_id for deploy in item_list},
            project_id__in=self.projects.keys(),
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
            "release": obj.release_version,  # type: ignore[attr-defined]
            "projects": attrs["projects"],
            "userAgent": obj.user_agent,
        }
