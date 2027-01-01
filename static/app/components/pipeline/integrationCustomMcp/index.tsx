import {useEffect, useState} from 'react';
import {IconAdd} from '@sentry/icons/add';
import {IconDelete} from '@sentry/icons/delete';
import {z} from 'zod';

import {Alert} from '@sentry/scraps/alert';
import {Button} from '@sentry/scraps/button';
import {Disclosure} from '@sentry/scraps/disclosure';
import {defaultFormOptions, setFieldErrors, useScrapsForm} from '@sentry/scraps/form';
import {Flex, Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {OAuthLoginStep} from 'sentry/components/pipeline/shared/oauthLoginStep';
import type {
  PipelineCompletionProps,
  PipelineDefinition,
  PipelineStepProps,
} from 'sentry/components/pipeline/types';
import {pipelineComplete} from 'sentry/components/pipeline/types';
import {t, tn} from 'sentry/locale';
import type {IntegrationWithConfig} from 'sentry/types/integrations';
import {requestErrorToFieldErrors} from 'sentry/utils/requestError/requestErrorToFieldErrors';

const schema = z.object({
  name: z.string().trim().min(1, t('Enter a server name')).max(100),
  description: z.string().trim().max(500),
  url: z
    .string()
    .trim()
    .url(t('Enter a valid URL'))
    .startsWith('https://', t('Enter a public HTTPS URL')),
  auth: z.string(),
  headers: z.array(
    z.object({key: z.string().trim().min(1, t('Enter a header name')), value: z.string()})
  ),
  token: z.string(),
  username: z.string(),
  password: z.string(),
  issuer: z.string(),
  clientId: z.string(),
  clientSecret: z.string(),
  scope: z.string(),
});
type Values = z.infer<typeof schema>;
type StepData = {
  initial?: Partial<Values> & {headerKeys?: string[]; needsReauth?: boolean};
  oauthUrl?: string;
};

function useServerForm(
  initial: StepData['initial'],
  advance: PipelineStepProps<StepData>['advance']
) {
  const defaultValues: Values = {
    name: initial?.name ?? '',
    description: initial?.description ?? '',
    url: initial?.url ?? '',
    auth: initial?.auth ?? 'auto',
    token: '',
    username: initial?.username ?? '',
    password: '',
    issuer: initial?.issuer ?? '',
    clientId: initial?.clientId ?? '',
    clientSecret: '',
    scope: initial?.scope ?? '',
    headers: initial?.headerKeys?.map(key => ({key, value: ''})) ?? [],
  };
  return useScrapsForm({
    ...defaultFormOptions,
    defaultValues,
    validators: {onDynamic: schema},
    onSubmit: ({value}) => advance(schema.parse(value)),
  });
}

interface ServerFieldProps {
  form: ReturnType<typeof useServerForm>;
  label: string;
  name: Exclude<keyof Values, 'headers' | 'auth'>;
  placeholder?: string;
}

function ServerField({form, name, label, placeholder}: ServerFieldProps) {
  const secret = ['password', 'token', 'clientSecret'].includes(name);
  return (
    <form.AppField name={name}>
      {field => (
        <field.Layout.Stack label={label} required={name === 'name' || name === 'url'}>
          {secret ? (
            <field.Password
              autoComplete="new-password"
              value={field.state.value}
              onChange={field.handleChange}
            />
          ) : (
            <field.Input
              value={field.state.value}
              onChange={field.handleChange}
              placeholder={placeholder}
            />
          )}
        </field.Layout.Stack>
      )}
    </form.AppField>
  );
}

function CredentialsStep({
  stepData,
  advance,
  isAdvancing,
  isInitializing,
  advanceError,
}: PipelineStepProps<StepData>) {
  const [dismissed, setDismissed] = useState<string>();
  const initial = stepData?.initial;
  const form = useServerForm(initial, advance);
  useEffect(() => {
    if (advanceError) {
      setFieldErrors(form, requestErrorToFieldErrors(advanceError, form.state.values));
    }
  }, [advanceError, form]);
  const oauthUrl = stepData?.oauthUrl;
  if (oauthUrl && oauthUrl !== dismissed && !advanceError) {
    return (
      <Stack gap="lg">
        <OAuthLoginStep
          oauthUrl={oauthUrl}
          serviceName={form.state.values.name}
          isLoading={isAdvancing}
          onOAuthCallback={({code, state, rest}) => {
            setDismissed(oauthUrl);
            advance({code, state, iss: rest.iss});
          }}
        />
        <Button disabled={isAdvancing} onClick={() => setDismissed(oauthUrl)}>
          {t('Back to settings')}
        </Button>
      </Stack>
    );
  }
  return (
    <form.AppForm form={form}>
      <Stack gap="lg">
        <Text>
          {t(
            'Only connect servers you trust. Seer can run tools for your organization without asking unless the server marks them as changing or deleting data.'
          )}
        </Text>
        {initial?.needsReauth && (
          <Alert variant="warning">
            {t('Authorization failed. Reconnect this server to use its tools again.')}
          </Alert>
        )}
        <ServerField
          form={form}
          name="name"
          label={t('Name')}
          placeholder={t('Internal Documentation')}
        />
        <ServerField
          form={form}
          name="description"
          label={t('Description (optional)')}
          placeholder={t('Search internal engineering documentation')}
        />
        <ServerField
          form={form}
          name="url"
          label={t('Server URL')}
          placeholder="https://mcp.example.com/mcp"
        />
        <form.AppField name="auth">
          {field => (
            <field.Layout.Stack label={t('Authentication')}>
              <field.Select
                value={field.state.value}
                onChange={value => field.handleChange(value)}
                options={[
                  {value: 'auto', label: t('Automatic')},
                  {value: 'none', label: t('None or custom headers')},
                  {value: 'bearer', label: t('Bearer token')},
                  {value: 'basic', label: t('Basic')},
                  {value: 'oauth', label: t('OAuth')},
                  {value: 'client_credentials', label: t('OAuth client credentials')},
                ]}
              />
            </field.Layout.Stack>
          )}
        </form.AppField>
        {initial && (
          <Text size="sm" variant="muted">
            {t(
              'Leave secrets blank to keep them. Enter new credentials when changing the server URL.'
            )}
          </Text>
        )}
        <form.Subscribe selector={s => s.values.auth}>
          {auth => (
            <Stack gap="lg">
              {auth === 'bearer' && (
                <ServerField form={form} name="token" label={t('Bearer token')} />
              )}
              {auth === 'basic' && (
                <ServerField form={form} name="username" label={t('Username')} />
              )}
              {auth === 'basic' && (
                <ServerField form={form} name="password" label={t('Password')} />
              )}
              <Disclosure>
                <Disclosure.Title>{t('Advanced settings')}</Disclosure.Title>
                <Disclosure.Content>
                  <Stack gap="lg">
                    {['auto', 'oauth', 'client_credentials'].includes(auth) && (
                      <Stack gap="lg">
                        <ServerField
                          form={form}
                          name="issuer"
                          label={t('OAuth issuer URL')}
                        />
                        <ServerField form={form} name="clientId" label={t('Client ID')} />
                        <ServerField
                          form={form}
                          name="clientSecret"
                          label={t('Client secret')}
                        />
                        <ServerField
                          form={form}
                          name="scope"
                          label={t('Scopes (space separated)')}
                        />
                      </Stack>
                    )}
                    <Text bold>{t('API keys and HTTP headers')}</Text>
                    <form.AppField name="headers" mode="array">
                      {headers => (
                        <Stack gap="md">
                          {headers.state.value.map((_, index) => (
                            <Flex key={index} align="end" gap="sm">
                              <form.AppField name={`headers[${index}].key`}>
                                {field => (
                                  <field.Layout.Stack label={t('Header name')}>
                                    <field.Input
                                      value={field.state.value}
                                      onChange={field.handleChange}
                                      placeholder="X-API-Key"
                                    />
                                  </field.Layout.Stack>
                                )}
                              </form.AppField>
                              <form.AppField name={`headers[${index}].value`}>
                                {field => (
                                  <field.Layout.Stack label={t('Value')}>
                                    <field.Password
                                      autoComplete="new-password"
                                      value={field.state.value}
                                      onChange={field.handleChange}
                                    />
                                  </field.Layout.Stack>
                                )}
                              </form.AppField>
                              <Button
                                aria-label={t('Remove header')}
                                icon={<IconDelete />}
                                onClick={() => headers.removeValue(index)}
                              />
                            </Flex>
                          ))}
                          <Button
                            icon={<IconAdd />}
                            onClick={() => headers.pushValue({key: '', value: ''})}
                          >
                            {t('Add header')}
                          </Button>
                        </Stack>
                      )}
                    </form.AppField>
                  </Stack>
                </Disclosure.Content>
              </Disclosure>
              <Flex justify="end" gap="sm">
                {initial && ['oauth', 'client_credentials'].includes(auth) && (
                  <Button
                    disabled={isAdvancing}
                    onClick={() => advance({...form.state.values, reconnect: true})}
                  >
                    {t('Reconnect')}
                  </Button>
                )}
                <form.SubmitButton busy={isAdvancing} disabled={isInitializing}>
                  {t('Save and test')}
                </form.SubmitButton>
              </Flex>
            </Stack>
          )}
        </form.Subscribe>
      </Stack>
    </form.AppForm>
  );
}

function Connected({data, finish}: PipelineCompletionProps<IntegrationWithConfig>) {
  const count = Number(data.configData?.toolCount);
  return (
    <Stack gap="lg">
      <Alert variant="success">
        {tn('Connected. Found %s tool.', 'Connected. Found %s tools.', count)}
      </Alert>
      <Flex justify="end">
        <Button variant="primary" onClick={finish}>
          {t('Done')}
        </Button>
      </Flex>
    </Stack>
  );
}

export const customMcpIntegrationPipeline = {
  type: 'integration',
  provider: 'custom-mcp',
  actionTitle: t('Connect a custom MCP server'),
  getCompletionData: pipelineComplete<IntegrationWithConfig>,
  completionView: Connected,
  steps: [
    {
      stepId: 'custom_mcp_credentials',
      shortDescription: t('Streamable HTTP'),
      component: CredentialsStep,
    },
  ],
} as const satisfies PipelineDefinition;
