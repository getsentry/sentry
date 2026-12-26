import {useEffect, useLayoutEffect} from 'react';
import {useMutation} from '@tanstack/react-query';

import {Alert} from '@sentry/scraps/alert';
import {Button, LinkButton} from '@sentry/scraps/button';
import {defaultFormOptions, setFieldErrors, useScrapsForm} from '@sentry/scraps/form';
import {Flex, Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import type {
  PipelineDefinition,
  PipelineStepProps,
} from 'sentry/components/pipeline/types';
import {pipelineComplete} from 'sentry/components/pipeline/types';
import {Placeholder} from 'sentry/components/placeholder';
import {TextCopyInput} from 'sentry/components/textCopyInput';
import {t, tct} from 'sentry/locale';
import type {IntegrationWithConfig} from 'sentry/types/integrations';
import {downloadObjectAsJson} from 'sentry/utils/downloadObjectAsJson';
import {getRequestErrorUserMessage} from 'sentry/utils/requestError/getRequestErrorUserMessage';
import {requestErrorToFieldErrors} from 'sentry/utils/requestError/requestErrorToFieldErrors';
import {
  awsAccountSchema,
  verifyAwsConnection,
  type AwsAccountInput,
  type AwsRoleInput,
} from 'sentry/utils/seer/awsConnection';
import {useOrganization} from 'sentry/utils/useOrganization';

interface AwsRoleStepData {
  cloudFormationTemplate: Record<string, unknown>;
  externalId: string;
  principalArn: string;
  /**
   * CloudFormation Quick Create links by region. Empty where Sentry has not published
   * the template; setup then falls back to downloading it.
   */
  quickCreateUrls: Record<string, string>;
  regions: string[];
  /** The IAM role the template creates. */
  roleName: string;
  rolePath: string;
}

function createStackUrl(region: string) {
  return `https://${region}.console.aws.amazon.com/cloudformation/home?region=${region}#/stacks/create/template`;
}

function AwsRoleStep({
  advance,
  advanceError,
  isAdvancing,
  isInitializing,
  stepData,
}: PipelineStepProps<AwsRoleStepData, AwsAccountInput>) {
  const form = useScrapsForm({
    ...defaultFormOptions,
    defaultValues: {accountId: '', region: stepData?.regions[0] ?? ''},
    validators: {onDynamic: awsAccountSchema},
    onSubmit: ({value}) => advance(awsAccountSchema.parse(value)),
  });

  // The form stops applying new default values once any field is touched, so an account
  // ID typed while the configuration loads would leave the region blank and hide the
  // stack link. Setting it before paint keeps the download fallback from flashing.
  const defaultRegion = stepData?.regions[0];
  useLayoutEffect(() => {
    if (defaultRegion && !form.getFieldValue('region')) {
      form.setFieldValue('region', defaultRegion, {dontUpdateMeta: true});
    }
  }, [defaultRegion, form]);

  useEffect(() => {
    if (advanceError) {
      setFieldErrors(form, requestErrorToFieldErrors(advanceError, form.state.values));
    }
  }, [advanceError, form]);

  const downloadTemplate = () => {
    if (stepData) {
      downloadObjectAsJson(stepData.cloudFormationTemplate, 'sentry-seer-aws');
    }
  };

  return (
    <form.AppForm form={form}>
      <Stack gap="lg">
        <Text>
          {t(
            'Connect an AWS role so Seer can read CloudWatch metrics and logs, X-Ray traces, and EC2/ECS resource information. Everyone with access to Seer in your Sentry organization shares this role’s telemetry access.'
          )}
        </Text>
        <Alert variant="info">
          {t(
            'You need permission to create CloudFormation stacks and IAM roles in the AWS account you connect, such as the AdministratorAccess policy, or IAMFullAccess with AWSCloudFormationFullAccess. PowerUserAccess isn’t enough.'
          )}
        </Alert>
        <Stack as="ol" gap="lg">
          <li>
            <form.AppField name="region">
              {field => (
                <field.Layout.Stack
                  label={t('AWS MCP Region')}
                  hintText={t(
                    'The region hosting the MCP server and the CloudFormation stack. Seer can query other AWS regions.'
                  )}
                  required
                >
                  <field.Select
                    value={field.state.value}
                    onChange={field.handleChange}
                    options={(stepData?.regions ?? []).map(region => ({
                      value: region,
                      label: region,
                    }))}
                  />
                </field.Layout.Stack>
              )}
            </form.AppField>
          </li>
          <li>
            <form.Subscribe selector={state => state.values.region}>
              {region => {
                // Whether to launch the stack or download its template depends on the
                // configuration, so neither is shown until it arrives. The text keeps the
                // step's number level with the top of the step.
                if (!stepData) {
                  return (
                    <Stack gap="sm">
                      <Text variant="muted">
                        {t('Preparing your CloudFormation template…')}
                      </Text>
                      <Placeholder height="100px" />
                    </Stack>
                  );
                }
                const quickCreateUrl = stepData.quickCreateUrls[region];
                return quickCreateUrl ? (
                  <Stack gap="sm">
                    <Text>
                      {t(
                        'Launch the stack in the AWS account you want to connect. Its parameters are filled in for your organization. Tick the box acknowledging that CloudFormation might create IAM resources with custom names, then create the stack and wait for it to finish.'
                      )}
                    </Text>
                    <Flex gap="md" align="center">
                      <LinkButton variant="primary" external href={quickCreateUrl}>
                        {t('Launch stack in AWS')}
                      </LinkButton>
                      <Button variant="link" onClick={downloadTemplate}>
                        {t('Download template instead')}
                      </Button>
                    </Flex>
                    <Text variant="muted" size="sm">
                      {t(
                        'If you download the template instead, uploading it also needs permission to create S3 buckets and to list, read and write their contents.'
                      )}
                    </Text>
                  </Stack>
                ) : (
                  <Stack gap="sm">
                    <Text>
                      {t(
                        'Download the CloudFormation template and create a stack with it in the AWS account you want to connect. Its parameters are pre-filled for your organization. Acknowledge IAM resource creation, then wait for the stack to finish. Uploading the template file also needs permission to create S3 buckets and to list, read and write their contents.'
                      )}
                    </Text>
                    <Flex gap="md">
                      <Button onClick={downloadTemplate}>{t('Download template')}</Button>
                      <LinkButton external href={createStackUrl(region || 'us-east-1')}>
                        {t('Open CloudFormation')}
                      </LinkButton>
                    </Flex>
                  </Stack>
                );
              }}
            </form.Subscribe>
            {stepData && (
              <Text variant="muted" size="sm">
                {tct(
                  'The stack creates the IAM role [role]. If it fails, its Events tab shows why.',
                  {role: <code>{`${stepData.rolePath}${stepData.roleName}`}</code>}
                )}
              </Text>
            )}
            <Text variant="muted" size="sm">
              {t(
                'AWS accounts on the free plan can’t be connected: they block access from other AWS accounts.'
              )}
            </Text>
          </li>
          <li>
            <form.AppField name="accountId">
              {field => (
                <field.Layout.Stack
                  label={t('AWS Account ID')}
                  hintText={t(
                    'The 12-digit ID of the account where you created the stack.'
                  )}
                  required
                >
                  <field.Input
                    value={field.state.value}
                    onChange={field.handleChange}
                    placeholder="123456789012"
                    inputMode="numeric"
                    autoComplete="off"
                  />
                </field.Layout.Stack>
              )}
            </form.AppField>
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
              'These values are managed by Sentry and stay the same when you restart setup. If another team manages your AWS infrastructure, send them the stack link or the template.'
            )}
          </Text>
        </Stack>
        <Flex>
          <form.SubmitButton busy={isAdvancing} disabled={isInitializing || !stepData}>
            {t('Continue')}
          </form.SubmitButton>
        </Flex>
      </Stack>
    </form.AppForm>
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
