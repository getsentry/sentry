from __future__ import annotations

import hashlib
from collections.abc import Mapping
from typing import Any

from sentry.utils.http import absolute_uri

WEBHOOK_SECRET_KEY = "webhook_secret"
# Holds a secret that is being rolled out to the integration's repository hooks. It moves
# to WEBHOOK_SECRET_KEY once every linked organization's hooks carry it.
PENDING_WEBHOOK_SECRET_KEY = "pending_webhook_secret"
# Stored on repository and organization integration configs to record which secret their
# hooks carry. Repository config is stored in plaintext, so never store the secret there.
WEBHOOK_SECRET_FINGERPRINT_KEY = "webhook_secret_fingerprint"


def webhook_secret_fingerprint(secret: str) -> str:
    return hashlib.sha256(secret.encode("utf-8")).hexdigest()[:16]


def target_webhook_secret(metadata: Mapping[str, Any]) -> str | None:
    """The secret repository hooks should carry: one being rolled out, else the current one."""
    secret = metadata.get(PENDING_WEBHOOK_SECRET_KEY) or metadata.get(WEBHOOK_SECRET_KEY)
    return secret if isinstance(secret, str) and secret else None


def accepted_webhook_secrets(metadata: Mapping[str, Any]) -> list[str]:
    """Secrets a delivery may be signed with: the current one and any being rolled out."""
    return [
        secret
        for secret in (metadata.get(WEBHOOK_SECRET_KEY), metadata.get(PENDING_WEBHOOK_SECRET_KEY))
        if isinstance(secret, str) and secret
    ]


def build_repository_webhook_data(organization_id: int, secret: str) -> dict[str, object]:
    return {
        "description": "sentry-bitbucket-repo-hook",
        "url": absolute_uri(f"/extensions/bitbucket/organizations/{organization_id}/webhook/"),
        "active": True,
        "secret": secret,
        "events": ["repo:push", "pullrequest:fulfilled"],
    }
