from __future__ import annotations

from django.http.request import HttpRequest

# The identity provider an organization trusts decides who can sign in to it, so
# choosing it is an Owner-level control: setting up a provider and changing an existing
# provider's trust (entity ID, SSO/SLO URLs, signing certificate, attribute mapping)
# need org:admin. Members with org:write keep the rest of the SSO settings page.
SSO_TRUST_SCOPE = "org:admin"


def can_manage_sso_trust(request: HttpRequest) -> bool:
    """Whether the request may choose or change the IdP the active organization trusts.

    Fails closed when the request has no organization access attached.
    """
    access = getattr(request, "access", None)
    if access is None:
        return False
    return bool(access.has_scope(SSO_TRUST_SCOPE))
