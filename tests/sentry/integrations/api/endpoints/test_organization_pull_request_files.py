from typing import Any
from unittest import mock
from unittest.mock import MagicMock

from django.test import override_settings
from scm.errors import (
    ProviderNotFound,
    RateLimitExceeded,
    RepositoryInactive,
    ResourceNotFound,
    SCMError,
)

from sentry.models.repository import Repository
from sentry.testutils.cases import APITestCase
from sentry.viewer_context import Actor, ActorType, ViewerContext, encode_viewer_context

_SECRET = "test-seer-api-shared-secret-thirty-two-bytes!"
_MAKE_SCM = "sentry.integrations.api.endpoints.organization_pull_request_files.make_scm"


def _page(files: list[dict[str, str | None]], next_cursor: str = "") -> dict[str, object]:
    return {
        "data": files,
        # Shaped like Cursor Origin's raw page, a dict rather than a list. The endpoint
        # must not read `raw`, whose shape differs by provider.
        "raw": {"headers": None, "data": {"files": [], "nextPageToken": next_cursor}},
        "meta": {"next_cursor": next_cursor},
    }


def _file(path: str) -> dict[str, str | None]:
    return {"filename": path, "status": "modified", "previous_filename": None, "patch": "@@"}


class _FakeScm:
    def __init__(
        self, pages: list[dict[str, object]] | None = None, error: SCMError | None = None
    ) -> None:
        self._pages = list(pages or [])
        self._error = error
        self.calls: list[str] = []

    def get_pull_request_files(
        self,
        pull_request_id: str,
        pagination: dict[str, object] | None = None,
        request_options: dict[str, object] | None = None,
    ) -> dict[str, object]:
        self.calls.append(pull_request_id)
        if self._error is not None:
            raise self._error
        return self._pages.pop(0)


class _FakeScmWithPullRequest(_FakeScm):
    """A provider that also reports the pull request, and so its head commit."""

    def __init__(self, pages: list[dict[str, object]], head_shas: list[str | None]) -> None:
        super().__init__(pages=pages)
        self._head_shas = list(head_shas)
        self.pull_request_calls: list[str] = []

    def get_pull_request(
        self, pull_request_id: str, request_options: dict[str, object] | None = None
    ) -> dict[str, object]:
        self.pull_request_calls.append(pull_request_id)
        return {"data": {"head": {"sha": self._head_shas.pop(0), "ref": "feature"}}}


class OrganizationPullRequestFilesTest(APITestCase):
    endpoint = "sentry-api-0-organization-pull-request-files"

    def setUp(self) -> None:
        super().setUp()
        self.login_as(user=self.user)
        self.repo = self.create_repo(
            project=self.project,
            name="getsentry/sentry",
            provider="integrations:github",
            integration_id=123,
            url="https://github.com/getsentry/sentry",
        )
        self.pull_request = self.create_pull_request(
            repository_id=self.repo.id,
            organization_id=self.organization.id,
            key="42",
        )

    def _set_scm(
        self,
        mock_make_scm: MagicMock,
        pages: list[dict[str, object]] | None = None,
        error: SCMError | None = None,
    ) -> _FakeScm:
        scm = _FakeScm(pages=pages, error=error)
        mock_make_scm.return_value = scm
        return scm

    @mock.patch(_MAKE_SCM)
    def test_returns_files_with_patches(self, mock_make_scm: MagicMock) -> None:
        scm = self._set_scm(
            mock_make_scm,
            pages=[_page([{"filename": "src/foo.py", "patch": "@@ -1 +1 @@\n-old\n+new"}])],
        )
        response = self.get_success_response(self.organization.slug, self.pull_request.id)
        assert response.data == {
            "files": [{"path": "src/foo.py", "patch": "@@ -1 +1 @@\n-old\n+new"}]
        }
        mock_make_scm.assert_called_once_with(
            self.organization.id, self.repo.id, referrer="pull-request-files"
        )
        assert scm.calls[0] == "42"

    @mock.patch(_MAKE_SCM)
    def test_does_not_read_the_head_commit(self, mock_make_scm: MagicMock) -> None:
        scm = _FakeScmWithPullRequest(pages=[_page([_file("a.py")])], head_shas=[])
        mock_make_scm.return_value = scm
        self.get_success_response(self.organization.slug, self.pull_request.id)
        assert scm.pull_request_calls == []

    @mock.patch(_MAKE_SCM)
    def test_binary_file_patch_is_null(self, mock_make_scm: MagicMock) -> None:
        self._set_scm(mock_make_scm, pages=[_page([{"filename": "image.png", "patch": None}])])
        response = self.get_success_response(self.organization.slug, self.pull_request.id)
        assert response.data == {"files": [{"path": "image.png", "patch": None}]}

    @mock.patch(_MAKE_SCM)
    def test_paginates_across_pages(self, mock_make_scm: MagicMock) -> None:
        self._set_scm(
            mock_make_scm,
            pages=[
                _page([{"filename": "a.py", "patch": "@@a"}], next_cursor="2"),
                _page([{"filename": "b.py", "patch": "@@b"}]),
            ],
        )
        response = self.get_success_response(self.organization.slug, self.pull_request.id)
        assert [f["path"] for f in response.data["files"]] == ["a.py", "b.py"]

    def test_pull_request_in_other_org_returns_404(self) -> None:
        other_org = self.create_organization(owner=self.create_user())
        other_repo = self.create_repo(
            project=self.create_project(organization=other_org),
            name="other/repo",
            provider="integrations:github",
            integration_id=456,
        )
        other_pull_request = self.create_pull_request(
            repository_id=other_repo.id,
            organization_id=other_org.id,
            key="7",
        )
        self.get_error_response(self.organization.slug, other_pull_request.id, status_code=404)

    def test_nonexistent_pull_request_returns_404(self) -> None:
        self.get_error_response(self.organization.slug, 999999, status_code=404)

    def test_non_numeric_pull_request_id_returns_404(self) -> None:
        self.get_error_response(self.organization.slug, "not-a-number", status_code=404)

    def test_api_token_is_rejected(self) -> None:
        token = self.create_user_auth_token(self.user, scope_list=["org:read"])
        self.get_error_response(
            self.organization.slug,
            self.pull_request.id,
            status_code=403,
            extra_headers={"HTTP_AUTHORIZATION": f"Bearer {token.token}"},
        )

    @override_settings(SEER_API_SHARED_SECRET=_SECRET)
    def test_viewer_context_is_rejected(self) -> None:
        context = encode_viewer_context(
            ViewerContext(actor=Actor(type=ActorType.USER, actor_id=self.user.id)), key=_SECRET
        )
        self.get_error_response(
            self.organization.slug,
            self.pull_request.id,
            status_code=403,
            extra_headers={"HTTP_X_VIEWER_CONTEXT": context},
        )

    @mock.patch(_MAKE_SCM)
    def test_inactive_repository_returns_404(self, mock_make_scm: MagicMock) -> None:
        mock_make_scm.side_effect = RepositoryInactive()
        self.get_error_response(self.organization.slug, self.pull_request.id, status_code=404)

    @mock.patch(_MAKE_SCM)
    def test_unsupported_provider_returns_empty(self, mock_make_scm: MagicMock) -> None:
        mock_make_scm.side_effect = ProviderNotFound()
        response = self.get_success_response(self.organization.slug, self.pull_request.id)
        assert response.data == {"files": []}

    @mock.patch(_MAKE_SCM)
    def test_provider_without_files_capability_returns_empty(
        self, mock_make_scm: MagicMock
    ) -> None:
        mock_make_scm.return_value = object()
        response = self.get_success_response(self.organization.slug, self.pull_request.id)
        assert response.data == {"files": []}

    @mock.patch(_MAKE_SCM)
    def test_provider_error_returns_502(self, mock_make_scm: MagicMock) -> None:
        self._set_scm(mock_make_scm, error=SCMError("boom"))
        self.get_error_response(self.organization.slug, self.pull_request.id, status_code=502)

    @mock.patch(_MAKE_SCM)
    def test_pull_request_missing_on_provider_returns_404(self, mock_make_scm: MagicMock) -> None:
        self._set_scm(mock_make_scm, error=ResourceNotFound())
        self.get_error_response(self.organization.slug, self.pull_request.id, status_code=404)

    @mock.patch(_MAKE_SCM)
    def test_provider_rate_limited_returns_429(self, mock_make_scm: MagicMock) -> None:
        self._set_scm(mock_make_scm, error=RateLimitExceeded())
        self.get_error_response(self.organization.slug, self.pull_request.id, status_code=429)


class OrganizationRepositoryPullRequestFilesTest(APITestCase):
    endpoint = "sentry-api-0-organization-repository-pull-request-files"

    def setUp(self) -> None:
        super().setUp()
        self.login_as(user=self.user)
        self.repo = self.create_repo(
            project=self.project,
            name="getsentry/sentry",
            provider="integrations:github",
            integration_id=123,
            url="https://github.com/getsentry/sentry",
        )

    @mock.patch(_MAKE_SCM)
    def test_returns_files_by_repo_name_and_number(self, mock_make_scm: MagicMock) -> None:
        mock_make_scm.return_value = _FakeScm(
            pages=[
                _page(
                    [
                        {
                            "filename": "src/new_name.py",
                            "status": "renamed",
                            "previous_filename": "src/old_name.py",
                            "patch": "@@ -1 +1 @@\n-old\n+new",
                        }
                    ]
                )
            ]
        )
        response = self.get_success_response(
            self.organization.slug, qs_params={"repo": "getsentry/sentry", "number": "42"}
        )
        assert response.data == {
            "files": [
                {
                    "path": "src/new_name.py",
                    "patch": "@@ -1 +1 @@\n-old\n+new",
                    "status": "renamed",
                    "previousPath": "src/old_name.py",
                }
            ],
            "headSha": None,
        }
        mock_make_scm.assert_called_once_with(
            self.organization.id, self.repo.id, referrer="pull-request-files"
        )
        assert mock_make_scm.return_value.calls == ["42"]

    def _get(self) -> Any:
        return self.get_success_response(
            self.organization.slug, qs_params={"repo": "getsentry/sentry", "number": "42"}
        ).data

    @mock.patch(_MAKE_SCM)
    def test_returns_the_head_commit_the_files_were_read_at(self, mock_make_scm: MagicMock) -> None:
        scm = _FakeScmWithPullRequest(
            pages=[_page([_file("a.py")], next_cursor="2"), _page([_file("b.py")])],
            head_shas=["abc123", "abc123"],
        )
        mock_make_scm.return_value = scm
        data = self._get()
        assert [f["path"] for f in data["files"]] == ["a.py", "b.py"]
        assert data["headSha"] == "abc123"
        assert scm.pull_request_calls == ["42", "42"]

    @mock.patch(_MAKE_SCM)
    def test_head_sha_is_null_when_a_push_lands_while_reading(
        self, mock_make_scm: MagicMock
    ) -> None:
        scm = _FakeScmWithPullRequest(
            pages=[_page([_file("old.py")])],
            head_shas=["abc123", "def456"],
        )
        mock_make_scm.return_value = scm
        data = self._get()
        assert [f["path"] for f in data["files"]] == ["old.py"]
        assert data["headSha"] is None
        assert scm.calls == ["42"]
        assert scm.pull_request_calls == ["42", "42"]

    @mock.patch(_MAKE_SCM)
    def test_head_sha_is_null_for_a_provider_without_pull_requests(
        self, mock_make_scm: MagicMock
    ) -> None:
        mock_make_scm.return_value = _FakeScm(pages=[_page([_file("a.py")])])
        data = self._get()
        assert [f["path"] for f in data["files"]] == ["a.py"]
        assert data["headSha"] is None

    @mock.patch(_MAKE_SCM)
    def test_deleted_files_do_not_change_the_head_sha(self, mock_make_scm: MagicMock) -> None:
        deleted = {
            "filename": "gone.py",
            "status": "removed",
            "previous_filename": None,
            "patch": None,
        }
        mock_make_scm.return_value = _FakeScmWithPullRequest(
            pages=[_page([deleted])], head_shas=["abc123", "abc123"]
        )
        data = self._get()
        assert data["files"][0]["status"] == "removed"
        assert data["headSha"] == "abc123"

    def test_requires_repo_and_numeric_number(self) -> None:
        self.get_error_response(self.organization.slug, status_code=400)
        self.get_error_response(
            self.organization.slug,
            qs_params={"repo": "getsentry/sentry", "number": "abc"},
            status_code=400,
        )

    def test_repo_in_other_org_returns_404(self) -> None:
        other_org = self.create_organization(owner=self.create_user())
        self.create_repo(
            project=self.create_project(organization=other_org),
            name="other/repo",
            provider="integrations:github",
            integration_id=456,
        )
        self.get_error_response(
            self.organization.slug,
            qs_params={"repo": "other/repo", "number": "1"},
            status_code=404,
        )

    def test_repo_without_integration_returns_404(self) -> None:
        self.create_repo(project=self.project, name="getsentry/plain", provider="github")
        self.get_error_response(
            self.organization.slug,
            qs_params={"repo": "getsentry/plain", "number": "1"},
            status_code=404,
        )

    @mock.patch(_MAKE_SCM)
    def test_provider_error_returns_502(self, mock_make_scm: MagicMock) -> None:
        mock_make_scm.return_value = _FakeScm(error=SCMError("boom"))
        self.get_error_response(
            self.organization.slug,
            qs_params={"repo": "getsentry/sentry", "number": "42"},
            status_code=502,
        )

    @mock.patch(_MAKE_SCM)
    def test_ambiguous_repo_name_returns_404(self, mock_make_scm: MagicMock) -> None:
        self.create_repo(
            project=self.project,
            name="getsentry/sentry",
            provider="integrations:github_enterprise",
            integration_id=456,
        )
        self.get_error_response(
            self.organization.slug,
            qs_params={"repo": "getsentry/sentry", "number": "42"},
            status_code=404,
        )
        mock_make_scm.assert_not_called()

    def _create_gitlab_repo(self, path: str) -> Repository:
        repo = self.create_repo(
            project=self.project,
            name=f"Display Name / {path}",
            provider="integrations:gitlab",
            integration_id=456,
            url=f"https://gitlab.com/{path}",
        )
        repo.update(config={"path": path})
        return repo

    @mock.patch(_MAKE_SCM)
    def test_finds_gitlab_repo_by_url_path(self, mock_make_scm: MagicMock) -> None:
        repo = self._create_gitlab_repo("my-group/app")
        self._create_gitlab_repo("parent/my-group/app")
        for name in (repo.name, "my-group/app"):
            mock_make_scm.return_value = _FakeScm(pages=[_page([_file("a.py")])])
            self.get_success_response(
                self.organization.slug, qs_params={"repo": name, "number": "42"}
            )
            mock_make_scm.assert_called_with(
                self.organization.id, repo.id, referrer="pull-request-files"
            )

    @mock.patch(_MAKE_SCM)
    def test_mirrors_without_a_pull_request_url_return_404(self, mock_make_scm: MagicMock) -> None:
        self._create_gitlab_repo("getsentry/sentry")
        self.get_error_response(
            self.organization.slug,
            qs_params={"repo": "getsentry/sentry", "number": "42"},
            status_code=404,
        )
        mock_make_scm.assert_not_called()

    @mock.patch(_MAKE_SCM)
    def test_pull_request_url_picks_between_mirrors(self, mock_make_scm: MagicMock) -> None:
        gitlab_repo = self._create_gitlab_repo("getsentry/sentry")
        for url, repo in (
            ("https://github.com/getsentry/sentry/pull/42", self.repo),
            ("https://gitlab.com/getsentry/sentry/-/merge_requests/42", gitlab_repo),
        ):
            mock_make_scm.return_value = _FakeScm(pages=[_page([_file("a.py")])])
            self.get_success_response(
                self.organization.slug,
                qs_params={"repo": "getsentry/sentry", "number": "42", "url": url},
            )
            mock_make_scm.assert_called_with(
                self.organization.id, repo.id, referrer="pull-request-files"
            )

    @mock.patch(_MAKE_SCM)
    def test_pull_request_url_of_an_unknown_repo_returns_404(
        self, mock_make_scm: MagicMock
    ) -> None:
        self.get_error_response(
            self.organization.slug,
            qs_params={
                "repo": "getsentry/sentry",
                "number": "42",
                "url": "https://gitlab.com/getsentry/sentry/-/merge_requests/42",
            },
            status_code=404,
        )
        mock_make_scm.assert_not_called()
