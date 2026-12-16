import {useMutation} from '@tanstack/react-query';

import {Alert} from '@sentry/scraps/alert';
import {Button, LinkButton} from '@sentry/scraps/button';
import {ScrapsForm, defaultFormValidators, useScrapsForm} from '@sentry/scraps/form';
import {Flex, Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import type {
  PipelineDefinition,
  PipelineStepProps,
} from 'sentry/components/pipeline/types';
import {pipelineComplete} from 'sentry/components/pipeline/types';
import {TextCopyInput} from 'sentry/components/textCopyInput';
import {t} from 'sentry/locale';
import type {IntegrationWithConfig} from 'sentry/types/integrations';
import {downloadObjectAsJson} from 'sentry/utils/downloadObjectAsJson';
import {getRequestErrorUserMessage} from 'sentry/utils/requestError/getRequestErrorUserMessage';
import {RequestError} from 'sentry/utils/requestError/requestError';
import {requestErrorToFieldErrors} from 'sentry/utils/requestError/requestErrorToFieldErrors';
import {
  awsRoleSchema,
  verifyAwsConnection,
  type AwsRoleInput,
} from 'sentry/utils/seer/awsConnection';
import {useOrganization} from 'sentry/utils/useOrganization';

interface AwsRoleStepData {
  cloudFormationTemplate: Record<string, unknown>;
  externalId: string;
  principalArn: string;
  regions: string[];
}

function AwsRoleStep({
  advance,
  isAdvancing,
  isInitializing,
  stepData,
}: PipelineStepProps<AwsRoleStepData, AwsRoleInput>) {
  const form = useScrapsForm({
    defaultValues: {roleArn: '', region: stepData?.regions[0] ?? ''},
    validators: defaultFormValidators(awsRoleSchema),
    onSubmit: async ({value, createValidationError}) => {
      try {
        await advance(awsRoleSchema.parse(value));
      } catch (error) {
        if (error instanceof RequestError) {
          const fields = requestErrorToFieldErrors(error, value);
          if (fields) {
            return createValidationError({fields});
          }
        }
      }
      return;
    },
  });

  return (
    <ScrapsForm form={form}>
      <Stack gap="lg">
        <Text>
          {t(
            'Connect an AWS role so Seer can read CloudWatch metrics and logs, X-Ray traces, and EC2/ECS resource information. Everyone with access to Seer in your Sentry organization shares this role’s telemetry access.'
          )}
        </Text>
        <Stack as="ol" gap="md">
          <li>
            <Stack gap="sm">
              <Text>
                {t('Download the CloudFormation template for your organization.')}
              </Text>
              <Flex>
                <Button
                  disabled={isInitializing || !stepData}
                  onClick={() => {
                    if (stepData) {
                      downloadObjectAsJson(
                        stepData.cloudFormationTemplate,
                        'sentry-seer-aws'
                      );
                    }
                  }}
                >
                  {t('Download template')}
                </Button>
              </Flex>
            </Stack>
          </li>
          <li>
            <Stack gap="sm">
              <Text>
                {t(
                  'Create a CloudFormation stack in the AWS account you want to connect. Upload the template, acknowledge IAM resource creation, and wait for the stack to finish.'
                )}
              </Text>
              <Text variant="muted" size="sm">
                {t(
                  'You need permission to create IAM roles in that account, such as the AdministratorAccess or IAMFullAccess policy. PowerUserAccess isn’t enough. If the stack fails, its Events tab shows why.'
                )}
              </Text>
              <Flex>
                <LinkButton
                  external
                  href="https://console.aws.amazon.com/cloudformation/home#/stacks/create/template"
                >
                  {t('Open CloudFormation')}
                </LinkButton>
              </Flex>
            </Stack>
          </li>
          <li>
            <Text>
              {t(
                'Copy RoleArn from the stack’s Outputs tab into the field below. Seer will verify the role’s trust policy and read metrics, logs, and traces before connecting.'
              )}
            </Text>
          </li>
        </Stack>
        <Stack gap="sm">
          <Text bold>{t('Sentry Workload Role')}</Text>
          <TextCopyInput aria-label={t('Sentry Workload Role')}>
            {stepData?.principalArn ?? ''}
          </TextCopyInput>
          <Text bold>{t('External ID')}</Text>
          <TextCopyInput aria-label={t('External ID')}>
            {stepData?.externalId ?? ''}
          </TextCopyInput>
          <Text variant="muted" size="sm">
            {t(
              'These values are managed by Sentry and stay the same when you restart setup. If another team manages your AWS infrastructure, send them the template.'
            )}
          </Text>
        </Stack>
        <form.Field name="roleArn">
          {field => (
            <field.Layout.Stack label={t('IAM Role ARN')} required>
              <field.Input
                value={field.value}
                onChange={field.handleChange}
                placeholder="arn:aws:iam::123456789012:role/sentry-seer/SeerTelemetry"
              />
            </field.Layout.Stack>
          )}
        </form.Field>
        <form.Field name="region">
          {field => (
            <field.Layout.Stack
              label={t('AWS MCP Region')}
              hintText={t(
                'The region hosting the MCP server. Seer can query other AWS regions.'
              )}
              required
            >
              <field.Select
                value={field.value}
                onChange={field.handleChange}
                options={(stepData?.regions ?? []).map(region => ({
                  value: region,
                  label: region,
                }))}
              />
            </field.Layout.Stack>
          )}
        </form.Field>
        <Flex>
          <form.SubmitButton busy={isAdvancing} disabled={isInitializing || !stepData}>
            {t('Continue')}
          </form.SubmitButton>
        </Flex>
      </Stack>
    </ScrapsForm>
  );
}

function AwsVerificationStep({
  advance,
  advanceError,
  isAdvancing,
  isInitializing,
  stepData,
}: PipelineStepProps<AwsRoleInput, {verificationReceipt: string}>) {
  const organization = useOrganization();
  const verification = useMutation({
    mutationFn: (role: AwsRoleInput) => verifyAwsConnection(organization.slug, role),
    onSuccess: result => {
      if (result.connectionStatus === 'connected') {
        advance({verificationReceipt: result.verificationReceipt});
      }
    },
  });
  // The pipeline dialog already shows step errors, which nest their detail under `data`.
  const requestError =
    advanceError?.responseJSON?.status === 'error' ? null : advanceError;
  // advanceError outlives a retry, so the latest verification result takes precedence.
  const errorMessage = verification.isError
    ? getRequestErrorUserMessage(
        verification.error,
        t('Could not verify the AWS connection. Try again.')
      )
    : (verification.data?.errorDetail ??
      (requestError ? getRequestErrorUserMessage(requestError) : null));

  return (
    <Stack gap="lg">
      <Text>
        {t(
          'Seer will check the role’s trust policy and test access to CloudWatch metrics and logs and to X-Ray traces.'
        )}
      </Text>
      {errorMessage && <Alert variant="danger">{errorMessage}</Alert>}
      <Flex>
        <Button
          variant="primary"
          busy={isAdvancing || verification.isPending}
          disabled={
            isInitializing ||
            isAdvancing ||
            verification.isPending ||
            !stepData?.roleArn ||
            !stepData.region
          }
          onClick={() => {
            if (stepData) {
              verification.mutate({roleArn: stepData.roleArn, region: stepData.region});
            }
          }}
        >
          {t('Verify and connect')}
        </Button>
      </Flex>
    </Stack>
  );
}

export const awsIntegrationPipeline = {
  type: 'integration',
  provider: 'aws',
  actionTitle: t('Installing AWS for Seer'),
  getCompletionData: pipelineComplete<IntegrationWithConfig>,
  completionView: null,
  steps: [
    {
      stepId: 'aws_role',
      shortDescription: t('Connecting your AWS telemetry role'),
      component: AwsRoleStep,
    },
    {
      stepId: 'aws_verification',
      shortDescription: t('Verifying your AWS connection'),
      component: AwsVerificationStep,
    },
  ],
} as const satisfies PipelineDefinition;
