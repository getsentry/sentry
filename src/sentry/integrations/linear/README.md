# Linear for Seer

An organization-level integration that shares one Linear workspace grant with Seer. It is built
on the shared code in `../seer_context/`, which has the architecture and the provider hooks. This
page covers running it locally.

## Linear OAuth app

Create an OAuth application in the API settings of a Linear workspace you can use for testing. Linear requires:

- Redirect URI: `https://<sentry-host>/extensions/linear/setup/`. Sentry sends this URI with the
  authorization request and the code exchange, so it must match exactly. Locally this is the
  HTTPS origin in front of your devserver, for example `https://dev.getsentry.net`.
- Scopes: `read` and `write`. Sentry requests them in the authorization URL, together with
  `actor=app` and `prompt=consent`, so the grant belongs to the workspace's app user and not to
  the person who authorizes it. A token response with other scopes fails the connection.

Sentry uses PKCE with S256 for the authorization request and the code exchange.

## Sentry configuration

In `~/.sentry/sentry.conf.py`:

```python
LINEAR_CLIENT_ID = "<client id>"
LINEAR_CLIENT_SECRET = "<client secret>"
SENTRY_OPTIONS["system.url-prefix"] = "https://dev.getsentry.net"
SENTRY_FEATURES["organizations:integrations-linear"] = True
SENTRY_FEATURES["organizations:seer-infra-telemetry"] = True
```

- `organizations:integrations-linear` allows the install, and Seer gets the connection only while
  it is enabled.
- `organizations:seer-infra-telemetry` is required for any monitoring-provider connection.
- Seer receives the access token encrypted with `SEER_GHE_ENCRYPT_KEY`. Without it Sentry logs an
  error and sends no connection. To generate a key, run
  `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`
  and export it as `SEER_GHE_ENCRYPT_KEY` for the devserver and the workers.

## HTTPS

The redirect URI must be HTTPS, and the devserver serves HTTP, so terminate TLS in front of it.
For example:

1. `mkcert -install && mkcert dev.getsentry.net`
2. Put a reverse proxy in front of `localhost:8000` that serves `https://dev.getsentry.net` with
   that certificate, such as Caddy:

   ```
   https://dev.getsentry.net {
   	tls dev.getsentry.net.pem dev.getsentry.net-key.pem
   	reverse_proxy localhost:8000
   }
   ```

3. Add `CSRF_TRUSTED_ORIGINS = ["https://dev.getsentry.net"]` and
   `SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")` to `sentry.conf.py`, because
   requests now arrive through the proxy.

Keep the certificate and key outside every repository.

## Connecting

Start the devserver, open the integrations page of an organization that has both flags, and
install **Linear for Seer**. Authorize the workspace in the popup. One grant covers one
workspace; to connect a different one, remove the current connection first.

To check what Seer receives, print a fresh MCP bearer token for the organization:

```bash
bin/seer/linear-mcp-token --org <id or slug>
bin/seer/linear-mcp-token --org <id or slug> --force-refresh
```

The token works against `https://mcp.linear.app/mcp/readonly`.

## Troubleshooting

- **"Linear OAuth is not configured in Sentry."** `LINEAR_CLIENT_ID` or `LINEAR_CLIENT_SECRET` is
  empty in the config the devserver loaded.
- **Redirect mismatch in Linear.** `system.url-prefix` doesn't match the registered redirect URI.
- **"The app can't read your Linear workspace."** The app is missing the `read` or `write` scope,
  or Linear returned a permission error.
- **The integration stops working after a while.** Sentry rotates the refresh token on every
  refresh. If the grant was revoked in Linear, reconnect the workspace.
