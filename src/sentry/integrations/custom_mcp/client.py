from __future__ import annotations

import base64
from typing import Any
from urllib.parse import urlsplit

import meteorjson as orjson
from urllib3.exceptions import HTTPError

from sentry.constants import ObjectStatus
from sentry.integrations.services.integration import integration_service
from sentry.integrations.services.integration.model import RpcIntegration
from sentry.seer.signed_seer_api import (
    make_signed_seer_api_request,
    seer_autofix_default_connection_pool,
)
from sentry.seer.utils import encrypt_access_token_for_seer
from sentry.shared_integrations.exceptions import IntegrationConfigurationError

FLAG = "organizations:integrations-custom-mcp"


def installations(org_id: int, integration_id: int | None = None) -> list[RpcIntegration]:
    return integration_service.get_integrations(
        organization_id=org_id,
        integration_ids=[integration_id] if integration_id is not None else None,
        providers=["custom-mcp"],
        status=ObjectStatus.ACTIVE,
        org_integration_status=ObjectStatus.ACTIVE,
    )


def require_https(url: str) -> None:
    try:
        parts = urlsplit(url)
        if (
            parts.scheme == "https"
            and parts.hostname
            and parts.username is None
            and not parts.fragment
            and "\\" not in url
            and url.isascii()
            and all(ord(c) > 32 for c in url)
            and (parts.port is None or parts.port > 0)
        ):
            return
    except ValueError:
        pass
    raise IntegrationConfigurationError("Enter a public HTTPS URL without embedded credentials.")


def encrypted_headers(config: dict[str, Any]) -> dict[str, str]:
    headers = dict(config["headers"])
    if config["auth"] == "basic":
        pair = f"{config['username']}:{config['password']}".encode()
        headers["Authorization"] = "Basic " + base64.b64encode(pair).decode()
    elif config.get("token"):
        headers["Authorization"] = "Bearer " + config["token"]
    encrypted = {}
    for name, value in headers.items():
        ciphertext = encrypt_access_token_for_seer(value)
        if not ciphertext:
            raise IntegrationConfigurationError("Unable to encrypt credentials for Seer.")
        encrypted[name] = ciphertext
    return encrypted


def verify(config: dict[str, Any]) -> dict[str, Any]:
    try:
        response = make_signed_seer_api_request(
            seer_autofix_default_connection_pool,
            "/v1/monitoring-providers/custom-mcp/verify-connection",
            body=orjson.dumps(
                {"url": config["url"], "encrypted_auth_headers": encrypted_headers(config)}
            ),
            timeout=20,
        )
        if response.status == 200:
            result = orjson.loads(response.data)
            if result.get("error") == "auth":
                return result
            if not result.get("error") and isinstance(result.get("tool_count"), int):
                return result
            raise IntegrationConfigurationError(
                "Couldn't list tools. Check the public Streamable HTTP URL, TLS certificate and headers."
            )
    except (HTTPError, ValueError):
        pass
    raise IntegrationConfigurationError("Seer could not test this connection. Try again.")
