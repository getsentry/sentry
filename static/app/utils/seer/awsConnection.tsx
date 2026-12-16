import {z} from 'zod';

import {t} from 'sentry/locale';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {fetchMutation} from 'sentry/utils/queryClient';

export const awsRoleSchema = z.object({
  roleArn: z
    .string()
    .trim()
    .max(2048)
    .regex(
      /^arn:aws:iam::\d{12}:role\/sentry-seer\/(?:[\w+=,.@-]+\/)*[\w+=,.@-]{1,64}$/,
      t('Enter an IAM role ARN with the /sentry-seer/ path.')
    ),
  region: z.string().min(1, t('Select an AWS MCP region.')),
});

export type AwsRoleInput = z.input<typeof awsRoleSchema>;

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
