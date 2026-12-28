from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any, cast

from django.urls import reverse

from sentry.auth.exceptions import IdentityNotValid
from sentry.auth.principal import RequestPrincipal
from sentry.integrations.mixins.issues import IssuePayload
from sentry.integrations.models.external_issue import ExternalIssue
from sentry.integrations.source_code_management.issues import SourceCodeIssueIntegration
from sentry.integrations.types import IntegrationIssueConfigField
from sentry.integrations.utils.issue_url import get_issue_url_path
from sentry.models.group import Group
from sentry.shared_integrations.constants import ERR_HTML_RESPONSE
from sentry.shared_integrations.exceptions import (
    ApiError,
    IntegrationConfigurationError,
    IntegrationError,
    IntegrationFormError,
)
from sentry.silo.base import all_silo_function
from sentry.utils.http import absolute_uri

ISSUE_EXTERNAL_KEY_FORMAT = re.compile(r".+:(.+)#(.+)")

ERR_ISSUE_ID_FORMAT = "Use the issue URL, or the format group/project#123."

GITLAB_ISSUE_TITLE_MAX_LENGTH = 255


class GitlabIssuesSpec(SourceCodeIssueIntegration):
    def make_external_key(self, data: Mapping[str, str]) -> str:
        return "{}:{}".format(self.model.metadata["domain_name"], data["key"])

    def get_issue_url(self, key: str) -> str:
        match = ISSUE_EXTERNAL_KEY_FORMAT.match(key)
        assert match is not None
        project, issue_id = match.group(1), match.group(2)
        return "{}/{}/issues/{}".format(self.model.metadata["base_url"], project, issue_id)

    def get_persisted_default_config_fields(self) -> Sequence[str]:
        return ["project"]

    def create_default_repo_choice(self, default_repo: str) -> tuple[str, str]:
        client = self.get_client()
        try:
            # default_repo should be the project_id
            project = client.get_project(default_repo)
        except (ApiError, IdentityNotValid, ValueError) as e:
            if isinstance(e, ApiError) and e.code == 404:
                return ("", "")
            # The project can still exist. Without a value, the form would drop the selection.
            return (default_repo, default_repo)
        return (str(project["id"]), project["name_with_namespace"])

    @all_silo_function
    def get_create_issue_config(
        self, group: Group | None, user: RequestPrincipal, **kwargs: object
    ) -> list[IntegrationIssueConfigField]:
        kwargs["link_referrer"] = "gitlab_integration"
        fields = super().get_create_issue_config(group, user, **kwargs)
        params_obj: object = kwargs.pop("params", dict[str, object]())
        params: Mapping[str, object] = cast(Mapping[str, object], params_obj)

        return [self._get_project_field(group, params, updates_form=False), *fields]

    def _get_search_url(self) -> str:
        return reverse(
            "sentry-extensions-gitlab-search", args=[self.organization.slug, self.model.id]
        )

    def _get_project_field(
        self, group: Group | None, params: Mapping[str, object], *, updates_form: bool
    ) -> IntegrationIssueConfigField:
        return self.get_repository_field(
            group,
            params,
            name="project",
            label="GitLab Project",
            search_url=self._get_search_url(),
            updates_form=updates_form,
        )

    def create_issue(self, data: IssuePayload, **kwargs: object) -> IssuePayload:
        client = self.get_client()

        project_id = data.get("project")

        if not project_id:
            raise IntegrationError("project kwarg must be provided")

        if (title := data.get("title")) is None:
            raise IntegrationFormError({"title": ["Title is required"]})

        if len(title) > GITLAB_ISSUE_TITLE_MAX_LENGTH:
            title = title[: GITLAB_ISSUE_TITLE_MAX_LENGTH - 3] + "..."

        try:
            issue = client.create_issue(
                project=project_id,
                data={"title": title, "description": data["description"]},
            )
            project = client.get_project(project_id)
        except ApiError as e:
            raise IntegrationError(self.message_from_error(e))

        project_and_issue_iid = "{}#{}".format(project["path_with_namespace"], issue["iid"])
        return {
            "key": project_and_issue_iid,
            "title": title,
            "description": issue["description"],
            "url": issue["web_url"],
            "project": project_id,
            "metadata": {"display_name": project_and_issue_iid},
        }

    def after_link_issue(self, external_issue: ExternalIssue, **kwargs: Any) -> None:
        data = kwargs["data"]
        project_id, issue_id = data.get("externalIssue", "").split("#")
        if not (project_id and issue_id):
            raise IntegrationError("Project and Issue id must be provided")

        client = self.get_client()
        comment = data.get("comment")
        if not comment:
            return

        try:
            # GitLab has projects which are equivalent to repos
            client.create_comment(repo=project_id, issue_id=issue_id, data={"body": comment})
        except ApiError as e:
            raise IntegrationError(self.message_from_error(e))

    def get_link_issue_config(
        self, group: Group, **kwargs: Any
    ) -> list[IntegrationIssueConfigField]:
        params = kwargs.pop("params", {})

        return [
            self._get_project_field(group, params, updates_form=True),
            {
                "name": "externalIssue",
                "label": "Issue",
                "default": "",
                "type": "select",
                "url": self._get_search_url(),
                "required": True,
            },
            {
                "name": "comment",
                "label": "Comment",
                "default": "Sentry Issue: [{issue_id}]({url})".format(
                    url=absolute_uri(
                        group.get_absolute_url(params={"referrer": "gitlab_integration"})
                    ),
                    issue_id=group.qualified_short_id,
                ),
                "type": "textarea",
                "required": False,
                "help": ("Leave blank if you don't want to add a comment to the GitLab issue."),
            },
        ]

    def get_issue_link_data(self, url: str) -> dict[str, str]:
        path = get_issue_url_path(url, self.model.metadata["base_url"])
        match = re.fullmatch(r"/(.+?)(?:/-)?/issues/(\d+)", path)
        group = self.model.metadata["domain_name"].partition("/")[2]
        if not match or (group and not match[1].startswith(f"{group}/")):
            raise IntegrationFormError(
                {"externalIssue": "Issue URL does not belong to this installation"}
            )
        return {"externalIssue": f"{match[1]}#{match[2]}"}

    def get_issue(self, issue_id: str | int, **kwargs: object) -> IssuePayload:
        issue_id = cast(str, issue_id)
        project_id, separator, issue_num = issue_id.partition("#")
        if not separator:
            raise IntegrationFormError({"externalIssue": ERR_ISSUE_ID_FORMAT})

        client = self.get_client()

        if not project_id:
            raise IntegrationError("project must be provided")

        if not issue_num:
            raise IntegrationError("issue must be provided")

        try:
            issue = client.get_issue(project_id, issue_num)
            project = client.get_project(project_id)
        except (ApiError, ValueError) as e:
            # Errors the integration's owner has to fix halt instead of failing. That includes
            # the ValueError the response parser raises when GitLab answers with a web page.
            if self.is_broken_integration_error(e):
                message = (
                    ERR_HTML_RESPONSE.format(provider="GitLab")
                    if isinstance(e, ValueError)
                    else self.message_from_error(e)
                )
                raise IntegrationConfigurationError(message) from e
            raise IntegrationError(self.message_from_error(e)) from e

        project_and_issue_iid = "{}#{}".format(project["path_with_namespace"], issue["iid"])
        return {
            "key": project_and_issue_iid,
            "title": issue["title"],
            "description": issue["description"],
            "url": issue["web_url"],
            "project": project_id,
            "metadata": {"display_name": project_and_issue_iid},
        }

    def get_issue_display_name(self, external_issue: ExternalIssue) -> str:
        display_name = external_issue.metadata["display_name"]
        return display_name
