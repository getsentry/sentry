# Seer Context OAuth providers

Shared code for organization-level integrations that give Seer access to a provider
organization through one OAuth grant, such as Supabase and Linear. A Sentry organization
connects through OAuth with PKCE. Sentry stores and rotates the grant's tokens, and hands
Seer a header-auth connection to the provider's API. The grant is not tied to a Sentry
user, and Sentry organizations that authorize the same provider organizations share it.

- `oauth.py`: `SeerContextOAuthApp` describes a provider's OAuth app. `SeerContextClient`
  refreshes and revokes its tokens.
- `integration.py`: the pipeline step, installation, integration provider and Seer
  monitoring provider.

## Using these modules

This covers only what the Seer Context modules require, not the general steps for adding
an integration.

1. Subclass `SeerContextOAuthApp` and implement its abstract hooks. See
   `supabase/client.py`. Defaults that a provider may override:
   - `token_success_statuses` and `revoke_success_statuses`, which are `{200}`.
   - `max_token_lifetime`, which is 30 days.
   - `multiple_organizations_error`, which is `response_error`.
   - `organization_noun`, which is `"organization"`. Linear sets `"workspace"`.
   - `no_granted_organizations_error`, which is `permissions_error`. It's shown when
     `granted_organizations` keeps none of the listed organizations.
   - `organizations_query`, which reads one unpaginated response from `organizations_url`.
     Override it to follow the provider's pages. A listing of more than `MAX_ORGANIZATIONS`
     organizations fails with `too_many_organizations_error` rather than leaving any out,
     since `granted_organizations` may call the provider once for each.
   - `organization_change_error`. It's shown when a Sentry organization that already has a
     grant authorizes other provider organizations: the user has to uninstall the
     integration, then install it again once the uninstall's scheduled deletion has run.
   - `granted_organizations`, which keeps every listed organization. Override it if
     `organizations_url` lists organizations the grant doesn't cover.
   - `granted_organization_names`, which sets no limit. Override it so Seer queries only the
     organizations the grant covers.
   - `allows_multiple_organizations`, which is `False`: a grant that covers several
     organizations fails with `multiple_organizations_error`. When it is `True`, override
     `granted_organization_names` too. The configuration page then lists the organizations
     and explains how to change them.
2. Subclass `SeerContextIntegration`, `SeerContextIntegrationProvider` and
   `SeerContextOrgMonitoringProvider`. Each sets `app`; `key` and `provider_key` are taken
   from `app.key`. See `supabase/integration.py`.
3. Register the monitoring provider in `org_monitoring_provider_registry` under `app.key`, in
   the module that defines the integration provider. Registration runs when
   `SENTRY_DEFAULT_INTEGRATIONS` imports that module.
4. Define the settings that `client_id_setting` and `client_secret_setting` name, in
   `sentry/conf/server.py`.
5. Register the feature flag `organizations:integrations-<app.key>` in
   `sentry/features/temporary.py`. The monitoring provider gives Seer a connection only
   while it is enabled.
6. Add `app.key` to `OAUTH_GRANT_ORG_MONITORING_PROVIDERS` in `sentry/integrations/types.py`.
   It feeds `ACCESS_TOKEN_PROVIDERS` and the `force_refresh` allowlist in
   `sentry/integrations/services/integration/impl.py`. Without it, `get_access_token` returns
   `None` and Seer gets no connection or refresh.
7. Add a `ProviderSpec` to `tests/sentry/integrations/seer_context/test_base.py` and append it
   to `SPECS`, which parametrizes `TestTokenRequests` and `TestFetchOrganizations`. Add a
   concrete subclass of each case class there (`TokenRefreshCases`, `ProviderCases`,
   `PipelineCases`, `MonitoringConnectionCases`). The shared cases skip a provider missing
   from either, so `test_provider_coverage.py` fails unless every registered Seer Context
   provider, and no other, has a spec in `SPECS` and a concrete subclass with
   `__test__ = True` of each case class. Test only what is specific to the provider, such as
   its scope rules, under `tests/sentry/integrations/<key>/`.

## Provider OAuth app

- Register `https://<sentry-host>/extensions/<app.key>/setup/` as the redirect URI. Sentry
  sends that URI with the authorization request and the code exchange.
- Configure the scopes in the provider's OAuth app, unless the provider takes them in the
  authorization request, as Linear does through `authorize_params`. `scopes` is what
  `scope_is_valid` checks the token response against.
- `fetch_organization` sends a GET to `organizations_url`. A GraphQL API, such as Linear's,
  overrides `organizations_request` to send a query, and `organizations_error_status` to read
  authentication and permission errors from the response body.
