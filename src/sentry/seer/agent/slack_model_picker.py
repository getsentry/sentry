from __future__ import annotations

from collections.abc import Sequence

from sentry.integrations.slack.message_builder.help import get_slash_command
from sentry.models.organization import Organization
from sentry.seer.agent.model_selection import (
    ModelSelection,
    SeerModel,
    get_last_chat_model_selection,
    get_org_default_chat_model_selection,
    get_seer_models,
)

SEER_MODEL_CURRENT_MESSAGE = "New Seer Agent threads in `{slug}` run on {current}, {source}."
SEER_MODEL_INVALID_MESSAGE = (
    "Seer can't run that model. Type `{slash_command} model` to see the models you can use."
)
SEER_MODEL_INVALID_EFFORT_MESSAGE = (
    "Seer can't run that model at that effort. Type `{slash_command} model` to see the efforts "
    "each model offers."
)
SEER_MODEL_AMBIGUOUS_PREFIX = "More than one model matches that name: "
SEER_MODEL_AMBIGUOUS_MESSAGE = (
    SEER_MODEL_AMBIGUOUS_PREFIX + "{aliases}. Type more of the name to choose one."
)
SEER_MODEL_USAGE_MESSAGE = (
    "Type `{slash_command} model <model> [effort]` to choose one, or "
    "`{slash_command} model default` to use the org default. Part of a model's name is enough "
    "when only one model matches it. Your choice also applies to new Seer chats in Sentry."
)


def find_seer_models(name: str) -> list[SeerModel]:
    """The model with this alias, else every model whose alias contains it."""
    seer_models = get_seer_models()
    exact = seer_models.get(name)
    if exact is not None:
        return [exact]
    return [seer_model for seer_model in seer_models.models if name in seer_model.alias.lower()]


def parse_selection(args: Sequence[str]) -> ModelSelection | None:
    """The model and effort `/sentry model <model> [effort]` names, or None when Seer chat
    doesn't offer them or the name matches several models. Without an effort, the model's default
    effort."""
    if len(args) > 2:
        return None
    matches = find_seer_models(args[0])
    if len(matches) != 1:
        return None
    seer_model = matches[0]
    effort = args[1] if len(args) == 2 else seer_model.default_effort
    if effort not in seer_model.efforts:
        return None
    return {"model": seer_model.alias, "reasoning_effort": effort}


def describe_invalid_selection(args: Sequence[str], is_staging: bool) -> str:
    """Why `parse_selection` refused these args: a name several models match, an effort the model
    doesn't offer, or the model."""
    slash_command = get_slash_command(is_staging)
    matches = find_seer_models(args[0])
    if len(matches) > 1 and len(args) <= 2:
        aliases = ", ".join(f"`{seer_model.alias}`" for seer_model in matches)
        return SEER_MODEL_AMBIGUOUS_MESSAGE.format(aliases=aliases)
    if len(args) == 2 and matches and args[1] not in matches[0].efforts:
        return SEER_MODEL_INVALID_EFFORT_MESSAGE.format(slash_command=slash_command)
    return SEER_MODEL_INVALID_MESSAGE.format(slash_command=slash_command)


def describe_selection(selection: ModelSelection | None) -> str:
    if selection is None:
        return "Seer's default model"
    seer_model = get_seer_models().get(selection["model"])
    label = seer_model.label if seer_model is not None else selection["model"]
    return f"*{label}* at {selection['reasoning_effort']} effort"


def describe_seer_models(organization: Organization, user_id: int, is_staging: bool) -> str:
    """The reply to `/sentry model`: what new threads run on, and the models to offer."""
    last_pick = get_last_chat_model_selection(organization.id, user_id)
    current = last_pick or get_org_default_chat_model_selection(organization)
    lines = [
        SEER_MODEL_CURRENT_MESSAGE.format(
            slug=organization.slug,
            current=describe_selection(current),
            source="your choice" if last_pick is not None else "the org default",
        ),
        "",
    ]
    for seer_model in get_seer_models().models:
        efforts = ", ".join(
            f"{effort} (default)" if effort == seer_model.default_effort else effort
            for effort in seer_model.efforts
        )
        lines.append(f"• `{seer_model.alias}` {seer_model.label}: {efforts}")
    lines += ["", SEER_MODEL_USAGE_MESSAGE.format(slash_command=get_slash_command(is_staging))]
    return "\n".join(lines)
