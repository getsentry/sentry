from collections.abc import Sequence
from typing import TypedDict

from django.db.models.query import QuerySet

from sentry.integrations.types import MONITORING_PROVIDERS
from sentry.models.promptsactivity import PromptsActivity


class _PromptConfig(TypedDict):
    required_fields: list[str]


DEFAULT_PROMPTS: dict[str, _PromptConfig] = {
    "alert_stream": {"required_fields": ["organization_id"]},
    "data_consent_banner": {"required_fields": ["organization_id"]},
    "data_consent_priority": {"required_fields": ["organization_id"]},
    "github_missing_members": {"required_fields": ["organization_id"]},
    "issue_android_tombstones_onboarding": {"required_fields": ["organization_id", "project_id"]},
    "issue_feedback_hidden": {"required_fields": ["organization_id", "project_id"]},
    "issue_metrickit_hang_flamegraph_onboarding": {
        "required_fields": ["organization_id", "project_id"]
    },
    "issue_priority": {"required_fields": ["organization_id"]},
    "issue_replay_inline_onboarding": {"required_fields": ["organization_id", "project_id"]},
    "metric_alert_ignore_archived_issues": {"required_fields": ["organization_id", "project_id"]},
    "releases": {"required_fields": ["organization_id", "project_id"]},
    "seer_autofix_setup_acknowledged": {"required_fields": ["organization_id"]},
    "seer_autofix_sw_notification": {"required_fields": ["organization_id"]},
    "seer_top_up_requested": {"required_fields": ["organization_id"]},
    "stacktrace_link": {"required_fields": ["organization_id", "project_id"]},
    "user_snooze_deprecation": {"required_fields": ["organization_id", "project_id"]},
    "workflow_engine_onboarding_banner": {"required_fields": ["organization_id"]},
}


class PromptsConfig:
    """
    Used to configure available 'prompts' (frontend modals or UI that may be
    dismissed or have some other action recorded about it). This config
    declares what prompts are available And what fields may be required.

    required_fields available: [organization_id, project_id]
    """

    def __init__(self, prompts: dict[str, _PromptConfig]):
        self.prompts = prompts

    def add(self, name: str, config: _PromptConfig) -> None:
        if self.has(name):
            raise Exception(f"Prompt key {name} is already in use")
        if "required_fields" not in config:
            raise Exception("'required_fields' must be present in the config dict")

        self.prompts[name] = config

    def has(self, name: str) -> bool:
        return name in self.prompts

    def get(self, name: str) -> _PromptConfig:
        return self.prompts[name]

    def required_fields(self, name: str) -> list[str]:
        return self.prompts[name]["required_fields"]


def seer_monitoring_provider_dont_ask_feature(provider_type: str) -> str:
    return f"seer_dont_ask_{provider_type}"


prompt_config = PromptsConfig(DEFAULT_PROMPTS)

# Dynamically register "don't ask again" dismissals for connecting monitoring providers to Seer.
for provider_type in MONITORING_PROVIDERS:
    prompt_config.add(
        seer_monitoring_provider_dont_ask_feature(provider_type),
        {"required_fields": ["organization_id"]},
    )


def get_prompt_activities_for_user(
    organization_ids: Sequence[int], user_id: int, features: Sequence[str]
) -> QuerySet[PromptsActivity]:
    return PromptsActivity.objects.filter(
        organization_id__in=organization_ids, feature__in=features, user_id=user_id
    )
