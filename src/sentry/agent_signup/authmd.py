from __future__ import annotations

from sentry.agent_signup.constants import POST_CLAIM_SCOPES, PRE_CLAIM_SCOPES

_TEMPLATE = """\
# Sentry: sign up as an agent

Sentry captures errors from applications. This file tells an AI agent how to get
a working Sentry DSN **without a Sentry account, a CLI, or a browser**, using plain
HTTP. A human claims the organization later.

- Service: Sentry ({base})
- Registration types: `anonymous` only. (`identity_assertion` and `service_auth`
  return `*_not_enabled`.)
- Protected resource metadata: {base}/.well-known/oauth-protected-resource
- Authorization server metadata: {base}/.well-known/oauth-authorization-server
  (see its `agent_auth` block)
- Identity endpoint: `POST {base}/agent/identity`
- Limits: 5 registrations per hour per network. A sandbox accepts 1000 events per
  day. Unclaimed sandboxes are deleted after 7 days.

All request and response bodies are JSON unless noted. Errors look like
`{{"error": "<code>", "error_description": "..."}}` with a 4xx status.

## Step 1: Get a proof-of-work challenge

```
POST {base}/api/0/agent/challenge/
```

Response (200):

```json
{{"challenge": "<opaque string>", "algorithm": "sha256-chain-v1",
 "iterations": 4194304, "segments": 16, "expires_at": "..."}}
```

The challenge is bound to your IP address, can be used once, and expires in 10
minutes.

## Step 2: Solve it

Compute a sequential SHA-256 hash chain over the raw 32-byte digests, and record
the hex value at the end of each of `segments` equal parts:

```
h_0 = sha256(utf8(challenge))
h_i = sha256(h_{{i-1}})          # i = 1 .. iterations, hash the 32 raw bytes
checkpoints[j] = hex(h_{{(j+1) * iterations / segments}})   # j = 0 .. segments-1
```

Reference solver (Python 3, standard library only, a few seconds of CPU):

```python
import hashlib, json, sys
c = json.load(sys.stdin)            # the Step 1 response
h = hashlib.sha256(c["challenge"].encode()).digest()
step = c["iterations"] // c["segments"]
checkpoints = []
for _ in range(c["segments"]):
    for _ in range(step):
        h = hashlib.sha256(h).digest()
    checkpoints.append(h.hex())
print(json.dumps({{"challenge": c["challenge"], "checkpoints": checkpoints}}))
```

The printed object is your `pow` value.

## Step 3: Register

```
POST {base}/agent/identity
Content-Type: application/json

{{"type": "anonymous", "pow": {{"challenge": "...", "checkpoints": ["...", "..."]}}}}
```

Response (201):

```json
{{
  "registration_id": "reg_...",
  "registration_type": "anonymous",
  "identity_assertion": "<signed JWT>",
  "assertion_expires": "...",
  "token_endpoint": "{base}/oauth/token/",
  "pre_claim_scopes": {pre_scopes},
  "organization": "agent-sandbox-...",
  "sandbox_endpoint": "{base}/api/0/agent/sandbox/",
  "claim_token": "clm_...",
  "claim_token_expires": "...",
  "claim_url": "{base}/agent/claim/clm_.../",
  "claim_endpoint": "{base}/agent/identity/claim",
  "post_claim_scopes": {post_scopes},
  "expires_at": "..."
}}
```

Store `identity_assertion` and `claim_token` as secrets. They are shown once. You
get a sandbox organization that only you can reach until a human claims it. In the
sandbox you cannot invite members, create alerts, or install integrations, and
Sentry sends no notifications.

Errors: `pow_required`, `pow_invalid`, `pow_expired`, `pow_reused`, `pow_wrong_ip`
(get a new challenge), `rate_limited` (HTTP 429, retry later).

## Step 3b: Exchange the assertion for an access token

```
POST {base}/oauth/token/
Content-Type: application/x-www-form-urlencoded

grant_type=urn:ietf:params:oauth:grant-type:jwt-bearer&assertion=<identity_assertion>
```

Response (200): `{{"access_token": "...", "token_type": "Bearer", "expires_in": 3600,
"scope": "...", "organization_id": "..."}}`. There is no refresh token: when the
access token expires (HTTP 401), exchange the same `identity_assertion` again. The
assertion is valid until `assertion_expires` (the sandbox's expiry) and stops
working once the sandbox is claimed or expires. Errors are HTTP 400:
`invalid_grant` (bad, expired, or no longer usable assertion) and `slow_down`
(more than 30 exchanges in an hour).

## Step 4: Create the project and get a DSN

```
POST {base}/api/0/agent/sandbox/
Authorization: Bearer <access_token>
Content-Type: application/json

{{"platform": "python"}}
```

`platform` is a Sentry platform id such as `python`, `node`, `javascript-react`,
`go`, `ruby`, `php`, `java`, or `other`. Response (201, or 200 when the project
exists):

```json
{{"organization": "agent-sandbox-...", "project": "agent-sandbox",
 "projectId": "...", "platform": "python",
 "dsn": "<scheme>://<key>@<host>/<project id>",
 "rateLimit": {{"count": 1000, "window": 86400}},
 "setup": {{"sdk": "sentry-sdk", "install": "pip install sentry-sdk",
           "code": "import sentry_sdk\\n\\nsentry_sdk.init(dsn=\\"...\\")",
           "notes": "...", "docs": "https://docs.sentry.io/platforms/python/"}}}}
```

Calling it again returns the same project. Run `setup.install` and add
`setup.code` to the app (the DSN is already filled in). For platforms without a
snippet, `setup.code` is null; follow `setup.docs`.

To check that events arrive, poll the same endpoint with GET. Events usually show
up within a few seconds; poll every 5 seconds for up to two minutes:

```
GET {base}/api/0/agent/sandbox/
Authorization: Bearer <access_token>
```

The response is the body above plus `"firstEventReceived": true|false`,
`"firstEventAt"`, and `"recentIssues"` (up to 5, newest first, each with `id`,
`shortId`, `title`, `count`, `firstSeen`, `lastSeen`). Before the project exists
it returns 404.

## Step 5: Have a human claim the organization

Give the human one of two options. Ask which works for them.

### Option A: code, while the human is talking to you

```
POST {base}/agent/identity/claim
Content-Type: application/json

{{"claim_token": "clm_..."}}
```

Response:

```json
{{"registration_id": "reg_...", "claim_attempt_id": "cla_...", "status": "initiated",
 "expires_at": "...",
 "claim_token": "clm_...", "claim_token_expires": "...", "claim_url": "{base}/agent/claim/clm_.../",
 "claim_attempt": {{"user_code": "ABCD-EFGH", "verification_uri": "{base}/oauth/device/?claim=...",
                   "expires_in": 600, "interval": 5}}}}
```

**This response rotates your claim token.** Replace your stored `claim_token` and
`claim_url` with the new ones; the old token and old claim link stop working.

Tell the human: open `verification_uri`, sign in or create a Sentry account, and
type the code `user_code`. The `claim` parameter in that link identifies this
claim attempt; it is meant for the human, but the link is useless without the code. The page says "Claim sandbox <organization>". The code
expires in 10 minutes and locks after 5 wrong tries; call this endpoint again for
a new one (the old link stops working).

Then poll the token endpoint every `interval` seconds with your current
`claim_token` (after a new attempt, poll with the token that attempt returned). Pending states come back as HTTP 400 with an
`error` field, as in OAuth device flow; they are not fatal:

```
POST {base}/oauth/token/
Content-Type: application/x-www-form-urlencoded

grant_type=urn:workos:agent-auth:grant-type:claim&claim_token=clm_...
```

- `{{"error": "authorization_pending"}}`: keep polling.
- `{{"error": "slow_down"}}`: add 5 seconds to your interval.
- `{{"error": "expired_token"}}`: the code expired or locked. Start Option A again.
- `{{"error": "invalid_grant"}}`: you polled with an old `claim_token`; use the latest.
- `{{"error": "access_denied"}}`: the human declined, or claimed by link (Option B).
- Success: `{{"access_token": "...", "token_type": "Bearer", "scope": "...",
  "organization_id": "..."}}`. This token acts as the human, limited to this
  organization and to `post_claim_scopes`. Your pre-claim token and
  `identity_assertion` stop working, so switch to the new token. The claim grant
  succeeds once. To check events after the claim, use
  `GET {base}/api/0/projects/<organization>/<project>/issues/`.

`urn:sentry:params:oauth:grant-type:agent-claim` is an alias for the same grant.

### Option B: link, when you can't wait for the human

Send the human your latest `claim_url`. They open it, sign in, and confirm. You
can offer Option B at any time, even after starting Option A; whichever the human
finishes first wins. Starting Option A again rotates the token, so a link you sent
before that stops working; send the new one. Claiming by link
revokes every credential you hold; polling returns `access_denied`. The DSN keeps
working. Use this when you run unattended or in the cloud.

## Expiry

If nobody claims the sandbox within 7 days (`expires_at`), Sentry deletes the
organization and its data, and your assertion and tokens stop working.

## Scopes

- Before claim: {pre_list}
- After claim: {post_list}

## Contact

security@sentry.io for abuse reports. Terms: https://sentry.io/terms/ (the
claiming human accepts them).
"""


def render_auth_md(base_url: str) -> str:
    return _TEMPLATE.format(
        base=base_url,
        pre_scopes=str(PRE_CLAIM_SCOPES).replace("'", '"'),
        post_scopes=str(POST_CLAIM_SCOPES).replace("'", '"'),
        pre_list=", ".join(f"`{s}`" for s in PRE_CLAIM_SCOPES),
        post_list=", ".join(f"`{s}`" for s in POST_CLAIM_SCOPES),
    )
