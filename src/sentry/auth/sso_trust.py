from __future__ import annotations

from django.http.request import HttpRequest

# Setting up an SSO provider, changing its identity provider settings, and changing
# SCIM settings require org:admin. Members with org:write keep the rest of the SSO
# settings page.
SSO_TRUST_SCOPE = "org:admin"


def can_manage_sso_trust(request: HttpRequest) -> bool:
    """Whether the request may change the SSO settings that require org:admin.

    Fails closed when the request has no organization access attached.
    """
    access = getattr(request, "access", None)
    if access is None:
        return False
    return bool(access.has_scope(SSO_TRUST_SCOPE))
