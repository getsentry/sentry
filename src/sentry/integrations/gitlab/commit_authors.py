from __future__ import annotations

import re
from collections.abc import Callable
from urllib.parse import urlparse

from django.db import IntegrityError, router, transaction

from sentry.integrations.models.integration import Integration
from sentry.integrations.services.integration import integration_service
from sentry.integrations.services.integration.model import RpcIntegration
from sentry.integrations.types import IntegrationProviderSlug
from sentry.models.commitauthor import COMMIT_AUTHOR_EXTERNAL_ID_LENGTH, CommitAuthor

# GitLab's private commit email is "<user id>-<username>@<commit email hostname>".
# See https://docs.gitlab.com/user/profile/#use-an-automatically-generated-private-commit-email
GITLAB_NOREPLY_LOCAL_PART = re.compile(r"[0-9]+-(?P<username>[^@]+)")


def get_commit_author_external_id(
    integration: Integration | RpcIntegration, email: str
) -> str | None:
    """
    The `CommitAuthor.external_id` for a GitLab private commit email, or None for any other email.

    The username is part of the address, which nobody can verify on a Sentry account, so the
    username is the only way to match these commits to a user.
    """
    local_part, _, domain = email.rpartition("@")
    # The default commit email hostname of an instance. Only an instance admin can change it.
    instance_host = urlparse(integration.metadata.get("base_url") or "").hostname
    if not instance_host or domain.lower() != f"users.noreply.{instance_host}":
        return None

    match = GITLAB_NOREPLY_LOCAL_PART.fullmatch(local_part)
    if match is None:
        return None

    external_id = f"{IntegrationProviderSlug.GITLAB.value}:{match['username']}"
    if len(external_id) > COMMIT_AUTHOR_EXTERNAL_ID_LENGTH:
        return None
    return external_id


def has_multiple_gitlab_hosts(organization_id: int) -> bool:
    integrations = integration_service.get_integrations(
        organization_id=organization_id, providers=[IntegrationProviderSlug.GITLAB.value]
    )
    hosts = {
        urlparse(integration.metadata.get("base_url") or "").netloc.lower()
        for integration in integrations
    }
    return len(hosts) > 1


def get_or_create_commit_author(
    integration: Integration | RpcIntegration,
    organization_id: int,
    email: str,
    name: str | None,
    has_multiple_hosts: Callable[[int], bool] = has_multiple_gitlab_hosts,
) -> CommitAuthor:
    author = CommitAuthor.objects.get_or_create(
        organization_id=organization_id,
        email=email,
        defaults={"name": name},
    )[0]

    external_id = get_commit_author_external_id(integration, email)
    if external_id is None:
        return author

    # Neither the external_id nor the user mapping lookup includes the instance, so with several
    # hosts a username could match another person. This also clears the external_id of an author
    # who was saved before the organization added a second host.
    if has_multiple_hosts(organization_id):
        external_id = None

    if author.external_id == external_id:
        return author

    # Another author in this organization can already have this username, for example after a
    # username was reused. Keep the commit's author without the username.
    if (
        external_id is not None
        and CommitAuthor.objects.filter(
            organization_id=organization_id, external_id=external_id
        ).exists()
    ):
        return author

    try:
        with transaction.atomic(router.db_for_write(CommitAuthor)):
            author.update(external_id=external_id)
    except IntegrityError:
        # A concurrent webhook gave the username to another author.
        pass
    else:
        # CommitAuthor has no cache_fields, so update() doesn't refresh its cached copy.
        CommitAuthor.objects.uncache_object(author.id)
    return author
