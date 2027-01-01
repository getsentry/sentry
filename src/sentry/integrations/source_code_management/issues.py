from __future__ import annotations

from abc import ABC
from collections.abc import Mapping

from sentry.integrations.mixins.issues import IssueBasicIntegration
from sentry.integrations.source_code_management.repository import BaseRepositoryIntegration
from sentry.integrations.types import IntegrationIssueConfigField
from sentry.models.group import Group


class SourceCodeIssueIntegration(IssueBasicIntegration, BaseRepositoryIntegration, ABC):
    def get_repository_field(
        self,
        group: Group | None,
        params: Mapping[str, object],
        *,
        name: str,
        label: str,
        search_url: str,
        updates_form: bool,
    ) -> IntegrationIssueConfigField:
        """
        Build the repository select of the create and link issue forms.

        Listing repositories can take many provider requests, so the field carries only the
        selected or saved repository. The form opens right away, then loads and searches the
        other repositories through `search_url`, a `SourceCodeSearchEndpoint`.
        """
        defaults = self.get_project_defaults(group.project_id) if group else {}
        selected = params.get(name) or defaults.get(name)

        default = ""
        choices: list[tuple[str, str]] = []
        if selected:
            choice = self.create_default_repo_choice(str(selected))
            # The value is empty when the provider can't find the repository.
            if choice[0]:
                default = choice[0]
                choices = [choice]

        return {
            "name": name,
            "label": label,
            "type": "select",
            "default": default,
            "choices": choices,
            "url": search_url,
            "updatesForm": updates_form,
            "required": True,
            "prefetch": True,
        }

    # TODO(saif): Make private and move all usages over to `get_defaults`
    def get_project_defaults(self, project_id: int | str) -> dict[str, str]:
        if not self.org_integration:
            return {}

        return self.org_integration.config.get("project_issue_defaults", {}).get(
            str(project_id), {}
        )

    def create_default_repo_choice(self, default_repo: str) -> tuple[str, str]:
        """
        Helper method for get_repository_field
        Returns the choice for the selected or saved repo as a (value, label) tuple
        """
        return (default_repo, default_repo)
