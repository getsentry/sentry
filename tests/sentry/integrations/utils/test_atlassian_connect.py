import importlib
import runpy
from unittest import mock

import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from django.test import RequestFactory, override_settings
from jwt import InvalidAlgorithmError

from sentry.integrations.utils.atlassian_connect import (
    AtlassianConnectTokenExpiredError,
    AtlassianConnectValidationError,
    authenticate_asymmetric_jwt,
    get_integration_from_jwt,
    get_query_hash,
    get_token,
    parse_integration_from_request,
)
from sentry.silo.base import SiloMode
from sentry.testutils.cases import TestCase
from sentry.testutils.silo import cell_silo_test
from sentry.utils import jwt
from sentry.utils.http import absolute_uri
from tests.sentry.utils.test_jwt import FUTURE_EXPIRATION


@pytest.mark.parametrize(
    "module_name",
    [
        "sentry.integrations.jira.client",
        "sentry.integrations.jira_server.client",
        "sentry.integrations.bitbucket.client",
        "sentry.integrations.utils.jira",
        "sentry.integrations.bitbucket.utils",
    ],
)
def test_import_does_not_read_options(module_name: str) -> None:
    module = importlib.import_module(module_name)
    assert module.__file__ is not None
    # Pytest has already imported these modules with system.url-prefix configured.
    # Execute their module bodies again without changing the cached modules, and
    # reject option reads even when test settings would otherwise make them safe.
    with mock.patch("sentry.options.get", side_effect=AssertionError("Option read during import")):
        runpy.run_path(module.__file__)


class AtlassianConnectTest(TestCase):
    def setUp(self) -> None:
        self.factory = RequestFactory()
        self.provider = "jira"
        self.integration = self.create_integration(
            organization=self.organization,
            external_id="testserver.jira:123",
            metadata={"shared_secret": "shared-super-secret"},
            provider=self.provider,
        )
        self.path = f"/extensions/{self.provider}/configure/"
        self.method = "GET"
        self.query_params = {"a": "1", "b": "2", "c": "3", "test": "pass"}
        self.query_string = "a=1&b=2&c=3&test=pass"
        self.query_hash = "36f43b88d6a8cdf89bb8f744e2378bb0ceb6378e80ab0b513082a8b72396bccc"
        self.valid_jwt = "eyJ0eXAiOiJKV1QiLCJhbGciOiJIUzI1NiJ9.eyJpc3MiOiJ0ZXN0c2VydmVyLmppcmE6MTIzIiwiaWF0IjoxMjM0NTY3ODkwLCJleHAiOjk5OTk5OTk5OTksInFzaCI6IjM2ZjQzYjg4ZDZhOGNkZjg5YmI4Zjc0NGUyMzc4YmIwY2ViNjM3OGU4MGFiMGI1MTMwODJhOGI3MjM5NmJjY2MiLCJzdWIiOiJjb25uZWN0OjEyMyJ9.DjaYGvzLDO0RWTbNRHk3jyXsUvo9Jb7fAP8hguqpMvE"
        self.unknown_issuer_jwt = "eyJ0eXAiOiJKV1QiLCJhbGciOiJIUzI1NiJ9.eyJpc3MiOiJ0ZXN0c2VydmVyLmppcmE6dW5rbm93biIsImlhdCI6MTIzNDU2Nzg5MCwiZXhwIjo5OTk5OTk5OTk5LCJxc2giOiIzNmY0M2I4OGQ2YThjZGY4OWJiOGY3NDRlMjM3OGJiMGNlYjYzNzhlODBhYjBiNTEzMDgyYThiNzIzOTZiY2NjIiwic3ViIjoiY29ubmVjdDoxMjMifQ.dhIYA45uNkp4jONnpniNeW-k7E3dywJhPzMI55KVlus"
        self.invalid_secret_jwt = "eyJ0eXAiOiJKV1QiLCJhbGciOiJIUzI1NiJ9.eyJpc3MiOiJ0ZXN0c2VydmVyLmppcmE6MTIzIiwiaWF0IjoxMjM0NTY3ODkwLCJleHAiOjk5OTk5OTk5OTksInFzaCI6IjM2ZjQzYjg4ZDZhOGNkZjg5YmI4Zjc0NGUyMzc4YmIwY2ViNjM3OGU4MGFiMGI1MTMwODJhOGI3MjM5NmJjY2MiLCJzdWIiOiJjb25uZWN0OjEyMyJ9.7nGQQWUeXewnfL8_yvwzLGyf_rgkGdaQxKbDoi7tu_g"
        self.none_alg_jwt = "eyJ0eXAiOiAiSldUIiwgImFsZyI6ICJub25lIn0.eyJpc3MiOiAidGVzdHNlcnZlci5qaXJhOjEyMyIsICJpYXQiOiAxMjM0NTY3ODkwLCAiZXhwIjogOTk5OTk5OTk5OSwgInFzaCI6ICIzNmY0M2I4OGQ2YThjZGY4OWJiOGY3NDRlMjM3OGJiMGNlYjYzNzhlODBhYjBiNTEzMDgyYThiNzIzOTZiY2NjIiwgInN1YiI6ICJjb25uZWN0OjEyMyJ9."
        self.expired_jwt = "eyJ0eXAiOiJKV1QiLCJhbGciOiJIUzI1NiJ9.eyJpc3MiOiJ0ZXN0c2VydmVyLmppcmE6MTIzIiwiaWF0IjoxMjM0NTY3ODkwLCJleHAiOjEyMzQ1Njc4OTAsInFzaCI6IjM2ZjQzYjg4ZDZhOGNkZjg5YmI4Zjc0NGUyMzc4YmIwY2ViNjM3OGU4MGFiMGI1MTMwODJhOGI3MjM5NmJjY2MiLCJzdWIiOiJjb25uZWN0OjEyMyJ9.1ZIrXDbaS6nUMgtmdCE1BFbsT7yvNKTkzVnSjX-Q7TA"

    def test_get_token_success(self) -> None:
        request = self.factory.post(path=self.path, HTTP_AUTHORIZATION=f"JWT {self.valid_jwt}")
        assert get_token(request) == self.valid_jwt

        request = self.factory.post(path=self.path, HTTP_AUTHORIZATION=f"Bearer {self.valid_jwt}")
        assert get_token(request) == self.valid_jwt

    def test_get_token_error(self) -> None:
        request = self.factory.post(path=self.path, AUTHORIZATION=f"JWT {self.valid_jwt}")
        with pytest.raises(AtlassianConnectValidationError):
            get_token(request)

        request = self.factory.post(path=self.path, HTTP_AUTHORIZATION=f"JWT{self.valid_jwt}")
        with pytest.raises(AtlassianConnectValidationError):
            get_token(request)

    def test_get_query_hash(self) -> None:
        result = get_query_hash(uri=self.path, method=self.method, query_params=self.query_params)
        assert result == self.query_hash

    def test_get_query_hash_sorts_multi_value_params(self) -> None:
        uri = "/rest/api/2/project/search"
        method = "GET"
        result_unsorted = get_query_hash(
            uri=uri, method=method, query_params={"id": ["10002", "10000", "10001"]}
        )
        result_sorted = get_query_hash(
            uri=uri, method=method, query_params={"id": ["10000", "10001", "10002"]}
        )
        assert result_unsorted == result_sorted

    def test_get_integration_from_jwt_success(self) -> None:
        integration = get_integration_from_jwt(
            token=self.valid_jwt,
            path=self.path,
            provider=self.provider,
            query_params=self.query_params,
            method=self.method,
        )
        assert integration.id == self.integration.id

    def test_get_integration_from_jwt_rejects_malformed_token(self) -> None:
        with pytest.raises(AtlassianConnectValidationError, match="Malformed token"):
            get_integration_from_jwt(
                token="not-a-jwt",
                path=self.path,
                provider=self.provider,
                query_params=self.query_params,
                method=self.method,
            )

    def test_get_integration_from_jwt_rejects_non_hs256_algorithm(self) -> None:
        # JWT with alg=none and a valid issuer — must be rejected
        with pytest.raises(AtlassianConnectValidationError, match="Invalid algorithm"):
            get_integration_from_jwt(
                token=self.none_alg_jwt,
                path=self.path,
                provider=self.provider,
                query_params=self.query_params,
                method=self.method,
            )

    def test_get_integration_from_jwt_requires_expiration(self) -> None:
        token = jwt.encode(
            {"iss": self.integration.external_id, "qsh": self.query_hash},
            self.integration.metadata["shared_secret"],
        )

        with pytest.raises(AtlassianConnectValidationError, match="Required claim is missing"):
            get_integration_from_jwt(
                token=token,
                path=self.path,
                provider=self.provider,
                query_params=self.query_params,
                method=self.method,
            )

    def test_get_integration_from_jwt_rejects_forge_only_integration(self) -> None:
        # Forge-only integrations are keyed by the site's public cloud ID and have no
        # Connect secret, so a Connect JWT naming one must be rejected, not crash.
        self.create_provider_integration(
            provider=self.provider, external_id="cloud-id", metadata={"base_url": "https://x"}
        )
        token = jwt.encode(
            {"iss": "cloud-id", "iat": 1234567890, "exp": 9999999999, "qsh": self.query_hash},
            "guessed-secret",
        )

        with pytest.raises(AtlassianConnectValidationError):
            get_integration_from_jwt(
                token=token,
                path=self.path,
                provider=self.provider,
                query_params=self.query_params,
                method=self.method,
            )

    def test_get_integration_from_jwt_failure(self) -> None:
        try:
            get_integration_from_jwt(
                token=None, path=self.path, provider=self.provider, query_params=None
            )
        except AtlassianConnectValidationError as e:
            assert str(e) == "No token parameter"

        try:
            get_integration_from_jwt(
                token=self.unknown_issuer_jwt,
                path=self.path,
                provider=self.provider,
                query_params=self.query_params,
                method=self.method,
            )
        except AtlassianConnectValidationError as e:
            assert str(e) == "No integration found"

        try:
            get_integration_from_jwt(
                token=self.invalid_secret_jwt,
                path=self.path,
                provider=self.provider,
                query_params=self.query_params,
                method=self.method,
            )
        except AtlassianConnectValidationError as e:
            assert str(e) == "Signature is invalid"

        try:
            get_integration_from_jwt(
                token=self.valid_jwt,
                path=self.path,
                provider=self.provider,
                query_params={"wrong": "query_params"},
                method=self.method,
            )
        except AtlassianConnectValidationError as e:
            assert str(e) == "Query hash mismatch"

        with pytest.raises(AtlassianConnectTokenExpiredError, match="Signature is expired"):
            get_integration_from_jwt(
                token=self.expired_jwt,
                path=self.path,
                provider=self.provider,
                query_params=self.query_params,
                method=self.method,
            )

    @override_settings(SILO_MODE=SiloMode.CONTROL)
    def test_parse_integration_from_request(self) -> None:
        """This is the only function unique to the Control Silo"""
        # From request header...
        request = self.factory.get(
            path=self.path,
            HTTP_AUTHORIZATION=f"JWT {self.valid_jwt}",
            QUERY_STRING=self.query_string,
        )
        integration = parse_integration_from_request(request=request, provider=self.provider)
        assert integration == self.integration

        # From query string...
        request = self.factory.get(
            path=self.path,
            QUERY_STRING=self.query_string + f"&jwt={self.valid_jwt}",
        )
        integration = parse_integration_from_request(request=request, provider=self.provider)
        assert integration == self.integration


# Cell callers (the issue webhooks) reach the JWT lookup over RPC.
@cell_silo_test
class GetIntegrationFromJwtCellTest(TestCase):
    def test_finds_integration_rekeyed_to_cloud_id(self) -> None:
        path = "/extensions/jira/issue-updated/"
        integration = self.create_integration(
            organization=self.organization,
            provider="jira",
            external_id="cloud-id",
            metadata={"shared_secret": "shared-super-secret"},
        )
        self.create_jira_connect_client_key(
            integration=integration, client_key="testserver.jira:123"
        )
        # The JWT still names the site by its Connect clientKey.
        token = jwt.encode(
            {
                "iss": "testserver.jira:123",
                "exp": FUTURE_EXPIRATION,
                "qsh": get_query_hash(uri=path, method="POST", query_params={}),
            },
            "shared-super-secret",
        )

        found = get_integration_from_jwt(
            token=token, path=path, provider="jira", query_params={}, method="POST"
        )
        assert found.id == integration.id


class AuthenticateAsymmetricJwtTest(TestCase):
    def setUp(self) -> None:
        self.key_id = "key-123"
        private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.public_pem = (
            private_key.public_key()
            .public_bytes(Encoding.PEM, PublicFormat.SubjectPublicKeyInfo)
            .decode("utf-8")
        )
        self.payload = {
            "aud": absolute_uri(),
            "iss": "connect:123",
            "exp": FUTURE_EXPIRATION,
        }

    def test_rejects_non_rs256_algorithm(self) -> None:
        """
        Test for an algorithm-confusion attack - the attacker presents a token whose header
        claims a symmetric algorithm (HS256) instead of RS256. since we hardcode algorithm to RS256,
        pyjwt rejects it on the algorithm mismatch before ever checking the signature against the public key
        """
        forged_token = jwt.encode(self.payload, "attacker-secret", algorithm="HS256")

        with mock.patch("sentry.integrations.utils.atlassian_connect.requests.get") as mock_get:
            mock_get.return_value.content = self.public_pem.encode("utf-8")
            with pytest.raises(InvalidAlgorithmError):
                authenticate_asymmetric_jwt(forged_token, self.key_id)
