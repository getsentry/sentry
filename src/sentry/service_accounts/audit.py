from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from sentry.models.apiapplication import ApiApplication
from sentry.service_accounts.models import ServiceAccount, ServiceAccountToken


def token_audit_log_data(
    service_account: ServiceAccount,
    token: ServiceAccountToken,
    *,
    account_deleted: bool = False,
) -> dict[str, Any]:
    # Never the token or its hash.
    data: dict[str, Any] = {
        "name": token.name,
        "scopes": sorted(token.scope_list),
        "service_account_id": service_account.id,
        "service_account_name": service_account.name,
    }
    if account_deleted:
        data["reason"] = "service_account_deleted"
    return data


def oauth_token_audit_log_data(
    service_account: ServiceAccount, application: ApiApplication | None, scopes: Iterable[str]
) -> dict[str, Any]:
    """For an OAuth token issued to the account. `name` is the application's, to tell it apart."""
    return {
        "name": f"{application.name} (OAuth)" if application is not None else "OAuth",
        "scopes": sorted(scopes),
        "service_account_id": service_account.id,
        "service_account_name": service_account.name,
        "application_id": application.id if application is not None else None,
    }
