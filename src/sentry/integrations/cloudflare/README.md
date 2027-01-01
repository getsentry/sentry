# Cloudflare for Seer

An organization-level integration that gives Seer read access to the Workers of one Cloudflare
account. An admin pastes the account ID and an
[account API token](https://developers.cloudflare.com/fundamentals/api/get-started/account-owned-tokens/).
Sentry checks both before it saves them.

## Token

- **Type:** an account API token, not a user API token. It belongs to the account, so it keeps
  working when the person who created it leaves. Creating one needs the Super Administrator role
  or the API Token Provisioning capability.
- **Permission:** only `Workers Metadata Read-Only`, which Cloudflare's
  [Workers roles](https://developers.cloudflare.com/workers/authorization/workers/) call
  "Metadata Read-Only" at the Workers product scope. It covers settings, metrics, logs and traces,
  but not source code or secret values. Don't use the older `Workers Scripts Read`, which includes
  source code.
- **Expiry:** recommend one. Sentry can't renew the token, so an admin pastes a new one in the
  integration's settings when it expires.

## If the Token Leaks

Its holder can read the logs, traces and settings of every Worker in the account, including
variables stored as plain text. Seer's own list of allowed routes limits only Seer.

Sentry can't tell whether a pasted token has more permissions than it needs.

## Removing the Connection

Uninstalling deletes Sentry's copy of the token. The token stays valid until an admin deletes it in
Cloudflare.
