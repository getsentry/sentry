import {useEffect} from 'react';
import {z} from 'zod';

import {InlineCode} from '@sentry/scraps/code';
import {defaultFormOptions, setFieldErrors, useScrapsForm} from '@sentry/scraps/form';
import {Flex, Stack} from '@sentry/scraps/layout';
import {ExternalLink} from '@sentry/scraps/link';
import {Text} from '@sentry/scraps/text';

import type {
  PipelineDefinition,
  PipelineStepProps,
} from 'sentry/components/pipeline/types';
import {pipelineComplete} from 'sentry/components/pipeline/types';
import {t, tct} from 'sentry/locale';
import type {IntegrationWithConfig} from 'sentry/types/integrations';
import {requestErrorToFieldErrors} from 'sentry/utils/requestError/requestErrorToFieldErrors';

// Cloudflare replaces `:account` with the account the admin picks. The link can also preselect
// permissions, but only by an ID that Cloudflare doesn't publish for this one.
const CLOUDFLARE_TOKENS_URL = 'https://dash.cloudflare.com/?to=/:account/api-tokens';

const credentialsSchema = z.object({
  accountId: z
    .string()
    .trim()
    .regex(
      /^[0-9a-f]{32}$/i,
      t('Account ID must be 32 characters: digits and the letters a to f')
    ),
  token: z.string().trim().min(1, t('Account API token is required')).max(255),
});

function CloudflareCredentialsStep({
  advance,
  advanceError,
  isAdvancing,
  isInitializing,
}: PipelineStepProps<Record<string, never>, {accountId: string; token: string}>) {
  const form = useScrapsForm({
    ...defaultFormOptions,
    defaultValues: {accountId: '', token: ''},
    validators: {onDynamic: credentialsSchema},
    onSubmit: ({value}) => advance(credentialsSchema.parse(value)),
  });

  useEffect(() => {
    if (advanceError) {
      setFieldErrors(form, requestErrorToFieldErrors(advanceError, form.state.values));
    }
  }, [advanceError, form]);

  return (
    <form.AppForm form={form}>
      <Stack gap="lg">
        <Text>
          {t(
            'Connect your Cloudflare account so Seer can read Workers logs, traces, errors and deployments for everyone in your organization.'
          )}
        </Text>
        <Stack as="ol" gap="sm">
          <li>
            <Text>
              {tct(
                "[link:Create an account API token] in Cloudflare. A user API token won't work.",
                {link: <ExternalLink href={CLOUDFLARE_TOKENS_URL} />}
              )}
            </Text>
          </li>
          <li>
            <Text>
              {tct(
                "Give it only the [permission] permission, for all Workers in the account. It doesn't include source code or secret values.",
                {permission: <InlineCode>Workers Metadata Read-Only</InlineCode>}
              )}
            </Text>
          </li>
          <li>
            <Text>
              {t(
                'Set an expiry, such as 90 days. When the token expires, paste a new one in this integration’s settings.'
              )}
            </Text>
          </li>
        </Stack>
        <form.AppField name="accountId">
          {field => (
            <field.Layout.Stack
              label={t('Account ID')}
              hintText={tct(
                '[link:Find the account ID] in the Cloudflare dashboard. It has 32 characters.',
                {
                  link: (
                    <ExternalLink href="https://developers.cloudflare.com/fundamentals/account/find-account-and-zone-ids/" />
                  ),
                }
              )}
              required
            >
              <field.Input
                value={field.state.value}
                onChange={field.handleChange}
                disabled={isAdvancing}
              />
            </field.Layout.Stack>
          )}
        </form.AppField>
        <form.AppField name="token">
          {field => (
            <field.Layout.Stack
              label={t('Account API token')}
              hintText={t('Sentry checks the token before saving it.')}
              required
            >
              <field.Password
                value={field.state.value}
                onChange={field.handleChange}
                autoComplete="new-password"
                disabled={isAdvancing}
              />
            </field.Layout.Stack>
          )}
        </form.AppField>
        <Text variant="muted" size="sm">
          {t(
            'Seer sees logs, traces and issues only for Workers that have each of them turned on in Cloudflare. Uninstalling this integration doesn’t revoke the token. To revoke it, delete it in Cloudflare.'
          )}
        </Text>
        <Flex>
          <form.SubmitButton busy={isAdvancing} disabled={isInitializing}>
            {t('Continue')}
          </form.SubmitButton>
        </Flex>
      </Stack>
    </form.AppForm>
  );
}

export const cloudflareIntegrationPipeline = {
  type: 'integration',
  provider: 'cloudflare',
  actionTitle: t('Installing Cloudflare'),
  getCompletionData: pipelineComplete<IntegrationWithConfig>,
  completionView: null,
  steps: [
    {
      stepId: 'cloudflare_credentials',
      shortDescription: t('Configuring Cloudflare credentials'),
      component: CloudflareCredentialsStep,
    },
  ],
} as const satisfies PipelineDefinition;
