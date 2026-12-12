from __future__ import annotations

from sentry.seer.agent.model_selection import ModelSelection

# Token billing and the rollout flag, which new chats need to start on a pick.
PICK_MODEL_FEATURES = [
    "organizations:token-billed-seer-enabled",
    "organizations:seer-chat-model-selection",
]

# Sentry registers the Seer chat model options empty, and sentry-options-automator sets them.
# Tests that pick a model enable these with override_options.
DEFAULT_CHAT_MODEL_SELECTION: ModelSelection = {"model": "sonnet-5.5", "reasoning_effort": "medium"}

CHAT_MODEL_OPTIONS: dict[str, object] = {
    "seer.chat.models": [
        {
            "alias": alias,
            "label": label,
            "efforts": ["low", "medium", "high", "xhigh", "max"],
            "default_effort": "medium",
        }
        for alias, label in (
            ("opus-5.5", "Opus 5.5"),
            ("sonnet-5.5", "Sonnet 5.5"),
            ("haiku-5.5", "Haiku 5.5"),
        )
    ],
    "seer.chat.default-selection": DEFAULT_CHAT_MODEL_SELECTION,
}

# Opus 6 took over the retired opus-5.5 and accepts fewer efforts.
OPUS_6_REPLACES_OPUS_5_5 = {
    "seer.chat.models": [
        {
            "alias": "opus-6",
            "label": "Opus 6",
            "efforts": ["medium", "high"],
            "default_effort": "high",
            "replaces": ["opus-5.5"],
        },
        {
            "alias": "haiku-5.5",
            "label": "Haiku 5.5",
            "efforts": ["low", "medium"],
            "default_effort": "low",
        },
    ],
    "seer.chat.default-selection": {"model": "haiku-5.5", "reasoning_effort": "low"},
}
