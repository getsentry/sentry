import {z} from 'zod';

import {t} from 'sentry/locale';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {fetchMutation} from 'sentry/utils/queryClient';

// A role under /sentry-seer/, the path the CloudFormation template creates it in. The
// first group is the role's account ID.
const SEER_ROLE_ARN =
  /^arn:aws:iam::(\d{12}):role\/sentry-seer\/(?:[\w+=,.@-]+\/)*[\w+=,.@-]{1,64}$/;

export const awsRoleSchema = z.object({
  roleArn: z
    .string()
    .trim()
    .max(2048)
    .regex(SEER_ROLE_ARN, t('Enter an IAM role ARN with the /sentry-seer/ path.')),
  region: z.string().min(1, t('Select an AWS MCP region.')),
});

export type AwsRoleInput = z.input<typeof awsRoleSchema>;

/**
 * Setup asks for the account the CloudFormation stack ran in, as an account ID or the
 * stack's RoleArn output; the backend derives the role's ARN from the account ID, since
 * the template names the role after the organization.
 */
export const awsAccountSchema = z.object({
  accountId: z
    .string()
    .transform(value => {
      // The stack's Outputs tab shows the role's ARN, which contains the account ID.
      // Only /sentry-seer/ roles count, so pasting Sentry's own workload role, shown
      // on the same page, can't pass for the customer's account.
      const fromRoleArn = SEER_ROLE_ARN.exec(value.trim())?.[1];
      // The AWS console shows account IDs with dashes, such as 1234-5678-9012.
      return fromRoleArn ?? value.replace(/[\s-]/g, '');
    })
    .pipe(
      z
        .string()
        .regex(
          /^\d{12}$/,
          t(
            'Enter your 12-digit AWS account ID, or the RoleArn from the stack’s Outputs tab.'
          )
        )
    ),
  region: z.string().min(1, t('Select an AWS MCP region.')),
});

export type AwsAccountInput = z.output<typeof awsAccountSchema>;

interface AwsVerificationResponse {
  connectionStatus: 'connected' | 'error';
  errorDetail: string | null;
  verificationReceipt: string;
}

export function verifyAwsConnection(organizationSlug: string, data: AwsRoleInput) {
  return fetchMutation<AwsVerificationResponse>({
    url: getApiUrl(
      '/organizations/$organizationIdOrSlug/monitoring-providers/aws/verify-connection/',
      {path: {organizationIdOrSlug: organizationSlug}}
    ),
    method: 'POST',
    data,
  });
}
