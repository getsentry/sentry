from __future__ import annotations

from collections.abc import Mapping
from typing import Annotated, Any, TypedDict

from rest_framework import serializers

from sentry import features
from sentry.apidocs.descriptions import ApiDescription
from sentry.auth.principal import RequestPrincipal
from sentry.models.organization import Organization
from sentry.users.services.user_option import user_option_service


class ModelSelection(TypedDict):
    """The model alias and reasoning effort a chat message runs on.

    Seer applies it from the message that carries it, ahead of intelligence_level and
    reasoning_effort.
    """

    model: Annotated[str, ApiDescription("Model alias, e.g. sonnet-5.5")]
    reasoning_effort: Annotated[
        str, ApiDescription("Reasoning effort: low, medium, high, xhigh or max")
    ]


REASONING_EFFORTS = ("low", "medium", "high", "xhigh", "max")

# The models Seer chat offers, each with the efforts it supports. The frontend keeps the same
# models with their labels and default efforts in static/app/views/seerExplorer/chatModels.tsx.
# Seer rejects aliases it doesn't know, so a model goes here only after Seer accepts it. We
# reject picks that aren't listed here, so add a model here before the frontend offers it, and
# remove it here only after the frontend stops offering it.
CHAT_MODEL_EFFORTS: dict[str, tuple[str, ...]] = {
    "opus-5.5": REASONING_EFFORTS,
    "sonnet-5.5": REASONING_EFFORTS,
    "haiku-5.5": REASONING_EFFORTS,
}

# What chats and Slack conversations run on until the organization sets its own default.
DEFAULT_CHAT_MODEL_SELECTION: ModelSelection = {
    "model": "sonnet-5.5",
    "reasoning_effort": "medium",
}

# An organization option holding the ModelSelection that its chats and Slack conversations run
# on when nobody picked one.
ORG_DEFAULT_CHAT_MODEL_SELECTION_OPTION = "sentry:seer_default_chat_model_selection"

# The SeerAgentRun.source of the runs that are chats: Seer chat in Sentry, which starts runs
# without a category, and Slack threads. Only chats run on a picked model. Other runs, including
# the ones a chat spawns, keep the model their feature chooses.
CHAT_RUN_SOURCES = frozenset({"", "slack_thread"})

# A UserOption scoped to the organization, holding the user's last ModelSelection there.
LAST_CHAT_MODEL_SELECTION_KEY = "seer_chat_model_selection"


def can_pick_chat_model(organization: Organization, actor: RequestPrincipal | None) -> bool:
    """Whether the organization's new chats start on a model it picks.

    Token-billed organizations pay for the model, so only they pick it. The rollout flag lets us
    turn picking off without touching token billing.
    """
    if not features.has("organizations:token-billed-seer-enabled", organization, actor=actor):
        return False
    return features.has("organizations:seer-chat-model-selection", organization, actor=actor)


class ModelSelectionSerializer(serializers.Serializer):
    model = serializers.CharField(max_length=64, help_text="A model alias, e.g. 'sonnet-5.5'.")
    reasoning_effort = serializers.ChoiceField(choices=REASONING_EFFORTS)

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        model = attrs["model"]
        effort = attrs["reasoning_effort"]
        supported_efforts = CHAT_MODEL_EFFORTS.get(model)
        if supported_efforts is None:
            raise serializers.ValidationError({"model": f"Seer chat doesn't offer '{model}'."})
        if effort not in supported_efforts:
            raise serializers.ValidationError(
                {"reasoning_effort": f"'{model}' doesn't support {effort} effort."}
            )
        return attrs


def is_offered_chat_model_selection(selection: Mapping[str, object]) -> bool:
    model = selection.get("model")
    if not isinstance(model, str):
        return False
    return selection.get("reasoning_effort") in CHAT_MODEL_EFFORTS.get(model, ())


def _offered_or_none(value: object) -> ModelSelection | None:
    if not isinstance(value, dict) or not is_offered_chat_model_selection(value):
        return None
    return {"model": value["model"], "reasoning_effort": value["reasoning_effort"]}


def get_org_default_chat_model_selection(organization: Organization) -> ModelSelection:
    """The model and effort the organization runs chats and Slack conversations on by default.

    DEFAULT_CHAT_MODEL_SELECTION when the organization hasn't set one, or when chat no longer
    offers it.
    """
    stored = organization.get_option(ORG_DEFAULT_CHAT_MODEL_SELECTION_OPTION)
    return _offered_or_none(stored) or DEFAULT_CHAT_MODEL_SELECTION


def get_last_chat_model_selection(organization_id: int, user_id: int) -> ModelSelection | None:
    """The model and effort the user last chatted with in the organization.

    None when there is no last pick, or when chat no longer offers it.
    """
    options = user_option_service.get_many(
        filter={
            "user_ids": [user_id],
            "organization_id": organization_id,
            "keys": [LAST_CHAT_MODEL_SELECTION_KEY],
        }
    )
    if not options:
        return None
    return _offered_or_none(options[0].value)


def set_last_chat_model_selection(
    organization_id: int, user_id: int, selection: ModelSelection | None
) -> None:
    """Store the user's pick in the organization, or clear it with None so their new chats
    start on the default again."""
    if selection is not None:
        user_option_service.set_option(
            user_id=user_id,
            organization_id=organization_id,
            key=LAST_CHAT_MODEL_SELECTION_KEY,
            value=selection,
        )
        return
    options = user_option_service.get_many(
        filter={
            "user_ids": [user_id],
            "organization_id": organization_id,
            "keys": [LAST_CHAT_MODEL_SELECTION_KEY],
        }
    )
    if options:
        user_option_service.delete_options(option_ids=[option.id for option in options])


def get_chat_model_selection(organization: Organization, user_id: int) -> ModelSelection:
    """The model and effort the user's next chat in the organization starts on: the user's last
    pick there, else the organization's default."""
    last_pick = get_last_chat_model_selection(organization.id, user_id)
    return last_pick or get_org_default_chat_model_selection(organization)
