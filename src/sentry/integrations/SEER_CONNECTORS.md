# Adding a Seer Connector

A Seer connector lets Seer read a third-party service (a database host, an issue tracker, an
observability tool) on behalf of a Sentry organization, so Seer can use that data when it answers a
question or investigates an issue. This guide covers an organization-level OAuth connector like
Supabase or PlanetScale, end to end. If something here is wrong or missing, fix it in your
connector's PR.

Worked examples:

- Sentry: [Supabase](https://github.com/getsentry/sentry/tree/master/src/sentry/integrations/supabase),
  and PlanetScale in [#133640](https://github.com/getsentry/sentry/pull/133640) (backend) and
  [#133641](https://github.com/getsentry/sentry/pull/133641) (setup UI).
- Seer: the `supabase` and `planetscale` entries in `src/seer/experimental/mcp/provider_registry.py`
  in getsentry/seer, which also documents the Seer side in `src/seer/experimental/mcp/AGENTS.md`.

## How a connector works

1. An organization admin installs "<Provider> for Seer" in Sentry and authorizes it with the
   provider's OAuth flow.
2. Sentry stores the access and refresh tokens in the integration's metadata and refreshes them.
3. When Seer starts a run, Sentry passes it an encrypted connection: the provider key, the API URL
   and the `Authorization` header.
4. Seer decrypts the header and calls the provider's API through a typed, allowlisted set of
   operations. When a token expires, Seer asks Sentry to refresh it.

Done means a question in Seer answered from the provider's live data, not passing unit tests.

## Before you write code

Answer these against a real provider account. A short script that runs the OAuth flow and calls
each endpoint is quicker than reading docs, and you can reuse it before each rollout.

**OAuth**

- Authorize, token and revoke URLs. Check for an authorization server metadata document
  (`/.well-known/oauth-authorization-server`).
- Whether PKCE is supported, and whether it is enforced once used.
- How client credentials are sent: form body or HTTP Basic.
- Access token lifetime, and whether each refresh issues a new refresh token.
- Whether revoking the refresh token also revokes the access token.
- Whether one grant can cover several organizations, and whether the grant belongs to the user who
  authorized it.
- Whether the redirect URI must be HTTPS. Most providers require it, which affects local testing.

**API**

- The smallest set of read-only scopes Seer needs. Write scopes should not be requested.
- Which endpoints work with those scopes, on the resource types customers use. PlanetScale deploy
  requests, for example, exist only for Vitess databases and fail for PostgreSQL.
- Where the OpenAPI spec is, and its size.
- What responses can contain: query text, literal values, secrets, personal data. This decides
  whether Seer needs a response filter.

## Files to change

One slug names the connector everywhere: the `IntegrationProviderSlug` value, the Seer provider key
(which must be identical, because Seer matches connections to providers by it), the feature flag
`organizations:integrations-<slug>`, the redirect path `/extensions/<slug>/setup/` and the logo
file. Use lowercase letters only, as `supabase` and `planetscale` do. Settings use the uppercase
name: `<SLUG>_FOR_SEER_CLIENT_ID`.

### Sentry backend

| File                                                                                                                                                                         | Change                                                                                                                                                |
| ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------- |
| `src/sentry/integrations/<slug>/`                                                                                                                                            | `client.py` (token exchange, refresh, revoke, API client), `integration.py` (OAuth pipeline step, installation, `OrgMonitoringProvider`), `README.md` |
| `src/sentry/integrations/types.py`                                                                                                                                           | Add the provider slug                                                                                                                                 |
| `src/sentry/conf/server.py`                                                                                                                                                  | Empty `<SLUG>_FOR_SEER_CLIENT_ID` and `_CLIENT_SECRET`, and the provider in `INTEGRATION_PROVIDERS`                                                   |
| `src/sentry/features/temporary.py`                                                                                                                                           | `organizations:integrations-<slug>`                                                                                                                   |
| `src/sentry/integrations/services/integration/impl.py`                                                                                                                       | Add the slug to the access token providers and to the `force_refresh` check                                                                           |
| `src/sentry/seer/agent/monitoring_providers.py`                                                                                                                              | Add the slug to the providers Seer may ask to refresh                                                                                                 |
| `tests/sentry/integrations/<slug>/`, `tests/sentry/seer/agent/test_monitoring_providers.py` and `tests/sentry/seer/endpoints/test_organization_seer_monitoring_providers.py` | Tests                                                                                                                                                 |

The provider class sets `features=frozenset([IntegrationFeatures.SEER_CONTEXT])`,
`requires_feature_flag = True` and `allow_multiple = False`. Validate the granted scopes, and reject
a grant that covers more than one organization unless you build a way to choose one; PlanetScale's
`validate_planetscale_access_token` does this when the code is exchanged.

The `OrgMonitoringProvider` is what hands the connection to Seer. Register it with
`@org_monitoring_provider_registry.register(<slug>)` and implement `build_connection`: return `None`
unless the feature flag is on and the integration and organization integration are active, then
return a `HeaderAuthConnectionData` with the provider's API URL, the `Authorization` header encrypted
with `encrypt_access_token_for_seer`, and `refreshable=True`. Seer sends credentials only to the
`api_base_url` in its own registry, never to the URL on the connection, so keep the two the same.
Copy Supabase's or PlanetScale's.

### Sentry frontend

| File                                                                                          | Change                                                                                                                                           |
| --------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------ |
| `static/app/components/pipeline/integration<Provider>/`                                       | The OAuth setup step and its tests                                                                                                               |
| `static/app/components/pipeline/registry.tsx`                                                 | Register the pipeline. Without it, adding the integration fails with "There was a problem rendering the dialog"                                  |
| `static/app/views/settings/organizationIntegrations/configureIntegration.tsx` and its spec    | The "Reconnect <Provider>" button. Supabase and Linear are hardcoded; PlanetScale's PR replaces that with a map of labels, so add an entry to it |
| `static/app/views/seerExplorer/callRecords.tsx`                                               | The provider's name on Seer's tool calls                                                                                                         |
| `static/app/icons/pluginIcon.tsx` and `src/sentry/static/sentry/images/logos/logo-<slug>.svg` | The logo. Use the provider's official file and check its brand guidelines                                                                        |

### Seer and getsentry

- **Seer:** a provider entry with an allowlist of read-only operations, a display name, call titles,
  and guidance for parameters the agent can't infer. See `src/seer/experimental/mcp/AGENTS.md` in getsentry/seer.
- **getsentry:** set the production client ID and read the client secret from the environment in
  `getsentry/conf/settings/defaults.py`, next to `SUPABASE_FOR_SEER_CLIENT_ID`.

## Pull requests

Sentry frontend and backend changes must be separate PRs. In order:

1. Sentry backend.
2. Sentry setup UI, stacked on the backend branch. Retarget it to `master` after the backend merges.
3. Seer provider.
4. getsentry production credentials.

Test end to end before asking for review: check out all three code branches locally (the Sentry UI
branch contains the backend) and follow the next section. Opening them as drafts earlier is fine.

Then enable the feature flag for one test organization and check a real question before a wider
rollout.

Write UI copy, the integration description and the PR text from what you tested. Don't promise data
Seer can't read.

## Testing locally end to end

The connect flow and the Seer side each need setup. Doing it in this order avoids most of the
problems below.

1. **HTTPS for Sentry.** Create a certificate with `mkcert dev.getsentry.net`, run `mkcert -install`
   so the browser trusts it, and put Caddy in front of the devserver:

   ```
   dev.getsentry.net {
       tls dev.getsentry.net.pem dev.getsentry.net-key.pem
       reverse_proxy localhost:8000
   }
   ```

   Register `https://dev.getsentry.net/extensions/<slug>/setup/` as the OAuth app's redirect URI.
   Keep the certificate files outside the repository.

2. **A separate Sentry config.** Keep the connector's settings out of your everyday
   `~/.sentry/sentry.conf.py` by giving them their own directory, and export `SENTRY_CONF` wherever
   you run the devserver or setup:

   ```bash
   mkdir -p ~/.sentry/<slug>-conf
   cp ~/.sentry/sentry.conf.py ~/.sentry/config.yml ~/.sentry/<slug>-conf/
   export SENTRY_CONF=~/.sentry/<slug>-conf
   ```

   Add the HTTPS settings to that copy:

   | Setting                                                                                                                    | Why                                                                                   |
   | -------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------- |
   | `SENTRY_OPTIONS["system.url-prefix"] = "https://dev.getsentry.net"`                                                        | Builds the redirect URI                                                               |
   | `CSRF_TRUSTED_ORIGINS = ["https://dev.getsentry.net"]` and `SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")` | Requests come through the proxy                                                       |
   | `SENTRY_SDK_CONFIG["ca_certs"]` set to the mkcert root (`mkcert -CAROOT`)                                                  | The backend's own SDK reports to the HTTPS URL, and Python ignores the macOS keychain |

3. **Run the devserver from your worktree,** with `SENTRY_CONF` exported. `devserver` starts its
   other processes by looking up `sentry` on `PATH`, so put the worktree's `.venv/bin` first.
   Otherwise the server and task worker can run another checkout's code. Check with `ps` that every
   process uses the worktree. If you run getsentry, note that it imports `../sentry`, not your
   worktree.

4. **Seer.** In a Seer worktree, run `direnv allow` and `devenv sync` (which needs
   `gcloud auth login --update-adc`).

5. **Connect Sentry and Seer** with [seer-test-sandbox](https://github.com/getsentry/seer-test-sandbox).
   Put the OAuth app's `CLIENT_ID` and `CLIENT_SECRET` in a `KEY=value` file outside every
   repository, then, from a sandbox checkout, with the devserver running and the same `SENTRY_CONF`:

   ```bash
   SENTRY_REPO=<sentry worktree> SEER_REPO=<seer worktree> \
     bin/setup --connector <slug> --connector-credentials ~/.sentry/<slug>/credentials.env
   ```

   It writes these to both sides, keeping values that already exist, and checks they match:

   | Sentry                                                                                                   | Seer                                                                 | Why                                                                    |
   | -------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------- | ---------------------------------------------------------------------- |
   | `SEER_API_SHARED_SECRET`                                                                                 | `JSON_API_SHARED_SECRETS`                                            | Seer accepts Sentry's requests                                         |
   | `SEER_RPC_SHARED_SECRET` (a list)                                                                        | `RPC_SHARED_SECRET`                                                  | Sentry accepts Seer's requests                                         |
   | `SEER_GHE_ENCRYPT_KEY`                                                                                   | `SEER_GHE_ENCRYPT_KEYS` (a JSON list)                                | Seer can decrypt the provider's token                                  |
   | `<SLUG>_FOR_SEER_CLIENT_ID`, `_CLIENT_SECRET`                                                            |                                                                      | The OAuth app                                                          |
   | `SENTRY_SELF_HOSTED = False`                                                                             |                                                                      | The UI hides every AI feature, including Ask Seer, in self-hosted mode |
   | `organizations:integrations-<slug>`, `organizations:seer-infra-telemetry`, `organizations:seer-explorer` |                                                                      | Show the integration and let Seer use it                               |
   |                                                                                                          | `NO_RPC_CLIENT=0`, `SENTRY_BASE_URL`                                 | Seer calls the local Sentry instead of a stub                          |
   |                                                                                                          | `feature.codemode-runtime-openapi-providers` in local sentry-options | Seer mounts OpenAPI providers                                          |

   Seer's `.envrc` loads `.env` last, so these override its defaults. Restart the devserver, then
   start Seer with `make dev`.

   If the sandbox can't be used, set the same values by hand. The Seer feature goes in the
   gitignored `sentry-options/values/seer/values.json`:

   ```json
   {
     "options": {
       "feature.codemode-runtime-openapi-providers": {
         "owner": {"team": "local"},
         "created_at": "1970-01-01",
         "segments": [{"name": "all", "rollout": 100, "conditions": []}]
       }
     }
   }
   ```

6. **Connect the integration** from the integrations page and confirm the connection is active.

7. **Check both directions** before chatting. A failure here otherwise surfaces as "There was an
   error sending your message". The sandbox only compares the configured values; these send real
   requests. From Sentry (`sentry django shell`, with the same `SENTRY_CONF` as the devserver):

   ```python
   from django.conf import settings
   from urllib3 import connection_from_url
   from sentry.seer.signed_seer_api import make_signed_seer_api_request
   from sentry.viewer_context import Actor, ActorType, ViewerContext, viewer_context_scope

   with viewer_context_scope(ViewerContext(actor=Actor(type=ActorType.UNKNOWN), organization_id=1)):
       r = make_signed_seer_api_request(
           connection_from_url(settings.SEER_AUTOFIX_URL),
           "/v1/automation/explorer/state",
           body=b'{"organization_id": 1, "run_id": 999999}',
       )
   print(r.status)  # 404 "Run not found" means the signature was accepted
   ```

   From Seer (`.venv/bin/python` in a shell where `direnv` has loaded `.env`):

   ```python
   from seer.rpc import SentryRpcClient

   print(SentryRpcClient("local-check").call("get_organization_slug", org_id=1))
   ```

8. **Ask Seer.** Start with a question that only needs one call ("List my <provider> resources"),
   then one that needs real data. Read Seer's tool calls, not only the answer.

The provider needs realistic data for the last step. Load a small schema or project with some
deliberately slow or failing traffic, using credentials separate from the connector's.

## Common problems

| Symptom                                                                           | Cause                                                                                      |
| --------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------ |
| "There was a problem rendering the dialog" when adding the integration            | The setup step isn't in `static/app/components/pipeline/registry.tsx`                      |
| The provider rejects the redirect, or the browser can't connect after authorizing | The redirect URI doesn't match exactly, or nothing serves HTTPS on it                      |
| `CERTIFICATE_VERIFY_FAILED` in the devserver log                                  | The SDK doesn't trust the mkcert root; set `SENTRY_SDK_CONFIG["ca_certs"]`                 |
| The integration works but its code changes have no effect                         | The devserver's processes run another checkout                                             |
| No Ask Seer button                                                                | Self-hosted mode, or `organizations:seer-explorer` is off                                  |
| "There was an error sending your message"                                         | Usually a shared secret differs; rerun the sandbox setup and check the devserver log       |
| Seer can't use the connection                                                     | The encryption keys differ, or the provider isn't registered in Seer or its feature is off |
| Seer passes the Sentry organization slug as the provider's organization           | Add Seer guidance saying where that parameter comes from                                   |
| A value in an env file is cut off at `&`                                          | Quote it                                                                                   |

## Rollout

- Set the production client ID and secret in getsentry.
- Enable the feature flag for one organization, connect it, and ask Seer a real question.
- Confirm that refresh, reconnect and uninstall work against the real provider. Unit tests mock
  them.
