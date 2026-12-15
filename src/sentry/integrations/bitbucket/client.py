from __future__ import annotations

import base64
import datetime
import logging
from typing import Any
from urllib.parse import parse_qs, urlsplit

from requests import PreparedRequest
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


class BitbucketAPIPath:
    """
    All UUID's must be surrounded by curlybraces.

    repo is the fully qualified slug containing 'username/repo_slug'

    repo_slug - repository slug or UUID
    username - username or UUID
    """

    workspace_hooks = "/2.0/workspaces/{workspace}/hooks"


class BitbucketApiClient(ApiClient, RepositoryClient):
    """
    The API Client for the Bitbucket Integration

    NOTE: repo is the fully qualified slug containing 'username/repo_slug'
    """

    integration_name = IntegrationProviderSlug.BITBUCKET.value
    base_url = "https://api.bitbucket.org"

    # Bitbucket Cloud defaults to pagelen=10 and caps at 100.
    page_size = 100
    page_number_limit = 200

    def __init__(self, integration: RpcIntegration | Integration) -> None:
        self.shared_secret = integration.metadata["shared_secret"]
        # subject is probably the clientKey
        self.subject = integration.external_id

        super().__init__(
            integration_id=integration.id,
            verify_ssl=True,
            logging_context=None,
        )

    def request(self, *args: Any, **kwargs: Any) -> Any:
        """The Bitbucket client doesn't use scm-platform's credentials_set, so drop it."""
        kwargs.pop("credentials_set", None)
        return super().request(*args, **kwargs)

    def finalize_request(self, prepared_request: PreparedRequest) -> PreparedRequest:
        assert prepared_request.url is not None
        assert prepared_request.method is not None
        path = prepared_request.url[len(self.base_url) :]
        url_params = dict(parse_qs(urlsplit(path).query))
        path = path.split("?")[0]
        jwt_payload = {
            "iss": get_bitbucket_key(),
            "iat": datetime.datetime.now(datetime.timezone.utc),
            "exp": datetime.datetime.now(datetime.timezone.utc)
            + datetime.timedelta(seconds=5 * 60),
            "qsh": get_query_hash(
                uri=path, method=prepared_request.method.upper(), query_params=url_params
            ),
            "sub": self.subject,
        }
        encoded_jwt = jwt.encode(jwt_payload, self.shared_secret)
        prepared_request.headers["Authorization"] = f"JWT {encoded_jwt}"
        return prepared_request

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
