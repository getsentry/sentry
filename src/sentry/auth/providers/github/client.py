from __future__ import annotations

import logging
from collections.abc import Iterator
from types import TracebackType
from typing import Any

import meteorjson as orjson
from requests import Response
from requests.exceptions import RequestException

from sentry import http
from sentry.integrations.github.client import is_rate_limit_response

from .constants import API_DOMAIN

logger = logging.getLogger(__name__)

# GitHub returns 30 organizations per page by default; ask for the maximum.
ORGS_PER_PAGE = 100
# Upper bound on pages fetched while listing a user's organizations.
MAX_ORG_PAGES = 10


class GitHubApiError(Exception):
    def __init__(
        self, message: str | bytes = "", status: int = 0, is_rate_limited: bool = False
    ) -> None:
        super().__init__(message)
        self.status = status
        self.is_rate_limited = is_rate_limited


class GitHubClient:
    def __init__(self, access_token: str) -> None:
        self.http = http.build_session()
        self.access_token = access_token
        self.org_list_truncated = False

    def __enter__(self) -> GitHubClient:
        return self

    def __exit__(
        self, exc_type: type | None, exc_value: Exception | None, traceback: TracebackType | None
    ) -> None:
        self.http.close()

    def _get(self, url: str) -> Response:
        headers = {"Authorization": f"token {self.access_token}"}

        try:
            req = self.http.get(url, headers=headers)
        except RequestException as e:
            raise GitHubApiError(f"{e}", status=getattr(e, "status_code", 0))
        if req.status_code < 200 or req.status_code >= 300:
            # A secondary limit can be a 403 with quota left, which only the body identifies.
            is_rate_limited = is_rate_limit_response(req) or (
                req.status_code == 403 and b"secondary rate limit" in req.content.lower()
            )
            raise GitHubApiError(
                req.content, status=req.status_code, is_rate_limited=is_rate_limited
            )
        return req

    def _request(self, path: str) -> dict[str, Any] | list[dict[str, Any]]:
        req = self._get(f"https://{API_DOMAIN}/{path.lstrip('/')}")
        data = orjson.loads(req.content)
        return data

    def _iter_org_pages(self) -> Iterator[list[dict[str, Any]]]:
        api_prefix = f"https://{API_DOMAIN}/"
        url: str | None = f"{api_prefix}user/orgs?per_page={ORGS_PER_PAGE}"
        pages = 0
        self.org_list_truncated = False
        while url is not None:
            if pages >= MAX_ORG_PAGES:
                self.org_list_truncated = True
                return
            req = self._get(url)
            pages += 1
            data = orjson.loads(req.content)
            yield data if isinstance(data, list) else [data]

            next_url = req.links.get("next", {}).get("url")
            url = next_url if next_url and next_url.startswith(api_prefix) else None

    def get_org_list(self) -> list[dict[str, Any]]:
        return [org for page in self._iter_org_pages() for org in page]

    def get_user(self) -> dict[str, Any] | list[dict[str, Any]]:
        return self._request("/user")

    def get_user_emails(self) -> list[dict[str, Any]]:
        res = self._request("/user/emails")
        if not isinstance(res, list):
            return [res]
        return res

    def is_org_member(self, org_id: int) -> bool:
        org_id_str = str(org_id)
        orgs_seen = 0
        pages = 0
        for page in self._iter_org_pages():
            pages += 1
            for o in page:
                orgs_seen += 1
                if str(o["id"]) == org_id_str:
                    return True

        logger.info(
            "auth.github.org_membership_not_found",
            extra={
                "github_org_id": org_id_str,
                "orgs_seen": orgs_seen,
                "pages_fetched": pages,
                "truncated": self.org_list_truncated,
            },
        )
        return False
