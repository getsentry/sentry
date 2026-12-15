from requests import Request

from sentry.integrations.atlassian_forge.client import ForgeTokenAuth


def test_forge_token_auth_sets_bearer_header() -> None:
    request = Request("GET", "https://api.bitbucket.org/2.0/user").prepare()

    signed = ForgeTokenAuth("forge-token")(request)

    assert signed.headers["Authorization"] == "Bearer forge-token"
