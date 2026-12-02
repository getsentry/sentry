import pytest

from sentry.ai_monitoring.prompt_cache import (
    ANTHROPIC,
    GEMINI,
    OPENAI,
    Call,
    GroupKey,
    analyze,
    cache_policy,
)
from sentry.relay.config.ai_model_costs import AIModelMetadataConfig

CLAUDE = "claude-sonnet-4"
GPT = "gpt-5"
CONFIG: AIModelMetadataConfig = {
    "version": 1,
    "models": {
        CLAUDE: {
            "costs": {
                "inputPerToken": 3e-6,
                "outputPerToken": 15e-6,
                "outputReasoningPerToken": 0.0,
                "inputCachedPerToken": 3e-7,
                "inputCacheWritePerToken": 3.75e-6,
            }
        },
        GPT: {
            "costs": {
                "inputPerToken": 1.25e-6,
                "outputPerToken": 10e-6,
                "outputReasoningPerToken": 0.0,
                "inputCachedPerToken": 1.25e-7,
                "inputCacheWritePerToken": 0.0,
            }
        },
    },
}
CLAUDE_KEY = GroupKey(
    provider="anthropic", model=CLAUDE, agent="support", code_file_path=None, code_function=None
)
GPT_KEY = GroupKey(
    provider="openai", model=GPT, agent=None, code_file_path=None, code_function=None
)


def call(
    start: float,
    *,
    read: float = 0,
    write: float = 0,
    uncached: float = 0,
    key: GroupKey = CLAUDE_KEY,
    conversation: str = "conversation-a",
) -> Call:
    return Call(
        conversation_id=conversation,
        project_id=1,
        start=start,
        key=key,
        input_tokens=read + write + uncached,
        cache_read_tokens=read,
        cache_write_tokens=write,
    )


@pytest.mark.parametrize(
    ("provider", "model", "policy"),
    [
        ("anthropic", "claude-opus-4-5", ANTHROPIC),
        ("aws.bedrock", "us.anthropic.claude-sonnet-4", ANTHROPIC),
        ("openai", "gpt-5", OPENAI),
        (None, "openai/o3-mini", OPENAI),
        ("gcp.vertex_ai", "gemini-2.5-pro", GEMINI),
        (None, "llama-3", None),
    ],
)
def test_cache_policy(provider: str | None, model: str, policy: object) -> None:
    assert cache_policy(provider, model) == policy


def test_expired_rewrite_is_waste_that_warming_recovers() -> None:
    group = analyze([call(0, write=100_000), call(600, write=100_000)], CONFIG).groups[CLAUDE_KEY]

    assert group.expired_rewrites == 1
    assert group.wasted == pytest.approx(100_000 * (3.75e-6 - 3e-7))
    # Two pings keep a 5 minute entry alive across a 10 minute gap.
    assert group.warming_cost == pytest.approx(2 * 100_000 * 3e-7)
    assert group.warming_savings == pytest.approx(group.wasted - group.warming_cost)
    # A one hour entry would have been read instead, at a higher price for the first write.
    assert group.extended_ttl_savings == pytest.approx(
        100_000 * (3.75e-6 - 3e-7) - 100_000 * (6e-6 - 3.75e-6)
    )
    assert group.wasted_by_conversation == {("conversation-a", 1): pytest.approx(group.wasted)}


def test_extended_ttl_pays_off_with_many_rewrites() -> None:
    calls = [call(index * 600, write=100_000) for index in range(6)]
    group = analyze(calls, CONFIG).groups[CLAUDE_KEY]

    benefit = 5 * 100_000 * (3.75e-6 - 3e-7)
    # Only the first write remains with a one hour lifetime.
    cost = 100_000 * (6e-6 - 3.75e-6)
    assert group.extended_ttl_savings == pytest.approx(benefit - cost)


def test_read_within_ttl_is_not_waste() -> None:
    group = analyze([call(0, write=100_000), call(60, read=100_000, write=500)], CONFIG).groups[
        CLAUDE_KEY
    ]

    assert group.wasted == 0
    assert group.calls == 2


def test_rewrite_within_ttl_is_a_prefix_change() -> None:
    group = analyze([call(0, write=100_000), call(60, read=5_000, write=80_000)], CONFIG).groups[
        CLAUDE_KEY
    ]

    assert group.expired_rewrites == 0
    assert group.prefix_changes == 1
    assert group.prefix_change_cost == pytest.approx(80_000 * (3.75e-6 - 3e-7))
    assert group.warming_savings == 0


def test_small_prefix_is_ignored() -> None:
    group = analyze([call(0, write=2_000), call(600, write=2_000)], CONFIG).groups[CLAUDE_KEY]

    assert group.wasted == 0


def test_gap_past_horizon_is_waste_without_warming() -> None:
    group = analyze([call(0, write=100_000), call(3 * 3600, write=100_000)], CONFIG).groups[
        CLAUDE_KEY
    ]

    assert group.expired_rewrites == 1
    assert group.wasted > 0
    assert group.warming_cost == 0
    assert group.warming_savings == 0
    # A one hour entry would also have expired, so its higher write price buys nothing.
    assert group.extended_ttl_savings == 0


def test_read_after_long_gap_infers_extended_ttl() -> None:
    calls = [
        call(0, write=100_000),
        call(900, read=100_000, write=1_000),
        call(900 + 3900, write=101_000),
    ]
    group = analyze(calls, CONFIG).groups[CLAUDE_KEY]

    assert group.expired_rewrites == 1
    # One hour writes cost twice the input price.
    assert group.wasted == pytest.approx(101_000 * (6e-6 - 3e-7))
    assert group.warming_cost == pytest.approx(101_000 * 3e-7)
    assert group.extended_ttl_cost == 0


def test_implicit_cache_miss_is_priced_at_input() -> None:
    calls = [call(0, uncached=50_000, key=GPT_KEY), call(3600, uncached=51_000, key=GPT_KEY)]
    group = analyze(calls, CONFIG).groups[GPT_KEY]

    assert group.wasted == pytest.approx(50_000 * (1.25e-6 - 1.25e-7))
    assert group.warming_cost == pytest.approx(2 * 50_000 * 1.25e-7)
    # A 12 hour lifetime writes the uncached prompt at 2.5x input, except the prefix it would read.
    assert group.extended_ttl_cost == pytest.approx(51_000 * (2.5 * 1.25e-6 - 1.25e-6))
    assert group.extended_ttl_savings == 0


def test_extended_ttl_benefit_goes_to_the_call_site_that_left_the_prefix_cached() -> None:
    writer = GroupKey(
        provider="anthropic",
        model=CLAUDE,
        agent="support",
        code_file_path="agents/plan.py",
        code_function="plan",
    )
    reader = GroupKey(
        provider="anthropic",
        model=CLAUDE,
        agent="support",
        code_file_path="agents/reply.py",
        code_function="reply",
    )
    analysis = analyze(
        [call(0, write=100_000, key=writer), call(600, write=100_000, key=reader)], CONFIG
    )

    assert analysis.groups[writer].extended_ttl_savings == pytest.approx(
        100_000 * (3.75e-6 - 3e-7) - 100_000 * (6e-6 - 3.75e-6)
    )
    assert analysis.groups[reader].wasted == pytest.approx(100_000 * (3.75e-6 - 3e-7))
    assert analysis.groups[reader].extended_ttl_savings == 0


def test_explicit_cache_uncached_tail_is_not_a_miss() -> None:
    group = analyze([call(0, write=10_000), call(600, uncached=60_000)], CONFIG).groups[CLAUDE_KEY]

    assert group.wasted == 0


def test_conversations_and_agents_are_replayed_separately() -> None:
    other_agent = GroupKey(
        provider="anthropic", model=CLAUDE, agent="titles", code_file_path=None, code_function=None
    )
    calls = [
        call(0, write=100_000),
        call(30, write=100_000, key=other_agent),
        call(60, read=100_000),
        call(90, write=100_000, conversation="conversation-b"),
    ]
    analysis = analyze(calls, CONFIG)

    assert analysis.groups[CLAUDE_KEY].wasted == 0
    assert analysis.groups[other_agent].wasted == 0
    assert analysis.groups[CLAUDE_KEY].conversations == {"conversation-a", "conversation-b"}


def test_unsupported_and_unpriced_calls_are_counted() -> None:
    gemini = GroupKey(
        provider="gcp.gemini",
        model="gemini-2.5-pro",
        agent=None,
        code_file_path=None,
        code_function=None,
    )
    unpriced = GroupKey(
        provider="anthropic",
        model="claude-unknown",
        agent=None,
        code_file_path=None,
        code_function=None,
    )
    analysis = analyze(
        [call(0, write=100_000, key=gemini), call(0, write=100_000, key=unpriced)], CONFIG
    )

    assert analysis.unsupported_calls == 1
    assert analysis.unpriced_calls == 1
    assert gemini not in analysis.groups
    assert analysis.groups[unpriced].wasted == 0
