# AWS for Seer

AWS access is shared across the Sentry organization. This integration stores a
customer role ARN, MCP region, and Sentry-chosen external ID. It never stores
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
Deploy the Sentry backend and the setup UI in separate PRs. Keep `organizations:integrations-aws` disabled until all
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

Setup uses a cell RPC in `sentry/integrations/services/aws_seer` to look up the
cell's workload role ARN for the CloudFormation template. The STS and token issuance code in `client.py`
runs only in cells, and investigations build connections there too. As a result,
the `AWS_SEER_PRINCIPAL_ARN` setting is read only in cells and may differ per cell.

## Workload Identity

Each cell's workload proves its identity to AWS with a Google ID token for its GetSentry
GCP service account. `_workload_credentials` in `client.py` fetches the token from the
GKE metadata server (audience `sts.amazonaws.com`) and calls
`sts:AssumeRoleWithWebIdentity` on a Sentry-owned IAM role, which the AWS SDK
credential chain cannot do on its own because a Google ID token is not a mountable
file. Credentials are cached per process by region and principal until shortly before
they expire. The AWS OIDC trust, one role per cell, is provisioned in getsentry/ops. It must
match the audience and the service account the cell runs as. Every workload that
verifies the role, builds monitoring connections, or handles token refreshes needs
that identity, along with egress to the GKE metadata server, STS and AWS Sign-In
(`https://{region}.oauth.signin.aws`) in every supported MCP region. Seer needs no
AWS configuration.

Set the `AWS_SEER_PRINCIPAL_ARN` environment variable on each cell's Sentry pods to
that role's IAM ARN, in getsentry/ops next to the role. It is the role the workload
assumes, and the one customer trust policies name. It is deployment configuration,
not a runtime option: changing it disconnects every organization in the cell until
each one verifies again. While cells move to the setting, an empty setting falls back
to the `aws-seer.principal-arn` option, which is removed afterwards. Sentry calls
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

The external ID is `sentry-org-<organization_id>` (`get_external_id`). AWS requires
it to be unique per customer and chosen by Sentry, not secret; the customer cannot
make Sentry present another organization's ID. Because it is derived, it survives
pipeline expiry, setup restarts, and reinstalls without being stored. A relocated
organization gets a new ID. After installation, the runtime uses the copy in the
integration config.

## Role Name and Quick Create

The template names the role after the external ID, so its ARN is
`arn:aws:iam::<account>:role/sentry-seer/sentry-org-<organization_id>`
(`get_role_arn`). Setup therefore asks only for the AWS account ID. Naming the role
per organization, not with one fixed name, lets several Sentry organizations connect
the same AWS account. A custom role name requires `CAPABILITY_NAMED_IAM`; any CLI
command shown to customers must pass it.

Roles created before the role was named have a CloudFormation-generated name. They
keep working, because the runtime uses the role ARN stored at installation, and setup
still accepts a full `roleArn` for them. Updating such a stack to the current template
replaces the role: CloudFormation creates the named role and deletes the old one, so
the stored ARN stops working until the customer saves the new ARN in settings (or
reinstalls with the account ID) and verification succeeds again.

There is one template (`build_cloudformation_template`), published as
`cloudformation/seer-role-v<N>.json`. It takes the Sentry workload role and external ID
as parameters; the copy setup offers for download has the organization's values as the
parameters' defaults. Its `AllowedPattern` accepts only Sentry's `seer-aws-mcp-*` cell roles,
so a development environment whose `aws-seer.principal-arn` is another role cannot
deploy it; `bin/seer/aws-sandbox-check` relaxes that constraint in its own copy. Setup links to it with a CloudFormation Quick Create URL
(`build_quick_create_url`) when `SENTRY_AWS_SEER_CLOUDFORMATION_URL` points at the
published copy. Published versions are immutable: when the template changes, bump
`AWS_SEER_TEMPLATE_VERSION`, publish the new file, then point the setting at it.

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

Sentry assumes the role, then tests that it rejects a missing external ID and
another organization's. Only an explicit `AccessDenied` counts as enforcement, so
a trust policy that accepts any `sentry-org-*` ID fails. Sentry then
exchanges the session for an MCP token and discards it. A `connected` status
means the role enforces the external ID and can issue a token. Setup does not
contact Seer or verify telemetry permissions; investigations exercise those
permissions when they read from AWS.

The AWS namespace also requires Seer's `codemode-runtime-mcp-providers` feature
and Sentry's `organizations:seer-infra-telemetry` feature. AWS exposes a generic
script tool, so its read-only authority comes from the STS policy. Seer sends the
token only to an `https://aws-mcp.{region}.api.aws/mcp` endpoint.

Sentry's tests stub STS and AWS Sign-In.
Before rollout, verify a sandbox AWS account end-to-end. `bin/seer/aws-sandbox-check`
tests the AWS side with the real template, session policy and token code. AWS does not
document two behaviours this design depends on, so confirm both:

- Calls made with the token are still bound by the session policy: a write that the
  customer's role policy allows is rejected.
- The AWS MCP server answers an expired token with HTTP 401, which is what makes
  Seer ask Sentry for a new one.

Also cover telemetry reads and a role created from the template before
`signin:CreateOAuth2Token` was added, which must fail verification with the token
message.
