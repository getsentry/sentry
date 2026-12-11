from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Annotated, Any, TypedDict, TypeGuard

from rest_framework import serializers

from sentry import features, options
from sentry.apidocs.descriptions import ApiDescription
from sentry.auth.principal import RequestPrincipal
from sentry.models.organization import Organization
from sentry.users.services.user_option import RpcUserOption, user_option_service

logger = logging.getLogger(__name__)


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

CHAT_MODELS_OPTION = "seer.chat.models"
DEFAULT_CHAT_MODEL_SELECTION_OPTION = "seer.chat.default-selection"


@dataclass(frozen=True)
class SeerModel:
    alias: str
    label: str
    efforts: tuple[str, ...]
    default_effort: str
    # Retired aliases this model took over. Selections stored with one of them run on it.
    replaces: tuple[str, ...]
    # Credits a chat message on this model is expected to use, about the p90.
    # None uses FALLBACK_CHAT_MESSAGE_ESTIMATE.
    credit_estimate: int | None = None


@dataclass(frozen=True)
class SeerModels:
    """The models Seer chat offers, from the seer.chat.models option."""

    models: tuple[SeerModel, ...]
    successors: Mapping[str, SeerModel]

    def get(self, alias: object) -> SeerModel | None:
        return next((model for model in self.models if model.alias == alias), None)

    def resolve(self, selection: object) -> ModelSelection | None:
        """What a stored selection runs on now: its model while chat offers it, else the model
        that replaced its alias. The effort stays when that model accepts it, else it's the
        model's default effort.

        None when chat neither offers nor replaced the model.
        """
        if not isinstance(selection, Mapping):
            return None
        alias = selection.get("model")
        model = self.get(alias)
        if model is None and isinstance(alias, str):
            model = self.successors.get(alias)
        if model is None:
            return None
        effort = selection.get("reasoning_effort")
        return {
            "model": model.alias,
            "reasoning_effort": effort if effort in model.efforts else model.default_effort,
        }

    def replacement(self, selection: object) -> ModelSelection | None:
        """What a stored selection runs on from now when chat retired its model or effort, else
        None."""
        current = self.resolve(selection)
        return current if current != selection else None


def _is_str_list(value: object) -> TypeGuard[Sequence[str]]:
    # A string is a sequence of its characters, so it doesn't count.
    return (
        isinstance(value, Sequence)
        and not isinstance(value, str)
        and all(isinstance(item, str) for item in value)
    )


def _parse_seer_model(entry: object) -> SeerModel | None:
    if not isinstance(entry, Mapping):
        return None
    alias = entry.get("alias")
    label = entry.get("label")
    efforts = entry.get("efforts")
    default_effort = entry.get("default_effort")
    # The automator's YAML reads `replaces:` with nothing under it as None.
    replaces = entry.get("replaces") or []
    if not isinstance(alias, str) or not isinstance(label, str) or not _is_str_list(replaces):
        return None
    if not _is_str_list(efforts) or not set(efforts) <= set(REASONING_EFFORTS):
        return None
    # This also rejects an entry without efforts.
    if not isinstance(default_effort, str) or default_effort not in efforts:
        return None
    credit_estimate = entry.get("credit_estimate")
    if credit_estimate is not None and (
        isinstance(credit_estimate, bool)
        or not isinstance(credit_estimate, int)
        or credit_estimate <= 0
    ):
        logger.error(
            "seer.chat_models.invalid_credit_estimate",
            extra={"alias": alias, "option": CHAT_MODELS_OPTION},
        )
        credit_estimate = None
    return SeerModel(
        alias=alias,
        label=label,
        efforts=tuple(efforts),
        default_effort=default_effort,
        replaces=tuple(replaces),
        credit_estimate=credit_estimate,
    )


def _parse_seer_models(entries: object) -> SeerModels:
    models: dict[str, SeerModel] = {}
    for entry in entries if isinstance(entries, Sequence) else ():
        model = _parse_seer_model(entry)
        if model is None or model.alias in models:
            # Chat keeps offering the valid models, so one bad entry doesn't take it down.
            logger.error(
                "seer.chat_models.invalid_entry",
                extra={"entry": entry, "option": CHAT_MODELS_OPTION},
            )
            continue
        models[model.alias] = model
    successors: dict[str, SeerModel] = {}
    for model in models.values():
        for retired in model.replaces:
            # An offered model stays itself, so nothing replaces it.
            if retired in models:
                continue
            if successors.setdefault(retired, model) is not model:
                logger.error(
                    "seer.chat_models.duplicate_successor",
                    extra={"alias": retired, "option": CHAT_MODELS_OPTION},
                )
    return SeerModels(models=tuple(models.values()), successors=successors)


def _resolve_default_selection(seer_models: SeerModels, stored: object) -> ModelSelection | None:
    if not seer_models.models:
        return None
    selection = seer_models.resolve(stored)
    if selection is not None:
        return selection
    if stored:
        logger.error(
            "seer.chat_models.default_not_offered",
            extra={"option": DEFAULT_CHAT_MODEL_SELECTION_OPTION},
        )
    first = seer_models.models[0]
    return {"model": first.alias, "reasoning_effort": first.default_effort}


@dataclass(frozen=True)
class _ParsedChatModelOptions:
    raw_models: object
    raw_default: object
    seer_models: SeerModels
    default_selection: ModelSelection | None


# Chat requests and polls read both options all the time, so we parse them only when they change.
# That also reports each configuration mistake once per process rather than on every read.
_parsed_chat_model_options: _ParsedChatModelOptions | None = None


def _get_parsed_chat_model_options() -> _ParsedChatModelOptions:
    global _parsed_chat_model_options
    raw_models = options.get(CHAT_MODELS_OPTION)
    raw_default = options.get(DEFAULT_CHAT_MODEL_SELECTION_OPTION)
    parsed = _parsed_chat_model_options
    if parsed is None or parsed.raw_models != raw_models or parsed.raw_default != raw_default:
        seer_models = _parse_seer_models(raw_models)
        parsed = _ParsedChatModelOptions(
            raw_models=raw_models,
            raw_default=raw_default,
            seer_models=seer_models,
            default_selection=_resolve_default_selection(seer_models, raw_default),
        )
        _parsed_chat_model_options = parsed
    return parsed


def get_seer_models() -> SeerModels:
    """The models Seer chat offers. Seer rejects aliases it doesn't know, so the option lists a
    model only after Seer accepts it. Without any, nobody picks the chat model."""
    return _get_parsed_chat_model_options().seer_models


def get_default_chat_model_selection() -> ModelSelection | None:
    """What chats and Slack conversations run on until the organization sets its own default.

    The first offered model at its default effort when the option is unset or names a model
    chat neither offers nor replaced, and None when chat offers no models.
    """
    selection = _get_parsed_chat_model_options().default_selection
    # A copy, so a caller can't change the cached selection.
    return None if selection is None else selection.copy()


# An organization option holding the ModelSelection that its chats and Slack conversations run
# on when nobody picked one.
ORG_DEFAULT_CHAT_MODEL_SELECTION_OPTION = "sentry:seer_default_chat_model_selection"

# The SeerAgentRun.source of the runs that are chats: Seer chat in Sentry, which starts runs
# without a category, and Slack threads. Only chats run on a picked model. Other runs, including
# the ones a chat spawns, keep the model their feature chooses. SeerAgentClient.start_run warns
# about an empty source because every other caller must set a category, or its runs count as
# chats here.
CHAT_RUN_SOURCES = frozenset({"", "slack_thread"})

# A UserOption scoped to the organization, holding the user's last ModelSelection there.
LAST_CHAT_MODEL_SELECTION_KEY = "seer_chat_model_selection"


def offers_chat_models(organization: Organization, actor: RequestPrincipal | None) -> bool:
    """Whether the organization's chats run on models it picks at all.

    Token-billed organizations pay for the model, so only they pick it. An empty
    seer.chat.models turns picking off without touching token billing.
    """
    return features.has(
        "organizations:token-billed-seer-enabled", organization, actor=actor
    ) and bool(get_seer_models().models)


def can_pick_chat_model(organization: Organization, actor: RequestPrincipal | None) -> bool:
    """Whether the organization's new chats start on a model it picks, which the rollout flag
    also turns off."""
    return offers_chat_models(organization, actor) and features.has(
        "organizations:seer-chat-model-selection", organization, actor=actor
    )


class ModelSelectionSerializer(serializers.Serializer):
    model = serializers.CharField(max_length=64, help_text="A model alias, e.g. 'sonnet-5.5'.")
    reasoning_effort = serializers.ChoiceField(choices=REASONING_EFFORTS)

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        # A partial update, such as the organization details endpoint's, skips the required
        # check on our fields, so we check that both are there.
        missing = {
            field: "This field is required."
            for field in ("model", "reasoning_effort")
            if field not in attrs
        }
        if missing:
            raise serializers.ValidationError(missing)
        model = attrs["model"]
        effort = attrs["reasoning_effort"]
        seer_model = get_seer_models().get(model)
        if seer_model is None:
            raise serializers.ValidationError({"model": f"Seer chat doesn't offer '{model}'."})
        if effort not in seer_model.efforts:
            raise serializers.ValidationError(
                {"reasoning_effort": f"'{model}' doesn't support {effort} effort."}
            )
        return attrs


def get_org_set_chat_model_selection(organization: Organization) -> ModelSelection | None:
    """The default the organization set for its chats and Slack conversations, as it runs now.

    None when the organization follows get_default_chat_model_selection: it never set one,
    cleared it, or set a model chat neither offers nor replaced.
    """
    return get_seer_models().resolve(
        organization.get_option(ORG_DEFAULT_CHAT_MODEL_SELECTION_OPTION)
    )


def get_org_default_chat_model_selection(organization: Organization) -> ModelSelection | None:
    """The model and effort the organization runs chats and Slack conversations on by default.

    The default from get_default_chat_model_selection when the organization hasn't set one, or
    when chat neither offers nor replaced its model. None when chat offers no models.
    """
    return get_org_set_chat_model_selection(organization) or get_default_chat_model_selection()


def _get_stored_last_picks(organization_id: int, user_id: int) -> list[RpcUserOption]:
    return user_option_service.get_many(
        filter={
            "user_ids": [user_id],
            "organization_id": organization_id,
            "keys": [LAST_CHAT_MODEL_SELECTION_KEY],
        }
    )


def get_last_chat_model_selection(organization_id: int, user_id: int) -> ModelSelection | None:
    """The model and effort the user last picked in the organization, moved to the model that
    replaced it if chat retired it.

    None when there is no last pick, or when chat neither offers nor replaced its model.
    """
    stored = _get_stored_last_picks(organization_id, user_id)
    if not stored:
        return None
    return get_seer_models().resolve(stored[0].value)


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
    stored = _get_stored_last_picks(organization_id, user_id)
    if stored:
        user_option_service.delete_options(option_ids=[option.id for option in stored])


def get_chat_model_selection(organization: Organization, user_id: int) -> ModelSelection | None:
    """The model and effort the user's next chat in the organization starts on: the user's last
    pick there, else the organization's default. None when chat offers no models."""
    last_pick = get_last_chat_model_selection(organization.id, user_id)
    return last_pick or get_org_default_chat_model_selection(organization)


def get_starting_chat_model_selection(
    organization: Organization, user_id: int | None
) -> ModelSelection | None:
    """What a new chat starts on: the user's last pick, else the organization's default."""
    if user_id is not None:
        try:
            return get_chat_model_selection(organization, user_id)
        except Exception:
            # The pick only chooses the model, so a control silo outage shouldn't fail the
            # message.
            logger.exception(
                "seer.agent_chat.read_model_selection_failed",
                extra={"organization_id": organization.id, "user_id": user_id},
            )
    return get_org_default_chat_model_selection(organization)
