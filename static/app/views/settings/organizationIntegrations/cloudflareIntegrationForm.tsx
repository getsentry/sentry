import {useMutation, type UseMutationOptions} from '@tanstack/react-query';
import {z} from 'zod';

import {Alert} from '@sentry/scraps/alert';
import {defaultFormOptions, setFieldErrors, useScrapsForm} from '@sentry/scraps/form';
import {Flex, Stack} from '@sentry/scraps/layout';
import {toast} from '@sentry/scraps/toast';

import {t} from 'sentry/locale';
import {getRequestErrorUserMessage} from 'sentry/utils/requestError/getRequestErrorUserMessage';
import {RequestError} from 'sentry/utils/requestError/requestError';
import {requestErrorToFieldErrors} from 'sentry/utils/requestError/requestErrorToFieldErrors';

type CloudflareConfig = {account_id: string; token: string};

const configSchema = z.object({
  account_id: z.string().trim().min(1, t('Account ID is required')).max(64),
  token: z.string().trim().max(255),
});

export function CloudflareIntegrationForm({
  initialAccountId,
  mutationOptions,
}: {
  initialAccountId: string;
  mutationOptions: UseMutationOptions<unknown, Error, CloudflareConfig>;
}) {
  const mutation = useMutation(mutationOptions);
  const form = useScrapsForm({
    ...defaultFormOptions,
    defaultValues: {account_id: initialAccountId, token: ''},
    validators: {onDynamic: configSchema},
    onSubmit: ({value}) =>
      mutation
        .mutateAsync(configSchema.parse(value))
        .then(() => {
          form.reset();
          toast.success(t('Cloudflare connection saved'));
        })
        .catch(error => {
          if (error instanceof RequestError) {
            setFieldErrors(form, requestErrorToFieldErrors(error, form.state.values));
          }
        }),
  });

  return (
    <form.AppForm form={form}>
      <Stack gap="lg">
        {mutation.error && (
          <Alert variant="danger" role="alert">
            {getRequestErrorUserMessage(mutation.error)}
          </Alert>
        )}
        <form.AppField name="account_id">
          {field => (
            <field.Layout.Row
              label={t('Account ID')}
              hintText={t('The ID of the Cloudflare account Seer can read.')}
              required
            >
              <field.Input
                value={field.state.value}
                onChange={field.handleChange}
                disabled={mutation.isPending}
              />
            </field.Layout.Row>
          )}
        </form.AppField>
        <form.AppField name="token">
          {field => (
            <field.Layout.Row
              label={t('Account API token')}
              hintText={t(
                'Leave blank to keep the current token. When changing accounts, enter a token for the new account. Replacing the token or uninstalling doesn’t revoke the old one: delete it in Cloudflare.'
              )}
            >
              <field.Password
                value={field.state.value}
                onChange={field.handleChange}
                autoComplete="new-password"
                disabled={mutation.isPending}
              />
            </field.Layout.Row>
          )}
        </form.AppField>
        <Flex justify="end">
          <form.SubmitButton>{t('Save and test')}</form.SubmitButton>
        </Flex>
      </Stack>
    </form.AppForm>
  );
}
