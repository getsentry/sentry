from __future__ import annotations

from django.db import router, transaction

from sentry.api.helpers.default_symbol_sources import set_default_symbol_sources
from sentry.api.serializers import ProjectSerializer
from sentry.auth.services.auth import AuthenticationContext
from sentry.constants import ObjectStatus
from sentry.deletions.models.scheduleddeletion import CellScheduledDeletion
from sentry.hybridcloud.rpc import OptionValue
from sentry.hybridcloud.rpc.filter_query import OpaqueSerializedResponse
from sentry.hybridcloud.rpc.service import RpcValidationException
from sentry.models.options.project_option import ProjectOption
from sentry.models.organization import Organization
from sentry.models.project import Project
from sentry.models.team import Team, TeamStatus
from sentry.projects.limits import check_project_limit_error
from sentry.projects.services.project import (
    ProjectFilterArgs,
    ProjectService,
    RpcProject,
    RpcProjectOptionValue,
)
from sentry.projects.services.project.model import ProjectUpdateArgs
from sentry.projects.services.project.serial import ProjectUpdateArgsSerializer, serialize_project
from sentry.seer.similarity.utils import set_default_project_similarity_grouping
from sentry.signals import project_created
from sentry.users.services.user import RpcUser


class DatabaseBackedProjectService(ProjectService):
    def get_by_id(self, *, organization_id: int, id: int) -> RpcProject | None:
        try:
            project: Project | None = Project.objects.get_from_cache(
                id=id, organization=organization_id
            )
        except ValueError:
            project = Project.objects.get_or_none(id=id, organization=organization_id)
        except Project.DoesNotExist:
            return None
        if project:
            return serialize_project(project)
        return None

    def get_by_slug(self, *, organization_id: int, slug: str) -> RpcProject | None:
        project: Project | None = Project.objects.get_or_none(
            slug=slug, organization=organization_id
        )
        if project:
            return serialize_project(project)
        return None

    def get_many_by_organizations(
        self,
        *,
        cell_name: str,
        organization_ids: list[int],
    ) -> list[RpcProject]:
        projects = Project.objects.filter(
            organization__in=organization_ids,
            status=ObjectStatus.ACTIVE,
        ).order_by("-date_added")
        return [serialize_project(p) for p in projects]

    def get_option(self, *, project: RpcProject, key: str) -> RpcProjectOptionValue:
        from sentry import projectoptions

        orm_project = Project.objects.get_from_cache(id=project.id)
        result = ProjectOption.objects.get_all_values(orm_project)
        keyed_result = result.get(key)

        well_known_key = projectoptions.lookup_well_known_key(key)
        well_known_result = None if well_known_key is None else well_known_key.get_default(project)

        return RpcProjectOptionValue(keyed_result=keyed_result, well_known_result=well_known_result)

    def update_option(self, *, project: RpcProject, key: str, value: OptionValue) -> bool:
        orm_project = Project.objects.get(id=project.id)
        return ProjectOption.objects.set_value(orm_project, key, value)

    def delete_option(self, *, project: RpcProject, key: str) -> None:
        orm_project = Project.objects.get(id=project.id)
        ProjectOption.objects.unset_value(orm_project, key)

    def serialize_many(
        self,
        *,
        organization_id: int,
        filter: ProjectFilterArgs,
        as_user: RpcUser | None = None,
        auth_context: AuthenticationContext | None = None,
    ) -> list[OpaqueSerializedResponse]:
        from sentry.api.serializers import serialize

        if as_user is None and auth_context:
            as_user = auth_context.user

        return serialize(
            list(
                Project.objects.filter(
                    id__in=filter.get("project_ids", []), organization_id=organization_id
                )
            ),
            user=as_user,
            serializer=ProjectSerializer(),
        )

    def create_project_for_organization(
        self,
        *,
        organization_id: int,
        project_name: str,
        platform: str,
        user_id: int,
        add_org_default_team: bool | None = False,
        external_id: str | None = None,
    ) -> RpcProject:
        project_limit_error = check_project_limit_error(
            Organization.objects.get_from_cache(id=organization_id)
        )
        if project_limit_error:
            raise RpcValidationException(
                detail=project_limit_error,
                code="project_limit_exceeded",
                service_name="project",
                method_name="create_project_for_organization",
            )

        with transaction.atomic(router.db_for_write(Project)):
            project = Project.objects.create(
                name=project_name,
                organization_id=organization_id,
                platform=platform,
                external_id=external_id,
            )

            if add_org_default_team:
                team = (
                    Team.objects.filter(organization_id=organization_id, status=TeamStatus.ACTIVE)
                    .order_by("date_added")
                    .first()
                )

                # Makes a best effort to add the default org team,
                #  but doesn't block if one doesn't exist.
                if team:
                    project.add_team(team)

            set_default_symbol_sources(project)
            set_default_project_similarity_grouping(project)

            project_created.send_robust(
                project=project,
                default_rules=True,
                sender=self.create_project_for_organization,
                user_id=user_id,
            )

            return serialize_project(project)

    def get_or_create_project_for_organization(
        self,
        *,
        organization_id: int,
        project_name: str,
        platform: str,
        user_id: int,
        add_org_default_team: bool | None = False,
        external_id: str | None = None,
    ) -> RpcProject:
        project_query = Project.objects.filter(
            organization_id=organization_id,
            name=project_name,
            platform=platform,
            external_id=external_id,
            status=ObjectStatus.ACTIVE,
        ).order_by("date_added")

        if project_query.exists():
            return serialize_project(project_query[0])

        return self.create_project_for_organization(
            organization_id=organization_id,
            project_name=project_name,
            platform=platform,
            user_id=user_id,
            add_org_default_team=add_org_default_team,
            external_id=external_id,
        )

    def update_project(
        self,
        *,
        organization_id: int,
        project_id: int,
        attrs: ProjectUpdateArgs,
    ) -> RpcProject:
        project: Project = Project.objects.get(
            id=project_id,
            organization_id=organization_id,
        )

        serializer = ProjectUpdateArgsSerializer(data=attrs)
        serializer.is_valid(raise_exception=True)

        if serializer.validated_data:
            for key, value in serializer.validated_data.items():
                setattr(project, key, value)
            project.save()

        return serialize_project(project)

    def delete_project(self, *, organization_id: int, project_id: int) -> bool:
        """Soft-delete a project; matches the behavior of the project DELETE
        endpoint except it does NOT write an audit log entry (callers are
        responsible for auditing) and does NOT schedule a Seer grouping-
        records cleanup (Stripe Projects sandboxes aren't similarity-
        backfilled so there's nothing to clean).

        Idempotent: a second call on an already-PENDING_DELETION row
        returns True without re-scheduling. Returns False if the project
        doesn't exist, doesn't belong to the given org, or is the internal
        project (``settings.SENTRY_PROJECT``).
        """
        try:
            project = Project.objects.get(id=project_id, organization_id=organization_id)
        except Project.DoesNotExist:
            return False

        if project.is_internal_project():
            # Match the project-details endpoint's protection; callers
            # should never hit this for Stripe Projects resources, but be
            # defensive.
            return False

        # Wrap the three-step deletion in a transaction so a failure on
        # ``CellScheduledDeletion.schedule`` or ``rename_on_pending_deletion``
        # doesn't leave the row in PENDING_DELETION with no actual
        # deletion scheduled -- a subsequent retry would find the row
        # already PENDING_DELETION and skip the whole block, orphaning
        # it forever.
        with transaction.atomic(router.db_for_write(Project)):
            # Atomic ACTIVE → PENDING_DELETION guards against
            # double-delete races; if the row is already
            # PENDING_DELETION, ``updated`` is 0 and we short-circuit
            # (the earlier call already scheduled deletion).
            updated = Project.objects.filter(id=project.id, status=ObjectStatus.ACTIVE).update(
                status=ObjectStatus.PENDING_DELETION
            )
            if updated:
                # Schedule first (matches the endpoint's order in
                # project_details.py); if rename fails after this, the
                # deletion task still runs and the row gets cleaned up
                # on its normal schedule.
                CellScheduledDeletion.schedule(project, days=0)
                # Rename the slug so a recreated project with the same
                # slug doesn't collide with the pending-deletion row
                # during its retention window. Without this,
                # deleting+recreating a Stripe Projects resource in
                # quick succession would fail with a uniqueness error.
                project.rename_on_pending_deletion()
        return True
