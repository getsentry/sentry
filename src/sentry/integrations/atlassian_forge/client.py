from __future__ import annotations

from requests import PreparedRequest

from sentry.integrations.client import ApiClient


class ForgeTokenClient(ApiClient):
    """
    Calls an Atlassian product's API with a Forge OAuth token, the app's system token or a
    user's token. `api_base_url` comes from the verified invocation token; check it is the
    product's API before sending a token there.
    """

    integration_name = "atlassian_forge"
    timeout = 10
    allow_redirects = False

    def __init__(self, api_base_url: str, token: str) -> None:
        self.base_url = api_base_url
        self.token = token
        super().__init__()

    def finalize_request(self, prepared_request: PreparedRequest) -> PreparedRequest:
        prepared_request.headers["Authorization"] = f"Bearer {self.token}"
        return prepared_request
