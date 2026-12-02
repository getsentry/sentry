# AWS for Seer

AWS access is shared across the Sentry organization. This integration stores a
customer role ARN, MCP region, and server-generated external ID. It never stores
customer AWS access keys.

Sentry owns authorization: it holds the AWS workload identity, assumes the
customer's role, and decides the role, external ID, and session policy. Seer holds
no AWS identity and never calls STS. It receives short-lived sessions from Sentry,
encrypted for it, and uses them to sign requests to the AWS MCP server, which it
calls directly.

## Deployment Order

Deploy Seer's `aws_assume_role` connection model, AWS runtime provider,
request-signing transport, session renewal, and
`/v1/monitoring-providers/aws/verify-connection` endpoint to **all** Seer workers
and API pods first. Older Seer pods reject the new connection discriminator.
Then deploy the Sentry backend and the setup UI in separate PRs. Keep
`organizations:integrations-aws` disabled until all cells and control have deployed
(including the conditional integration-config update), runtime configuration is in
place, and live verification is complete.

## Silos

Setup and settings run in the control silo, but each cell has its own AWS
workload identity and its own Seer, so verification mirrors the GCP integration:
the browser calls the org-scoped, cell-silo endpoint
`/organizations/{org}/monitoring-providers/aws/verify-connection/`, which Synapse
routes to the organization's cell. That endpoint assumes the role itself, then
calls the cell's Seer for the telemetry read (it holds that request for up to
`AWS_VERIFY_CONNECTION_TIMEOUT`, 90s, without retries). For installed integrations
it records the outcome only if the verified
configuration still matches in control. For setup it returns a signed
`verificationReceipt`; the browser posts that field to the `aws_verification`
pipeline step. The receipt expires after five minutes and is valid only for that
organization, role, region, external ID, and workload principal. The pipeline
ignores browser-supplied statuses and error details. After a settings change or
workload principal rotation, investigations receive no AWS connection until
verification succeeds for the new configuration.

Setup also uses the `aws_seer.get_principal_arn` cell RPC
(`sentry/integrations/services/aws_seer`), which supplies the cell's workload role
ARN for the CloudFormation template. The STS and Seer-facing code in `client.py`
runs only in cells, and investigations build connections there too. As a result,
`aws-seer.principal-arn` is read only in cells and may differ per cell.

## Workload Identity

Configure the AWS SDK credential chain of Sentry's cell workloads to resolve a
Sentry-owned IAM workload role. On an OIDC-enabled workload, this can use
`AWS_ROLE_ARN` and `AWS_WEB_IDENTITY_TOKEN_FILE`, with the AWS OIDC provider and
role trust policy provisioned by infrastructure. A supported AWS SDK assume-role
profile or workload credential provider can also supply this identity. Every
workload that serves the verify-connection endpoint or Seer's credential requests
(the Seer RPC and `/seer/monitoring-integrations/{id}/token/`) needs it. Seer needs
no AWS configuration.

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

The external ID is persisted in the organization option `aws-seer.external-id`
before the CloudFormation template is returned. It survives pipeline expiry,
setup restarts, and reinstalls. Organization imports do not copy this option; a
newly imported organization generates its own external ID during setup.

## Sessions and Permission Boundary

A run's connection carries only the MCP URL, region, and integration ID. When Seer
first needs AWS, and again shortly before a session expires or when AWS rejects
one, it asks Sentry for a session through the integration-token refresh
(`refresh_monitoring_provider_integration_token`). Sentry issues one only for an
active integration whose stored role is verified for the cell's current workload
principal. It assumes the role with the stored external ID, encrypts the
15-minute session with the Seer credential key (`SEER_GHE_ENCRYPT_KEY`), and
returns it as `encrypted_aws_session`. Sessions are never stored in Sentry or in
Seer's run state.

Every assumption, during verification and for runs, supplies
`SEER_SESSION_POLICY` from `client.py`. It allows only the telemetry actions in
the CloudFormation template and explicitly denies everything else, including role
chaining. Changing the customer's role policy cannot widen a session beyond that
ceiling, and Seer has no way to request a different role, external ID, or policy.

## Verification

Sentry assumes the role, then tests that it rejects a missing and an incorrect
external ID. Only an explicit `AccessDenied` counts as enforcement. Sentry then
sends the encrypted session to Seer, which performs CloudWatch, CloudWatch Logs,
and X-Ray reads through the same signed MCP transport used by investigations. The
recorded `connection_status` must be `connected` before Seer treats the
integration as verified (`AwsOrgMonitoringProvider.is_verified`). Empty telemetry
accounts are valid; successful MCP initialization or tool discovery alone is not
verification.

The AWS namespace also requires Seer's `codemode-runtime-mcp-providers` feature
and Sentry's `organizations:seer-infra-telemetry` feature. AWS exposes a generic
script tool, so its read-only authority comes from the STS policy. Seer signs each
HTTP request with service `aws-mcp` in the endpoint region and refuses alternate
credential destinations and redirects.

Sentry's tests stub STS and mock Seer's verification response. Before rollout,
verify a sandbox AWS account end-to-end, including session expiry, telemetry
reads, and IAM rejection of writes despite a broader customer role policy.
