from collections.abc import Generator
from contextlib import contextmanager
from unittest.mock import patch

from sentry.models.organization import Organization
from sentry.roles.manager import OrganizationRole, Role


@contextmanager
def roles_granting(*scopes: str) -> Generator[None]:
    """Patch every organization role to also grant `scopes`.

    For testing endpoints that accept a scope before any role grants it. Token scopes are
    limited to the member's role scopes, so without this such a token can't reach the
    endpoint. Use as a decorator or context manager.
    """
    get_scopes = Organization.get_scopes

    def get_scopes_granting(self: Organization, role: Role) -> frozenset[str]:
        role_scopes = get_scopes(self, role)
        if isinstance(role, OrganizationRole):
            return role_scopes | frozenset(scopes)
        return role_scopes

    with patch.object(Organization, "get_scopes", get_scopes_granting):
        yield
