from __future__ import annotations

import time
from typing import Any

import meteorjson as orjson
import pytest
import responses
from cryptography.hazmat.primitives.asymmetric import rsa
from django.core.cache import cache
from jwt.algorithms import RSAAlgorithm
from jwt.utils import base64url_encode

from sentry.integrations.atlassian_forge.invocation_token import (
    ForgeInvocation,
    ForgeInvocationTokenError,
    verify_forge_invocation_token,
)
from sentry.testutils.cases import TestCase
from sentry.utils import jwt

APP_ID = "ari:cloud:ecosystem::app/00000000-0000-0000-0000-000000000001"
OTHER_APP_ID = "ari:cloud:ecosystem::app/00000000-0000-0000-0000-000000000002"
KID = "forge/invocation-token/test-key"

SIGNING_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


JWKS_URL = "https://forge.cdn.prod.atlassian-dev.net/.well-known/jwks.json"


def _jwks() -> dict[str, Any]:
    jwk = orjson.loads(RSAAlgorithm.to_jwk(SIGNING_KEY.public_key()))
    return {"keys": [{**jwk, "kid": KID, "alg": "RS256", "use": "sig"}]}


def _claims(**overrides: Any) -> dict[str, Any]:
    now = int(time.time())
    claims: dict[str, Any] = {
        "iss": "forge/invocation-token",
        "aud": APP_ID,
        "iat": now,
        "nbf": now,
        "exp": now + 25,
        "app": {
            "id": APP_ID,
            "installationId": "ari:cloud:ecosystem::installation/abc",
            "apiBaseUrl": "https://api.atlassian.com/ex/jira/cloud-123",
            "environment": {"type": "DEVELOPMENT"},
            "module": {"key": "issue-updated-endpoint", "type": "core:endpoint"},
        },
        "context": {"cloudId": "cloud-123"},
    }
    claims.update(overrides)
    return claims


def _token(claims: dict[str, Any], key: rsa.RSAPrivateKey = SIGNING_KEY, kid: str = KID) -> str:
    return jwt.encode(claims, key, algorithm="RS256", headers={"kid": kid})


class VerifyForgeInvocationTokenTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        cache.clear()
        self.enterContext(responses.mock)
        responses.add(responses.GET, JWKS_URL, json=_jwks())

    def test_valid_token(self) -> None:
        assert verify_forge_invocation_token(
            _token(_claims()), app_ids=[APP_ID]
        ) == ForgeInvocation(
            app_id=APP_ID,
            installation_id="ari:cloud:ecosystem::installation/abc",
            api_base_url="https://api.atlassian.com/ex/jira/cloud-123",
            cloud_id="cloud-123",
            environment_type="DEVELOPMENT",
            module_key="issue-updated-endpoint",
            principal=None,
        )

        # The key set is cached between requests.
        verify_forge_invocation_token(_token(_claims()), app_ids=[APP_ID])
        assert len(responses.calls) == 1

    def test_reads_issue_key_from_signed_context(self) -> None:
        context = {"cloudId": "cloud-123", "extension": {"issue": {"key": "APP-1", "id": "10001"}}}
        invocation = verify_forge_invocation_token(
            _token(_claims(context=context)), app_ids=[APP_ID]
        )
        assert invocation.issue_key == "APP-1"

    def test_reads_workspace_id_from_signed_context(self) -> None:
        # Bitbucket names the workspace by its ARI in the signed context.
        workspace_uuid = "b7ea02c9-0871-4858-a2a6-a190d7de977c"
        context = {
            "cloudId": workspace_uuid,
            "moduleKey": "installation",
            "id": f"ari:cloud:bitbucket::workspace/{workspace_uuid}",
        }
        invocation = verify_forge_invocation_token(
            _token(_claims(context=context)), app_ids=[APP_ID]
        )
        assert invocation.workspace_id == workspace_uuid

        jira_context = {"cloudId": "cloud-123", "id": "ari:cloud:jira::site/cloud-123"}
        invocation = verify_forge_invocation_token(
            _token(_claims(context=jira_context)), app_ids=[APP_ID]
        )
        assert invocation.workspace_id is None

    def test_reads_workspace_id_from_installation_contexts(self) -> None:
        # Backend calls, such as triggers, have an empty top-level context.
        workspace_uuid = "b7ea02c9-0871-4858-a2a6-a190d7de977c"
        other_uuid = "11111111-2222-3333-4444-555555555555"
        jira = {"name": "jira", "cloudId": "cloud-123"}
        bitbucket = {"name": "bitbucket", "workspaceId": workspace_uuid}
        by_ari = {"name": "bitbucket", "id": f"ari:cloud:bitbucket::workspace/{workspace_uuid}"}
        other = {"name": "bitbucket", "workspaceId": other_uuid}

        def workspace_id(contexts: object, context: dict[str, Any]) -> str | None:
            app = {**_claims()["app"], "installation": {"contexts": contexts}}
            token = _token(_claims(app=app, context=context))
            return verify_forge_invocation_token(token, app_ids=[APP_ID]).workspace_id

        assert workspace_id([jira, bitbucket], {}) == workspace_uuid
        assert workspace_id([by_ari], {}) == workspace_uuid
        # The workspace the call was made for wins over where the app is installed.
        assert workspace_id([other], {"workspaceId": workspace_uuid}) == workspace_uuid
        assert workspace_id([bitbucket, other], {}) is None
        assert workspace_id([jira], {}) is None
        assert workspace_id(None, {}) is None

    def test_rejects_invalid_tokens(self) -> None:
        now = int(time.time())
        app = _claims()["app"]
        # PyJWT refuses to encode a non-string kid, so swap in a hand-built header.
        non_string_kid = ".".join(
            [base64url_encode(orjson.dumps({"alg": "RS256", "kid": 123})).decode()]
            + _token(_claims()).split(".")[1:]
        )
        invalid = {
            "untrusted app": _token(_claims(aud=OTHER_APP_ID, app={**app, "id": OTHER_APP_ID})),
            "app id differs from audience": _token(_claims(app={**app, "id": OTHER_APP_ID})),
            "expired": _token(_claims(iat=now - 60, nbf=now - 60, exp=now - 30)),
            "wrong issuer": _token(_claims(iss="someone-else")),
            "signed by another key": _token(_claims(), key=OTHER_KEY),
            "unknown key id": _token(_claims(), kid="forge/invocation-token/unknown"),
            "isolated cloud": _token(_claims(icLabel="orange")),
            "missing installation": _token(_claims(app={**app, "installationId": None})),
            "non-string key id": non_string_kid,
            "not a jwt": "not-a-jwt",
        }
        for reason, token in invalid.items():
            with pytest.raises(ForgeInvocationTokenError):
                verify_forge_invocation_token(token, app_ids=[APP_ID])
                pytest.fail(f"accepted a token with {reason}")
