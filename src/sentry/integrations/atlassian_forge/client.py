from __future__ import annotations

from requests import PreparedRequest
from requests.auth import AuthBase

from sentry.integrations.client import ApiClient


class ForgeTokenAuth(AuthBase):
    """
    Signs a request with a Forge OAuth token, the app's system token or a user's token.
    Check the request goes to the product's API before sending a token there.
    """

    def __init__(self, token: str) -> None:
        self.token = token

    def __call__(self, request: PreparedRequest) -> PreparedRequest:
        request.headers["Authorization"] = f"Bearer {self.token}"
        return request


class ForgeTokenClient(ApiClient):
    """
    Calls an Atlassian product's API with a Forge OAuth token. `api_base_url` comes from
    the verified invocation token; check it is the product's API before sending a token
    there.
    """

    integration_name = "atlassian_forge"
    timeout = 10
    allow_redirects = False

    def __init__(self, api_base_url: str, token: str) -> None:
        self.base_url = api_base_url
        self.auth = ForgeTokenAuth(token)
        super().__init__()

    def finalize_request(self, prepared_request: PreparedRequest) -> PreparedRequest:
        return self.auth(prepared_request)
