# Vercel for Seer

An organization-level integration that gives Seer read-only access to one Vercel team: its
projects, deployments, build and runtime logs, metrics and feature flags.

It is separate from the `vercel` integration, which syncs environment variables and releases.
That integration's token can write environment variables, so Seer never receives it. The two
have different keys, credentials and stored data, and either can be installed or removed
without the other.

## Who Owns the Connection

An access token acts on behalf of the Vercel user who authorizes the app. The connection may
stop working when that user leaves the team, so authorize it with a Vercel user created for
this purpose rather than a person's own account.

Refresh tokens last 30 days and are replaced on each use. Sentry refreshes only when Seer needs
a token, so an organization that doesn't use Seer for 30 days may have to reconnect.

## One Team per Connection

Vercel documents `GET /v2/teams` as listing every team the user belongs to. Sentry reads every
page and keeps the teams whose projects the token can list. It refuses the connection unless
exactly one is left, because Seer refuses a connection that doesn't name exactly one team. Seer
receives the team's id. A user in more than 100 teams can't connect.

## Vercel App Configuration

Create a Vercel App in a Sentry-owned Vercel team:

- **Authorization callback URL**: `https://<sentry-host>/extensions/vercelseer/setup/`
- **Scopes**: `openid` and `offline_access`. Without `offline_access`, Vercel issues no refresh
  token and the connection fails.
- **Permissions**, all Read Only: Team, Projects, Deployments, Deployment Checks, Flags and
  Monitoring.
- **Team selection**: one team.

Vercel's API permissions are in private beta, so Vercel must turn them on for the app.

Set `VERCEL_FOR_SEER_CLIENT_ID` and `VERCEL_FOR_SEER_CLIENT_SECRET` in Sentry's server
configuration, and enable `organizations:integrations-vercelseer` and
`organizations:seer-infra-telemetry`.

Without API permissions the app can still sign a user in, but Vercel's authorization screen
doesn't ask for a team, and `GET /v2/teams` returns an empty list instead of an error.

Sentry refuses a token whose `scope` lists anything other than those two scopes and names that
start with `read:`. Vercel doesn't document whether `scope` lists API permissions. If it
doesn't, the app's own settings are all that keeps the connection read-only.

## Credentials

Access and refresh tokens are stored in integration metadata. Only the access token is passed
to Seer, encrypted with `SEER_GHE_ENCRYPT_KEY`. Uninstall revokes the refresh token once no
other Sentry organization uses the integration.

## Rollout Check

This was built from Vercel's documentation and tested against mocked responses. Signing in and
the token response were also checked with a real Vercel App that had no API permissions. Before enabling
it for customers, verify with a real Vercel App that:

- a user in several teams can connect the one they select
- the token can read deployments, build and runtime logs, metrics and flags, and can't write
- the token can't read a team that wasn't selected
- `scope` in the token response passes the check above
- uninstalling revokes access, including the access token already issued
