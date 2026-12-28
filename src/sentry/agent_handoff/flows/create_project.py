from sentry.agent_handoff.codes import ProjectSetupContext
from sentry.agent_handoff.flows.base import Flow, InvalidHandoffContext
from sentry.agent_handoff.flows.common import ProjectSetupContextSerializer, can_connect_github
from sentry.agent_handoff.runbook import MARKDOWN_JINJA_ENV
from sentry.organizations.services.organization.model import RpcUserOrganizationContext
from sentry.organizations.services.organization.service import organization_service
from sentry.users.models.user import User


class CreateProjectFlow(Flow[ProjectSetupContext]):
    def get_context_serializer(self) -> type[ProjectSetupContextSerializer]:
        return ProjectSetupContextSerializer

    def render(
        self, context: object, *, user: User, organization_context: RpcUserOrganizationContext
    ) -> str:
        organization = organization_context.organization
        parsed = ProjectSetupContext.parse_obj(context)
        issued = organization_service.issue_onboarding_reporting_code(
            organization_id=organization.id, user_id=user.id, run_id=parsed.run_id
        )
        if issued is None:
            raise InvalidHandoffContext("Project setup run is unavailable")

        return MARKDOWN_JINJA_ENV.get_template("sentry/agent_handoff/create_project.md").render(
            run_code=issued.code,
            organization_slug=organization.slug,
            can_connect_github=can_connect_github(user, organization_context),
        )
