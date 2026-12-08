# Seer Context OAuth providers

Shared code for organization-level integrations that give Seer access to a provider
organization through one OAuth grant, such as Supabase and Linear. A Sentry organization
connects through OAuth with PKCE. Sentry stores and rotates the grant's tokens, and hands
Seer a header-auth connection to the provider's API. The grant is not tied to a Sentry
user, and Sentry organizations that authorize the same provider organization share it.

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
6. Add `app.key` to:
   - `ACCESS_TOKEN_PROVIDERS` in `sentry/integrations/services/integration/impl.py`. Without
     it, `get_access_token` returns `None` and Seer gets no connection.
   - The `force_refresh` allowlist in the same file's `get_access_token`, so a rejected token
     can be replaced.
   - The provider list in `refresh_monitoring_provider_integration_token` in
     `sentry/seer/agent/monitoring_providers.py`, so Seer can request a refresh.
7. Add a `ProviderSpec` to `tests/sentry/integrations/seer_context/test_base.py` and append it
   to `SPECS`, which parametrizes `TestTokenRequests` and `TestFetchOrganization`. Add a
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
  authentication and permission errors from the body of a 200 response.
