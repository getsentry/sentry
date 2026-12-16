from django.conf import settings

from sentry import features
from sentry.models.organization import Organization
from sentry.organizations.services.organization.model import RpcOrganization
from sentry.seer.constants import (
    SEER_BITBUCKET_SCM_PROVIDERS,
    SEER_CURSOR_ORIGIN_SCM_PROVIDERS,
    SEER_GITLAB_SCM_PROVIDERS,
    SEER_SUPPORTED_SCM_PROVIDERS,
)
from sentry.utils.settings import is_self_hosted


def get_supported_scm_providers(organization: Organization | None = None) -> list[str]:
    providers = [*SEER_SUPPORTED_SCM_PROVIDERS, *SEER_GITLAB_SCM_PROVIDERS]
    if organization is not None and features.has(
        "organizations:seer-cursor-origin-support", organization
    ):
        providers.extend(SEER_CURSOR_ORIGIN_SCM_PROVIDERS)
    if organization is not None and features.has(
        "organizations:seer-bitbucket-support", organization
    ):
        providers.extend(SEER_BITBUCKET_SCM_PROVIDERS)
    return providers


def has_seer_access(organization: Organization | RpcOrganization) -> bool:
    return (not is_self_hosted() or settings.IS_DEV) and not bool(
        organization.get_option("sentry:hide_ai_features")
    )


def has_seer_access_with_detail(
    organization: Organization | RpcOrganization,
) -> tuple[bool, str | None]:
    if is_self_hosted() and not settings.IS_DEV:
        return False, "Seer is not available on this installation."

    if organization.get_option("sentry:hide_ai_features"):
        return False, "AI features are disabled for this organization."

    return True, None
