import re
from typing import Any

from rest_framework import serializers

from sentry import features
from sentry.agent_handoff.codes import ProjectSetupContext
from sentry.api.serializers.rest_framework import CamelSnakeSerializer
from sentry.organizations.services.organization.model import RpcUserOrganizationContext
from sentry.organizations.services.organization.service import organization_service
from sentry.users.models.user import User
from sentry.utils.slug import ORG_SLUG_PATTERN


def can_connect_github(user: User, organization_context: RpcUserOrganizationContext) -> bool:
    """Whether the user could create and approve a GitHub install session for the organization."""
    member = organization_context.member
    return (
        # The runbook puts the slug in a command, where Markdown escaping would break it.
        re.fullmatch(ORG_SLUG_PATTERN, organization_context.organization.slug) is not None
        and member is not None
        and "org:integrations" in member.scopes
        and features.has(
            "organizations:github-headless-install", organization_context.organization, actor=user
        )
    )


class ProjectSetupContextSerializer(CamelSnakeSerializer[ProjectSetupContext]):
    run_id = serializers.RegexField(r"^[a-f0-9]{32}$")

    def to_internal_value(self, data: Any) -> ProjectSetupContext:
        if isinstance(data, ProjectSetupContext):
            return data

        return ProjectSetupContext(**super().to_internal_value(data))

    def validate(self, context: ProjectSetupContext) -> ProjectSetupContext:
        if not organization_service.has_active_onboarding_run(
            organization_id=self.context["organization_id"],
            user_id=self.context["user_id"],
            run_id=context.run_id,
        ):
            raise serializers.ValidationError({"run_id": ["Onboarding run is unavailable."]})

        return context
