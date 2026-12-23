from sentry.agent_handoff.flows.base import Flow
from sentry.organizations.services.organization.model import RpcUserOrganizationContext
from sentry.users.models.user import User


class GuidedNextStepsFlow(Flow[None]):
    def render(
        self, context: object, *, user: User, organization_context: RpcUserOrganizationContext
    ) -> str:
        return "Now ask the user what they would like to do next."
