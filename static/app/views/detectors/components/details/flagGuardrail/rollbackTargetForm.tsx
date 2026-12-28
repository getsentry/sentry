import {useMutation, useQueryClient} from '@tanstack/react-query';
import {z} from 'zod';

import {defaultFormOptions, setFieldErrors, useScrapsForm} from '@sentry/scraps/form';
import {Flex, Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';
import {toast} from '@sentry/scraps/toast';

import {
  flagGuardrailsOptions,
  type GuardrailRollback,
} from 'sentry/components/featureFlags/flagGuardrails';
import {t} from 'sentry/locale';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {fetchMutation} from 'sentry/utils/queryClient';
import {RequestError} from 'sentry/utils/requestError/requestError';
import {requestErrorToFieldErrors} from 'sentry/utils/requestError/requestErrorToFieldErrors';
import {useOrganization} from 'sentry/utils/useOrganization';
import {PROVIDER_LABELS} from 'sentry/views/explore/sessions/flagGuardrails';

const PROVIDERS = ['launchdarkly', 'unleash', 'statsig', 'generic'] as const;
type Provider = (typeof PROVIDERS)[number];

/** The providers called with a token; the others carry their credential in the URL or sign the call. */
const NEEDS_TOKEN: ReadonlySet<string> = new Set<Provider>(['unleash', 'statsig']);

const URL_HINTS: Record<Provider, string> = {
  launchdarkly: t('The flag trigger URL that turns the flag off.'),
  unleash: t('The admin API URL that turns the flag off in its environment.'),
  statsig: t('The console API URL that disables the gate.'),
  generic: t('Your webhook, signed with the organization’s generic flag signing secret.'),
};

const schema = z.object({
  provider: z.enum(PROVIDERS),
  url: z.string().trim(),
  token: z.string(),
  automatic: z.boolean(),
});

interface RollbackTargetPayload {
  automatic: boolean;
  provider: Provider;
  token?: string;
  url?: string;
}

function isProvider(value: string | undefined): value is Provider {
  return PROVIDERS.some(provider => provider === value);
}

/**
 * Where the guardrail tells the flag provider to turn its flag off. The stored URL
 * and token are never sent back: the form says a token is set, and an empty field
 * keeps what is stored.
 */
export function RollbackTargetForm({
  detectorId,
  flag,
  rollback,
}: {
  detectorId: string;
  flag: string;
  rollback: GuardrailRollback | null;
}) {
  const organization = useOrganization();
  const queryClient = useQueryClient();
  const {mutateAsync} = useMutation({
    mutationFn: (data: RollbackTargetPayload) =>
      fetchMutation<GuardrailRollback>({
        method: 'PUT',
        url: getApiUrl(
          '/organizations/$organizationIdOrSlug/sessions-v2/flag-guardrails/$detectorId/rollback/',
          {path: {organizationIdOrSlug: organization.slug, detectorId}}
        ),
        data: {...data},
      }),
    onSuccess: () => {
      toast.success(t('Saved the rollback target.'));
      queryClient.invalidateQueries({
        queryKey: flagGuardrailsOptions(organization.slug, flag).queryKey,
      });
    },
  });

  const form = useScrapsForm({
    ...defaultFormOptions,
    defaultValues: {
      provider: isProvider(rollback?.provider) ? rollback.provider : 'launchdarkly',
      url: '',
      token: '',
      automatic: rollback?.automatic ?? true,
    } as z.input<typeof schema>,
    validators: {onDynamic: schema},
    onSubmit: async ({value, formApi}) => {
      const parsed = schema.parse(value);
      const payload: RollbackTargetPayload = {
        provider: parsed.provider,
        automatic: parsed.automatic,
      };
      if (parsed.url) {
        payload.url = parsed.url;
      }
      if (!NEEDS_TOKEN.has(parsed.provider)) {
        // This provider takes no token: drop one left from another provider.
        if (rollback?.hasToken) {
          payload.token = '';
        }
      } else if (parsed.token) {
        payload.token = parsed.token;
      }
      try {
        await mutateAsync(payload);
        formApi.reset({...parsed, url: '', token: ''});
      } catch (error) {
        const fieldErrors =
          error instanceof RequestError
            ? requestErrorToFieldErrors(error, formApi.state.values)
            : {};
        if (Object.keys(fieldErrors).length > 0) {
          setFieldErrors(formApi, fieldErrors);
        } else {
          toast.error(t('Could not save the rollback target.'));
        }
      }
    },
  });

  return (
    <form.AppForm form={form}>
      <Stack gap="lg">
        <form.AppField name="provider">
          {field => (
            <field.Layout.Stack label={t('Provider')} required>
              <field.Select
                value={field.state.value}
                onChange={field.handleChange}
                options={PROVIDERS.map(provider => ({
                  value: provider,
                  label: PROVIDER_LABELS[provider] ?? provider,
                }))}
              />
            </field.Layout.Stack>
          )}
        </form.AppField>
        <form.Subscribe selector={state => state.values.provider}>
          {provider => (
            <form.AppField
              name="url"
              validators={{
                onDynamic: rollback
                  ? z.union([z.literal(''), z.url(t('Enter an http or https URL.'))])
                  : z.url(t('Enter an http or https URL.')),
              }}
            >
              {field => (
                <field.Layout.Stack
                  label={t('URL')}
                  hintText={
                    rollback
                      ? t('%s Leave empty to keep the stored one.', URL_HINTS[provider])
                      : URL_HINTS[provider]
                  }
                  required={!rollback}
                >
                  <field.Password
                    value={field.state.value}
                    onChange={field.handleChange}
                    placeholder={rollback ? t('Stored, not shown') : 'https://'}
                    autoComplete="off"
                  />
                </field.Layout.Stack>
              )}
            </form.AppField>
          )}
        </form.Subscribe>
        <form.Subscribe selector={state => NEEDS_TOKEN.has(state.values.provider)}>
          {needsToken =>
            needsToken ? (
              <form.AppField name="token">
                {field => (
                  <field.Layout.Stack
                    label={t('Token')}
                    hintText={
                      rollback?.hasToken
                        ? t('A token is set. Enter a new one to replace it.')
                        : t('No token is set.')
                    }
                  >
                    <field.Password
                      value={field.state.value}
                      onChange={field.handleChange}
                      placeholder={rollback?.hasToken ? t('Set, not shown') : undefined}
                      autoComplete="off"
                    />
                  </field.Layout.Stack>
                )}
              </form.AppField>
            ) : null
          }
        </form.Subscribe>
        <form.AppField name="automatic">
          {field => (
            <field.Layout.Row
              label={t('Roll back on its own')}
              hintText={t(
                'Turn the flag off when the guardrail goes to high priority. Otherwise only a person rolls back.'
              )}
            >
              <field.Switch checked={field.state.value} onChange={field.handleChange} />
            </field.Layout.Row>
          )}
        </form.AppField>
        <Flex justify="end" align="center" gap="md">
          {rollback ? null : (
            <Text size="sm" variant="muted">
              {t('No rollback target yet.')}
            </Text>
          )}
          <form.SubmitButton>{t('Save rollback target')}</form.SubmitButton>
        </Flex>
      </Stack>
    </form.AppForm>
  );
}
