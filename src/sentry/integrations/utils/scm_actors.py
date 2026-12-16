from __future__ import annotations

from typing import TYPE_CHECKING

from sentry.integrations.models.external_actor import ExternalActor
from sentry.integrations.types import EXTERNAL_PROVIDERS_REVERSE_VALUES
from sentry.models.organizationmember import OrganizationMember
from sentry.users.services.user import RpcUser
from sentry.users.services.user.service import user_service

if TYPE_CHECKING:
    from sentry.models.commitauthor import CommitAuthor


def find_user_for_scm_actor(
    *,
    organization_id: int,
    integration_id: int,
    username: str,
    external_id: str | int | None = None,
) -> RpcUser | None:
    external_actors = ExternalActor.objects.filter(
        organization_id=organization_id,
        integration_id=integration_id,
        user_id__isnull=False,
    )

    user_ids: set[int] = set()
    if external_id is not None:
        user_ids = {
            user_id
            for user_id in external_actors.filter(external_id=str(external_id)).values_list(
                "user_id", flat=True
            )
            if user_id is not None
        }
        if len(user_ids) > 1:
            return None

    if not user_ids:
        user_ids = {
            user_id
            for user_id in external_actors.filter(
                external_name__iexact=f"@{username.lstrip('@')}"
            ).values_list("user_id", flat=True)
            if user_id is not None
        }

    if len(user_ids) != 1:
        return None

    user_id = user_ids.pop()
    if not OrganizationMember.objects.filter(
        organization_id=organization_id, user_id=user_id
    ).exists():
        return None

    return user_service.get_user(user_id=user_id)


def find_user_for_commit_author(
    author: CommitAuthor,
    *,
    organization_id: int,
    integration_id: int | None = None,
) -> RpcUser | None:
    """
    Resolve a commit author to a Sentry user for issue-resolution credit.

    User Mappings (ExternalActor) take precedence, matching
    ``get_users_for_authors``: authors who commit with a provider noreply
    address (e.g. ``123456789+username@users.noreply.github.com``) cannot
    verify that email, so the verified-email lookup in
    ``CommitAuthor.find_users()`` never credits them even when a mapping
    exists. ``find_users()`` itself is left unchanged because the GitHub
    webhook uses it to create mappings from verified emails.

    A mapping only counts for the same provider as the author's
    ``external_id`` ("<provider>:<login>"), since "@login" is only unique
    within a provider. When the repository's integration is known its
    mapping wins; otherwise an ambiguous mapping (several distinct users)
    credits nobody rather than guessing. The mapped user must still be a
    member of the organization, as with the verified-email lookup.
    """
    provider_slug = author.get_provider_from_external_id()
    username = author.get_username_from_external_id()
    if provider_slug is not None and username:
        provider = EXTERNAL_PROVIDERS_REVERSE_VALUES.get(provider_slug)
        if provider is not None:
            mappings = ExternalActor.objects.filter(
                organization_id=organization_id,
                provider=provider.value,
                external_name__iexact=f"@{username.lstrip('@')}",
                user_id__isnull=False,
            )
            user_ids: set[int] = set()
            if integration_id is not None:
                user_ids = {
                    user_id
                    for user_id in mappings.filter(integration_id=integration_id).values_list(
                        "user_id", flat=True
                    )
                    if user_id is not None
                }
            if not user_ids:
                user_ids = {
                    user_id
                    for user_id in mappings.values_list("user_id", flat=True)
                    if user_id is not None
                }
            if len(user_ids) == 1:
                user_id = user_ids.pop()
                if OrganizationMember.objects.filter(
                    organization_id=organization_id, user_id=user_id
                ).exists():
                    return user_service.get_user(user_id=user_id)

    users = author.find_users()
    return users[0] if users else None
