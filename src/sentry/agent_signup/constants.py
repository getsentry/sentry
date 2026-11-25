# POC: anonymous agent signup (auth.md "user claimed" flow).

# The pre-claim token only reaches the sandbox org's projects and their events.
PRE_CLAIM_SCOPES = ["project:read", "project:write", "event:read"]
POST_CLAIM_SCOPES = [
    "org:read",
    "team:read",
    "member:read",
    "project:read",
    "project:write",
    "project:admin",
    "event:read",
    "event:write",
    "alerts:read",
    "alerts:write",
]

CLAIM_GRANT_TYPE = "urn:workos:agent-auth:grant-type:claim"
SENTRY_CLAIM_GRANT_TYPE = "urn:sentry:params:oauth:grant-type:agent-claim"
CLAIM_GRANT_TYPES = (CLAIM_GRANT_TYPE, SENTRY_CLAIM_GRANT_TYPE)

# auth.md: the agent exchanges its identity_assertion for short-lived access tokens.
JWT_BEARER_GRANT_TYPE = "urn:ietf:params:oauth:grant-type:jwt-bearer"
