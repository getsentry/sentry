"""Estimate what expired or rewritten LLM prompt caches cost, and where keeping them warm pays.

Each conversation's LLM calls are replayed in start order. When the gap between two calls
outlives the provider's cache lifetime and the later call writes most of the earlier prefix
again, the difference between the write price and the read price is wasted. Keeping that
prefix warm costs one cache read of it per ping until the next call. A rewrite inside the
lifetime means the prefix itself changed, which warming cannot fix.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import timedelta

from sentry.ai_monitoring.utils import model_costs
from sentry.relay.config.ai_model_costs import AIModelMetadataConfig

# Smaller prefixes cost too little to be worth warming, and some models do not cache them.
MIN_PREFIX_TOKENS = 4_096
# Share of the earlier prefix the next call has to write again to count as a rewrite.
MIN_REWRITE_SHARE = 0.5
# Gaps longer than this are new sessions, not something worth keeping a cache warm for.
WARMING_HORIZON = timedelta(hours=2)
# A ping has to land before the entry expires, so it goes out this long before the lifetime ends.
WARMING_MARGIN = timedelta(seconds=30)
# A rewrite this large that read almost nothing, inside the lifetime, means the prefix changed.
PREFIX_CHANGE_MIN_WRITE_TOKENS = 50_000
PREFIX_CHANGE_MAX_READ_TOKENS = 20_000


@dataclass(frozen=True)
class CachePolicy:
    """How a provider caches prompt prefixes and what a longer lifetime costs."""

    ttl: timedelta
    # Whether the provider caches the whole prompt by itself. Without it, tokens after the
    # caller's last cache breakpoint are left uncached on purpose and are not misses.
    implicit: bool
    extended_ttl: timedelta | None = None
    # Price of an extended-lifetime write, as a multiple of the uncached input price.
    extended_write_multiplier: float | None = None
    # Whether a request that only reads the prefix reliably keeps it cached.
    warmable: bool = True


# Anthropic: writes live 5 minutes and 1 hour writes cost 2x input. Every read refreshes the
# lifetime. https://platform.claude.com/docs/en/build-with-claude/prompt-caching
ANTHROPIC = CachePolicy(
    ttl=timedelta(minutes=5),
    implicit=False,
    extended_ttl=timedelta(hours=1),
    extended_write_multiplier=2.0,
)
# OpenAI: GPT-5.6 and later default to a 30 minute lifetime and offer 12 hours at 2.5x input.
# Earlier models keep extended retention entries for around 30 minutes.
# https://platform.openai.com/docs/guides/prompt-caching#cache-lifetime
OPENAI = CachePolicy(
    ttl=timedelta(minutes=30),
    implicit=True,
    extended_ttl=timedelta(hours=12),
    extended_write_multiplier=2.5,
)
# Gemini: implicit caching is best effort with no guaranteed retention, and keep-alive
# requests do not guarantee a prefix stays cached.
# https://ai.google.dev/gemini-api/docs/caching#implicit-caching
GEMINI = CachePolicy(ttl=timedelta(minutes=5), implicit=True, warmable=False)

POLICIES_BY_PROVIDER: dict[str, CachePolicy] = {
    "anthropic": ANTHROPIC,
    "openai": OPENAI,
    "azure.ai.openai": OPENAI,
    "gcp.gemini": GEMINI,
    "gcp.vertex_ai": GEMINI,
    "gcp.gen_ai": GEMINI,
}

# Gateways and clouds such as Bedrock report their own provider name, so fall back to the model.
_POLICIES_BY_MODEL: tuple[tuple[re.Pattern[str], CachePolicy], ...] = (
    (re.compile(r"claude"), ANTHROPIC),
    (re.compile(r"gpt|(?:^|[/:.])o\d"), OPENAI),
    (re.compile(r"gemini"), GEMINI),
)


def cache_policy(provider: str | None, model: str) -> CachePolicy | None:
    if provider and (policy := POLICIES_BY_PROVIDER.get(provider.lower())):
        return policy
    normalized = model.lower()
    for pattern, policy in _POLICIES_BY_MODEL:
        if pattern.search(normalized):
            return policy
    return None


@dataclass(frozen=True)
class GroupKey:
    """Where a call comes from: what the rankings are grouped by."""

    provider: str | None
    model: str
    agent: str | None
    code_file_path: str | None
    code_function: str | None


@dataclass(frozen=True)
class Call:
    """One LLM call, with input token counts that include cached tokens."""

    conversation_id: str
    project_id: int | None
    start: float
    key: GroupKey
    input_tokens: float
    cache_read_tokens: float
    cache_write_tokens: float

    @property
    def uncached_tokens(self) -> float:
        return max(self.input_tokens - self.cache_read_tokens - self.cache_write_tokens, 0.0)


@dataclass(frozen=True)
class Prices:
    """Per-token prices for one model."""

    input: float
    cache_read: float
    cache_write: float


def model_prices(model: str, config: AIModelMetadataConfig | None) -> Prices | None:
    costs = model_costs(model, config) if config else None
    if costs is None:
        return None
    # Zero means the price feed has no price, not that the tokens are free.
    if costs["inputPerToken"] <= 0 or costs["inputCachedPerToken"] <= 0:
        return None
    write = costs["inputCacheWritePerToken"]
    return Prices(
        input=costs["inputPerToken"],
        cache_read=costs["inputCachedPerToken"],
        cache_write=write if write > 0 else costs["inputPerToken"],
    )


@dataclass
class GroupTotals:
    """What one group's calls lost to cache misses, and what fixing them would save."""

    calls: int = 0
    input_tokens: float = 0.0
    conversations: set[str] = field(default_factory=set)
    expired_rewrites: int = 0
    expired_rewrite_cost: float = 0.0
    warming_cost: float = 0.0
    warming_savings: float = 0.0
    extended_ttl_benefit: float = 0.0
    extended_ttl_cost: float = 0.0
    prefix_changes: int = 0
    prefix_change_cost: float = 0.0
    wasted_by_conversation: dict[tuple[str, int | None], float] = field(default_factory=dict)

    @property
    def wasted(self) -> float:
        return self.expired_rewrite_cost + self.prefix_change_cost

    @property
    def extended_ttl_savings(self) -> float:
        return max(self.extended_ttl_benefit - self.extended_ttl_cost, 0.0)

    def add_waste(self, call: Call, cost: float) -> None:
        conversation = (call.conversation_id, call.project_id)
        self.wasted_by_conversation[conversation] = (
            self.wasted_by_conversation.get(conversation, 0.0) + cost
        )


@dataclass
class Analysis:
    groups: dict[GroupKey, GroupTotals] = field(default_factory=dict)
    unpriced_calls: int = 0
    unsupported_calls: int = 0

    def group(self, key: GroupKey) -> GroupTotals:
        return self.groups.setdefault(key, GroupTotals())


def _prefix_tokens(call: Call, policy: CachePolicy) -> float:
    """Tokens of this call's prompt that the next call can read from cache."""
    cached = call.cache_read_tokens + call.cache_write_tokens
    return cached + call.uncached_tokens if policy.implicit else cached


def _rewrite(prev: Call, call: Call, policy: CachePolicy) -> tuple[float, float]:
    """Return the earlier prefix tokens this call wrote again and paid full input for."""
    prefix = _prefix_tokens(prev, policy)
    written = min(call.cache_write_tokens, prefix)
    uncached = min(call.uncached_tokens, prefix - written) if policy.implicit else 0.0
    return written, uncached


def _uses_extended_ttl(calls: Sequence[Call], policy: CachePolicy) -> bool:
    """Whether a read after a gap longer than the default lifetime shows a longer one is in use."""
    if policy.extended_ttl is None:
        return False
    default_ttl = policy.ttl.total_seconds()
    extended_ttl = policy.extended_ttl.total_seconds()
    for prev, call in zip(calls, calls[1:]):
        gap = call.start - prev.start
        prefix = _prefix_tokens(prev, policy)
        if (
            default_ttl < gap <= extended_ttl
            and prefix >= MIN_PREFIX_TOKENS
            and call.cache_read_tokens >= MIN_REWRITE_SHARE * prefix
        ):
            return True
    return False


def _analyze_sequence(
    calls: Sequence[Call],
    policy: CachePolicy,
    prices_for: dict[str, Prices | None],
    analysis: Analysis,
) -> None:
    extended = _uses_extended_ttl(calls, policy)
    ttl = (policy.extended_ttl if extended else None) or policy.ttl
    ttl_seconds = ttl.total_seconds()
    warm_interval = (ttl - WARMING_MARGIN).total_seconds()
    horizon = WARMING_HORIZON.total_seconds()
    extended_ttl_seconds = policy.extended_ttl.total_seconds() if policy.extended_ttl else 0.0

    def write_price(prices: Prices) -> float:
        if extended and policy.extended_write_multiplier:
            return prices.input * policy.extended_write_multiplier
        return prices.cache_write

    def score(
        prev: Call, call: Call, prices: Prices, group: GroupTotals, prev_group: GroupTotals
    ) -> tuple[float, float]:
        """Totals the cost of this call's rewrite.

        Returns the written and uncached tokens that a longer lifetime would have read instead.
        """
        prefix = _prefix_tokens(prev, policy)
        gap = call.start - prev.start
        written, uncached = _rewrite(prev, call, policy)
        if prefix < MIN_PREFIX_TOKENS or written + uncached < MIN_REWRITE_SHARE * prefix:
            return 0.0, 0.0
        cost = written * (write_price(prices) - prices.cache_read) + uncached * (
            prices.input - prices.cache_read
        )
        if cost <= 0:
            return 0.0, 0.0

        if gap <= ttl_seconds:
            if (
                written + uncached > PREFIX_CHANGE_MIN_WRITE_TOKENS
                and call.cache_read_tokens < PREFIX_CHANGE_MAX_READ_TOKENS
            ):
                group.prefix_changes += 1
                group.prefix_change_cost += cost
                group.add_waste(call, cost)
            return 0.0, 0.0

        group.expired_rewrites += 1
        group.expired_rewrite_cost += cost
        group.add_waste(call, cost)
        if gap <= horizon:
            pings = math.ceil((gap - ttl_seconds) / warm_interval)
            warming_cost = pings * prefix * prices.cache_read
            group.warming_cost += warming_cost
            group.warming_savings += max(cost - warming_cost, 0.0)
        if extended or gap > extended_ttl_seconds:
            return 0.0, 0.0
        # The lifetime is set by the requests that keep the prefix cached, so a longer one pays
        # off for the call site that left it cached, not the one that found it expired.
        prev_group.extended_ttl_benefit += cost
        return written, uncached

    for index, call in enumerate(calls):
        group = analysis.group(call.key)
        group.calls += 1
        group.input_tokens += call.input_tokens
        group.conversations.add(call.conversation_id)
        prices = prices_for[call.key.model]
        if prices is None:
            continue
        avoided_written, avoided_uncached = (
            score(calls[index - 1], call, prices, group, analysis.group(calls[index - 1].key))
            if index
            else (0.0, 0.0)
        )
        if not extended and policy.extended_write_multiplier:
            # Writes that remain under a longer lifetime pay its higher price. Implicit providers
            # write the uncached prompt too.
            extended_write = prices.input * policy.extended_write_multiplier
            group.extended_ttl_cost += (call.cache_write_tokens - avoided_written) * (
                extended_write - prices.cache_write
            )
            if policy.implicit:
                group.extended_ttl_cost += (call.uncached_tokens - avoided_uncached) * (
                    extended_write - prices.input
                )


def analyze(calls: Iterable[Call], config: AIModelMetadataConfig | None) -> Analysis:
    """Replay the calls of each conversation, model, and agent in order and total misses by group."""
    analysis = Analysis()
    # Each model keeps its own cache, and each agent usually sends its own system prompt.
    sequences: dict[tuple[str, str | None, str, str | None], tuple[CachePolicy, list[Call]]] = {}
    prices_for: dict[str, Prices | None] = {}
    for call in calls:
        policy = cache_policy(call.key.provider, call.key.model)
        if policy is None or not policy.warmable:
            analysis.unsupported_calls += 1
            continue
        if call.key.model not in prices_for:
            prices_for[call.key.model] = model_prices(call.key.model, config)
        if prices_for[call.key.model] is None:
            analysis.unpriced_calls += 1
        key = (call.conversation_id, call.key.provider, call.key.model, call.key.agent)
        sequences.setdefault(key, (policy, []))[1].append(call)

    for policy, sequence in sequences.values():
        sequence.sort(key=lambda call: call.start)
        _analyze_sequence(sequence, policy, prices_for, analysis)
    return analysis
