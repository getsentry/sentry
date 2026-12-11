from __future__ import annotations

import base64
import datetime
import logging
from collections.abc import Mapping, MutableMapping, Sequence
from typing import Any, cast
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
from sentry.models.organization import Organization
from sentry.models.repository import Repository
from sentry.scm.errors import to_api_error
from sentry.scm.factory import new as make_scm
from sentry.scm.factory import uses_scm_platform
from sentry.shared_integrations.exceptions import ApiError, ApiPaginationTruncated
from sentry.shared_integrations.response import MappingApiResponse
from sentry.utils import jwt
from sentry.utils.hashlib import md5_text
from sentry.utils.patch_set import FileChange, patch_to_file_changes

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

    issue = "/2.0/repositories/{repo}/issues/{issue_id}"
    issues = "/2.0/repositories/{repo}/issues"
    issue_comments = "/2.0/repositories/{repo}/issues/{issue_id}/comments"

    repository = "/2.0/repositories/{repo}"
    repositories = "/2.0/repositories/{username}"
    workspace = "/2.0/workspaces/{workspace}"
    workspace_hooks = "/2.0/workspaces/{workspace}/hooks"
    user_workspace_permission = "/2.0/user/workspaces/{workspace}/permission"
    repository_commit = "/2.0/repositories/{repo}/commit/{sha}"
    repository_commits = "/2.0/repositories/{repo}/commits/{revision}"
    repository_diff = "/2.0/repositories/{repo}/diff/{spec}"
    repository_hook = "/2.0/repositories/{repo}/hooks/{uid}"
    repository_hooks = "/2.0/repositories/{repo}/hooks"

    source = "/2.0/repositories/{repo}/src/{sha}/{path}"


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

    def get_issue(self, repo: str, issue_id: str) -> MappingApiResponse:
        response: MappingApiResponse = self.get_mapping(
            BitbucketAPIPath.issue.format(repo=repo, issue_id=issue_id)
        )
        return response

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

    def create_issue(self, repo: str, data: Mapping[str, object]) -> MappingApiResponse:
        response: MappingApiResponse = self.post_mapping(
            path=BitbucketAPIPath.issues.format(repo=repo), data=data
        )
        return response

    def search_issues(self, repo: str, query: str) -> dict[str, Any]:
        # Query filters can be found here:
        # https://developer.atlassian.com/bitbucket/api/2/reference/meta/filtering#supp-endpoints
        return self.get_mapping(path=BitbucketAPIPath.issues.format(repo=repo), params={"q": query})

    def create_comment(
        self, repo: str, issue_id: str, data: Mapping[str, object]
    ) -> MappingApiResponse:
        # Call the method as below:
        # client.create_comment('repo', '1', {"content": {"raw": "Whatever you're commenting."}})
        # https://developer.atlassian.com/bitbucket/api/2/reference/resource/repositories/%7Busername%7D/%7Brepo_slug%7D/issues/%7Bissue_id%7D/comments#post
        response: MappingApiResponse = self.post_mapping(
            path=BitbucketAPIPath.issue_comments.format(repo=repo, issue_id=issue_id), data=data
        )
        return response

    def get_repo(self, repo: str) -> MappingApiResponse:
        response: MappingApiResponse = self.get_mapping(
            BitbucketAPIPath.repository.format(repo=repo)
        )
        return response

    def _get_all_from_paginated(
        self,
        path: str,
        params: dict[str, Any] | None = None,
        page_number_limit: int | None = None,
        raise_on_page_limit: bool = False,
    ) -> list[dict[str, Any]]:
        """
        Aggregate all pages from a Bitbucket Cloud paginated endpoint.

        Bitbucket uses a ``next`` URL in the response body (not headers)
        to link to the next page.
        """
        if page_number_limit is None or page_number_limit > self.page_number_limit:
            page_number_limit = self.page_number_limit

        if params is None:
            params = {}
        params.setdefault("pagelen", self.page_size)

        output: list[dict[str, Any]] = []
        resp = self.get_mapping(path, params=params)
        output.extend(resp.get("values", []))

        page_number = 1
        while "next" in resp and page_number < page_number_limit:
            resp = self.get_mapping(resp["next"])
            output.extend(resp.get("values", []))
            page_number += 1

        if raise_on_page_limit and "next" in resp:
            raise ApiPaginationTruncated(output)

        return output

    def get_repos(
        self,
        username: str,
        page_number_limit: int | None = None,
        raise_on_page_limit: bool = False,
    ) -> list[dict[str, Any]]:
        # Full repo objects make each page take seconds; these fields take well under one.
        return self._get_all_from_paginated(
            BitbucketAPIPath.repositories.format(username=username),
            params={"fields": "next,values.uuid,values.full_name"},
            page_number_limit=page_number_limit,
            raise_on_page_limit=raise_on_page_limit,
        )

    def search_repositories(self, username: str, query: str) -> MappingApiResponse:
        response: MappingApiResponse = self.get_mapping(
            path=BitbucketAPIPath.repositories.format(username=username), params={"q": query}
        )
        return response

    def create_hook(self, repo: str, data: Mapping[str, object]) -> MappingApiResponse:
        response: MappingApiResponse = self.post_mapping(
            path=BitbucketAPIPath.repository_hooks.format(repo=repo), data=data
        )
        return response

    def get_hooks(self, repo: str) -> MappingApiResponse:
        response: MappingApiResponse = self.get_mapping(
            path=BitbucketAPIPath.repository_hooks.format(repo=repo)
        )
        return response

    def delete_hook(self, repo: str, hook_id: str) -> dict[str, object]:
        response: dict[str, object] = self.delete_mapping(
            path=BitbucketAPIPath.repository_hook.format(repo=repo, uid=hook_id)
        )
        return response

    def get_commit_filechanges(self, repo: str, sha: str) -> list[FileChange]:
        resp = self.get(
            BitbucketAPIPath.repository_diff.format(repo=repo, spec=sha), allow_text=True
        )
        return patch_to_file_changes(resp.text)

    def zip_commit_data(
        self, repo: str, commit_list: Sequence[MutableMapping[str, object]]
    ) -> Sequence[MutableMapping[str, object]]:
        for commit in commit_list:
            sha = cast(str, commit["hash"])
            commit.update({"patch_set": self.get_commit_filechanges(repo, sha)})
        return commit_list

    def get_commit(self, repo: str, sha: str) -> MappingApiResponse:
        response: MappingApiResponse = self.get_mapping(
            BitbucketAPIPath.repository_commit.format(repo=repo, sha=sha)
        )
        return response

    def get_commits(
        self, repo: str, revision: str, exclude: str | None = None, pagelen: int | None = None
    ) -> list[dict[str, Any]]:
        """One page of the commits reachable from revision, newest first, leaving out those
        reachable from exclude."""
        params: dict[str, Any] = {}
        if exclude is not None:
            params["exclude"] = exclude
        if pagelen is not None:
            params["pagelen"] = pagelen
        data = self.get_mapping(
            BitbucketAPIPath.repository_commits.format(repo=repo, revision=revision),
            params=params,
        )
        values: list[dict[str, Any]] = data["values"]
        return values

    def get_last_commits(self, repo: str, end_sha: str) -> Sequence[Mapping[str, object]]:
        # return api request that fetches last ~30 commits
        # see https://developer.atlassian.com/bitbucket/api/2/reference/resource/repositories/%7Busername%7D/%7Brepo_slug%7D/commits/%7Brevision%7D
        # using end_sha as parameter
        data = self.get_mapping(
            BitbucketAPIPath.repository_commits.format(repo=repo, revision=end_sha)
        )
        return self.zip_commit_data(repo, data["values"])

    def compare_commits(
        self, repo: str, start_sha: str, end_sha: str
    ) -> Sequence[Mapping[str, object]]:
        # where start_sha is oldest and end_sha is most recent
        # see
        # https://developer.atlassian.com/bitbucket/api/2/reference/resource/repositories/%7Busername%7D/%7Brepo_slug%7D/commits/%7Brevision%7D
        commits: list[dict[str, Any]] = []
        done = False

        url = BitbucketAPIPath.repository_commits.format(repo=repo, revision=end_sha)

        while not done and len(commits) < 90:
            data = self.get_mapping(url)

            for commit in data["values"]:
                if commit["hash"] == start_sha:
                    done = True
                    break
                commits.append(commit)

            # move page forward
            try:
                url = data["next"]
            except KeyError:
                break

        return self.zip_commit_data(repo, commits)

    def check_file(self, repo: Repository, path: str, version: str | None) -> object | None:
        if self._uses_scm_platform(repo):
            return self._check_file_with_scm(repo, path, version)
        return self.head_cached(
            path=BitbucketAPIPath.source.format(
                repo=repo.name,
                sha=version,
                path=path,
            ),
        )

    def get_file(
        self, repo: Repository, path: str, ref: str | None, codeowners: bool = False
    ) -> str:
        if self._uses_scm_platform(repo):
            return self._get_file_with_scm(repo, path, ref)
        response = self.get_cached(
            path=BitbucketAPIPath.source.format(
                repo=repo.name,
                sha=ref,
                path=path,
            ),
            allow_redirects=True,
            raw_response=True,
        )
        return response.text

    def _uses_scm_platform(self, repo: Repository) -> bool:
        organization = Organization.objects.get_from_cache(id=repo.organization_id)
        return uses_scm_platform(organization, self.integration_name)

    def _scm_cache_key(self, repo: Repository, path: str, ref: str, kind: str) -> str:
        # Every Bitbucket integration shares the cache prefix, so key by repository.
        return f"{self.get_cache_prefix()}{kind}:{repo.id}:{md5_text(ref, path).hexdigest()}"

    def _check_file_with_scm(self, repo: Repository, path: str, version: str | None) -> bool | None:
        """True if the file exists, else None. Only hits are cached, as with head_cached."""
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

    def _get_file_with_scm(self, repo: Repository, path: str, ref: str | None) -> str:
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
