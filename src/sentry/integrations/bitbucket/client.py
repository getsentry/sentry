from __future__ import annotations

import base64
import datetime
import logging
from collections.abc import Mapping
from typing import Any
from urllib.parse import parse_qs, urlsplit

from requests import PreparedRequest
from requests.auth import AuthBase
from scm import actions as scm_actions
from scm.errors import SCMCodedError
from scm.types import FileExistsProtocol, GetFileContentProtocol

from sentry.integrations.bitbucket.utils import get_bitbucket_key
from sentry.integrations.client import ApiClient
from sentry.integrations.models.integration import Integration
from sentry.integrations.services.integration.model import RpcIntegration
from sentry.integrations.source_code_management.repository import RepositoryClient
from sentry.integrations.types import IntegrationProviderSlug
from sentry.integrations.utils.atlassian_connect import get_query_hash
from sentry.models.repository import Repository
from sentry.scm.errors import to_api_error
from sentry.scm.factory import new as make_scm
from sentry.shared_integrations.exceptions import ApiError
from sentry.shared_integrations.response import MappingApiResponse
from sentry.utils import jwt
from sentry.utils.hashlib import md5_text

logger = logging.getLogger(__name__)

# A workspace member's permission on it; owners administer it.
# https://developer.atlassian.com/cloud/bitbucket/rest/api-group-workspaces/
WORKSPACE_ADMIN_PERMISSION = "owner"


class BitbucketAPIPath:
    """
    All UUID's must be surrounded by curlybraces.

    repo is the fully qualified slug containing 'username/repo_slug'

    repo_slug - repository slug or UUID
    username - username or UUID
    """

    workspace = "/2.0/workspaces/{workspace}"
    workspace_hooks = "/2.0/workspaces/{workspace}/hooks"
    user_workspace_permission = "/2.0/user/workspaces/{workspace}/permission"


class BitbucketConnectAuth(AuthBase):
    """Signs a request with a JWT from the Connect installation's shared secret."""

    def __init__(self, shared_secret: str, client_key: str) -> None:
        self.shared_secret = shared_secret
        self.client_key = client_key

    @classmethod
    def for_integration(cls, integration: RpcIntegration | Integration) -> BitbucketConnectAuth:
        # Connect integrations are keyed by the installation's clientKey.
        return cls(integration.metadata["shared_secret"], integration.external_id)

    def __call__(self, request: PreparedRequest) -> PreparedRequest:
        assert request.url is not None
        assert request.method is not None
        url = urlsplit(request.url)
        jwt_payload = {
            "iss": get_bitbucket_key(),
            "iat": datetime.datetime.now(datetime.timezone.utc),
            "exp": datetime.datetime.now(datetime.timezone.utc)
            + datetime.timedelta(seconds=5 * 60),
            "qsh": get_query_hash(
                uri=url.path,
                method=request.method.upper(),
                query_params=dict(parse_qs(url.query)),
            ),
            "sub": self.client_key,
        }
        encoded_jwt = jwt.encode(jwt_payload, self.shared_secret)
        request.headers["Authorization"] = f"JWT {encoded_jwt}"
        return request


class BitbucketApiClient(ApiClient, RepositoryClient):
    """
    The API Client for the Bitbucket Integration. `auth` signs each request: a Connect JWT
    or a Forge token.

    NOTE: repo is the fully qualified slug containing 'username/repo_slug'
    """

    integration_name = IntegrationProviderSlug.BITBUCKET.value
    base_url = "https://api.bitbucket.org"

    # Bitbucket Cloud defaults to pagelen=10 and caps at 100.
    page_size = 100
    page_number_limit = 200

    def __init__(
        self,
        auth: AuthBase,
        *,
        base_url: str | None = None,
        integration_id: int | None = None,
        timeout: int | None = None,
    ) -> None:
        self.auth = auth
        if base_url is not None:
            self.base_url = base_url
        if timeout is not None:
            self.timeout = timeout
        super().__init__(
            integration_id=integration_id,
            verify_ssl=True,
            logging_context=None,
        )

    def request(self, *args: Any, **kwargs: Any) -> Any:
        """The Bitbucket client doesn't use scm-platform's credentials_set, so drop it."""
        kwargs.pop("credentials_set", None)
        return super().request(*args, **kwargs)

    def finalize_request(self, prepared_request: PreparedRequest) -> PreparedRequest:
        return self.auth(prepared_request)

    def get_workspace(self, workspace: str) -> MappingApiResponse:
        return self.get_mapping(BitbucketAPIPath.workspace.format(workspace=workspace))

    def is_workspace_admin(self, workspace_uuid: str) -> bool:
        """Whether the signed-in user administers the workspace. Needs a user's token."""
        try:
            result = self.get(
                BitbucketAPIPath.user_workspace_permission.format(workspace=workspace_uuid)
            )
        except ApiError as e:
            # Bitbucket doesn't confirm a workspace exists to someone outside it.
            if e.code in (403, 404):
                return False
            raise
        except ValueError as e:
            # A body that isn't JSON, such as a gateway error page.
            raise ApiError("Unexpected Bitbucket permission response") from e
        if not isinstance(result, Mapping):
            raise ApiError("Unexpected Bitbucket permission response")
        workspace = result.get("workspace")
        return (
            result.get("permission") == WORKSPACE_ADMIN_PERMISSION
            and isinstance(workspace, Mapping)
            and workspace.get("uuid") == workspace_uuid
        )

    def get_workspace_hooks(self, workspace: str) -> MappingApiResponse:
        return self.get_mapping(BitbucketAPIPath.workspace_hooks.format(workspace=workspace))

    def check_file(self, repo: Repository, path: str, version: str | None) -> bool | None:
        """True if the file exists, else None. Only hits are cached."""
        if version is None:
            return None
        cache_key = self._scm_cache_key(repo, path, version, "scm-file-exists")
        if self.check_cache(cache_key):
            return True
        try:
            scm = make_scm(repo.organization_id, repo.id, referrer="check-file")
            assert isinstance(scm, FileExistsProtocol)
            exists = scm_actions.file_exists(scm, path, version)
        except SCMCodedError as e:
            raise to_api_error(e) from e
        if not exists:
            return None
        self.set_cache(cache_key, True, self.cache_time)
        return True

    def get_file(
        self, repo: Repository, path: str, ref: str | None, codeowners: bool = False
    ) -> str:
        if ref is None:
            raise ApiError("A file can't be read without a ref.", code=404)
        cache_key = self._scm_cache_key(repo, path, ref, "scm-file-content")
        if (cached := self.check_cache(cache_key)) is not None:
            return cached
        try:
            scm = make_scm(repo.organization_id, repo.id, referrer="get-file")
            assert isinstance(scm, GetFileContentProtocol)
            content = scm_actions.get_file_content(scm, path, ref)["data"]["content"]
        except SCMCodedError as e:
            raise to_api_error(e) from e
        text = base64.b64decode(content).decode("utf-8", errors="replace")
        self.set_cache(cache_key, text, self.cache_time)
        return text

    def _scm_cache_key(self, repo: Repository, path: str, ref: str, kind: str) -> str:
        # Every Bitbucket integration shares the cache prefix, so key by repository.
        return f"{self.get_cache_prefix()}{kind}:{repo.id}:{md5_text(ref, path).hexdigest()}"
