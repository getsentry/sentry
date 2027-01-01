import os

from sentry.options import register
from sentry.options.manager import (
    FLAG_ALLOW_EMPTY,
    FLAG_AUTOMATOR_MODIFIABLE,
    FLAG_BOOL,
    FLAG_CREDENTIAL,
    FLAG_IMMUTABLE,
    FLAG_MODIFIABLE_BOOL,
    FLAG_MODIFIABLE_RATE,
    FLAG_NOSTORE,
    FLAG_PRIORITIZE_DISK,
    FLAG_REQUIRED,
    FLAG_SCALAR,
)
from sentry.quotas.base import build_metric_abuse_quotas
from sentry.utils.types import Any, Bool, Dict, Float, Int, NonNegativeInt, Sequence, String

# Cache
# register('cache.backend', flags=FLAG_NOSTORE)
# register('cache.options', type=Dict, flags=FLAG_NOSTORE)


# System
register("system.admin-email", flags=FLAG_REQUIRED)
register(
    "system.support-email",
    flags=FLAG_ALLOW_EMPTY | FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "system.security-email",
    flags=FLAG_ALLOW_EMPTY | FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)
# register('system.debug', default=False, flags=FLAG_NOSTORE)
register(
    "system.event-retention-days",
    default=0,
    flags=FLAG_ALLOW_EMPTY | FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)
# A lookup renews a debug file, release file or artifact bundle only once it is older than this
# many days. Artifact bundles are documented to stay for 90 days after their last use, so they
# are deleted, and expire in Objectstore, 90 days plus this threshold after `date_added` (see
# `artifact_bundle_retention`). The `cleanup` command never uses a shorter cutoff for them.
# Raising the threshold keeps bundles longer; lowering it renews them more often.
register(
    "system.debug-files-renewal-age-threshold-days",
    default=7,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register("system.secret-key", flags=FLAG_CREDENTIAL | FLAG_NOSTORE)
# This is used for the chunk upload endpoint
register("system.upload-url-prefix", flags=FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE)


# URL configuration
# Absolute URL to the sentry root directory. Should not include a trailing slash.
register(
    "system.url-prefix",
    ttl=60,
    grace=3600,
    default=os.environ.get("SENTRY_SYSTEM_URL_PREFIX"),
    flags=FLAG_REQUIRED | FLAG_PRIORITIZE_DISK,
)

# Organization
register(
    "organization.default-owner-id-cache-ttl",
    type=Int,
    default=300,  # 5 minutes
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Data Forwarding
register(
    "data-forwarding.project-cache-ttl",
    type=Int,
    default=300,  # 5 minutes
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "data-forwarding.task-rollout-rate",
    type=Float,
    default=0.0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Redis
register(
    "redis.clusters",
    type=Dict,
    default={"default": {"hosts": {0: {"host": "127.0.0.1", "port": 6379}}}},
    flags=FLAG_NOSTORE | FLAG_IMMUTABLE,
)


# Mail
register(
    "mail.host",
    default="127.0.0.1",
    flags=FLAG_REQUIRED | FLAG_PRIORITIZE_DISK,
)
register(
    "mail.port",
    default=25,
    flags=FLAG_REQUIRED | FLAG_PRIORITIZE_DISK,
)
register(
    "mail.username",
    flags=FLAG_REQUIRED | FLAG_ALLOW_EMPTY | FLAG_PRIORITIZE_DISK,
)
register(
    "mail.password",
    flags=FLAG_REQUIRED | FLAG_ALLOW_EMPTY | FLAG_PRIORITIZE_DISK,
)
register(
    "mail.use-tls",
    default=False,
    flags=FLAG_REQUIRED | FLAG_PRIORITIZE_DISK,
)
register(
    "mail.use-ssl",
    default=False,
    flags=FLAG_REQUIRED | FLAG_PRIORITIZE_DISK,
)
register(
    "mail.from",
    default="root@localhost",
    flags=FLAG_REQUIRED | FLAG_PRIORITIZE_DISK,
)
register(
    "mail.timeout",
    default=10,
    type=Int,
    flags=FLAG_ALLOW_EMPTY | FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "mail.send-dedupe.enabled",
    default=False,
    type=Bool,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# TOTP (Auth app)
register(
    "totp.disallow-new-enrollment",
    default=False,
    type=Bool,
    flags=FLAG_ALLOW_EMPTY | FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)

# SMS
register(
    "sms.disallow-new-enrollment",
    default=False,
    type=Bool,
    flags=FLAG_ALLOW_EMPTY | FLAG_AUTOMATOR_MODIFIABLE,
)

# U2F
register(
    "u2f.app-id",
    default="",
    flags=FLAG_ALLOW_EMPTY | FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "u2f.disallow-new-enrollment",
    default=False,
    type=Bool,
    flags=FLAG_ALLOW_EMPTY | FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)

# Recovery Codes
register(
    "recovery.disallow-new-enrollment",
    default=False,
    type=Bool,
    flags=FLAG_ALLOW_EMPTY | FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)

# Operations (`RepointIntegrationOp` values) allowed to move an organization's data from
# one integration to another in its cell. Empty refuses every one.
register(
    "repository.repoint-integration-data.enabled-ops",
    type=Sequence,
    default=[],
    flags=FLAG_ALLOW_EMPTY | FLAG_AUTOMATOR_MODIFIABLE,
)

# OAuth client IDs that may redeem one-time setup codes with the setup_code
# grant. Empty disables setup codes.
register(
    "oauth.setup-code.allowed-client-ids",
    type=Sequence,
    default=[],
    flags=FLAG_ALLOW_EMPTY | FLAG_AUTOMATOR_MODIFIABLE,
)

# Public CLI application used for private onboarding handoffs. Empty disables minting.
register(
    "onboarding.agent-handoff.client-id",
    default="",
    flags=FLAG_ALLOW_EMPTY | FLAG_AUTOMATOR_MODIFIABLE,
)

# Auth
register(
    "auth.ip-rate-limit",
    default=0,
    flags=FLAG_ALLOW_EMPTY | FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "auth.user-rate-limit",
    default=0,
    flags=FLAG_ALLOW_EMPTY | FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "auth.allow-registration",
    default=False,
    flags=FLAG_ALLOW_EMPTY | FLAG_PRIORITIZE_DISK | FLAG_REQUIRED,
)
# Share of accounts asked for an emailed code when they sign in with a password in a
# browser that is not yet verified for them, including browsers they used before the
# rollout. Set it to 0 to turn the check off, for example while email is down.
register(
    "auth.sign-in-verification.rollout-rate",
    type=Float,
    default=0.0,
    flags=FLAG_AUTOMATOR_MODIFIABLE | FLAG_MODIFIABLE_RATE,
)
# Share of organizations whose owners must choose to continue without SSO and verify that
# it's them. Applies only to owners who may skip SSO because no owner has linked it. At 0,
# they skip it without being asked. Turn it on after the login page offers the choice.
register(
    "auth.sso-owner-fallback.rollout-rate",
    type=Float,
    default=0.0,
    flags=FLAG_AUTOMATOR_MODIFIABLE | FLAG_MODIFIABLE_RATE,
)
register(
    "auth.email-verification-at-signup.rollout-rate",
    type=Float,
    default=0.0,
    flags=FLAG_AUTOMATOR_MODIFIABLE | FLAG_MODIFIABLE_RATE,
)
register(
    "auth.email-verification-at-signup.force-in-experiment",
    type=Sequence,
    default=[],
    flags=FLAG_ALLOW_EMPTY | FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "auth.email-verification-at-signup.email-password-enabled",
    default=True,
    type=Bool,
    flags=FLAG_ALLOW_EMPTY | FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "auth.email-verification-at-signup.sso-enabled",
    default=False,
    type=Bool,
    flags=FLAG_ALLOW_EMPTY | FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "auth.email-verification-at-signup.social-auth-enabled",
    default=False,
    type=Bool,
    flags=FLAG_ALLOW_EMPTY | FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)
# Turns on the deprecated scope translation in sentry.auth.deprecated_scope_translation, which
# grants tokens holding a deprecated scope (e.g. org:read) the granular scopes replacing it.
# Turning this off is safe while endpoints still accept the deprecated scopes. Before any
# endpoint stops accepting them regardless of this option, enable it everywhere and remove it.
register(
    "auth.deprecated-scope-translation.enabled",
    default=False,
    type=Bool,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
# When a cell rejects a session nonce, ask control for the user's current one,
# to tell a stale cell cache from an old session.
register(
    "auth.invalid-nonce.check-control.enabled",
    default=False,
    type=Bool,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# User Settings
register(
    "user-settings.signed-url-confirmation-emails-salt",
    type=String,
    default="signed-url-confirmation-emails-salt",
    flags=FLAG_ALLOW_EMPTY | FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)

# Staff
register(
    "staff.ga-rollout",
    type=Bool,
    default=False,
    flags=FLAG_MODIFIABLE_BOOL | FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "staff.user-email-allowlist",
    type=Sequence,
    default=[],
    flags=FLAG_ALLOW_EMPTY | FLAG_AUTOMATOR_MODIFIABLE,
)
# Superuser read/write
register(
    "superuser.read-write.ga-rollout",
    type=Bool,
    default=False,
    flags=FLAG_MODIFIABLE_BOOL | FLAG_AUTOMATOR_MODIFIABLE,
)


register(
    "api.rate-limit.org-create",
    default=5,
    flags=FLAG_ALLOW_EMPTY | FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)

# Personal tokens that can be created from one IP address per UTC day. 0 turns the limit off.
register(
    "api.rate-limit.personal-token-create",
    type=Int,
    default=20,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

register(
    "api.permission-scope-audit.enabled",
    type=Bool,
    default=False,
    flags=FLAG_MODIFIABLE_BOOL | FLAG_AUTOMATOR_MODIFIABLE,
)

# When disabled, any subdomain of SENTRY_BASE_HOSTNAME still gets credentialed
# CORS and origins outside is_credentialed_origin are only logged.
register(
    "api.cors.enforce-credentialed-origins",
    type=Bool,
    default=False,
    flags=FLAG_MODIFIABLE_BOOL | FLAG_AUTOMATOR_MODIFIABLE,
)

# POST rate limit for ProjectTransferEndpoint, overridable via automator.
register(
    "api.project-transfer.rate-limit-overrides",
    type=Int,
    default=3,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Beacon
register("beacon.anonymous", type=Bool, flags=FLAG_REQUIRED)
register(
    "beacon.record_cpu_ram_usage",
    type=Bool,
    flags=FLAG_ALLOW_EMPTY | FLAG_REQUIRED,
)

# Deletions
register(
    "deletions.group-hashes-batch-size",
    default=100,
    type=Int,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "deletions.group-hash-metadata.batch-size",
    default=1000,
    type=Int,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
# Aggregate rows/sec ceiling for MonitorCheckIn deletions across all concurrent
# deletion tasks. 0 disables rate limiting.
register(
    "deletions.monitor-check-in.rate-limit",
    default=1000,
    type=Int,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
# Aggregate rows/sec ceiling for PullRequest deletions across all concurrent
# deletion tasks. 0 disables rate limiting. Sized to sit well above the
# steady-state deletion rate while keeping any backlog drain gentle, so it
# needs no tuning around deploys.
register(
    "deletions.pull-request.rate-limit",
    default=100,
    type=Int,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

register(
    "deletions.nodestore.killswitch-projects",
    default=[],
    type=Any,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

register(
    "unmerge.killswitch-projects",
    default=[],
    type=Any,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

register(
    "merge.killswitch-projects",
    default=[],
    type=Any,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Maximum completion checks and outstanding source refreshes dispatched per operation table per tick.
register(
    "issues.merge-completion.poll-batch-size",
    default=0,
    type=Int,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Maximum stalled operations to inspect per operation table per maintenance tick.
register(
    "issues.merge-recovery.batch-size",
    default=0,
    type=Int,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Idempotency guard for self-chaining tasks (e.g. merge_groups, unmerge): dedupe the chain-step
# spawn keyed on the broker activation id so a broker re-pend cannot fork the chain.
register(
    "taskworker.selfchain_idempotency.enabled",
    default=True,
    type=Bool,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "taskworker.selfchain_idempotency.ttl",
    default=3600,
    type=Int,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)


register(
    "cleanup.abort_execution",
    default=False,
    type=Bool,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "cleanup.inbox-events.enabled",
    default=False,
    type=Bool,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "cleanup.inbox-items.enabled",
    default=False,
    type=Bool,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "cleanup.inbox-events.sample-rate",
    default=0.0,
    type=Float,
    flags=FLAG_MODIFIABLE_RATE | FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "cleanup.inbox-items.sample-rate",
    default=0.0,
    type=Float,
    flags=FLAG_MODIFIABLE_RATE | FLAG_AUTOMATOR_MODIFIABLE,
)
# Notification Platform thread retention, run by `sentry cleanup`. Dry-run is on by
# default so deletion volume can be measured before anything is removed.
register(
    "cleanup.notification-thread.dry-run",
    default=True,
    type=Bool,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "cleanup.notification-thread.retention-days",
    default=90,
    type=Int,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "cleanup.notification-thread.batch-size",
    default=100,
    type=Int,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Teapot (GPU crash dump symbolication service)
register(
    "teapot.enabled",
    default=False,
    flags=FLAG_ALLOW_EMPTY | FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)
# Covers the decode (seconds for a page fault dump) and the shader binary lookups;
# teapot gets this minus 2 s as its budget (`sentry.lang.native.teapot`).
register(
    "teapot.timeout-seconds",
    default=15,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
# Sends teapot the project's debug-files source, so that it looks up the shader
# binaries of a GPU crash itself (with the system token).
register(
    "teapot.shader-sources.enabled",
    default=False,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
# Retries only on transient 5xx; low so a slow teapot can't pile up work.
register(
    "teapot.max-attempts",
    default=2,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
# After `error_limit` failures in `error_limit_window`s, skip teapot for
# `broken_state_duration`s so an outage can't back up the GPU pool.
register(
    "teapot.circuit-breaker-config",
    default={
        "error_limit_window": 60,
        "error_limit": 20,
        "broken_state_duration": 60,
    },
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Killswitch for symbolication sources, based on a list of source IDs. Meant to be used in extreme
# situations where it is preferable to break symbolication in a few places as opposed to letting
# it break everywhere.
register(
    "symbolicator.ignored_sources",
    type=Sequence,
    default=[],
    flags=FLAG_ALLOW_EMPTY | FLAG_AUTOMATOR_MODIFIABLE,
)

# Replay Options
#
# Globally disables replay-video.
register(
    "replay.replay-video.disabled",
    type=Bool,
    default=False,
    flags=FLAG_ALLOW_EMPTY | FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)
# Disables viewed by queries for a list of project ids.
register(
    "replay.viewed-by.project-denylist",
    type=Sequence,
    default=[],
    flags=FLAG_ALLOW_EMPTY | FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)
# Enables trace-item ingestion.
register(
    "replay.recording.ingest-trace-items.rollout",
    type=Float,
    default=0.0,
    flags=FLAG_ALLOW_EMPTY | FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)
# Enable new msgspec-based recording parser.
register(
    "replay.consumer.msgspec_recording_parser",
    type=Bool,
    default=False,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
# Maximum number of bytes a single recording segment may decompress to at ingest. Segments
# which inflate past this limit are dropped instead of stored. Negative values are rejected
# because zlib treats a `max_length` of 0 as unlimited.
register(
    "replay.consumer.max-segment-decompressed-size",
    type=NonNegativeInt,
    default=100 * 1024 * 1024,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
# Maximum number of bytes a stored recording segment may decompress to when read with
# `organizations:replay-bounded-segment-reads`. Segments over the limit are served as empty. Kept
# separate from the ingest limit, which only covers rrweb: video segments are stored packed
# with their video, which Relay bounds at about 15 MiB per recording message. It also keeps
# lowering the ingest limit from hiding stored replays.
register(
    "replay.reader.max-segment-decompressed-size",
    type=NonNegativeInt,
    default=128 * 1024 * 1024,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
# Enable new database query caching.
register(
    "replay.consumer.enable_new_query_caching_system",
    type=Bool,
    default=False,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
# Page size of the Snuba query that the bulk replay deletion task runs per activation.
register(
    "replay.bulk-delete.batch-size",
    type=NonNegativeInt,
    default=100,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
# Trace sampling rates for replay summary endpoint.
register(
    "replay.endpoints.project_replay_summary.trace_sample_rate_post",
    default=0.0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "replay.endpoints.project_replay_summary.trace_sample_rate_get",
    default=0.0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# User Feedback Options
register(
    "feedback.organizations.slug-denylist",
    type=Sequence,
    default=[],
    flags=FLAG_ALLOW_EMPTY | FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "feedback.message.max-size",
    type=Int,
    default=4096,
    flags=FLAG_ALLOW_EMPTY | FLAG_AUTOMATOR_MODIFIABLE,
)
# Fraction of LLM-classified feedbacks that are also scored by the shadow spam classifier in Seer.
register(
    "feedback.spam-shadow.sample-rate",
    type=Float,
    default=0.0,
    flags=FLAG_MODIFIABLE_RATE | FLAG_AUTOMATOR_MODIFIABLE,
)
# Organizations whose feedback message text may be logged by Seer on a shadow classifier mismatch.
# Messages can contain PII, so this should only ever include internal (Sentry) organizations.
register(
    "feedback.spam-shadow.message-log-org-ids",
    type=Sequence,
    default=[],
    flags=FLAG_ALLOW_EMPTY | FLAG_AUTOMATOR_MODIFIABLE,
)

# Dev Toolbar Options
register(
    "devtoolbar.analytics.enabled",
    type=Bool,
    default=False,
    flags=FLAG_ALLOW_EMPTY | FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)

# Extract logs from python loggers within sentry itself
# 1.0 = extract all warning-level logs
register(
    "ourlogs.sentry-emit-rollout",
    default=0.0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)


# Allow the Relay to skip normalization of spans for certain hosts.
register(
    "relay.span-normalization.allowed_hosts",
    default=[],
    flags=FLAG_ALLOW_EMPTY | FLAG_AUTOMATOR_MODIFIABLE,
)

# Drop attachments in transaction envelopes in Relay.
register(
    "relay.drop-transaction-attachments",
    type=Bool,
    default=False,
    flags=FLAG_ALLOW_EMPTY | FLAG_AUTOMATOR_MODIFIABLE,
)

# Rollout rate for the Spans V2 format in Kafka.
register(
    "relay.kafka.span-v2.sample-rate",
    type=Float,
    default=0.0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Killswitch for fetching projects in the endpoints.
register(
    "relay.endpoint-fetch-config.enabled",
    type=Bool,
    default=True,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Threshold for inlining attachments in relay.
register(
    "relay.attachment-inline.limit",
    type=Int,
    default=0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Rollout rate for double writing sessions to EAP.
register(
    "relay.sessions-eap.rollout-rate",
    type=Float,
    default=0.0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

register(
    "relay.objectstore-attachments.sample-rate",
    type=Float,
    default=0.0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

register(
    "relay.generic-metrics.disabled",
    type=Bool,
    default=False,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Desired chunk max size for TUS uploads.
register(
    "relay.upload-max-chunk.size",
    type=Int,
    default=0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Maximum amount of non-empty buckets Relay stores for a histogram converted from OTLP metrics.
register(
    "relay.otel-metrics.max-histogram-buckets",
    type=Int,
    default=32,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Disable install-triggered GitLab webhook repairs without affecting settings updates.
register(
    "gitlab.webhook-update-on-install.enabled",
    default=True,
    type=Bool,
    flags=FLAG_MODIFIABLE_BOOL | FLAG_AUTOMATOR_MODIFIABLE,
)

# Bound GitLab project webhook reconciliation independently in each cell region. Each
# repository consumes five capacity tokens to leave room for repairs that make multiple
# GitLab API requests.
register(
    "gitlab.webhook-reconcile.rate-limit.burst",
    default=5,
    type=Int,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

register(
    "gitlab.webhook-reconcile.rate-limit.per-second",
    default=1,
    type=Int,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

register(
    "gitlab.webhook-reconcile.rate-limit.retry-delay-seconds",
    default=73,
    type=Int,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

register(
    "gitlab.webhook-reconcile.rate-limit.max-deferrals",
    default=30,
    type=Int,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

register(
    "gitlab.webhook-reconcile.forced-fanout-jitter-max-seconds",
    default=601,
    type=Int,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Reject Bitbucket Server webhooks without a valid signature. While off, signatures are still
# checked and reported in the `bitbucket_server.webhook.signature` metric, but never rejected.
register(
    "bitbucket_server.webhook.signature-enforcement.enabled",
    default=False,
    type=Bool,
    flags=FLAG_MODIFIABLE_BOOL | FLAG_AUTOMATOR_MODIFIABLE,
)

# Repair Bitbucket Server repository webhooks that do not have signing secrets.
register(
    "bitbucket_server.webhook.secret-repair.enabled",
    default=False,
    type=Bool,
    flags=FLAG_MODIFIABLE_BOOL | FLAG_AUTOMATOR_MODIFIABLE,
)

# Bitbucket Forge apps whose invocation tokens we accept, as app ARIs
# (`ari:cloud:ecosystem::app/<uuid>`). Empty rejects every Bitbucket Forge request.
register(
    "bitbucket.forge.app-ids",
    type=Sequence,
    default=[],
    flags=FLAG_ALLOW_EMPTY | FLAG_AUTOMATOR_MODIFIABLE,
)

# Repo webhooks the hourly backfill may create in each cell, across all workspaces. 0 turns it
# off. Bitbucket allows 1,000 webhook requests an hour, and repo syncs and users adding repos
# share them.
register(
    "bitbucket.webhook-backfill.hourly-limit",
    type=Int,
    default=0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Moves organizations from a Bitbucket workspace's Connect integration to its Forge
# integration. Off pauses every move where it stands; the cell must also allow the
# `bitbucket_connect_to_forge` op in `repository.repoint-integration-data.enabled-ops`.
register(
    "bitbucket.forge.connect-migration.enabled",
    default=False,
    type=Bool,
    flags=FLAG_MODIFIABLE_BOOL | FLAG_AUTOMATOR_MODIFIABLE,
)

# Slack Integration
register("slack.debug-workspace", flags=FLAG_AUTOMATOR_MODIFIABLE)
register("slack.debug-channel", flags=FLAG_AUTOMATOR_MODIFIABLE)
# Log unfurl payloads for debugging
register("slack.log-unfurl-payload", default=False, flags=FLAG_AUTOMATOR_MODIFIABLE)
# Frequency of slack nudge blocks on issue alerts (0.0 to 1.0, where 0.3 = 30%)
register(
    "slack.nudge-frequency",
    type=Float,
    default=0.3,
    flags=FLAG_MODIFIABLE_RATE | FLAG_AUTOMATOR_MODIFIABLE,
)

# The bot scopes requested when installing slack apps.
# The required/optional scopes should match the app configuration so re-installation banners are
# accurate to new requirements, and not just noise after passing an optional scope.
register(
    "slack.oauth-required-scopes",
    type=Sequence,
    default=[
        "channels:read",
        "groups:read",
        "users:read",
        "chat:write",
        "links:read",
        "links:write",
        "team:read",
        "im:read",
        "im:history",
        "chat:write.public",
        "chat:write.customize",
        "commands",
        "app_mentions:read",
    ],
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "slack.oauth-optional-scopes",
    type=Sequence,
    default=["channels:history", "groups:history"],
    flags=FLAG_ALLOW_EMPTY | FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "slack-staging.additional-oauth-required-scopes",
    type=Sequence,
    default=[
        "assistant:write",
        "reactions:read",
        "reactions:write",
    ],
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "slack-staging.additional-oauth-optional-scopes",
    type=Sequence,
    default=[],
    flags=FLAG_ALLOW_EMPTY | FLAG_AUTOMATOR_MODIFIABLE,
)

# Issue Summary Auto-trigger rate (max number of autofix runs auto-triggered per project per hour)
register(
    "seer.max_num_autofix_autotriggered_per_hour",
    default=20,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
# Seer Scanner Auto-trigger rate (max number of scans auto-triggered per project per 10 seconds)
register(
    "seer.max_num_scanner_autotriggered_per_ten_seconds",
    default=15,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
# The models Seer chat offers, as {alias, label, efforts, default_effort, replaces}. A model
# goes here only after Seer accepts its alias. `replaces` lists the retired aliases a model
# takes over, including the ones a retired model took over, because we don't chain them.
# sentry-options-automator sets the list, and without one nobody picks the chat model.
# src/sentry/seer/agent/model_selection.py reads and checks it.
register(
    "seer.chat.models",
    type=Sequence,
    default=[],
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
# The {model, reasoning_effort} that Seer chats start on until the user picks one.
register(
    "seer.chat.default-selection",
    type=Dict,
    default={},
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Coding Workflows
register(
    "seer.code-review.excluded-pr-author-logins",
    type=Sequence,
    default=[],
    flags=FLAG_ALLOW_EMPTY | FLAG_AUTOMATOR_MODIFIABLE,
)
# Cooldown (seconds) between a PR's terminal close/merge webhook and emitting its
# scm.pr.closed metrics row, so late attribution and activity can settle first.
register(
    "pr_metrics.emit_cooldown_seconds",
    default=3600,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# GitHub Integration
register(
    "github-app.required-permissions",
    type=Dict,
    default=None,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "github-app.rate-limit-sensitive-orgs",
    type=Sequence,
    default=[],
    flags=FLAG_ALLOW_EMPTY | FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "github-app.fetch-commits.max-compare-commits",
    type=Int,
    default=500,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "github-app.pull-request-status.chunk-size",
    type=Int,
    default=25,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "integrations.backfill_github_external_actor.gh_api_fetch_interval_s",
    type=Float,
    default=0.1,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Cursor Origin Integration
register(
    "cursor-origin-app.fetch-commits.max-compare-commits",
    type=Int,
    default=500,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Github Enterprise Integration
register(
    "github-enterprise-app.allowed-hosts-legacy-webhooks",
    type=Sequence,
    default=[],
    flags=FLAG_ALLOW_EMPTY | FLAG_AUTOMATOR_MODIFIABLE,
)

# Add consent prompt for Azure DevOps Integration
register(
    "vsts.consent-prompt",
    default=False,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Vercel Integration
register("vercel.integration-slug", default="sentry", flags=FLAG_AUTOMATOR_MODIFIABLE)

# Jira Forge apps whose invocation tokens we accept, as app ARIs
# (`ari:cloud:ecosystem::app/<uuid>`). Empty rejects every Forge request.
register(
    "jira.forge.app-ids",
    type=Sequence,
    default=[],
    flags=FLAG_ALLOW_EMPTY | FLAG_AUTOMATOR_MODIFIABLE,
)
# Forge apps with no Connect predecessor, such as the staging app. Their installs get a
# Forge-only integration. Installs of any other trusted Forge app are linked to the
# site's Connect integration, so a missing entry fails safely instead of creating one.
register(
    "jira.forge.native-app-ids",
    type=Sequence,
    default=[],
    flags=FLAG_ALLOW_EMPTY | FLAG_AUTOMATOR_MODIFIABLE,
)
# Jira integrations whose outbound API calls use their Forge system token instead
# of the Connect JWT. Forge-only integrations have no Connect secret and always do.
register(
    "jira.forge.integration-ids",
    type=Sequence,
    default=[],
    flags=FLAG_ALLOW_EMPTY | FLAG_AUTOMATOR_MODIFIABLE,
)
# Shares of Jira integrations with a Connect secret switched to Forge, on top of the lists:
# outbound calls (also needs a usable Forge token) and inbound issue changes (also needs
# the rekey). Each integration keeps its bucket, so raising a rate only adds integrations,
# and with the issue-events rate at or below the outbound one, its integrations are a
# subset of the outbound ones. 1.0 switches everyone; lowering a rate switches back.
# As with the list below, only raise the issue-events rate once the Forge version sites run
# sends issue-updated events, or a rekeyed site inside it gets no inbound sync at all.
register(
    "jira.forge.outbound-rollout-rate",
    type=Float,
    default=0.0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "jira.forge.issue-events-rollout-rate",
    type=Float,
    default=0.0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
# Jira integrations that still have a Connect secret but take inbound issue changes from
# Forge events instead of the Connect issue-updated webhook, which is ignored for them so
# a change isn't applied twice while both feeds run. Forge-only integrations always do.
# Only takes effect once an integration is keyed by its cloud ID, since Forge events can't
# find it before then; listing and rekeying can happen in either order. Only list sites
# whose installed Forge app sends issue-updated events, or a listed, rekeyed site gets no
# inbound sync at all.
register(
    "jira.forge.issue-events-integration-ids",
    type=Sequence,
    default=[],
    flags=FLAG_ALLOW_EMPTY | FLAG_AUTOMATOR_MODIFIABLE,
)
# Jira integrations kept on Connect in both directions, whatever the lists and rates above
# say, such as sites that asked to be switched last. Removing one lets the lists and rates
# apply to it again. Forge-only integrations have no Connect secret and aren't affected.
register(
    "jira.forge.excluded-integration-ids",
    type=Sequence,
    default=[],
    flags=FLAG_ALLOW_EMPTY | FLAG_AUTOMATOR_MODIFIABLE,
)
# Drops every Forge issue-updated event with a 202, before the invocation token is checked.
# Unlike the shed-inbound killswitch, it leaves the Connect webhook alone. Integrations that
# take Forge events get no inbound sync while it's on: listed ones (unlist them first) and
# Forge-only ones, which have no Connect webhook to fall back to.
register(
    "jira.forge.issue-events-dropped",
    type=Bool,
    default=False,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Microsoft Teams Integration
register(
    "msteams.client-secret-expires-at",
    default="",
    flags=FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "msteams.personal-installation-link.enabled",
    default=False,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register("msteams.debug-team", flags=FLAG_AUTOMATOR_MODIFIABLE)
register("msteams.debug-channel", flags=FLAG_AUTOMATOR_MODIFIABLE)

# Discord Integration
register("discord.debug-server", flags=FLAG_AUTOMATOR_MODIFIABLE)
register("discord.debug-channel", flags=FLAG_AUTOMATOR_MODIFIABLE)

# AWS MCP Integration
register("aws-seer.principal-arn", default="", flags=FLAG_AUTOMATOR_MODIFIABLE)

# AWS Lambda Integration
register(
    "aws-lambda.node.layer-name",
    default="SentryNodeServerlessSDK",
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register("aws-lambda.node.layer-version", flags=FLAG_AUTOMATOR_MODIFIABLE)
register(
    "aws-lambda.python.layer-name",
    default="SentryPythonServerlessSDK",
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register("aws-lambda.python.layer-version", flags=FLAG_AUTOMATOR_MODIFIABLE)
# the region of the host account we use for assuming the role
register("aws-lambda.host-region", default="us-east-2", flags=FLAG_AUTOMATOR_MODIFIABLE)
# the number of threads we should use to install Lambdas
register("aws-lambda.thread-count", default=100, flags=FLAG_AUTOMATOR_MODIFIABLE)

# Snuba
register(
    "snuba.search.pre-snuba-candidates-optimizer",
    type=Bool,
    default=False,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "snuba.search.min-pre-snuba-candidates",
    default=500,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "snuba.search.max-pre-snuba-candidates",
    default=5000,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
# Statement timeout (ms) for the issue search pre-Snuba candidate query. On timeout, search
# proceeds as if there were too many candidates. 0 disables the timeout.
register(
    "snuba.search.candidate-query-timeout-ms",
    default=0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register("snuba.search.chunk-growth-rate", default=1.5, flags=FLAG_AUTOMATOR_MODIFIABLE)
register("snuba.search.max-chunk-size", default=2000, flags=FLAG_AUTOMATOR_MODIFIABLE)
register(
    "snuba.search.max-total-chunk-time-seconds",
    default=30.0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register("snuba.search.hits-sample-size", default=100, flags=FLAG_AUTOMATOR_MODIFIABLE)
register(
    "snuba.search.recommended.recency-weight",
    default=0.20,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "snuba.search.recommended.spike-weight",
    default=0.20,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "snuba.search.recommended.severity-weight",
    default=0.20,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "snuba.search.recommended.severity-aggregate",
    type=String,
    default="max",
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "snuba.search.recommended.user-impact-weight",
    default=0.05,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "snuba.search.recommended.event-volume-weight",
    default=0.20,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "snuba.search.recommended.group-type-boost",
    type=Dict,
    default={7001: 0.15},
    flags=FLAG_ALLOW_EMPTY | FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "snuba.search.recommended.message-penalty-weight",
    default=0.0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "snuba.search.recommended.assignment-weight",
    default=0.30,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "snuba.search.recommended.fixability-weight",
    default=0.20,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "snuba.search.recommended.agent-weight",
    default=0.20,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
# Additive boost for regressed issues (GroupSubStatus.REGRESSED). A regression that just
# came back is worth surfacing again; new/escalating issues are already lifted by recency
# and the spike factor, so they aren't boosted here.
register(
    "snuba.search.recommended.regressed-weight",
    default=0.10,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
# Additive boost for newly-seen issues, decayed on Group.first_seen. The base recency
# factor decays on last_seen (recent activity), so it can't distinguish a brand-new issue
# from an old chronic one that just fired; this rewards true first appearance. Boost is
# newness-weight * 1/2^(hours_since_first_seen / newness-halflife-hours).
register(
    "snuba.search.recommended.newness-weight",
    default=0.10,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
# Halflife (hours) of the newness decay. Governs how far back "new" reaches: at 24h the
# boost is ~spent within a day or two; raise it (e.g. 168 = 1 week) to keep distinguishing
# week-old from month-old issues. Set to 0 to disable newness.
register(
    "snuba.search.recommended.newness-halflife-hours",
    default=24.0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Weights for agentic triage candidate ranking.
# Each factor weight defaults to 0.25 (equal weighting across 4 factors).
# Set a weight to 0 to skip that factor's aggregation entirely.
register(
    "snuba.search.agentic-triage.recency-weight",
    default=0.25,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "snuba.search.agentic-triage.severity-weight",
    default=0.25,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "snuba.search.agentic-triage.user-impact-weight",
    default=0.25,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "snuba.search.agentic-triage.event-volume-weight",
    default=0.25,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
# Lookback window in seconds for Snuba aggregation (default: 2 days).
register(
    "snuba.search.agentic-triage.lookback-seconds",
    default=172800,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# The percentage of tagkeys that we want to cache. Set to 1.0 in order to cache everything, <=0.0 to stop caching
register(
    "snuba.tagstore.cache-tagkeys-rate",
    default=0.0,
    flags=FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)

# Cooldown period (in seconds) between Snuba queries for groupsnooze user count validation. Value of 0 disables the debounce check.
register(
    "snuba.groupsnooze.user-counts-debounce-seconds",
    default=0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
    type=Int,
)


# Before the artifact-lookup endpoint falls back to its two legacy `ReleaseFile` queries, check
# that the release has any `ReleaseFile` for the requested dist, and skip both when it has none.
register(
    "sourcemaps.artifact-lookup.skip-legacy-without-release-files",
    type=Bool,
    default=False,
    flags=FLAG_MODIFIABLE_BOOL | FLAG_AUTOMATOR_MODIFIABLE,
)

# TODO(INFRENG-460): unregister once the sentry-options-automator entries are gone
register(
    "symbolicator.sourcemaps-bundle-index-refresh-sample-rate",
    default=0.0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Upper bound on the number of `ArtifactBundleIndex` rows a single URL lookup in the
# artifact-lookup endpoint scans. Releases that have more indexed files than this scan
# their active bundles (uploaded or renewed recently) first, then the others, newest
# first, until the budget is spent. 0 disables the limit and scans every bundle.
register(
    "sourcemaps.artifact-bundles.url-lookup.max-index-rows",
    type=Int,
    default=0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
# Days added to `system.debug-files-renewal-age-threshold-days` to decide which bundles
# count as active for the URL lookup. A bundle in use is renewed once it is older than the
# threshold, so the margin must cover the time between lookups of a bundle in use.
register(
    "sourcemaps.artifact-bundles.url-lookup.active-margin-days",
    type=Int,
    default=7,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
# Number of active, and of idle, bundles the URL lookup reads at most when
# `sourcemaps.artifact-bundles.url-lookup.max-index-rows` is set. Lookups of releases with more
# bundles than this are cut short even when the row budget isn't spent, which the
# `artifact_bundle_url_lookup.candidates` metric tags as `truncated:candidates`. Capped at 10,000.
register(
    "sourcemaps.artifact-bundles.url-lookup.max-candidate-bundles",
    type=Int,
    default=1000,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
# Fraction of the URL lookups cut short by the row budget or the bundle cap that are logged,
# with the organization, project and release, to tell which releases lose files.
register(
    "sourcemaps.artifact-bundles.url-lookup.truncated-log-sample-rate",
    type=Float,
    default=0.01,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Number of debug-ID rows the artifact-lookup endpoint reads for a debug ID, before it checks
# which of their bundles belong to the project, instead of joining the bundle, project and
# debug-ID tables in one query. Debug IDs with more rows than this, such as those of files that
# many uploads share, still use that query. 0 always uses it. Capped at 10,000.
register(
    "sourcemaps.artifact-bundles.debug-id-lookup.max-rows",
    type=Int,
    default=0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Do not add `ArtifactBundleIndex` rows for files stored under a name built from their own
# debug ID (`~/<debug-id>-<n>.js`), which lookups find by debug ID rather than by URL.
register(
    "sourcemaps.artifact-bundles.index-skip-debug-id-names",
    type=Bool,
    default=False,
    flags=FLAG_MODIFIABLE_BOOL | FLAG_AUTOMATOR_MODIFIABLE,
)

# Use presigned Objectstore URLs for artifact bundle download redirects.
register(
    "sourcemaps.artifact-bundles.presigned-urls",
    type=Bool,
    default=False,
    flags=FLAG_MODIFIABLE_BOOL | FLAG_AUTOMATOR_MODIFIABLE,
)

# Decide whether a release is fully indexed from its newest bundles only, instead of
# counting every bundle in the release on each artifact-lookup request.
register(
    "sourcemaps.artifact-bundles.bounded-indexing-state",
    type=Bool,
    default=False,
    flags=FLAG_MODIFIABLE_BOOL | FLAG_AUTOMATOR_MODIFIABLE,
)
# Seconds to cache the bundle count per release used by the upload task to decide whether
# to index and backfill. 0 disables the cache.
register(
    "sourcemaps.artifact-bundles.indexing-state-cache-ttl",
    type=Int,
    default=0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
# Keep `date_added` up to date on `ArtifactBundle` only. Re-uploading or renewing a bundle then
# no longer rewrites its debug-ID, release, project and URL index rows, whose `date_added`
# nothing reads.
register(
    "sourcemaps.artifact-bundles.date-only-on-bundle",
    type=Bool,
    default=False,
    flags=FLAG_MODIFIABLE_BOOL | FLAG_AUTOMATOR_MODIFIABLE,
)
# When a bundle is uploaded again, update its debug-ID rows by bundle alone. False filters them by
# organization as well, which lets Postgres also read the organization's slice of that table's
# organization index. Has no effect with `sourcemaps.artifact-bundles.date-only-on-bundle`,
# which skips the update.
register(
    "sourcemaps.artifact-bundles.assemble.redate-debug-ids-by-bundle",
    type=Bool,
    default=True,
    flags=FLAG_MODIFIABLE_BOOL | FLAG_AUTOMATOR_MODIFIABLE,
)


# Killswitch to stop storing any reprocessing payloads.
register("store.reprocessing-force-disable", default=False, flags=FLAG_AUTOMATOR_MODIFIABLE)

register(
    "store.ingest-events-raw-task.inline-save-event",
    type=Bool,
    default=False,
    flags=FLAG_MODIFIABLE_BOOL | FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "store.ingest-events-raw-task.inline-save-event-transaction",
    type=Bool,
    default=False,
    flags=FLAG_MODIFIABLE_BOOL | FLAG_AUTOMATOR_MODIFIABLE,
)
# Whether or not to query postgres for pending attachments in `save_transaction_events`.
#
# Change this value to `False` in case `save_event_transaction` becomes slow.
register(
    "store.transactions.check-pending-attachments",
    type=Bool,
    default=True,
    flags=FLAG_MODIFIABLE_BOOL | FLAG_AUTOMATOR_MODIFIABLE,
)
# Killswitch for bounding Bigtable (nodestore) operations while saving events.
register(
    "store.save-event.bigtable-operation-timeout.disabled",
    type=Bool,
    default=False,
    flags=FLAG_MODIFIABLE_BOOL | FLAG_AUTOMATOR_MODIFIABLE,
)

# Share of error events (by event id) whose failed nodestore write, from a transient
# Bigtable error, is finished later in `retry_persist_error_event` instead of dropped.
# 0 turns retries off.
register(
    "store.save-event-error.persist-retry.rollout",
    type=Float,
    default=0.0,
    flags=FLAG_MODIFIABLE_RATE | FLAG_AUTOMATOR_MODIFIABLE,
)
# Killswitch for `retry_persist_error_event`: queued retries drop their event instead
# of retrying the write. The rollout above only stops new retries from being queued.
register(
    "store.save-event-error.persist-retry.disabled",
    type=Bool,
    default=False,
    flags=FLAG_MODIFIABLE_BOOL | FLAG_AUTOMATOR_MODIFIABLE,
)
# Share of transactions (by event id) whose failed nodestore write, from a transient
# Bigtable error, is finished later in `retry_persist_transaction_event` instead of
# dropped. 0 turns retries off.
register(
    "store.save-event-transaction.persist-retry.rollout",
    type=Float,
    default=0.0,
    flags=FLAG_MODIFIABLE_RATE | FLAG_AUTOMATOR_MODIFIABLE,
)
# Killswitch for `retry_persist_transaction_event`: queued retries drop their transaction
# instead of retrying the write. The rollout above only stops new retries from being
# queued.
register(
    "store.save-event-transaction.persist-retry.disabled",
    type=Bool,
    default=False,
    flags=FLAG_MODIFIABLE_BOOL | FLAG_AUTOMATOR_MODIFIABLE,
)


# Killswitch for batched nodestore fetches in group events endpoint.
# When disabled, falls back to lazy per-event nodestore fetches.
register(
    "issues.group_events.batch_nodestore_enabled",
    default=True,
    type=Bool,
    flags=FLAG_MODIFIABLE_BOOL | FLAG_AUTOMATOR_MODIFIABLE,
)

# Killswitch for all Seer services
#
# TODO: So far this is only being checked when calling the Seer similar issues service during
# ingestion
register(
    "seer.global-killswitch.enabled",
    default=False,
    type=Bool,
    flags=FLAG_MODIFIABLE_BOOL | FLAG_AUTOMATOR_MODIFIABLE,
)

# Killswitches for individual Seer services
#
# TODO: Most of these are not yet being used. The one current exception is the similarity service
# killswitch, which is checked before calling Seer when potentially creating a  new group as part of
# ingestion.
register(
    "seer.similarity-killswitch.enabled",
    default=False,
    type=Bool,
    flags=FLAG_MODIFIABLE_BOOL | FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "seer.similarity-embeddings-killswitch.enabled",
    default=False,
    type=Bool,
    flags=FLAG_MODIFIABLE_BOOL | FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "seer.similarity-embeddings-delete-by-hash-killswitch.enabled",
    default=False,
    type=Bool,
    flags=FLAG_MODIFIABLE_BOOL | FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "seer.similarity.grouping_killswitch_projects",
    default=[],
    type=Sequence,
    flags=FLAG_ALLOW_EMPTY | FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "seer.similarity.grouping-ingest-retries",
    type=Int,
    default=0,
    flags=FLAG_ALLOW_EMPTY | FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "seer.similarity.grouping-ingest-timeout",
    type=Int,
    default=1,
    flags=FLAG_ALLOW_EMPTY | FLAG_AUTOMATOR_MODIFIABLE,
)

# Agent context engine indexing options
register(
    "explorer.context_engine_indexing.enable",
    default=False,
    type=Bool,
    flags=FLAG_MODIFIABLE_BOOL | FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "explorer.service_map.max_edges",
    default=5000,
    type=Int,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "explorer.service_map.max_segments",
    default=500,
    type=Int,
    flags=FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "explorer.service_map.parent_span_batch_size",
    default=500,
    type=Int,
    flags=FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "seer.similarity.global-rate-limit",
    type=Dict,
    default={"limit": 20, "window": 1},  # window is in seconds
    flags=FLAG_ALLOW_EMPTY | FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "seer.similarity.per-project-rate-limit",
    type=Dict,
    default={"limit": 5, "window": 1},  # window is in seconds
    flags=FLAG_ALLOW_EMPTY | FLAG_AUTOMATOR_MODIFIABLE,
)

# Note: This is based on US volume. Since other regions are lower-traffic, this effectively means
# the circuit breaker is disabled for any region without its own values configured (you can hardly
# have 33K Seer errors if you don't even have 33K events, so the breaker will never be tripped in
# smaller regions relying on the default).
register(
    "seer.similarity.circuit-breaker-config",
    type=Dict,
    default={
        "error_limit": 33250,  # 95% error rate * avg volume of ~35K events with new hashes/10 min
        "error_limit_window": 600,  # 10 min
        "broken_state_duration": 300,  # 5 min
    },
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

register(
    "seer.similarity.ingest.num_matches_to_request",
    type=Int,
    default=1,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Temporary killswitch for making a second request to Seer to store the incoming event when we have
# a hybrid fingerprint and none of the matches returned by Seer is a fingerprint match
register(
    "seer.similarity.ingest.store_hybrid_fingerprint_non_matches",
    type=Bool,
    default=True,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)


# TODO: Once Seer grouping is GA-ed, we probably either want to turn this down or get rid of it in
# favor of the default 10% sample rate
register(
    "seer.similarity.metrics_sample_rate",
    type=Float,
    default=1.0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Controls whether token count metrics are collected for stacktraces sent to Seer
register(
    "seer.similarity.token_count_metrics_enabled",
    type=Bool,
    default=True,
    flags=FLAG_MODIFIABLE_BOOL | FLAG_AUTOMATOR_MODIFIABLE,
)

# Maximum token count for stacktraces sent to Seer for similarity analysis
register(
    "seer.similarity.max_token_count",
    type=Int,
    default=7000,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)


register(
    "embeddings-grouping.seer.delete-record-batch-size",
    type=Int,
    default=100,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

register(
    "seer.explorer_index.killswitch.enable",
    type=Bool,
    default=False,
    flags=FLAG_MODIFIABLE_BOOL | FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "seer.pull-request-linking.killswitch.enabled",
    type=Bool,
    default=False,
    flags=FLAG_MODIFIABLE_BOOL | FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "seer.explorer.context-engine-rollout",
    type=Float,
    default=0.0,
    flags=FLAG_MODIFIABLE_RATE | FLAG_AUTOMATOR_MODIFIABLE,
)
# Serves 304 responses from endpoints using ConditionalGetResponseMixin.
register(
    "api.conditional_get.enabled",
    type=Bool,
    default=False,
    flags=FLAG_MODIFIABLE_BOOL | FLAG_AUTOMATOR_MODIFIABLE,
)
# Endpoint class names whose ConditionalGetResponseMixin cache_tier is applied.
# Requires api.conditional_get.enabled. A browser keeps a cached response for up to
# the tier's seconds after its endpoint is removed from this list.
register(
    "api.conditional_get.max_age_endpoints",
    type=Sequence,
    default=[],
    flags=FLAG_ALLOW_EMPTY | FLAG_AUTOMATOR_MODIFIABLE,
)

# Deterministic % of gen_ai conversations that get Seer title generation, keyed
# on conversation id. 0.0 disables generation; 1.0 enables it for every
# conversation in orgs that have not hidden AI features.
register(
    "ai-monitoring.conversation-title-generation.rollout-rate",
    type=Float,
    default=0.0,
    flags=FLAG_MODIFIABLE_RATE | FLAG_AUTOMATOR_MODIFIABLE,
)

# Enables telemetry classifier enrichment writes to snuba-items.
register(
    "telemetry-classifiers.eap-write.enabled",
    type=Bool,
    default=False,
    flags=FLAG_MODIFIABLE_BOOL | FLAG_AUTOMATOR_MODIFIABLE,
)

# Most entities one telemetry classifier selection enqueues, and its page size.
register(
    "telemetry-classifiers.select-limit",
    type=Int,
    default=100,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Organizations whose telemetry classifiers aren't processed.
register(
    "telemetry-classifiers.killswitch-organization-ids",
    type=Sequence,
    default=[],
    flags=FLAG_ALLOW_EMPTY | FLAG_AUTOMATOR_MODIFIABLE,
)

# Kill switch for sentry.cadence: when False, no triggers are claimed or fired.
register(
    "cadence.tick.enabled",
    type=Bool,
    default=False,
    flags=FLAG_MODIFIABLE_BOOL | FLAG_AUTOMATOR_MODIFIABLE,
)

# How many sweep workers each cadence sweep enqueues. Raise it to catch up a large backlog of
# triggers that came due before the tick's window.
register(
    "cadence.sweep.workers",
    type=Int,
    default=1,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# When True, firings whose targets their trigger type reports missing are dropped and their
# triggers deleted. When False, every firing is dispatched.
register(
    "cadence.missing_target_check.enabled",
    type=Bool,
    default=True,
    flags=FLAG_MODIFIABLE_BOOL | FLAG_AUTOMATOR_MODIFIABLE,
)

register(
    "seer.night_shift.enable",
    type=Bool,
    default=False,
    flags=FLAG_MODIFIABLE_BOOL | FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "seer.night_shift.enable_for_legacy_orgs",
    type=Bool,
    default=False,
    flags=FLAG_MODIFIABLE_BOOL | FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "seer.night_shift.issues_per_org",
    default=10,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "seer.night_shift.shard_size",
    type=Int,
    default=5,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
# Per-org overrides for agentic triage run options. Keyed by stringified
# organization id; each value is a partial set of run-option overrides (e.g.
# {"max_candidates": 20}) that layer on top of the global defaults but below
# any explicit caller-provided options. See
# sentry.tasks.seer.agentic_triage.tweaks.get_agentic_triage_org_tweaks.
register(
    "seer.night_shift.org_tweaks",
    type=Dict,
    default={},
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Safety ceilings on how many smart-assignment Seer runs we dispatch, on top of
# the feature flag and per-issue dedup. Rolling 24h windows; set to 0 to pause
# dispatching entirely. See sentry.seer.smart_assignment.trigger.
register(
    "seer.smart_assignment.max_dispatches_per_org_per_day",
    type=Int,
    default=1000,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "seer.smart_assignment.max_dispatches_per_day",
    type=Int,
    default=2000,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
# Unused: ASSIGNED / resolution activities no longer dispatch runs. Remove once
# sentry-options-automator no longer sets it.
register(
    "seer.smart_assignment.eval_sample_rate",
    type=Float,
    default=0.10,
    flags=FLAG_MODIFIABLE_RATE | FLAG_AUTOMATOR_MODIFIABLE,
)
# Share of smart assignment runs that use Seer's Code Mode tools instead of the classic tools.
# Each run is sampled at dispatch and records its mode, so accuracy can be compared by mode.
register(
    "seer.smart_assignment.code_mode_sample_rate",
    type=Float,
    default=0.0,
    flags=FLAG_MODIFIABLE_RATE | FLAG_AUTOMATOR_MODIFIABLE,
)
# Impact assessments equal to or above this score will trigger smart assignment
register(
    "seer.smart_assignment.min_impact_score",
    type=Float,
    default=60.0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
# Scheduled Seer impact assessments. See sentry.issues.impact.tasks.
register(
    "issues.impact.scheduled.enable",
    type=Bool,
    default=False,
    flags=FLAG_MODIFIABLE_BOOL | FLAG_AUTOMATOR_MODIFIABLE,
)
# Opted-in scope: every active project in a listed org, plus each listed project.
# Nothing runs for projects in neither list.
register(
    "issues.impact.scheduled.organization_ids",
    type=Sequence,
    default=[],
    flags=FLAG_ALLOW_EMPTY | FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "issues.impact.scheduled.project_ids",
    type=Sequence,
    default=[],
    flags=FLAG_ALLOW_EMPTY | FLAG_AUTOMATOR_MODIFIABLE,
)
# Max issues assessed per project per hourly run.
register(
    "issues.impact.scheduled.issues_per_project",
    type=Int,
    default=5,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
# Hard per-org daily dispatch ceiling across all of the org's projects (fixed UTC-day
# window). 0 pauses dispatching.
register(
    "issues.impact.scheduled.max_dispatches_per_org_per_day",
    type=Int,
    default=500,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
# Spread child run_auto_transition_issues_* tasks across this many seconds
# after each schedule tick, to smooth burst load (DB/signals/queues).
register(
    "issues.auto_ongoing_issues.child_task_spread_seconds",
    type=Int,
    default=0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "issues.derived_data.read_path_checks.killswitch",
    type=Bool,
    default=False,
    flags=FLAG_MODIFIABLE_BOOL | FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "issues.derived_data.status_reconciliation.enabled",
    type=Bool,
    default=False,
    flags=FLAG_MODIFIABLE_BOOL | FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "issues.derived_data.status_reconciliation.dry_run",
    type=Bool,
    default=True,
    flags=FLAG_MODIFIABLE_BOOL | FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "issues.action_log.use_db_sequence_for_outbox_identifier",
    type=Bool,
    default=False,
    flags=FLAG_MODIFIABLE_BOOL | FLAG_AUTOMATOR_MODIFIABLE,
)
# Stops logging FIRST_SEEN when ingest creates a group.
register(
    "issues.action_log.first_seen_on_create.killswitch",
    type=Bool,
    default=False,
    flags=FLAG_MODIFIABLE_BOOL | FLAG_AUTOMATOR_MODIFIABLE,
)
# Stops rate-limiting VIEW actions from group details; every view is published.
register(
    "issues.action_log.view_rate_limit.killswitch",
    type=Bool,
    default=False,
    flags=FLAG_MODIFIABLE_BOOL | FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "issues.backfill_group_action_log.killswitch",
    type=Bool,
    default=False,
    flags=FLAG_MODIFIABLE_BOOL | FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "issues.backfill_group_action_log.batch_size",
    type=Int,
    default=500,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "issues.backfill_group_action_log.inter_batch_delay_s",
    type=Int,
    default=1,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "issues.backfill_group_action_log.coordinator_killswitch",
    type=Bool,
    default=False,
    flags=FLAG_MODIFIABLE_BOOL | FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "issues.backfill_group_action_log.coordinator_batch_size",
    type=Int,
    default=50,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "issues.backfill_group_action_log.coordinator_inter_batch_delay_s",
    type=Int,
    default=5,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "issues.backfill_group_action_log.enrollment_killswitch",
    type=Bool,
    default=False,
    flags=FLAG_MODIFIABLE_BOOL | FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "issues.backfill_group_action_log.enrollment_organization_batch_size",
    type=Int,
    default=1000,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "issues.backfill_group_action_log.enrollment_project_batch_size",
    type=Int,
    default=500,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "issues.backfill_group_action_log.enrollment_organization_inter_batch_delay_s",
    type=Int,
    default=1,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "issues.backfill_group_action_log.enrollment_project_inter_batch_delay_s",
    type=Int,
    default=5,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "issues.backfill_pr_lifecycle_action_log.killswitch",
    type=Bool,
    default=False,
    flags=FLAG_MODIFIABLE_BOOL | FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "issues.backfill_pr_lifecycle_action_log.batch_size",
    type=Int,
    default=500,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "issues.backfill_pr_lifecycle_action_log.inter_batch_delay_s",
    type=Int,
    default=1,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "issues.backfill_pr_lifecycle_state.killswitch",
    type=Bool,
    default=False,
    flags=FLAG_MODIFIABLE_BOOL | FLAG_AUTOMATOR_MODIFIABLE,
)
# Minimum seconds between provider requests, so the backfill leaves headroom for live
# traffic on the same installation.
register(
    "issues.backfill_pr_lifecycle_state.api_interval_s",
    type=Float,
    default=0.1,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "issues.backfill_pr_lifecycle_state.rate_limited_backoff_s",
    type=Float,
    default=5.0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

register(
    "seer.supergroups_backfill_lightweight.killswitch",
    type=Bool,
    default=False,
    flags=FLAG_MODIFIABLE_BOOL | FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "seer.supergroups_backfill_lightweight.batch_size",
    type=Int,
    default=40,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "seer.supergroups_backfill_lightweight.inter_batch_delay_s",
    type=Int,
    default=5,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "seer.supergroups_backfill_lightweight.max_failures_per_batch",
    type=Int,
    default=20,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# ## sentry.killswitches
#
# The following options are documented in sentry.killswitches in more detail
register(
    "store.load-shed-group-creation-projects",
    type=Any,
    default=[],
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "store.load-shed-pipeline-projects",
    type=Any,
    default=[],
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "store.load-shed-parsed-pipeline-projects",
    type=Any,
    default=[],
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "store.load-shed-save-event-projects",
    type=Any,
    default=[],
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "store.load-shed-process-event-projects",
    type=Any,
    default=[],
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "store.load-shed-process-event-projects-gradual",
    type=Dict,
    default={},
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
# Applies load shedding per project gradually. 1.0 means full load shedding
# 0.0 or no config means no load shedding.
register(
    "store.load-shed-symbolicate-event-projects",
    type=Any,
    default=[],
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "store.load-shed-gpu-crash-projects",
    type=Any,
    default=[],
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "post_process.get-autoassign-owners",
    type=Sequence,
    default=[],
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "post_process.disable-pipeline-steps",
    type=Sequence,
    default=[],
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "api.organization.disable-last-deploys",
    type=Sequence,
    default=[],
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Switch for new logic for release health metrics, based on filtering on org & project ids
register(
    "release-health.use-org-and-project-filter",
    type=Bool,
    default=False,
    flags=FLAG_MODIFIABLE_BOOL | FLAG_AUTOMATOR_MODIFIABLE,
)

register(
    "release-health.disable-release-last-seen-update",
    type=Bool,
    default=False,
    flags=FLAG_MODIFIABLE_BOOL | FLAG_AUTOMATOR_MODIFIABLE,
)

register(
    "release-health.monitor-release-adoption-jitter-seconds",
    type=Int,
    default=45 * 60,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)


# All Relay options (statically authenticated Relays can be registered here)
# Whether Relay requests sent from internal ip addresses should be allowed even if the
# credentials can not be verified.
register("relay.allow_internal_ip_auth", default=True, flags=FLAG_AUTOMATOR_MODIFIABLE)

# Relay should emit a usage metric to track total spans.
register("relay.span-usage-metric", default=False, flags=FLAG_AUTOMATOR_MODIFIABLE)

# When True, schedule_invalidate_project_config calls the invalidation callback
# directly when outside an atomic block, instead of going through
# transaction.on_commit(). This fixes TransactionManagementError in the
# taskworker where autocommit is off.
register(
    "relay.invalidation-direct-outside-atomic",
    default=False,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Controls the encoding used in Relay for encoding distributions and sets
# when writing to Kafka.
#
# Key is the metric namespace (as used by Relay) and the value is the desired encoding.
register("relay.metric-bucket-set-encodings", default={}, flags=FLAG_AUTOMATOR_MODIFIABLE)
register(
    "relay.metric-bucket-distribution-encodings",
    default={},
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Write new kafka headers in eventstream
register("eventstream:kafka-headers", default=True, flags=FLAG_AUTOMATOR_MODIFIABLE)

# Post process forwarder options
# Gets data from Kafka headers
register(
    "post-process-forwarder:kafka-headers",
    default=True,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Subscription queries sampling rate
register("subscriptions-query.sample-rate", default=0.01, flags=FLAG_AUTOMATOR_MODIFIABLE)


# The ratio of events for which we emit verbose apple symbol stats.
#
# This is to allow collecting more information on why symx is not performing as it should.
register("symbolicate.symx-logging-rate", default=0.0, flags=FLAG_AUTOMATOR_MODIFIABLE)

# The list of specific os_name+os_version for which we log extra infromation.
#
# This is done since SYMX is not performing bad across the board but rather only in specific case (what we are interested in).
register("symbolicate.symx-os-description-list", default=[], flags=FLAG_AUTOMATOR_MODIFIABLE)

# Drop delete_old_primary_hash messages for a particular project.
register(
    "reprocessing2.drop-delete-old-primary-hash",
    default=[],
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# The poll limit for the tempest service.
#
# 25 every 1 min ~ 36k per day
register("tempest.poll-limit", default=25, flags=FLAG_AUTOMATOR_MODIFIABLE)

# Timeout in seconds for fetching the latest crash ID from Tempest.
# This should be less than the task processing_deadline_duration (60s).
register("tempest.latest-id-timeout", default=55, flags=FLAG_AUTOMATOR_MODIFIABLE)

# Timeout in seconds for fetching crashes from Tempest.
# This should be less than the task processing_deadline_duration (60s).
register("tempest.crashes-timeout", default=55, flags=FLAG_AUTOMATOR_MODIFIABLE)

# Task processing deadline in seconds (for documentation/monitoring reference).
# Note: The actual @instrumented_task decorator requires compile-time constants,
# so changing this option won't affect running tasks. This documents the expected
# value and can be used for configuring monitoring alerts.
register("tempest.task-deadline-seconds", default=60, flags=FLAG_AUTOMATOR_MODIFIABLE)

# Extra buffer time (in seconds) added to task deadline for lock duration.
# Lock duration = task-deadline-seconds + lock-buffer-seconds
# This ensures the lock outlives the task to prevent race conditions.
register("tempest.lock-buffer-seconds", default=30, flags=FLAG_AUTOMATOR_MODIFIABLE)

# BEGIN ABUSE QUOTAS

# Example:
# >>> org = Organization.objects.get(slug='foo')
# >>> org.update_option("project-abuse-quota.transaction-limit", 42)
# >>> for q in SubscriptionQuota()._get_abuse_quotas(org): print(q.to_json())
# {'id': 'pat', 'scope': 'project', 'categories': ['transaction'], 'limit': 420, 'window': 10, 'reasonCode': 'project_abuse_limit'}
# You can see that for this organization, 42 transactions per second
# is effectively enforced as 420/s because the rate limiting window is 10 seconds.

# DEPRECATED (only in use by getsentry).
# Use "project-abuse-quota.window" instead.
register(
    "getsentry.rate-limit.window",
    type=Int,
    default=10,
    flags=FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)

# Relay isn't effective at enforcing 1s windows - 10 seconds has worked well.
# If the limit is negative, then it means completely blocked.
# I don't see this value needing to be tweaked on a per-org basis,
# so for now the org option "project-abuse-quota.window" doesn't do anything.
register(
    "project-abuse-quota.window",
    type=Int,
    default=10,
    flags=FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)

# DEPRECATED. Use "project-abuse-quota.error-limit" instead.
# This is set to 0: don't limit by default, because it is configured in production.
# The DEPRECATED org option override is "sentry:project-error-limit".
register(
    "getsentry.rate-limit.project-errors",
    type=Int,
    default=0,
    flags=FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)
# DEPRECATED. Use "project-abuse-quota.transaction-limit" instead.
# This is set to 0: don't limit by default, because it is configured in production.
# The DEPRECATED org option override is "sentry:project-transaction-limit".
register(
    "getsentry.rate-limit.project-transactions",
    type=Int,
    default=0,
    flags=FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)

# These are set to 0: don't limit by default.
# These have yet to be configured in production.
# For errors and transactions, the above DEPRECATED options take
# precedence for now, until we decide on values to set for all these.
# Set the same key as an org option which will override these values for the org.
# Similarly, for now, the DEPRECATED org options "sentry:project-error-limit"
# and "sentry:project-transaction-limit" take precedence.
register(
    "project-abuse-quota.error-limit",
    type=Int,
    default=0,
    flags=FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "project-abuse-quota.transaction-limit",
    type=Int,
    default=0,
    flags=FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "project-abuse-quota.attachment-limit",
    type=Int,
    default=0,
    flags=FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "project-abuse-quota.attachment-item-limit",
    type=Int,
    default=0,
    flags=FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "project-abuse-quota.session-limit",
    type=Int,
    default=0,
    flags=FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "project-abuse-quota.span-limit",
    type=Int,
    default=0,
    flags=FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)

register(
    "organization-abuse-quota.metric-bucket-limit",
    type=Int,
    default=0,
    flags=FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)


for mabq in build_metric_abuse_quotas():
    register(
        mabq.option,
        type=Int,
        default=0,
        flags=FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
    )

# END ABUSE QUOTAS

# Send event messages for specific project IDs to random partitions in Kafka
# contents are a list of project IDs to message types to be randomly assigned
# e.g. [{"project_id": 2, "message_type": "error"}, {"project_id": 3, "message_type": "transaction"}]
register(
    "kafka.send-project-events-to-random-partitions",
    default=[],
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Default brownout crontab for api deprecations
# Used when a deprecation doesn't have a custom key defined.
register(
    "api.deprecation.brownout-cron",
    default="0 12 * * *",
    type=String,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
# Brownout duration fallback in seconds.
# Used when a deprecation doesn't have a custom key defined.
register(
    "api.deprecation.brownout-duration",
    type=Int,
    default=60,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Brownout schedule for the deprecated alerts API endpoints.
# 5 minute blackout every half hour
register(
    "api.deprecation.alerts-cron",
    default="0,30 * * * *",
    type=String,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "api.deprecation.alerts-duration",
    type=Int,
    default=300,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Brownout schedule for API requests that query the legacy transactions,
# discover, and events datasets. 1 minute blackout at noon UTC.
register(
    "api.deprecation.legacy-datasets-cron",
    default="0 12 * * *",
    type=String,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "api.deprecation.legacy-datasets-duration",
    type=Int,
    default=60,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Option to disable misbehaving use case IDs
register(
    "sentry-metrics.indexer.disabled-namespaces",
    default=[],
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# An option to tune the percentage of cache keys that gets replenished during indexer resolve
register(
    "sentry-metrics.indexer.disable-memcache-replenish-rollout",
    default=0.0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# An option to enable reading from the new schema for the caching indexer
register(
    "sentry-metrics.indexer.read-new-cache-namespace",
    default=False,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# An option to enable writing from the new schema for the caching indexer
register(
    "sentry-metrics.indexer.write-new-cache-namespace",
    default=False,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Option to control sampling percentage of schema validation on the release health metrics
# pipeline based on namespace.
register(
    "sentry-metrics.indexer.release-health.schema-validation-rules",
    default={},  # empty dict means validate schema for all use cases
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Option to enable orjson for JSON parsing in reconstruct_messages function
register(
    "sentry-metrics.indexer.reconstruct.enable-orjson",
    default=0.0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)


# Option to remove support for percentiles on a per-use case basis.
# Add the use case name (e.g. "custom") to this list
# to disable percentiles storage for the use case
register(
    "sentry-metrics.drop-percentiles.per-use-case",
    default=[],
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Global and per-organization limits on the writes to the string indexer's DB.
#
# Format is a list of dictionaries of format {
#   "window_seconds": ...,
#   "granularity_seconds": ...,
#   "limit": ...
# }
#
# See sentry.ratelimiters.sliding_windows for an explanation of what each of
# those terms mean.
#
# Note that changing either window or granularity_seconds of a limit will
# effectively reset it, as the previous data can't/won't be converted.
register(
    "sentry-metrics.writes-limiter.limits.transactions.per-org",
    default=[],
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "sentry-metrics.writes-limiter.limits.sessions.per-org",
    default=[],
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "sentry-metrics.writes-limiter.limits.spans.per-org",
    default=[],
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "sentry-metrics.writes-limiter.limits.releasehealth.per-org",
    default=[],
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "sentry-metrics.writes-limiter.limits.custom.per-org",
    default=[],
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

register(
    "sentry-metrics.writes-limiter.limits.transactions.global",
    default=[],
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "sentry-metrics.writes-limiter.limits.sessions.global",
    default=[],
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "sentry-metrics.writes-limiter.limits.spans.global",
    default=[],
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "sentry-metrics.writes-limiter.limits.releasehealth.global",
    default=[],
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "sentry-metrics.writes-limiter.limits.custom.global",
    default=[],
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

register(
    "sentry-metrics.10s-granularity",
    default=False,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Flag to determine whether abnormal_mechanism tag should be extracted
register(
    "sentry-metrics.releasehealth.abnormal-mechanism-extraction-rate",
    default=0.0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)


register(
    "sentry-metrics.synchronized-rebalance-delay",
    default=15,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Performance issue option for *all* performance issues detection
register(
    "performance.issues.all.problem-detection",
    default=1.0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Individual system-wide options in case we need to turn off specific detectors for load concerns, ignoring the set project options.
register(
    "performance.issues.compressed_assets.problem-creation",
    default=1.0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "performance.issues.consecutive_db.problem-creation",
    default=1.0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "performance.issues.consecutive_http.problem-creation",
    default=1.0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "performance.issues.large_http_payload.problem-creation",
    default=1.0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "performance.issues.n_plus_one_db.problem-creation",
    default=1.0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "performance.issues.file_io_main_thread.problem-creation",
    default=1.0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "performance.issues.db_main_thread.problem-creation",
    default=1.0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "performance.issues.n_plus_one_api_calls.problem-creation",
    default=1.0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "performance.issues.slow_db_query.problem-creation",
    default=1.0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "performance.issues.render_blocking_assets.problem-creation",
    default=1.0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "performance.issues.m_n_plus_one_db.problem-creation",
    default=1.0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "performance.issues.http_overhead.problem-creation",
    default=1.0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "performance.issues.sql_injection.problem-creation",
    default=0.0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "performance.issues.query_injection.problem-creation",
    default=0.0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Fingerprint N+1 DB and Slow DB Query issues on Relay's span group instead of Sentry's span hash.
# Switching regroups existing issues of those types once.
register(
    "performance.issues.db.fingerprint-use-span-group",
    type=Bool,
    default=False,
    flags=FLAG_MODIFIABLE_BOOL | FLAG_AUTOMATOR_MODIFIABLE,
)

# System-wide options for default performance detection settings for any org opted into the performance-issues-ingest feature. Meant for rollout.
register(
    "performance.issues.n_plus_one_db.count_threshold",
    default=5,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "performance.issues.n_plus_one_db.duration_threshold",
    default=50.0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "performance.issues.slow_db_query.duration_threshold",
    default=1000.0,  # ms
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "performance.issues.render_blocking_assets.fcp_minimum_threshold",
    default=2000.0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "performance.issues.render_blocking_assets.fcp_maximum_threshold",
    default=10000.0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "performance.issues.render_blocking_assets.fcp_ratio_threshold",
    default=0.33,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "performance.issues.render_blocking_assets.size_threshold",
    default=500000,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "performance.issues.consecutive_http.max_duration_between_spans",
    default=500,  # ms
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "performance.issues.consecutive_http.consecutive_count_threshold",
    default=3,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "performance.issues.consecutive_http.span_duration_threshold",
    default=500,  # ms
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "performance.issues.consecutive_http.min_time_saved_threshold",
    default=2000,  # ms
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "performance.issues.large_http_payload.size_threshold",
    default=300000,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)  # 1MB
register(
    "performance.issues.large_http_payload.filtered_paths",
    default="",
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "performance.issues.db_on_main_thread.total_spans_duration_threshold",
    default=16,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)  # ms
register(
    "performance.issues.file_io_on_main_thread.total_spans_duration_threshold",
    default=16,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)  # ms
register(
    "performance.issues.uncompressed_asset.size_threshold",
    default=500 * 1024,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)  # 512 kilo bytes
register(
    "performance.issues.uncompressed_asset.duration_threshold",
    default=300,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)  # ms
register(
    "performance.issues.consecutive_db.min_time_saved_threshold",
    default=100,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)  # ms
register(
    "performance.issues.http_overhead.http_request_delay_threshold",
    default=250,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)  # ms
register(
    "performance.issues.n_plus_one_api_calls.total_duration",
    default=300,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)  # ms
register(
    "performance.issues.sql_injection.query_value_length_threshold",
    default=3,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Adjusting some time buffers in the trace endpoint
register(
    "performance.traces.pagination.max-iterations",
    type=Int,
    default=1,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "performance.traces.pagination.query-limit",
    type=Int,
    default=10_000,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "performance.traces.pagination.max-timeout",
    type=Float,
    default=0.0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

register(
    "performance.traces.transaction_query_timebuffer_days",
    type=Float,
    default=1.5,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)  # days
register(
    "performance.traces.span_query_timebuffer_hours",
    type=Float,
    default=1.0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)  # hours
register(
    "performance.traces.trace-item-details-timebuffer-minutes",
    type=Float,
    default=5.0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)  # minutes
register(
    "performance.traces.query_timestamp_projects",
    type=Bool,
    default=False,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "performance.traces.trace-explorer-skip-recent-seconds",
    type=Int,
    default=0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "performance.traces.check_span_extraction_date",
    type=Bool,
    default=False,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    # the timestamp that spans extraction was enabled for this environment
    "performance.traces.spans_extraction_date",
    type=Int,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "performance.trace.span_with_errors_ok_status.sample_rate",
    type=Float,
    default=0.0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

register(
    "performance.spans-tags-key.max",
    type=Int,
    default=1000,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "performance.spans-tags-values.max",
    type=Int,
    default=1000,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "explore.trace-items.keys.max",
    type=Int,
    default=1000,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "explore.trace-items.values.max",
    type=Int,
    default=1000,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)


# Used for the z-score when calculating the margin of error in performance
register(
    "performance.extrapolation.confidence.z-score",
    type=Float,
    default=1.96,
    flags=FLAG_ALLOW_EMPTY | FLAG_AUTOMATOR_MODIFIABLE,
)

# Dynamic Sampling system-wide options
# Number of large transactions to retrieve from Snuba for transaction re-balancing.
register(
    "dynamic-sampling.prioritise_transactions.num_explicit_large_transactions",
    30,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
# Lower bound on the per-transaction sample rate produced by transaction rebalancing. When a project
# has many low-volume transaction classes, the per-class ideal collapses to a near-zero rate and the
# highest-volume transactions are pushed to a huge extrapolation factor (1 / rate), making their
# extrapolated volume spiky and the sampling distribution non-ergodic. Flooring the explicit rates at
# this value caps that factor at 1 / min_sample_rate and reclaims the cost from the implicit (tail)
# rate. The floor is clamped to the project's overall rate, so it never raises a class above it.
# 0.0 disables the floor (default), preserving the previous behaviour until rolled out via automator.
register(
    "dynamic-sampling.prioritise_transactions.min_sample_rate",
    default=0.0,
    flags=FLAG_MODIFIABLE_RATE | FLAG_AUTOMATOR_MODIFIABLE,
)

# TTL in minutes of the recalibration factor stored in Redis.
register(
    "dynamic-sampling.recalibration.factor-ttl-minutes",
    type=Int,
    default=10,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# When True, a recalibration factor outside the rebalance bounds is clamped to the
# nearest bound instead of deleted. Deletion drops the factor back to 1.0 for a full
# cycle, which makes the effective sample rate oscillate; clamping keeps it steady.
register(
    "dynamic-sampling.recalibration.clamp-factor",
    default=False,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Stops dynamic sampling rules from being emitted in relay config.
# This is required for ST instances that have flakey flags as we want to be able kill DS ruining customer data if necessary.
# It is only a killswitch for behaviour, it may actually increase infra load if flipped for a user currently being sampled.
register("dynamic-sampling.config.killswitch", default=False, flags=FLAG_AUTOMATOR_MODIFIABLE)

# Killswitch for the per-org dynamic sampling pipeline. When set to True, the
# scheduled entry point exits before it can enqueue work.
register(
    "dynamic-sampling.per_org.killswitch",
    default=False,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Share of organizations the per-org dynamic sampling pipeline runs for, keyed on
# organization id. 1.0 runs it for every org and is the default, so that the pipeline
# works without any option set; 0.0 stops it for every org. Intermediate values select a
# stable hash-based subset, so lowering and raising the rate does not reshuffle which
# orgs run.
register(
    "dynamic-sampling.per_org.rollout-rate",
    type=Float,
    default=1.0,
    flags=FLAG_MODIFIABLE_RATE | FLAG_AUTOMATOR_MODIFIABLE,
)

# Sample rate for metrics emitted by the per-org dynamic sampling pipeline
# (status counters, org_status counters, duration timer). 1.0 emits every
# event; lower values drop events proportionally. Use this to reduce metric
# volume/cost when the pipeline is rolled out to many organizations.
register(
    "dynamic-sampling.per_org.metrics-sample-rate",
    type=Float,
    default=1.0,
    flags=FLAG_MODIFIABLE_RATE | FLAG_AUTOMATOR_MODIFIABLE,
)

# Per-project sample rate overrides for custom dynamic sampling. Maps a stringified
# project id to a fixed sample rate (0.0-1.0) that hard-replaces the rate the custom
# dynamic sampling path would otherwise compute for that project. Example:
# {"12345": 0.5}. An empty mapping disables the override.
register(
    "dynamic-sampling.sample-rate-override-per-project",
    default={},
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# === Hybrid cloud subsystem options ===
# UI rollout
register(
    "hybrid_cloud.disable_relative_upload_urls",
    default=False,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "hybrid_cloud.disable_tombstone_cleanup",
    default=False,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# List of event IDs to pass through
register(
    "hybrid_cloud.audit_log_event_id_invalid_pass_list",
    default=[],
    type=Sequence,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)


# Feature flagging error capture rate.
# When feature flagging has faults, it can become very high volume and we can overwhelm sentry.
register("features.error.capture_rate", default=0.1, flags=FLAG_AUTOMATOR_MODIFIABLE)

# Retry controls
register("hybridcloud.regionsiloclient.retries", default=5, flags=FLAG_AUTOMATOR_MODIFIABLE)
register("hybridcloud.rpc.retries", default=5, flags=FLAG_AUTOMATOR_MODIFIABLE)
# Seconds a pooled RPC session may sit idle before it is replaced; 0 disables.
register(
    "hybridcloud.rpc.connection_max_idle_seconds",
    default=0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register("hybridcloud.integrationproxy.retries", default=5, flags=FLAG_AUTOMATOR_MODIFIABLE)
register(
    "hybridcloud.integrationproxy.retry_max_sleep",
    default=60,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "hybridcloud.integrationproxy.respect_retry_after",
    default=False,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
# Seconds a cell waits for the integration proxy beyond the timeout it forwards to control, so
# that control's own work before calling the provider doesn't make the cell give up first.
register(
    "hybridcloud.integrationproxy.cell_timeout_margin",
    default=2.0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "hybridcloud.rpc.method_retry_overrides",
    default={},
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "hybridcloud.rpc.method_timeout_overrides",
    default={},
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
# Per-destination circuit breaker for outbound RPCs. `enabled` tracks outcomes and
# records would-be rejections; `enforce` actually rejects calls while the breaker is open.
register(
    "hybridcloud.rpc.circuit-breaker.enabled",
    type=Bool,
    default=False,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "hybridcloud.rpc.circuit-breaker.enforce",
    type=Bool,
    default=False,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "hybridcloud.rpc.circuit-breaker.config",
    type=Dict,
    default={
        "error_limit_window": 60,  # seconds
        "broken_state_duration": 30,  # seconds
        "threshold": 0.5,  # fraction of calls that must fail to trip
        "floor": 50,  # minimum failures before the threshold applies
    },
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
# Calls slower than this count as failures: a slow destination ties up workers the
# same way a failing one does.
register(
    "hybridcloud.rpc.circuit-breaker.slow-call-seconds",
    type=Float,
    default=5.0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
# Destinations (cell names, or "control") whose calls are rejected outright, whatever the
# options above say. A manual switch for cutting off a cell during an outage.
register(
    "hybridcloud.rpc.circuit-breaker.force-open-destinations",
    type=Sequence,
    default=[],
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "hybridcloud.apigateway.use_pooling.rate",
    default=0.0,
    type=Float,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Webhook processing controls
# Most threads a skip-on-failure claim delivers on, bounded by the records it
# claimed.
register(
    "hybridcloud.webhookpayload.worker_threads",
    default=16,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
# How many payloads over the rate window one delivery thread should be worth. Times
# `worker_threads`, this is the depth a mailbox reaches before its split widens, so
# lowering it splits sooner and wider. Tunable because the right value is not known:
# the `buckets` tag on `hybridcloud.webhookpayload.mailbox_routing` is what would
# settle it.
register(
    "hybridcloud.webhookpayload.payloads_per_thread",
    default=4,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
# Most mailboxes one integration's split may occupy; past it they simply grow deeper.
# A safety valve on how many scheduler rows and dispatch slots one sender can take.
# Rounded down to a power of two when read: the split climbs a ladder of doublings,
# and a cap off that ladder makes a resize into it re-map nearly every key instead of
# half.
register(
    "hybridcloud.webhookpayload.max_mailbox_buckets",
    default=128,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
# Providers whose mailbox drains skip a failed message and keep going instead of
# aborting. Also gates concurrent delivery: only these providers' claims deliver
# on `worker_threads` threads, and only they dispatch from the due head. Only safe for
# providers whose cell-side handlers tolerate reordering, since a skipped or
# concurrently delivered message can land after the ones behind it. Providers not
# listed deliver strictly: one record at a time, in order, stopping on failure.
register(
    "hybridcloud.webhookpayload.skip_on_failure_providers",
    type=Sequence,
    default=[
        "github",
        "github_enterprise",
        "bitbucket",
        "bitbucket_server",
        "gitlab",
        "jira",
        "jira_server",
        "vsts",
        "msteams",
    ],
    flags=FLAG_ALLOW_EMPTY | FLAG_AUTOMATOR_MODIFIABLE,
)
# How many chained drains a strict provider's mailbox may run per lineage,
# counting the ordinary dispatch as the first link: at 1 a finished drain never
# chains, and each increment lets a busy mailbox re-dispatch itself once more
# before falling back to the scheduler.
register(
    "hybridcloud.webhookpayload.max_chain_depth",
    default=8,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
# Break glass for inbound webhook floods. Matching webhooks are dropped with a
# 429 before any WebhookPayload row is written, and whatever the sender does not
# redeliver is lost. Conditions are documented in sentry.killswitches.
register(
    "hybridcloud.webhookpayload.shed-inbound",
    type=Sequence,
    default=[],
    flags=FLAG_ALLOW_EMPTY | FLAG_AUTOMATOR_MODIFIABLE,
)
# Kill switches for the extra per-tick outbox observability queries run by the
# outbox scheduler. Both add full or per-shard aggregates over the outbox
# tables, so they can be turned off if they become expensive during a backlog.
register(
    "hybridcloud.outbox.category_depth_metric.enabled",
    default=True,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "hybridcloud.outbox.deep_shard_logging.enabled",
    default=True,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
# Shards with at least this many queued rows are logged with their sharding
# columns and dominant category by the scheduler.
register(
    "hybridcloud.outbox.deep_shard_logging.threshold",
    default=10_000,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
# Outbox category names (e.g. ORGANIZATION_MEMBER_UPDATE) whose synchronous
# drains are tagged with the calling endpoint or task. Opt-in to bound cardinality.
register(
    "hybridcloud.outbox.sync_drain_caller_tag.categories",
    type=Sequence,
    default=[],
    flags=FLAG_ALLOW_EMPTY | FLAG_AUTOMATOR_MODIFIABLE,
)
# Outbox contexts opened at this depth or deeper are counted, tagged with their depth and
# the calling endpoint or task. The outermost context is depth 1; 0 reports nothing.
register(
    "hybridcloud.outbox.context_depth_metric.min_depth",
    type=Int,
    default=0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
# Replicate Organization writes to control asynchronously, except where control needs
# the change right away.
register(
    "hybridcloud.outbox.organization_async_replication.enabled",
    default=False,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
# Replicate OrganizationMember writes to control asynchronously, except where control
# needs the change right away.
register(
    "hybridcloud.outbox.organization_member_async_replication.enabled",
    default=False,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "hybridcloud.outbox.sentry_app_installation_delete_async.enabled",
    default=False,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
# 2FA logins don't wait for cells to clear their cached user; the scheduled outbox drain does it.
register(
    "hybridcloud.outbox.authenticator_mark_used_async.enabled",
    default=False,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
# Leave telling control about a deleted project to the scheduled outbox drain.
register(
    "hybridcloud.outbox.project_delete_async.enabled",
    default=False,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
# Break glass controls
register(
    "hybrid_cloud.rpc.disabled-service-methods",
    default=[],
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
# == End hybrid cloud subsystem

# Decides whether an incoming transaction triggers an update of the clustering rule applied to it.
register("txnames.bump-lifetime-sample-rate", default=0.1, flags=FLAG_AUTOMATOR_MODIFIABLE)

# === Nodestore related runtime options ===

register(
    "nodestore.set-subkeys.enable-set-cache-item",
    default=True,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# TTL in seconds for nodestore cache entries. Event bodies are immutable
# so longer TTLs are safe and improve cache hit rates for batch reads
# (e.g. group events list endpoint).
register(
    "nodestore.cache-ttl",
    default=300,
    type=Int,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# === Backpressure related runtime options ===

# Enables monitoring of services for backpressure management.
register("backpressure.monitoring.enabled", default=False, flags=FLAG_AUTOMATOR_MODIFIABLE)
# How often the monitor will check service health.
register("backpressure.monitoring.interval", default=5, flags=FLAG_AUTOMATOR_MODIFIABLE)

# Enables checking consumer health for backpressure management.
register("backpressure.checking.enabled", default=False, flags=FLAG_AUTOMATOR_MODIFIABLE)
# How often a consumer will check for its health in a debounced fassion.
register("backpressure.checking.interval", default=5, flags=FLAG_AUTOMATOR_MODIFIABLE)


# How long a status is persisted, which means that updates to health status can be paused for that long before consumers will assume things are unhealthy
register("backpressure.status_ttl", default=60, flags=FLAG_AUTOMATOR_MODIFIABLE)

# The high-watermark levels per-service which will mark a service as unhealthy.
# This should mirror the `SENTRY_PROCESSING_SERVICES` setting.
register(
    "backpressure.high_watermarks.attachments-store",
    default=0.8,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "backpressure.high_watermarks.processing-locks",
    default=0.8,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "backpressure.high_watermarks.post-process-locks",
    default=0.8,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Killswitch for monitor check-ins
register(
    "crons.organization.disable-check-in",
    type=Sequence,
    default=[],
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Temporary killswitch to enable dispatching incident occurrences into the
# incident_occurrence_consumer
register(
    "crons.dispatch_incident_occurrences_to_consumer",
    default=False,
    flags=FLAG_BOOL | FLAG_AUTOMATOR_MODIFIABLE,
)

# Enables recording tick volume metrics and tick decisions based on those
# metrics. Decisions are used to delay notifications in a system incident.
register(
    "crons.system_incidents.collect_metrics",
    default=False,
    flags=FLAG_BOOL | FLAG_AUTOMATOR_MODIFIABLE,
)

# Enables the the crons incident occurrence consumer to consider the clock-tick
# decision made based on volume metrics to determine if a incident occurrence
# should be processed, delayed, or dropped entirely.
register(
    "crons.system_incidents.use_decisions",
    default=False,
    flags=FLAG_BOOL | FLAG_AUTOMATOR_MODIFIABLE,
)

# The threshold that the tick metric must surpass for a tick to be determined
# as anomalous. This value should be negative, since we will only determine an
# incident based on a decrease in volume.
#
# See the `monitors.system_incidents` module for more details
register(
    "crons.system_incidents.pct_deviation_anomaly_threshold",
    default=-10,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# The threshold that the tick metric must surpass to transition to an incident
# state. This should be a fairly high value to avoid false positive incidents.
register(
    "crons.system_incidents.pct_deviation_incident_threshold",
    default=-30,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# This is the number of previous ticks we will consider the tick metrics and
# tick decisions for to determine a decision about the tick being evaluated.
register(
    "crons.system_incidents.tick_decision_window",
    default=5,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Determines how many check-ins per-minute will be allowed per monitor. This is
# used when computing the QuotaConfig for the DataCategory.MONITOR (check-ins)
#
# See the sentry.monitors.rate_limt module for more details.
#
# XXX(epurkhiser): Remember a single check-in may often consist of two check-in
# messages, one for IN_PROGRESS and another for OK.
register(
    "crons.per_monitor_rate_limit",
    type=Int,
    default=6,
    flags=FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)

# Sends relay a quota that limits each monitor environment to
# `crons.per_monitor_rate_limit` check-ins per minute.
register(
    "crons.per_monitor_relay_quota.enabled",
    default=False,
    flags=FLAG_BOOL | FLAG_AUTOMATOR_MODIFIABLE,
)

# Deterministic % of check-ins that use the seat-acceptance timeout wrapper.
# Keyed on project id. Default 0.0 so deploy is a no-op until dialed up via
# sentry-options-automator.
register(
    "crons.check_accept_monitor_checkin.timeout_rollout_rate",
    type=Float,
    default=0.0,
    flags=FLAG_MODIFIABLE_RATE | FLAG_AUTOMATOR_MODIFIABLE,
)

# Bound how long the crons ingest consumer waits on seat/quota acceptance when
# the timeout rollout selects the check-in. On timeout the check-in is accepted
# (fail-open) so a slow quotas backend cannot stall the consumer. Set to 0 to
# disable the timeout wrapper even for selected traffic.
register(
    "crons.check_accept_monitor_checkin.timeout_sec",
    type=Float,
    default=1.0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Killswitch for the monitor clock tick hold.
#
# The hold stalls the monitor clock tick while the partition clock set is short
# of the partition list learned from the clock pulse. This is a protection
# against losing the clock data in Redis, so that partitions arriving after
# data loss are not automatically treated as "the minimum", and incorrectly
# bump the clock to beyond the actual minimum partition timestamp.
#
# Enable this if you want to un-stall the monitors clock. Be aware
# that doing so could result in an incorrect fast-forwarded monitor
# clock time, since the clock will no longer wait to assess the actual minimum
# time from the full partition set.
register(
    "crons.clock_tick.disable_hold_on_missing_partitions",
    default=True,
    flags=FLAG_BOOL | FLAG_AUTOMATOR_MODIFIABLE,
)


# Sets the timeout for webhooks
register(
    "sentry-apps.webhook.timeout.sec",
    default=1.0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
# Webhook timeout overrides by installation organization ID. Values are seconds.
# Example: {"123456": {"webhook_timeout_override": 0.5, "hard_timeout_override": 5.0}}
register(
    "sentry-apps.override.organization_ids.webhook.timeouts.sec",
    type=Dict,
    default={},
    flags=FLAG_ALLOW_EMPTY | FLAG_AUTOMATOR_MODIFIABLE,
)

# Hard timeout for webhook requests to prevent indefinite hangs.
# Must be strictly less than the shortest task processing_deadline_duration that
# calls send_and_save_webhook_request (currently 8s for send_alert_webhook_v2 and
# send_resource_change_webhook), otherwise timeout_alarm raises ValueError.
register(
    "sentry-apps.webhook.hard-timeout.sec",
    default=5.0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Circuit breaker configuration for webhook endpoint failure detection.
# Keys match RateBasedTripStrategyConfig + CircuitBreakerConfig
register(
    "sentry-apps.webhook.circuit-breaker.config",
    type=Dict,
    default={
        "error_limit_window": 600,  # 10 minutes
        "broken_state_duration": 300,  # 5 minutes
        "threshold": 0.5,  # 50% error rate
        "floor": 500,  # 500 errors before error rate check applies
        "metrics_key": "sentry-app.webhook",  # to avoid high cardinality slug tag
    },
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Enables statistical detectors for a project
register(
    "statistical_detectors.enable",
    default=False,
    flags=FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)
# Anomaly detection rollout limits (sentry.anomaly_detection.schedule)
# Whether this cell scans for anomaly detectors to schedule and cleans up their state.
register(
    "anomaly_detection.schedule.enabled",
    type=Bool,
    default=False,
    flags=FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "anomaly_detection.max_organizations_per_tick",
    type=Int,
    default=20,
    flags=FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "anomaly_detection.max_projects_per_organization",
    type=Int,
    default=10,
    flags=FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "anomaly_detection.max_catchup_minutes",
    type=Int,
    default=15,
    flags=FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)
# Checkpoints further behind than this restart cold instead of replaying the gap.
register(
    "anomaly_detection.max_resume_lag_minutes",
    type=Int,
    default=60,
    flags=FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)
# Optional evaluator stages. Off until their precision is proven in production.
register(
    "anomaly_detection.rate_shifts.enabled",
    type=Bool,
    default=False,
    flags=FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "anomaly_detection.novelty_admission.enabled",
    type=Bool,
    default=False,
    flags=FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "anomaly_detection.shared_dependencies.enabled",
    type=Bool,
    default=False,
    flags=FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "statistical_detectors.query.batch_size",
    type=Int,
    default=100,
    flags=FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "statistical_detectors.query.transactions.timeseries_days",
    type=Int,
    default=14,
    flags=FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "statistical_detectors.query.functions.timeseries_days",
    type=Int,
    default=14,
    flags=FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "statistical_detectors.ratelimit.ema",
    type=Int,
    default=-1,
    flags=FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)

register(
    "statistical_detectors.throughput.threshold.transactions",
    default=50,
    type=Int,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

register(
    "statistical_detectors.throughput.threshold.functions",
    default=25,
    type=Int,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

register(
    "metric_alerts.extended_max_subscriptions",
    default=1250,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "metric_alerts.extended_max_subscriptions_orgs",
    default=[],
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# SDK Crash Detection
#
# The project ID belongs to the sentry organization: https://sentry.sentry.io/projects/cocoa-sdk-crashes/?project=4505469596663808.
register(
    "issues.sdk_crash_detection.cocoa.project_id",
    default=4505469596663808,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

register(
    "issues.sdk_crash_detection.cocoa.sample_rate",
    default=1.0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# The project ID belongs to the sentry organization: https://sentry.sentry.io/projects/cocoa-sdk-crashes/?project=4506155486085120.
register(
    "issues.sdk_crash_detection.react-native.project_id",
    default=4506155486085120,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# The allowlist of org IDs that the react-native crash detection is enabled for.
register(
    "issues.sdk_crash_detection.react-native.organization_allowlist",
    type=Sequence,
    default=[],
    flags=FLAG_ALLOW_EMPTY | FLAG_AUTOMATOR_MODIFIABLE,
)

register(
    "issues.sdk_crash_detection.react-native.sample_rate",
    default=0.0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

register(
    "issues.sdk_crash_detection.java.project_id",
    default=0,
    type=Int,
    flags=FLAG_ALLOW_EMPTY | FLAG_AUTOMATOR_MODIFIABLE,
)

# The allowlist of org IDs that the java crash detection is enabled for.
register(
    "issues.sdk_crash_detection.java.organization_allowlist",
    type=Sequence,
    default=[],
    flags=FLAG_ALLOW_EMPTY | FLAG_AUTOMATOR_MODIFIABLE,
)

register(
    "issues.sdk_crash_detection.java.sample_rate",
    default=0.0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

register(
    "issues.sdk_crash_detection.native.project_id",
    default=0,
    type=Int,
    flags=FLAG_ALLOW_EMPTY | FLAG_AUTOMATOR_MODIFIABLE,
)

register(
    "issues.sdk_crash_detection.native.organization_allowlist",
    type=Sequence,
    default=[],
    flags=FLAG_ALLOW_EMPTY | FLAG_AUTOMATOR_MODIFIABLE,
)

register(
    "issues.sdk_crash_detection.native.sample_rate",
    default=0.0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

register(
    "issues.sdk_crash_detection.dart.project_id",
    default=0,
    type=Int,
    flags=FLAG_ALLOW_EMPTY | FLAG_AUTOMATOR_MODIFIABLE,
)

register(
    "issues.sdk_crash_detection.dart.organization_allowlist",
    type=Sequence,
    default=[],
    flags=FLAG_ALLOW_EMPTY | FLAG_AUTOMATOR_MODIFIABLE,
)

register(
    "issues.sdk_crash_detection.dart.sample_rate",
    default=0.0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

register(
    "issues.sdk_crash_detection.dotnet.project_id",
    default=0,
    type=Int,
    flags=FLAG_ALLOW_EMPTY | FLAG_AUTOMATOR_MODIFIABLE,
)

register(
    "issues.sdk_crash_detection.dotnet.organization_allowlist",
    type=Sequence,
    default=[],
    flags=FLAG_ALLOW_EMPTY | FLAG_AUTOMATOR_MODIFIABLE,
)

register(
    "issues.sdk_crash_detection.dotnet.sample_rate",
    default=0.0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# END: SDK Crash Detection

register(
    # Lists the shared resource ids we want to account usage for.
    "shared_resources_accounting_enabled",
    default=[],
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)


# Relocation: whether or not the self-serve API for the feature is enabled. When set on a region
# silo, this flag controls whether or not that region's API will serve relocation requests to
# non-superuser clients. When set on the control silo, it can be used to regulate whether or not
# certain global UI (ex: the relocation creation form at `/relocation/`) is visible to users.
register(
    "relocation.enabled",
    default=False,
    flags=FLAG_BOOL | FLAG_AUTOMATOR_MODIFIABLE,
)

# Relocation: the step at which new relocations should be autopaused, requiring admin approval
# before continuing.
# DEPRECATED: will be removed after the new `relocation.autopause.*` options are fully rolled out.
register(
    "relocation.autopause",
    default="",
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Relocation: the step at which new `SELF_HOSTED` relocations should be autopaused, requiring an
# admin to unpause before continuing.
register(
    "relocation.autopause.self-hosted",
    default="",
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Relocation: the step at which new `SELF_HOSTED` relocations should be autopaused, requiring an
# admin to unpause before continuing.
register(
    "relocation.autopause.saas-to-saas",
    default="",
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Relocation: globally limits the number of small (<=10MB) relocations allowed per silo per day.
register(
    "relocation.daily-limit.small",
    default=0,
    flags=FLAG_SCALAR | FLAG_AUTOMATOR_MODIFIABLE,
)

# Relocation: globally limits the number of medium (>10MB && <=100MB) relocations allowed per silo
# per day.
register(
    "relocation.daily-limit.medium",
    default=0,
    flags=FLAG_SCALAR | FLAG_AUTOMATOR_MODIFIABLE,
)

# Relocation: globally limits the number of large (>100MB) relocations allowed per silo per day.
register(
    "relocation.daily-limit.large",
    default=0,
    flags=FLAG_SCALAR | FLAG_AUTOMATOR_MODIFIABLE,
)

register(
    "profiling.killswitch.ingest-profiles",
    type=Sequence,
    default=[],
    flags=FLAG_ALLOW_EMPTY | FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)

# max number of profiles to use for computing
# the aggregated flamegraph.
register(
    "profiling.flamegraph.profile-set.size",
    type=Int,
    default=100,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# the duration of the first datetime chunk of data queried
# expressed in hours.
register(
    "profiling.flamegraph.query.initial_chunk_delta.hours",
    type=Int,
    default=12,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# the max duration of any datetime chunk of data queried
# expressed in hours.
register(
    "profiling.flamegraph.query.max_delta.hours",
    type=Int,
    default=48,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# The value by which the current delta is multiplied
register(
    "profiling.flamegraph.query.multiplier",
    type=Int,
    default=2,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# list of platform names for which we allow using unsampled profiles for the purpose
# of improving profile (function) metrics
register(
    "profiling.profile_metrics.unsampled_profiles.platforms",
    type=Sequence,
    default=[],
    flags=FLAG_ALLOW_EMPTY | FLAG_AUTOMATOR_MODIFIABLE,
)

# sample rate for tuning the amount of unsampled profiles that we "let through"
register(
    "profiling.profile_metrics.unsampled_profiles.sample_rate",
    default=0.0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# killswitch for profile metrics
register(
    "profiling.profile_metrics.unsampled_profiles.enabled",
    default=False,
    type=Bool,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)


# TODO: For now, only a small number of projects are going through a grouping config transition at
# any given time, so we're sampling at 100% in order to be able to get good signal. Once we've fully
# transitioned to the optimized logic, and before the next config change, we probably either want to
# turn this down or get rid of it in favor of the default 10% sample rate
register(
    "grouping.config_transition.metrics_sample_rate",
    type=Float,
    default=1.0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# This is here in case we want to roll out a new config gradually. Can also be used as a killswitch
# for config upgrades if one is ever needed.
register(
    "grouping.config_transition.config_upgrade_sample_rate",
    type=Float,
    default=1.0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# When handling grouphashes during ingest, use the cache to reduce postgres load. With secondary
# grouphashes we want to use ones which are already there but not create new ones, so we track the
# boolean result of their `.exists()` check. For all existing grouphashes, secondary or not, we know
# that if they already have a group assigned they won't be modified, so in that case we also cache
# the full `GroupHash` object.
register(
    "grouping.use_ingest_grouphash_caching",
    type=Bool,
    default=True,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)


# SPAN BUFFER
# Span buffer killswitch
register(
    "spans.drop-in-buffer",
    type=Sequence,
    default=[],
    flags=FLAG_ALLOW_EMPTY | FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)
# Enables profiling of the process-spans consumer
register(
    "spans.process-spans.profiling.rate",
    type=Float,
    default=0.0,
    flags=FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)
# Timeout for stale segments without a root span to be flushed.
register(
    "spans.buffer.timeout",
    type=Int,
    default=60,
    flags=FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)
# Timeout for completed segments with root span to be flushed.
register(
    "spans.buffer.root-timeout",
    type=Int,
    default=10,
    flags=FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)
# Number of spans to fetch at once from the buffer during flush (SCAN count).
register(
    "spans.buffer.segment-page-size",
    type=Int,
    default=100,
    flags=FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)
# Maximum size of a segment in bytes. Larger segments drop the oldest spans.
register(
    "spans.buffer.max-segment-bytes",
    type=Int,
    default=10 * 1024 * 1024,
    flags=FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)
# TTL for keys in Redis. This is a downside protection in case of bugs.
register(
    "spans.buffer.redis-ttl",
    type=Int,
    default=3600,
    flags=FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)
# Maximum number of segments to fetch and flush per cycle.
register(
    "spans.buffer.max-flush-segments",
    type=Int,
    default=500,
    flags=FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)
# Maximum memory percentage for the span buffer in Redis before rejecting messages.
register(
    "spans.buffer.max-memory-percentage",
    type=Float,
    default=1.0,
    flags=FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)
# Number of seconds the flusher needs to be saturated before we issue backpressure
register(
    "spans.buffer.flusher.backpressure-seconds",
    default=10,
    flags=FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)
# Timeout for flusher checkins before the process is killed and restarted
register(
    "spans.buffer.flusher.max-unhealthy-seconds",
    default=60,
    flags=FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)
# Enable stuck detector to log stack traces when subprocess initialization hangs
register(
    "spans.buffer.flusher.use-stuck-detector",
    default=False,
    flags=FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)
# TTL (in seconds) for the per-segment lock acquired at flush time to
# prevent two flushers from producing the same segment concurrently.
# The lock is explicitly released by the flusher after the segment payloads
# are flushed/produced and metadata are cleaned up.
# Pick a value larger than the expected flush+produce latency but smaller than
# `spans.buffer.root-timeout` so a re-entered segment isn't blocked from its
# next flush cycle. If set to 0, no locks will be acquired.
register(
    "spans.buffer.flusher.flush-lock-ttl",
    type=Int,
    default=0,
    flags=FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)
# Compression level for spans buffer segments. Default -1 disables compression, 0-22 for zstd levels
register(
    "spans.buffer.compression.level",
    type=Int,
    default=0,
    flags=FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)
# Maximum number of subsegments to process in each Redis pipeline. Each
# subsegment triggers an EVALSHA call which can be slow. Set to 0 for unlimited.
register(
    "spans.buffer.pipeline-batch-size",
    type=Int,
    default=0,
    flags=FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)
# Maximum number of spans per EVALSHA call. Large subsegments are split into
# chunks to avoid Lua unpack() limits. Set to 0 for unlimited.
register(
    "spans.buffer.max-spans-per-evalsha",
    type=Int,
    default=0,
    flags=FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)
# Latency threshold in milliseconds for logging slow EVALSHA pipeline operations
register(
    "spans.buffer.evalsha-latency-threshold",
    type=Int,
    default=100,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "spans.buffer.evalsha-cumulative-logger-enabled",
    default=False,
    flags=FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "spans.buffer.flusher-cumulative-logger-enabled",
    default=False,
    flags=FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "spans.buffer.flusher.log-flushed-segments",
    default=False,
    flags=FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)
# List of trace_ids to enable debug logging for. Empty = debug off.
# When set, logs detailed metrics about zunionstore set sizes, key existence, and trace structure.
register(
    "spans.buffer.debug-traces",
    type=Sequence,
    default=[],
    flags=FLAG_ALLOW_EMPTY | FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "spans.buffer.use-msgspec-decoder",
    default=0.0,
    flags=FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "spans.process-segments.schema-validation",
    default=0.0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "spans.process-segments.drop-segments",
    type=Sequence,
    default=[],
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "spans.process-segments.skip-enrichment-projects",
    type=Sequence,
    default=[],
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
# TTL in seconds for span deduplication tracking. When > 0, the process_segment
# task will use Redis SETNX to detect duplicate spans and emit metrics.
# Set to 0 to disable.
register(
    "spans.process-segments.dedupe-ttl",
    type=Int,
    default=0,
    flags=FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)
# When True (and dedupe-ttl > 0), actually filter out duplicate spans
# instead of just detecting and emitting metrics.
register(
    "spans.process-segments.dedupe-filter-enable",
    default=False,
    flags=FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)

# OUTAGE DETECTOR
# Count outbound calls to third-party dependencies in process-spans and post_process.
register(
    "outage_detector.collect",
    type=Bool,
    default=False,
    flags=FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)
# Fraction of orgs to count, from 0 to 1, picked by org ID.
register(
    "outage_detector.collect.rollout",
    type=Float,
    default=0.0,
    flags=FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)
# How often each process writes its counts to Redis, in seconds.
register(
    "outage_detector.collect.flush_interval_seconds",
    type=Float,
    default=1.0,
    flags=FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)
# Fraction of calls to unlisted domains we sample for the domain ranking.
register(
    "outage_detector.domain_ranking.sample_rate",
    type=Float,
    default=0.01,
    flags=FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)
# Size of the windows calls are counted in. It's part of the Redis key, so changing it starts new buckets.
register(
    "outage_detector.window_seconds",
    type=Int,
    default=30,
    flags=FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)
# Span outcomes the detector counts as failed calls. A 4xx is the caller's fault, so it's left out.
register(
    "outage_detector.failure_outcomes",
    type=Sequence,
    default=["5xx", "no_resp"],
    flags=FLAG_ALLOW_EMPTY | FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)
# Turns on the detector. It scores windows and logs outage state changes, but doesn't notify anyone.
register(
    "outage_detector.detect",
    type=Bool,
    default=False,
    flags=FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)
# Leave chronic orgs out of the score and the baseline. ClassSettings says which orgs are chronic.
register(
    "outage_detector.exclude_chronic_orgs",
    type=Bool,
    default=False,
    flags=FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)
# Overrides for each client class's detector thresholds, by name. See ClassSettings.
register(
    "outage_detector.thresholds.backend",
    type=Dict,
    default={},
    flags=FLAG_ALLOW_EMPTY | FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "outage_detector.thresholds.mobile",
    type=Dict,
    default={},
    flags=FLAG_ALLOW_EMPTY | FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "outage_detector.thresholds.browser",
    type=Dict,
    default={},
    flags=FLAG_ALLOW_EMPTY | FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)


register(
    "feedback.filter_garbage_messages",
    type=Bool,
    default=False,
    flags=FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)

# Notification Options - Start
# Options for migrating to the notification platform
# Notifications for internal testing
register(
    "notifications.platform-rollout.internal-testing",
    type=Dict,
    default={},
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Notifications for Sentry organizations
register(
    "notifications.platform-rollout.is-sentry",
    type=Dict,
    default={},
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Notifications for a curated set of customer organizations in limited access
register(
    "notifications.platform-rollout.limited-access",
    type=Dict,
    default={},
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Notifications for early adopter organizations
register(
    "notifications.platform-rollout.early-adopter",
    type=Dict,
    default={},
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Notifications for general access organizations
register(
    "notifications.platform-rollout.general-access",
    type=Dict,
    default={},
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Providers allowed to send each alert source through the notification platform
register(
    "notifications.platform.alert-providers",
    type=Dict,
    default={},
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Killswitch list of NotificationSource values that should be blocked from being
# dispatched by the notification platform's NotificationService. Values must match
# the string values of `sentry.notifications.platform.types.NotificationSource`.
register(
    "notifications.platform.killswitch.sources",
    type=Sequence,
    default=[],
    flags=FLAG_ALLOW_EMPTY | FLAG_AUTOMATOR_MODIFIABLE,
)

# Number of alerts per variant per day whose legacy payload is compared with the notification
# platform's render of it. A variant is the source, provider, and the alert attributes the legacy
# renderers branch on. 0 disables the comparison. Independent of the platform-rollout options above.
register(
    "notifications.platform.shadow-render.variant-daily-limit",
    type=Int,
    default=0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Notification sources that don't record engagement tracking (sent and engagement events) or
# decorate their links. Every other source is tracked. Values are the string values of
# `sentry.notifications.platform.types.NotificationSource`.
register(
    "notifications.tracking.killswitch.sources",
    type=Sequence,
    default=[],
    flags=FLAG_ALLOW_EMPTY | FLAG_AUTOMATOR_MODIFIABLE,
)
# Notification Options - End


register(
    "sentry.save-event-attachments.project-per-5-minute-limit",
    type=Int,
    default=2000,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

register(
    "sentry.save-event-attachments.project-per-sec-limit",
    type=Int,
    default=100,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# max number of profile chunks to use for computing
# the merged profile.
register(
    "profiling.continuous-profiling.chunks-set.size",
    type=Int,
    default=50,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "profiling.continuous-profiling.chunks-query.size",
    type=Int,
    default=250,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)


# Controls the rate of using the sentry api shared secret for communicating to sentry.
# DEPRECATED: will be removed after the shared secret is confirmed to always be set.
register(
    "seer.api.use-shared-secret",
    default=0.0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

register(
    "similarity.new_project_seer_grouping.enabled",
    default=False,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
# Use Seer embeddings similarity for every project. Off for self-hosted, which keeps the legacy
# Redis index.
register(
    "similarity.seer_grouping.all_projects",
    type=Bool,
    default=False,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "delayed_processing.batch_size",
    default=10000,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "delayed_workflow.rollout",
    type=Bool,
    default=False,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "workflow_engine.associate_error_detectors",
    type=Bool,
    default=False,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "workflow_engine.ensure_detector_association",
    type=Bool,
    default=True,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

register(
    "grouping.grouphash_metadata.ingestion_writes_enabled",
    type=Bool,
    default=True,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

register(
    "workflow_engine.group.type_id.disable_issue_stream_detector",
    type=Sequence,
    default=[8001],  # MetricIssue.type_id
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "workflow_engine.all_projects_detectors_enabled",
    type=Bool,
    default=False,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "workflow_engine.all_projects_detectors.rollout-rate",
    type=Float,
    default=0.0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "workflow_engine.auto_creation.pull_request_workflow",
    type=Bool,
    default=False,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "workflow_engine.auto_creation.all_projects_detector",
    type=Bool,
    default=False,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "workflow_engine.tasks.health_check_organization.enabled",
    type=Bool,
    default=False,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

register(
    "workflow_engine.group.type_id.open_periods_type_denylist",
    type=Sequence,
    default=[],
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

register(
    "workflow_engine.num_cohorts",
    type=Int,
    default=1,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

register(
    "workflow_engine.schedule.min_cohort_scheduling_age_seconds",
    type=Int,
    default=50,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "workflow_engine.evaluation_log_sample_rate",
    type=Float,
    default=0.1,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
# Workflows for which to always try to record evaluation logs.
register(
    "workflow_engine.evaluation_log_target_workflow_ids",
    type=Sequence,
    default=[],
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Whether to directly log workflow evaluation logs to Sentry instead of using the stdlib
# logger (which also logs to Sentry).
register(
    "workflow_engine.evaluation_logs_direct_to_sentry",
    type=Bool,
    default=False,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "workflow_engine.process_workflows_debug_workflow_ids",
    type=Sequence,
    default=[],
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
# Safe default limit for workflows. Should be high enough to cover almost all orgs,
# low enough to have no concerns about stability impact.
register(
    "workflow_engine.max_workflows_per_org",
    type=Int,
    default=1000,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
# Higher opt-in limit for workflows; intended for orgs we know are hitting limits legitimately,
# generally set to 'as high as we think we can safely handle for a handful of orgs'.
register(
    "workflow_engine.max_more_workflows_per_org",
    type=Int,
    default=10000,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Restrict uptime issue creation for specific host provider identifiers. Items
# in this list map to the `host_provider_id` column in the UptimeSubscription
# table.
#
# This may be used to stop issue creation in the event that a network / hosting
# provider blocks the uptime checker causing false positives.
register(
    "uptime.restrict-issue-creation-by-hosting-provider-id",
    type=Sequence,
    default=[],
    flags=FLAG_ALLOW_EMPTY | FLAG_AUTOMATOR_MODIFIABLE,
)

register(
    "uptime.checker-regions-mode-override",
    type=Dict,
    default={},
    flags=FLAG_ALLOW_EMPTY | FLAG_AUTOMATOR_MODIFIABLE,
)

# Controls whether uptime monitoring creates issues via the issue platform.
register(
    "uptime.create-issues",
    type=Bool,
    default=True,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Kill switch for the scheduled Redis/Postgres uptime config drift sweep.
register(
    "uptime.config-drift.enabled",
    type=Bool,
    default=False,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Hours one full drift sweep is spread across, i.e. how stale drift may be before it is seen.
register(
    "uptime.config-drift.cycle-hours",
    type=Int,
    default=24,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Controls whether uptime monitoring automatically detects hostnames from error events.
register(
    "uptime.automatic-hostname-detection",
    type=Bool,
    default=True,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Controls whether uptime monitoring automatically creates subscriptions for detected URLs.
register(
    "uptime.automatic-subscription-creation",
    type=Bool,
    default=True,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

register(
    "uptime.use-detectors-by-data-source-cache",
    type=Bool,
    default=True,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Configures the list of public IP addresses that are returned from the
# `uptime-ips` API. This does NOT control what actual IPs are used to make the
# check, we simply have this as an option so that we can quickly update this
# list without the need for a code-change.
register(
    "uptime.uptime-ips-api-response",
    type=Sequence,
    default=[],
    flags=FLAG_ALLOW_EMPTY | FLAG_AUTOMATOR_MODIFIABLE,
)

# Configures the list of public IP addresses that are returned from the
# `tempest-ips` API. This provides a way to configure and retrieve
# IP addresses for Tempest purposes without code changes.
register(
    "tempest.tempest-ips-api-response",
    type=Sequence,
    default=[],
    flags=FLAG_ALLOW_EMPTY | FLAG_AUTOMATOR_MODIFIABLE,
)

register(
    "releases.no_snuba_for_release_creation",
    type=Bool,
    default=False,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Maximum number of commits associated with a release in one set_commits call.
# Longer lists keep only the newest commits.
register(
    "releases.set-commits.max-commits",
    type=Int,
    default=1000,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Secret Scanning. Allows to temporarily disable signature verification.
register(
    "secret-scanning.github.enable-signature-verification",
    type=Bool,
    default=True,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Measurement-only probe (SEC-2369): when on, the auth path runs the debounced
# cache check a `date_last_used` on ApiToken would use and emits a metric where
# the DB write would go, without adding a column or writing anything. Lets us
# size the write volume on one region before committing to the schema change.
register(
    "apitoken.measure-last-used",
    type=Bool,
    default=False,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Secret-scanning partners. Each partner's endpoint stays off until its option is set.
register(
    "secret-scanning.partners.truffle.enabled",
    type=Bool,
    default=False,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
# While set, partner findings are checked but no token is revoked. Findings stay
# pending, and the sweeper revokes them once this is turned off.
register(
    "secret-scanning.partners.dry-run",
    type=Bool,
    default=True,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
# Signed partner requests accepted per minute, across all partners.
register(
    "secret-scanning.partners.requests-per-minute",
    type=Int,
    default=600,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
# Unresolved findings older than this many days show up in the daily deadline report.
register(
    "secret-scanning.partners.deadline-report-days",
    type=Int,
    default=7,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Public self-service token revocation endpoint. While off, the endpoint accepts
# nothing.
register(
    "secret-scanning.public.enabled",
    type=Bool,
    default=False,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
# While set, self-reported tokens are checked but none is revoked. Findings stay
# pending, and the sweeper revokes them once this is turned off. Independent of
# the partner dry-run, so the public endpoint can roll out on its own.
register(
    "secret-scanning.public.dry-run",
    type=Bool,
    default=True,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
# Requests accepted per minute across all callers of the public endpoint, on top
# of the per-IP limit enforced by the endpoint's rate_limits.
register(
    "secret-scanning.public.requests-per-minute",
    type=Int,
    default=60,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Hands the tokens GitHub's secret scanning reports to the shared revocation
# pipeline.
register(
    "secret-scanning.github.pipeline-enabled",
    type=Bool,
    default=False,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
# While set, GitHub findings are recorded but no token is revoked, and the
# endpoint keeps emailing the owners itself. Once off, the pipeline revokes and
# notifies instead, including for findings recorded during the dry run.
register(
    "secret-scanning.github.dry-run",
    type=Bool,
    default=True,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Rate limiting for the occurrence consumer
register(
    "issues.occurrence-consumer.rate-limit.quota",
    type=Dict,
    default={"window_seconds": 3600, "granularity_seconds": 60, "limit": 1000},
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

register(
    "issues.occurrence-consumer.rate-limit.enabled",
    type=Bool,
    default=False,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "eventstore.adjacent_event_ids_use_snql",
    type=Bool,
    default=False,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Demo mode
register(
    "demo-mode.enabled",
    type=Bool,
    default=False,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

register(
    "demo-mode.orgs",
    default=[],
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

register(
    "demo-mode.users",
    default=[],
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

register(
    "demo-org-ids",
    default=[],
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# option for sample size when fetching project tag keys
register(
    "visibility.tag-key-sample-size",
    default=1_000_000,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# option for clamping project tag key date range
register(
    "visibility.tag-key-max-date-range.days",
    default=14,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

register(
    "performance.event-tracker.sample-rate.transactions",
    default=0.0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# allows us to disable indexing during maintenance events
register(
    "sentry.similarity.indexing.enabled",
    default=True,
    type=Bool,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Enforces a QueryBuilder check that the first relevant event has been sent for each project
register(
    "sentry.search.events.project.check_event",
    default=0.0,
    type=Float,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

register(
    "sentry.demo_mode.sync_debug_artifacts.enable",
    type=Bool,
    default=False,
    flags=FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "sentry.demo_mode.sync_debug_artifacts.source_org_id",
    type=Int,
    flags=FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)

# Taskbroker flags
register(
    "taskworker.producer.max_futures",
    type=Int,
    default=1000,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "taskworker.route.overrides",
    default={},
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Enable HTTP/2 transport in Sentry SDK
register(
    "sdk_http2_experiment.enabled",
    default=False,
    type=Bool,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "sdk-deprecation.profile-chunk.python",
    default="2.24.1",
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "sdk-deprecation.profile-chunk.python.hard",
    default="2.24.1",
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "sdk-deprecation.profile-chunk.cocoa",
    default="8.49.2",
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "sdk-deprecation.profile-chunk.cocoa.hard",
    default="8.49.0",
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "sdk-deprecation.profile-chunk.cocoa.reject",
    default="8.49.2",
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
register(
    "sdk-deprecation.profile.cocoa.reject",
    default="8.49.2",
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)


# Orgs for which compression should be disabled in the chunk upload endpoint.
# This is intended to circumvent sporadic 503 errors reported by some customers.
register("chunk-upload.no-compression", default=[], flags=FLAG_AUTOMATOR_MODIFIABLE)
# Decompress chunk uploads into temporary files instead of memory, so a request
# doesn't hold up to its full decompressed size in the web worker.
register(
    "chunk-upload.spool-decompressed-chunks",
    type=Bool,
    default=False,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
# With spooling on, how many bytes of each decompressed chunk stay in memory
# before the rest is written to a temporary file. 0 never writes to disk.
register(
    "chunk-upload.spool-max-memory-size",
    type=Int,
    default=1024 * 1024,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

register(
    "issues.client_error_sampling.project_allowlist",
    type=Sequence,
    default=[],
    flags=FLAG_ALLOW_EMPTY | FLAG_AUTOMATOR_MODIFIABLE,
)

# Enable experimental message parameterization in grouping.
register(
    "grouping.experimental_parameterization",
    type=Float,
    default=0.0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Fraction of attachments that are being stored exclusively in the new objectstore.
register("objectstore.enable_for.attachments", default=0.0, flags=FLAG_AUTOMATOR_MODIFIABLE)

# Fraction of expiring pending attachments that are checked for a matching event before
# being deleted. Each check costs one nodestore read.
register(
    "attachments.pending.premature_deletion_check_rate",
    type=Float,
    default=0.0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)


register(
    "sentry.send_onboarding_task_metrics",
    type=Bool,
    default=False,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Skip recording onboarding tasks if organization onboarding is already complete
register(
    "sentry:skip-record-onboarding-tasks-if-complete",
    type=Bool,
    default=False,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Database field encryption method
# Supported values:
# - 'plaintext': No encryption (default)
# - 'fernet': Fernet symmetric encryption
# - 'keysets': (Future) Google Tink keysets for key rotation
register(
    "database.encryption.method",
    type=String,
    default="plaintext",
    flags=FLAG_PRIORITIZE_DISK | FLAG_AUTOMATOR_MODIFIABLE,
)

# Lists all the consumers we want to dump the stacktrace upon shutdown.
# We have seen some consumers hanging after restart. This should help
# us to identify where they get stuck.
# The consumer name is the ones defined in sentry.consumers.KAFKA_CONSUMERS.
register(
    "consumer.dump_stacktrace_on_shutdown",
    type=Sequence,
    default=[],
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Lists all the consumers we need verbose multiprocess logs for.
# We observed some consumers hanging after restarts. We narrowed down the
# issue to the shared memory manager initialization. Specifically,
# the consumer hangs when the shared memory manager initializes a subprocess.
register(
    "consumer.verbose_multiprocessing_logs",
    type=Sequence,
    default=[],
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Forces ArroyoRunTaskWithMultiprocessing steps to instruct the SharedMemoryManager to
# spawn processes rather than forking.
# As this impacts the shared memory manager initialization, which happens during
# the creation of the strategy, a rebalance or a restart is needed for this
# option change to take effect.
register(
    "consumer.shared_memory_spawn_process",
    type=Bool,
    default=False,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)


# Rate at which to forward events to eap_items. 1.0
# means that 100% of projects will forward events to eap_items.
register(
    "eventstream.eap_forwarding_rate",
    default=0.0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Killswich for LLM issue detection
register(
    "issue-detection.llm-detection.enabled",
    type=Bool,
    default=False,
    flags=FLAG_MODIFIABLE_BOOL | FLAG_AUTOMATOR_MODIFIABLE,
)

register(
    "issue-detection.llm-detection.traces-per-invocation",
    type=Dict,
    default={"team": 1, "business": 1},
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Controls whether deletion from EAP is enabled.
register(
    "eventstream.eap.deletion-enabled",
    type=Bool,
    default=True,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Send logs for sentry app webhooks sent. Should only be enabled for debugging a specific app or installation.
register(
    "sentry-apps.webhook-logging.enabled",
    type=Dict,
    default={
        "sentry_app_slug": [],
        "installation_uuid": [],
    },
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Which issue categories should we not send issue.created webhooks for
register(
    "sentry-apps.unsupported-webhook-categories",
    type=Sequence,
    default=[
        9,  # TEST_NOTIFICATION
    ],
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Manual option for disabling misbehaving sentry apps from sending webhooks.
register(
    "sentry-apps.webhook.restricted-webhook-sending",
    type=Sequence,
    default=[],
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Enforce is_disabled field on sentry app endpoints and webhooks.
register(
    "sentry-apps.disabled-enforcement",
    type=Bool,
    default=False,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Disable paranoia for sentry apps
register(
    "sentry-apps.hard-delete",
    type=Bool,
    default=False,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Manual option for hard deleting sentry apps and installations
register(
    "sentry-apps.disable-paranoia",
    type=Bool,
    default=False,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Killswitch to reject the OAuth token-exchange flow (authorization-code, refresh, and
# client-secret-JWT grants) for internal integrations. Off by default so the flow can be metered
# and the affected integrations migrated before enforcement is turned on.
register(
    "sentry-apps.block-internal-integration-token-exchange",
    type=Bool,
    default=False,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Rollout rate for legacy webhook payload validation (0.0 to 1.0)
register(
    "sentry-apps.legacy-webhook-payload-validation.rate",
    type=Float,
    default=0.0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Sets the sample rate for profiles collected via the JoinProfiler arroyo strategy
register(
    "consumer.join.profiling.rate",
    type=Float,
    default=0.0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)


# Enabled Prebuilt Dashboard IDs
register(
    "dashboards.prebuilt-dashboard-ids",
    default=[],
    type=Sequence,
    flags=FLAG_ALLOW_EMPTY | FLAG_AUTOMATOR_MODIFIABLE,
)


# Cap on consecutive automated PR iterations (check suites + bot re-reviews);
# human feedback resets the streak. See ``automated_streak_cap_reached``.
register(
    "autofix.pr-iteration.max-iterations",
    type=Int,
    default=5,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Kill switch for the PR comment that says PR iteration stopped for Seer credits.
register(
    "autofix.pr-iteration.out-of-credits-comment.enabled",
    type=Bool,
    default=True,
    flags=FLAG_MODIFIABLE_BOOL | FLAG_AUTOMATOR_MODIFIABLE,
)

# TODO(telkins): Remove once we no longer need integration_id on SLO metrics
register(
    "integrations.slo.integration-id-tag-enabled",
    default=False,
    type=Bool,
    flags=FLAG_MODIFIABLE_BOOL | FLAG_AUTOMATOR_MODIFIABLE,
)

# Serializes inbound assignee sync per external issue with a row lock. Off degrades to the
# watermark's conditional update, which orders sequential deliveries but not concurrent ones.
register(
    "integrations.assignee-sync.lock-external-issue",
    default=False,
    type=Bool,
    flags=FLAG_MODIFIABLE_BOOL | FLAG_AUTOMATOR_MODIFIABLE,
)

# Records in IntegrationHealth whether each repo sync could reach and log in to the provider.
# Turn on only once the integration_health RPC service has deployed to every cell.
register(
    "integrations.repo-sync.record-health",
    default=False,
    type=Bool,
    flags=FLAG_MODIFIABLE_BOOL | FLAG_AUTOMATOR_MODIFIABLE,
)

# Allows the recording of Seer actions as issue activities
# https://linear.app/getsentry/project/add-seer-actions-to-issue-activityaction-log-0e641e1f5dac/overview
register(
    "issues.record-seer-actions-as-activities",
    default=True,
    type=Bool,
    flags=FLAG_MODIFIABLE_BOOL | FLAG_AUTOMATOR_MODIFIABLE,
)


# Rolls out the new TaskProducer to the clock_pulse task
register(
    "tasks.producer.clock-pulse.rollout",
    type=Float,
    default=0.0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Rolls out the new TaskProducer to calls of produce_snapshot_to_kafka from within taskworkers
register(
    "tasks.producer.snapshots.rollout",
    type=Float,
    default=0.0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Rolls out the new TaskProducer to profiling tasks
register(
    "tasks.producer.profiles.rollout",
    type=Float,
    default=0.0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Rolls out the new TaskProducer to replays tasks
register(
    "tasks.producer.replays.rollout",
    type=Float,
    default=0.0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Rolls out the new TaskProducer to preprod tasks
register(
    "tasks.producer.preprod.rollout",
    type=Float,
    default=0.0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Rolls out the new TaskProducer to uptime tasks
register(
    "tasks.producer.uptime.rollout",
    type=Float,
    default=0.0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Rolls out FutureTrackingProducer as the replays eap_items producer
register(
    "tasks.producer.replays-eap-items.rollout",
    type=Float,
    default=0.0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Rolls out the new TaskProducer to processing_errors tasks
register(
    "tasks.producer.processing-errors.rollout",
    type=Float,
    default=0.0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Rolls out FutureTrackingProducer to the Kafka eventstream
register(
    "tasks.producer.eventstream.rollout",
    type=Float,
    default=0.0,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# If False, TaskWorkers will wait for a task's producer futures to complete
# before marking a task as complete
register(
    "taskworker.skip.awaiting.futures",
    type=Bool,
    default=True,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# List of producer names to roll out poll metrics to. Enables everywhere if
# list contains "all".
register(
    "arroyo.producer.record_poll_metrics",
    type=Sequence,
    default=None,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Arroyo producer poll metrics should be logged every X poll iterations.
register(
    "arroyo.producer.poll_metric_frequency",
    type=Int,
    default=10,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

register(
    "github-enterprise.disallow-domain-mismatch",
    type=Bool,
    default=False,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

register(
    "error-embeds.control-silo-address",
    type=Bool,
    default=False,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Issues derived data — generate_project_derived_data task
# Number of groups per batch task when fanning out project-wide processing.
register(
    "issues.derived.project-batch-size",
    default=500,
    type=Int,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
# Maximum number of batch tasks to schedule; aborts if exceeded.
register(
    "issues.derived.project-max-tasks",
    default=1000,
    type=Int,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
# Kill switch for heal_stale_derived_data task.
register(
    "issues.derived.heal-enabled",
    default=True,
    type=Bool,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
# Number of groups per batch task when fanning out heal_stale_derived_data.
register(
    "issues.derived.heal-batch-size",
    default=500,
    type=Int,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
# Maximum number of batch tasks a single heal_stale_derived_data invocation
# may schedule. Overflow waits for the next invocation.
register(
    "issues.derived.heal-max-tasks",
    default=100,
    type=Int,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
# Max random check batches heal_stale_derived_data may schedule from leftover
# heal-max-tasks budget (after any stale regeneration work is scheduled).
register(
    "issues.derived.check-task-count",
    default=5,
    type=Int,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
# When enabled, check_fresh_derived_data_batch also observes status consistency
# for projects where derived data should cover full history.
register(
    "issues.derived.status-consistency-check-enabled",
    default=True,
    type=Bool,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Kill switch for Objectstore Debug Files migration
register(
    "debug-files.objectstore-migration.enabled",
    default=True,
    type=Bool,
    flags=FLAG_MODIFIABLE_BOOL | FLAG_AUTOMATOR_MODIFIABLE,
)

# Treat artifact bundles uploaded with the release name "undefined", "null" or "" as uploaded
# without a release, when every file in the bundle can be found by debug ID. Build tooling sends
# these names when no release was set or detected.
register(
    "sourcemaps.artifact-bundles.assemble.ignore-placeholder-releases",
    default=False,
    type=Bool,
    flags=FLAG_MODIFIABLE_BOOL | FLAG_AUTOMATOR_MODIFIABLE,
)
# The same for release names that are an unexpanded environment variable, such as `$GITHUB_SHA`,
# or the bare name of one, such as `VERCEL_GIT_COMMIT_SHA`.
register(
    "sourcemaps.artifact-bundles.assemble.ignore-env-var-releases",
    default=False,
    type=Bool,
    flags=FLAG_MODIFIABLE_BOOL | FLAG_AUTOMATOR_MODIFIABLE,
)
# Number of `ArtifactBundleIndex` rows the source map debugger reads at most to match the frames
# of an event to the files of its release by URL. When set, it reads once per request the URLs of
# the release's newest bundles, as many bundles as fit in this many rows and always the newest
# one, up to this many rows, instead of looking up each URL in all the release's bundles. Files
# only found in older bundles, or beyond the rows read, are then reported as not found. 0 keeps
# the per-URL lookups, which have no index on `url` since the `(url, artifact_bundle_id)` index
# was dropped.
register(
    "sourcemaps.source-map-debug.url-match-max-index-rows",
    default=0,
    type=Int,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Killswitch for token-level remapping of compound Dart exception types.
register(
    "dart.compound-type-deobfuscation.enabled",
    default=True,
    type=Bool,
    flags=FLAG_MODIFIABLE_BOOL | FLAG_AUTOMATOR_MODIFIABLE,
)

# Selectively allow issue detectors to run (via the create-a-fake-transaction-event shim) during
# segment processing. Enabled detectors should be specified by their corresponding `DetectorType`
# value. To run all possible detectors, set the value to `["*"]`.
register(
    "spans.process-segments.detect-performance-problems.detectors-enabled",
    default=[],
    type=Sequence,
    flags=FLAG_ALLOW_EMPTY | FLAG_AUTOMATOR_MODIFIABLE,
)

# How far back the ingestion delay measurement window reaches, in minutes.
register(
    "ingestion-delay.measurement-lookback-minutes",
    type=Int,
    default=60,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# How long an ingestion delay measurement is cached, in seconds. 0 disables the cache.
register(
    "ingestion-delay.measurement-cache-seconds",
    type=Int,
    default=30,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Skip the ingestion delay lookup for events-timeseries requests whose window ended long ago,
# since ingestion has caught up for those windows and the lookup only adds Snuba load.
register(
    "ingestion-delay.skip-for-past-windows",
    type=Bool,
    default=True,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

# Longest a series stays in the incremental events-timeseries cache, in seconds. A series
# only requested with shorter windows is kept for the longest of them. Every write renews
# it, so a chart that keeps refreshing stays cached.
register(
    "explore.incremental-timeseries.cache-ttl-seconds",
    type=Int,
    default=4 * 60 * 60,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)

register(
    "integrations.client.disable_retries",
    default=False,
    type=Bool,
    flags=FLAG_AUTOMATOR_MODIFIABLE,
)
