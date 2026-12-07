# Seer Context OAuth providers

Shared code for organization-level integrations that give Seer read-only access to a
provider organization through one OAuth grant, such as Supabase. A Sentry organization
connects through OAuth with PKCE. Sentry stores and rotates the grant's tokens, and hands
Seer a header-auth connection to the provider's API. The grant is not tied to a Sentry
user, and Sentry organizations that authorize the same provider organization share it.

- `oauth.py`: `SeerContextOAuthApp` describes a provider's OAuth app. `SeerContextClient`
  refreshes and revokes its tokens.
- `integration.py`: the pipeline step, installation, integration provider and Seer
  monitoring provider.

## Adding a provider

1. Subclass `SeerContextOAuthApp` in `sentry/integrations/<key>/client.py` and implement
   its abstract hooks. See `supabase/client.py`.
2. Subclass `SeerContextIntegration`, `SeerContextIntegrationProvider` and
   `SeerContextOrgMonitoringProvider` in `<key>/integration.py`, and register the
   monitoring provider. Each sets `app`; `key` and `provider_key` are taken from it. See
   `supabase/integration.py`.
3. Add the key to `IntegrationProviderSlug` in `sentry/integrations/types.py`.
4. In `sentry/conf/server.py`, add `<KEY>_FOR_SEER_CLIENT_ID` and
   `<KEY>_FOR_SEER_CLIENT_SECRET`, and the provider to `SENTRY_DEFAULT_INTEGRATIONS`.
5. Register `organizations:integrations-<key>` in `sentry/features/temporary.py`. The
   monitoring provider checks the flag by that name.
6. Allow token refresh in `sentry/integrations/services/integration/impl.py` (add the key to
   `ACCESS_TOKEN_PROVIDERS` and the `force_refresh` allowlist), and in
   `refresh_monitoring_provider_integration_token` in
   `sentry/seer/agent/monitoring_providers.py`.
7. Add a `ProviderSpec` to `tests/sentry/integrations/seer_context/test_base.py` and a
   concrete subclass of each shared case class in that directory. Test only what is
   specific to the provider, such as its scope rules, under `tests/sentry/integrations/<key>/`.
8. Document the provider's OAuth app setup in `<key>/README.md`.

Seer also needs a provider entry before it can use the connection.
