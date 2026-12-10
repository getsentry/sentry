import {useMutation} from '@tanstack/react-query';

import {Alert} from '@sentry/scraps/alert';
import {
  defaultFormOptions,
  DisplayField,
  setFieldErrors,
  useScrapsForm,
} from '@sentry/scraps/form';
import {Flex, Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {t} from 'sentry/locale';
import type {OrganizationIntegration} from 'sentry/types/integrations';
import type {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {fetchMutation} from 'sentry/utils/queryClient';
import {getRequestErrorUserMessage} from 'sentry/utils/requestError/getRequestErrorUserMessage';
import {RequestError} from 'sentry/utils/requestError/requestError';
import {requestErrorToFieldErrors} from 'sentry/utils/requestError/requestErrorToFieldErrors';
import {
  awsRoleSchema,
  verifyAwsConnection,
  type AwsRoleInput,
} from 'sentry/utils/seer/awsConnection';

export function AwsConnectionSettings({
  endpoint,
  integration,
  onUpdated,
  organizationSlug,
}: {
  endpoint: ReturnType<typeof getApiUrl>;
  integration: OrganizationIntegration;
  onUpdated: () => Promise<unknown>;
  organizationSlug: string;
}) {
  const config = integration.configData;
  const defaultValues: AwsRoleInput = {
    roleArn: typeof config?.role_arn === 'string' ? config.role_arn : '',
    region: typeof config?.region === 'string' ? config.region : '',
  };
  const regionField = integration.configOrganization?.find(
    field => field.name === 'region'
  );
  const regions = regionField?.type === 'select' ? (regionField.choices ?? []) : [];
  const hasChanges = ({roleArn, region}: AwsRoleInput) =>
    roleArn.trim() !== defaultValues.roleArn || region !== defaultValues.region;
  const save = useMutation({
    mutationFn: ({roleArn, region}: AwsRoleInput) =>
      fetchMutation({url: endpoint, method: 'POST', data: {role_arn: roleArn, region}}),
  });
  const verification = useMutation({
    mutationFn: (data: AwsRoleInput) => verifyAwsConnection(organizationSlug, data),
    onSettled: onUpdated,
  });
  const form = useScrapsForm({
    ...defaultFormOptions,
    defaultValues,
    validators: {onDynamic: awsRoleSchema},
    onSubmit: async ({value, formApi}) => {
      const role = awsRoleSchema.parse(value);
      save.reset();
      verification.reset();
      if (hasChanges(role)) {
        try {
          await save.mutateAsync(role);
        } catch (error) {
          if (error instanceof RequestError) {
            setFieldErrors(formApi, requestErrorToFieldErrors(error, role));
          }
          return;
        }
      }
      verification.mutate(role);
    },
  });
  const busy = save.isPending || verification.isPending;
  const status = busy
    ? t('Verifying connection…')
    : config?.connection_status === 'connected'
      ? t('Connected')
      : config?.connection_status === 'error'
        ? t('Verification failed')
        : t('Not verified');

  return (
    <form.AppForm form={form}>
      <Stack gap="lg">
        <DisplayField.Stack label={t('Connection status')}>
          <Text role="status">{status}</Text>
        </DisplayField.Stack>
        <DisplayField.Stack label={t('External ID')}>
          <Text monospace>
            {typeof config?.external_id === 'string' ? config.external_id : '—'}
          </Text>
        </DisplayField.Stack>
        {save.isError && (
          <Alert variant="danger">
            {getRequestErrorUserMessage(
              save.error,
              t('Could not save the AWS connection settings.')
            )}
          </Alert>
        )}
        {verification.isError ? (
          <Alert variant="danger">
            {getRequestErrorUserMessage(
              verification.error,
              t('Could not verify the AWS connection. Try again.')
            )}
          </Alert>
        ) : !busy && typeof config?.error_detail === 'string' ? (
          <Alert variant="danger">{config.error_detail}</Alert>
        ) : null}
        <form.AppField name="roleArn">
          {field => (
            <field.Layout.Stack label={t('IAM Role ARN')} required>
              <field.Input
                value={field.state.value}
                onChange={field.handleChange}
                disabled={busy}
              />
            </field.Layout.Stack>
          )}
        </form.AppField>
        <form.AppField name="region">
          {field => (
            <field.Layout.Stack label={t('AWS MCP Region')} required>
              <field.Select
                value={field.state.value}
                onChange={field.handleChange}
                options={regions.map(([value, label]) => ({value: String(value), label}))}
                disabled={busy}
              />
            </field.Layout.Stack>
          )}
        </form.AppField>
        <Flex>
          <form.Subscribe selector={state => hasChanges(state.values)}>
            {changed => (
              <form.SubmitButton busy={busy}>
                {changed ? t('Save and verify') : t('Verify connection')}
              </form.SubmitButton>
            )}
          </form.Subscribe>
        </Flex>
      </Stack>
    </form.AppForm>
  );
}
