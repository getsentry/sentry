"""OAuth discovery for a single installed Streamable HTTP resource."""

from __future__ import annotations

import base64
import hashlib
import ipaddress
import secrets
import time
from typing import Any
from urllib.parse import quote_plus, urlencode, urlsplit

import meteorjson as orjson
from requests import RequestException

from sentry.exceptions import RestrictedIPAddress
from sentry.integrations.custom_mcp.client import require_https
from sentry.net.http import SafeSession
from sentry.net.socket import is_ipaddress_allowed
from sentry.shared_integrations.exceptions import IntegrationConfigurationError
from sentry.utils.http import absolute_uri

CLIENT_PATH = "/.well-known/seer-mcp-client.json"
CALLBACK = "/extensions/custom-mcp/setup/"
INVALID = "The server returned invalid OAuth metadata. Check the server URL and OAuth settings."


def client_metadata() -> dict[str, Any]:
    return {
        "client_name": "Sentry Seer",
        "redirect_uris": [absolute_uri(CALLBACK)],
        "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"],
        "token_endpoint_auth_method": "none",
    }


def _public(address: str) -> bool:
    ip = ipaddress.ip_address(address)
    return (
        ip.is_global
        and not ip.is_multicast
        and not ip.is_reserved
        and not (isinstance(ip, ipaddress.IPv6Address) and (ip.sixtofour or ip.teredo))
        and is_ipaddress_allowed(address)
    )


class GrantRejected(IntegrationConfigurationError):
    """The authorization server has permanently rejected this grant."""


def request_json(url: str, *, optional: bool = False, **kwargs: Any) -> dict[str, Any]:
    require_https(url)
    # The adapter validates the IP it connects to. Disable proxy, netrc and redirects
    # so credentials stay scoped to the requested endpoint.
    try:
        with SafeSession(is_ipaddress_permitted=_public) as session:
            session.trust_env = False
            with session.request(
                "POST" if kwargs else "GET",
                url,
                allow_redirects=False,
                timeout=5,
                stream=True,
                **kwargs,
            ) as response:
                if optional and response.status_code in (404, 405):
                    return {}
                body = bytearray()
                for chunk in response.iter_content(16384):
                    body.extend(chunk)
                    if len(body) > 1024 * 1024:
                        raise IntegrationConfigurationError(INVALID)
                result = orjson.loads(bytes(body))
                if isinstance(result, dict):
                    if response.status_code in (200, 201):
                        return result
                    if response.status_code in (400, 401) and result.get("error") in (
                        "invalid_grant",
                        "invalid_client",
                    ):
                        raise GrantRejected(
                            "OAuth credentials were rejected. Reconnect this server."
                        )
                    raise IntegrationConfigurationError(
                        "OAuth request rejected. Check the client, scopes and authorization."
                    )
    except (RestrictedIPAddress, RequestException, ValueError, OSError):
        pass
    raise IntegrationConfigurationError(
        "Could not read OAuth details over public HTTPS. Check the endpoint."
    )


def _text(data: dict[str, Any], key: str) -> str:
    value = data.get(key)
    if not isinstance(value, str) or not value:
        raise IntegrationConfigurationError(INVALID)
    return value


def discover(url: str, metadata_url: str | None, issuer: str) -> tuple[dict[str, Any], str]:
    endpoint = urlsplit(url)
    base = f"https://{endpoint.netloc}"
    resource_base = base + "/.well-known/oauth-protected-resource"
    resource = {}
    for location in dict.fromkeys([metadata_url, resource_base + endpoint.path, resource_base]):
        if location and (resource := request_json(location, optional=True)):
            break
    if resource:
        servers = resource.get("authorization_servers")
        if (
            _text(resource, "resource").rstrip("/") != url.rstrip("/")
            or not isinstance(servers, list)
            or not servers
            or not isinstance(servers[0], str)
            or (issuer and issuer not in servers)
        ):
            raise IntegrationConfigurationError(INVALID)
        issuer = issuer or servers[0]
    issuer = issuer or base
    require_https(issuer)
    parts = urlsplit(issuer)
    if parts.query:
        raise IntegrationConfigurationError(INVALID)
    root = f"https://{parts.netloc}/.well-known/"
    path = parts.path.rstrip("/")
    for location in dict.fromkeys(
        [
            root + "oauth-authorization-server" + path,
            root + "openid-configuration" + path,
            issuer.rstrip("/") + "/.well-known/openid-configuration",
        ]
    ):
        if server := request_json(location, optional=True):
            if server.get("issuer") != issuer:
                raise IntegrationConfigurationError(
                    "OAuth issuer did not match its discovery document."
                )
            scopes = resource.get("scopes_supported", [])
            if not isinstance(scopes, list) or not all(isinstance(s, str) for s in scopes):
                raise IntegrationConfigurationError(INVALID)
            return server, " ".join(scopes)
    raise IntegrationConfigurationError(
        "OAuth discovery failed. Check the authorization server URL or choose manual authentication."
    )


def _issuer_endpoint(issuer_url: str, url: str) -> str:
    """Only trust endpoints on the discovered issuer's HTTPS origin."""
    require_https(issuer_url)
    require_https(url)
    issuer = urlsplit(issuer_url)
    endpoint = urlsplit(url)
    if (endpoint.hostname, endpoint.port or 443) != (issuer.hostname, issuer.port or 443):
        raise IntegrationConfigurationError("OAuth endpoint does not match the issuer origin.")
    return url


def begin(config: dict[str, Any], metadata_url: str | None) -> str | None:
    server, scopes = discover(config["url"], metadata_url, config["issuer"])
    machine = config["auth"] == "client_credentials"
    config["auth"] = "client_credentials" if machine else "oauth"
    config["scope"] = config["scope"] or scopes
    token_url = _issuer_endpoint(server["issuer"], _text(server, "token_endpoint"))
    config["token_url"] = token_url
    if config["clientSecret"]:
        expected = urlsplit(config["issuer"] or config["url"]).netloc
        if urlsplit(token_url).netloc != expected:
            raise IntegrationConfigurationError(
                "Specify the OAuth issuer for these client credentials. Its host must match the token endpoint."
            )
    config["issuer"] = server["issuer"]
    methods = server.get("token_endpoint_auth_methods_supported", ["client_secret_basic"])
    if not isinstance(methods, list):
        raise IntegrationConfigurationError(INVALID)
    config["use_basic"] = "client_secret_basic" in methods
    if machine:
        if not config["clientId"] or not config["clientSecret"]:
            raise IntegrationConfigurationError("Enter a client ID and secret.")
        exchange(config, "client_credentials")
        return None

    endpoint = _issuer_endpoint(server["issuer"], _text(server, "authorization_endpoint"))
    pkce = server.get("code_challenge_methods_supported")
    if not isinstance(pkce, list) or "S256" not in pkce:
        raise IntegrationConfigurationError("The authorization server must support S256 PKCE.")
    if not config["clientId"]:
        if config["clientSecret"]:
            raise IntegrationConfigurationError("Enter the client ID for this client secret.")
        if server.get("client_id_metadata_document_supported") is True:
            config["clientId"] = absolute_uri(CLIENT_PATH)
            require_https(config["clientId"])
        elif server.get("registration_endpoint"):
            registration = request_json(
                _issuer_endpoint(server["issuer"], _text(server, "registration_endpoint")),
                json=client_metadata(),
            )
            config["clientId"] = _text(registration, "client_id")
            if registration.get("token_endpoint_auth_method", "none") != "none":
                config["clientSecret"] = _text(registration, "client_secret")
                config["use_basic"] = (
                    registration["token_endpoint_auth_method"] == "client_secret_basic"
                )
        else:
            raise IntegrationConfigurationError(
                "Enter a pre-registered OAuth client ID in Advanced settings."
            )
    verifier = secrets.token_urlsafe(64)
    state = secrets.token_urlsafe(32)
    config.update(verifier=verifier, state=state, started=time.time())
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=")
    params = {
        "client_id": config["clientId"],
        "response_type": "code",
        "redirect_uri": absolute_uri(CALLBACK),
        "state": state,
        "code_challenge": challenge.decode(),
        "code_challenge_method": "S256",
        "resource": config["url"],
    }
    if config["scope"]:
        params["scope"] = config["scope"]
    return endpoint + ("&" if "?" in endpoint else "?") + urlencode(params)


def exchange(config: dict[str, Any], grant: str, code: str = "") -> None:
    client_id = config["clientId"]
    secret = config["clientSecret"]
    form = {"grant_type": grant, "resource": config["url"], "client_id": client_id}
    headers = {"Accept": "application/json"}
    if secret:
        if config["use_basic"]:
            pair = f"{quote_plus(client_id)}:{quote_plus(secret)}".encode()
            headers["Authorization"] = "Basic " + base64.b64encode(pair).decode()
            del form["client_id"]
        else:
            form["client_secret"] = secret
    if grant == "authorization_code":
        form.update(
            code=code, redirect_uri=absolute_uri(CALLBACK), code_verifier=config.pop("verifier")
        )
    elif grant == "refresh_token":
        form["refresh_token"] = config["refresh_token"]
    elif config["scope"]:
        form["scope"] = config["scope"]
    # Recheck stored endpoints on refresh, including installations created before this policy.
    token_url = _issuer_endpoint(_text(config, "issuer"), _text(config, "token_url"))
    token = request_json(token_url, data=form, headers=headers)
    if str(token.get("token_type", "bearer")).lower() != "bearer":
        raise IntegrationConfigurationError("The authorization server must return a bearer token.")
    config["token"] = _text(token, "access_token")
    if token.get("refresh_token"):
        config["refresh_token"] = _text(token, "refresh_token")
    expires = token.get("expires_in")
    if expires is not None and (type(expires) is not int or expires <= 0):
        raise IntegrationConfigurationError(INVALID)
    config["expires"] = time.time() + expires if expires else None
