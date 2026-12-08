# AWS for Seer

AWS access is shared across the Sentry organization. This integration stores a
customer role ARN, MCP region, and server-generated external ID. It never stores
customer AWS access keys.

Sentry owns authorization: it holds the AWS workload identity, assumes the
customer's role, and decides the role, external ID, and session policy. Seer holds
no AWS identity or credentials and never calls AWS's identity services. It receives
short-lived AWS MCP bearer tokens from Sentry, encrypted for it, and sends them to
the AWS MCP server, which it calls directly. To Seer, AWS is a header-authenticated
MCP provider like any other.

## Deployment Order

Deploy Seer's AWS runtime provider to **all** Seer workers and API pods first. The connection is an ordinary `header_auth` one, so older Seer
pods accept it; they have no `aws` provider and leave it unused.
The setup code calls the external-ID provisioning RPC on the cells, so it can
only succeed once the cells have deployed. Deploy the Sentry backend and the setup
UI in separate PRs. Keep `organizations:integrations-aws` disabled until all
cells and control have deployed (including the conditional integration-config
update), runtime configuration is in place, and live verification is complete.

## Silos

Setup and settings run in the control silo, but each cell has its own AWS
workload identity. To verify the role, the browser calls the org-scoped endpoint
`/organizations/{org}/monitoring-providers/aws/verify-connection/`, which Synapse
routes to the organization's cell. For installed integrations, the cell records
the outcome only if the verified configuration still matches in control. For setup it returns a signed
`verificationReceipt`; the browser posts that field to the `aws_verification`
pipeline step. The receipt expires after five minutes and is valid only for that
organization, role, region, external ID, and workload principal. The pipeline
ignores browser-supplied statuses and error details. After a settings change or
workload principal rotation, investigations receive no AWS connection until
verification succeeds for the new configuration.

Setup uses cell RPCs in `sentry/integrations/services/aws_seer` to look up the
cell's workload role ARN and provision the organization's external ID for the
CloudFormation template. The STS and token issuance code in `client.py`
runs only in cells, and investigations build connections there too. As a result,
`aws-seer.principal-arn` is read only in cells and may differ per cell.

## Workload Identity

Configure the AWS SDK credential chain of Sentry's cell workloads to resolve a
Sentry-owned IAM workload role. On an OIDC-enabled workload, this can use
`AWS_ROLE_ARN` and `AWS_WEB_IDENTITY_TOKEN_FILE`, with the AWS OIDC provider and
role trust policy provisioned by infrastructure. A supported AWS SDK assume-role
profile or workload credential provider can also supply this identity. Every
workload that verifies the role, builds monitoring connections, or handles token
refreshes needs that identity, along with
egress to STS and AWS Sign-In (`https://{region}.oauth.signin.aws`) in every
supported MCP region. Seer needs no AWS configuration.

Set `aws-seer.principal-arn` to that role's IAM ARN. The option asserts the
expected identity; it does not provide credentials. Sentry calls
`GetCallerIdentity` before assuming a customer role and refuses credentials
resolving to a different account or role. The workload role needs
`sts:AssumeRole` on the customer roles; each customer role must trust it and
require that organization's external ID.

Customer roles must be created under the IAM path `/sentry-seer/`
(`AWS_CUSTOMER_ROLE_PATH`); the CloudFormation template sets it and
`parse_role_arn` rejects any other role. The workload role's policy in
getsentry/ops allows `sts:AssumeRole` only on `arn:aws:iam::*:role/sentry-seer/*`.
This is an allowlist: roles that trust Sentry's whole AWS account, such as the AWS
Lambda integration's `SentryRole`, stay out of Seer's reach. A path change
also requires updating the workload policy in ops.

The cell stores a per-organization `AwsSeerExternalId` record before setup
returns the CloudFormation template. The ID survives pipeline expiry, setup
restarts, reinstalls, and full-instance restores. It does not travel with an
organization export or import; a relocated organization gets a new ID during
setup. After installation, the runtime uses the copy in the integration config.

## Tokens and Permission Boundary

Sentry issues the initial token when it builds the run's AWS connection. If it
cannot issue one, it omits AWS from the run. If AWS later rejects the token with
a 401, Seer requests a replacement through the same org-integration refresh used
by Linear and Supabase. In both cases Sentry issues a token only for an active
integration whose stored role is verified for the cell's current workload
principal. It assumes the role with the stored external ID, then has AWS Sign-In
exchange that 15-minute session for a bearer token the AWS MCP server accepts
(`CreateOAuth2TokenWithIAM`, client-credentials grant, resource
`aws-mcp.amazonaws.com`). The token lives no longer than the session. Sentry
encrypts its `Authorization` header with the Seer credential key
(`SEER_GHE_ENCRYPT_KEY`) and returns it in `encrypted_auth_headers`. The session
never leaves Sentry. Seer's run state stores the encrypted header, not the
plaintext bearer token.

Every assumption, during verification and for runs, supplies
`SEER_SESSION_POLICY` from `client.py`. It allows only the telemetry actions in
the CloudFormation template, plus `signin:CreateOAuth2Token` for the AWS MCP
server, and explicitly denies everything else, including role chaining. Changing
the customer's role policy cannot widen a session beyond that ceiling, and Seer
has no way to request a different role, external ID, or policy.

The policy allows `logs:StartQuery`, and CloudWatch Logs Insights bills the
customer per GB scanned. Seer's agent chooses its own queries through the AWS MCP
server's generic script tool, so investigations can add to the customer's AWS bill.

The token request is signed by hand in `client.py` because the pinned botocore
predates the `signin` service model. Once [getsentry/pypi](https://github.com/getsentry/pypi)
carries a botocore that has it, replace `_create_mcp_token`'s request with
`boto3.client("signin").create_oauth2_token_with_iam`.

## Verification

Sentry assumes the role, then tests that it rejects a missing and an incorrect
external ID. Only an explicit `AccessDenied` counts as enforcement. Sentry then
exchanges the session for an MCP token and discards it. A `connected` status
means the role enforces the external ID and can issue a token. Setup does not
contact Seer or verify telemetry permissions; investigations exercise those
permissions when they read from AWS.

The AWS namespace also requires Seer's `codemode-runtime-mcp-providers` feature
and Sentry's `organizations:seer-infra-telemetry` feature. AWS exposes a generic
script tool, so its read-only authority comes from the STS policy. Seer sends the
token only to an `https://aws-mcp.{region}.api.aws/mcp` endpoint.

Sentry's tests stub STS and AWS Sign-In.
Before rollout, verify a sandbox AWS account end-to-end. AWS does not document two
behaviours this design depends on, so confirm both:

- Calls made with the token are still bound by the session policy: a write that the
  customer's role policy allows is rejected.
- The AWS MCP server answers an expired token with HTTP 401, which is what makes
  Seer ask Sentry for a new one.

Also cover telemetry reads and a role created from the template before
`signin:CreateOAuth2Token` was added, which must fail verification with the token
message.
