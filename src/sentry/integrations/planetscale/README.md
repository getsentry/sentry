# PlanetScale for Seer

An organization-level integration that shares one PlanetScale OAuth grant with Seer.

PlanetScale grants belong to a user, not to a PlanetScale organization. The connection
stops working if that user's access is revoked; reconnect with another user.

A grant can cover several PlanetScale organizations. `GET /organizations` lists every
organization the user belongs to, including ones not selected on the consent screen, so
Sentry keeps only those whose databases the token can list. Seer receives their names and
queries only those organizations.

## OAuth App Configuration

Create an OAuth application under **Settings > OAuth applications** in a Sentry-owned
PlanetScale organization. The callback is `https://<sentry-host>/extensions/planetscale/setup/`
and must use HTTPS. Grant exactly these scopes; any other scope fails the connection:

| Level        | Scope                | Purpose                         |
| ------------ | -------------------- | ------------------------------- |
| User         | `read_organizations` | List the user's organizations   |
| Organization | `read_databases`     | Discover databases              |
| Organization | `read_branches`      | Read branches and their metrics |
| Organization | `read_insights`      | Read query insights             |

Set `PLANETSCALE_FOR_SEER_CLIENT_ID` and `PLANETSCALE_FOR_SEER_CLIENT_SECRET` in Sentry's
server configuration, and enable `organizations:integrations-planetscale` and
`organizations:seer-infra-telemetry`.

## Credentials

Access and refresh tokens are stored in integration metadata. Only the access token is
passed to Seer, encrypted with `SEER_GHE_ENCRYPT_KEY`. Each refresh stores the new refresh
token. Uninstall revokes it once no other Sentry organization uses the integration.

## Local Development

PlanetScale requires an HTTPS callback, and the devserver serves HTTP. Terminate TLS in
front of it, for example with `mkcert` and `caddy`, and set `system.url-prefix` to that
HTTPS origin.

## Rollout Check

Before enabling this for customers, verify against a PlanetScale organization with a
database that insights, metrics and schemas are readable and writes are refused.
