import {css} from '@emotion/react';
import styled from '@emotion/styled';
import {useMutation, useQuery} from '@tanstack/react-query';
import {z} from 'zod';

import sentryPattern from 'sentry-images/pattern/sentry-pattern.png';

import {Alert} from '@sentry/scraps/alert';
import {defaultFormOptions, useScrapsForm} from '@sentry/scraps/form';
import {Flex, Grid, Stack, Surface} from '@sentry/scraps/layout';
import {ExternalLink} from '@sentry/scraps/link';
import {Heading, Text} from '@sentry/scraps/text';
import {toast} from '@sentry/scraps/toast';

import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {SentryDocumentTitle} from 'sentry/components/sentryDocumentTitle';
import {t, tct} from 'sentry/locale';
import {ConfigStore} from 'sentry/stores/configStore';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {fetchMutation} from 'sentry/utils/queryClient';
import {getRequestErrorUserMessage} from 'sentry/utils/requestError/getRequestErrorUserMessage';
import type {OptionResponse, OptionValue} from 'sentry/views/admin/options';

type InstallWizardProps = {onConfigured: () => void};

export type InstallWizardOptions = Record<string, OptionResponse>;

/**
 * The options registered with `FLAG_REQUIRED` in
 * `src/sentry/options/defaults.py`. The wizard has a field for each one, so a
 * newly required option needs a field here too; until then it is not shown.
 */
const WIZARD_OPTION_KEYS = new Set([
  'system.url-prefix',
  'system.admin-email',
  'mail.from',
  'mail.host',
  'mail.port',
  'mail.username',
  'mail.password',
  'mail.use-tls',
  'mail.use-ssl',
  'auth.allow-registration',
  'beacon.anonymous',
  'beacon.record_cpu_ram_usage',
]);

function getShownKeys(options: InstallWizardOptions) {
  const entries = Object.entries(options).filter(([key]) => WIZARD_OPTION_KEYS.has(key));
  const missing = entries.filter(([, option]) => !option.field.isSet);
  // On a fresh install the backend reports every required option as set, so
  // prompt for all of them to have the admin confirm the values.
  return new Set(
    (missing.length > 0 ? missing : entries)
      .filter(([, option]) => !option.field.disabled)
      .map(([key]) => key)
  );
}

/**
 * The stored value once the admin has set the option. Unset options report
 * the server default, which is empty for options without one (`false` for
 * booleans, `''` for strings), so fall back to the wizard's suggestion then.
 */
function getInitialValue(option: OptionResponse | undefined, fallback: string) {
  const value = option?.field.isSet
    ? (option.value ?? fallback)
    : option?.value || fallback;
  return String(value);
}

function InstallWizardForm({
  options,
  onConfigured,
}: InstallWizardProps & {options: InstallWizardOptions}) {
  const shownKeys = getShownKeys(options);
  const show = (key: string) => shownKeys.has(key);
  const showSection = (section: string) =>
    [...shownKeys].some(key => key.startsWith(`${section}.`));

  const mutation = useMutation({
    mutationFn: (data: Record<string, OptionValue>) =>
      fetchMutation({
        url: getApiUrl('/internal/options/'),
        method: 'PUT',
        data,
        options: {query: {query: 'is:required'}},
      }),
    onSuccess: onConfigured,
    onError: error => {
      toast.error(
        getRequestErrorUserMessage(error, t('Unable to save the configuration.'))
      );
    },
  });

  const form = useScrapsForm({
    ...defaultFormOptions,
    // Nested by the option key's prefix, so `system.url-prefix` is both the
    // option key and the field name.
    defaultValues: {
      system: {
        'url-prefix': getInitialValue(
          options['system.url-prefix'],
          `${document.location.protocol}//${document.location.host}`
        ),
        'admin-email': getInitialValue(
          options['system.admin-email'],
          ConfigStore.get('user').email
        ),
      },
      mail: {
        from: getInitialValue(
          options['mail.from'],
          `sentry@${document.location.hostname}`
        ),
        host: getInitialValue(options['mail.host'], 'localhost'),
        port: getInitialValue(options['mail.port'], '25'),
        username: getInitialValue(options['mail.username'], ''),
        password: getInitialValue(options['mail.password'], ''),
        'use-tls': Boolean(options['mail.use-tls']?.value),
        'use-ssl': Boolean(options['mail.use-ssl']?.value),
      },
      auth: {'allow-registration': Boolean(options['auth.allow-registration']?.value)},
      beacon: {
        anonymous: getInitialValue(options['beacon.anonymous'], 'false'),
        record_cpu_ram_usage: getInitialValue(
          options['beacon.record_cpu_ram_usage'],
          'true'
        ),
      },
    },
    onSubmit: ({value}) => {
      const data: Record<string, OptionValue> = {};
      for (const [section, fields] of Object.entries(value)) {
        for (const [name, fieldValue] of Object.entries(fields)) {
          const key = `${section}.${name}`;
          if (shownKeys.has(key)) {
            data[key] = fieldValue;
          }
        }
      }

      return mutation.mutateAsync(data).catch(() => {});
    },
  });

  return (
    <form.AppForm form={form}>
      <Stack gap="xl">
        <Text as="p">
          {t('Complete setup by filling out the required configuration.')}
        </Text>

        <Stack>
          {showSection('system') && (
            <form.FieldGroup>
              {show('system.url-prefix') && (
                <form.AppField
                  name="system.url-prefix"
                  validators={{
                    onDynamic: z.url({
                      protocol: /^https?$/,
                      error: t('Enter a valid HTTP or HTTPS URL'),
                    }),
                  }}
                >
                  {field => (
                    <field.Layout.Row
                      label={t('Root URL')}
                      hintText={t(
                        'The root web address which is used to communicate with the Sentry backend.'
                      )}
                      required
                    >
                      <field.Input
                        type="url"
                        placeholder="https://sentry.example.com"
                        value={field.state.value}
                        onChange={field.handleChange}
                      />
                    </field.Layout.Row>
                  )}
                </form.AppField>
              )}
              {show('system.admin-email') && (
                <form.AppField
                  name="system.admin-email"
                  validators={{
                    onDynamic: z.email({
                      pattern: z.regexes.html5Email,
                      error: t('Enter a valid email address'),
                    }),
                  }}
                >
                  {field => (
                    <field.Layout.Row
                      label={t('Admin Email')}
                      hintText={t('The technical contact for this Sentry installation.')}
                      required
                    >
                      <field.Input
                        type="email"
                        placeholder="admin@example.com"
                        value={field.state.value}
                        onChange={field.handleChange}
                      />
                    </field.Layout.Row>
                  )}
                </form.AppField>
              )}
            </form.FieldGroup>
          )}

          {showSection('mail') && (
            <form.FieldGroup title={t('Outbound email')}>
              {show('mail.from') && (
                <form.AppField
                  name="mail.from"
                  validators={{
                    onDynamic: z.email({
                      pattern: z.regexes.html5Email,
                      error: t('Enter a valid email address'),
                    }),
                  }}
                >
                  {field => (
                    <field.Layout.Row
                      label={t('Email From')}
                      hintText={t(
                        'Email address to be used in From for all outbound email.'
                      )}
                      required
                    >
                      <field.Input
                        type="email"
                        value={field.state.value}
                        onChange={field.handleChange}
                      />
                    </field.Layout.Row>
                  )}
                </form.AppField>
              )}
              {show('mail.host') && (
                <form.AppField
                  name="mail.host"
                  validators={{onDynamic: z.string().trim().min(1, t('Enter a value'))}}
                >
                  {field => (
                    <field.Layout.Row label={t('SMTP Host')} required>
                      <field.Input
                        placeholder="localhost"
                        value={field.state.value}
                        onChange={field.handleChange}
                      />
                    </field.Layout.Row>
                  )}
                </form.AppField>
              )}
              {show('mail.port') && (
                <form.AppField
                  name="mail.port"
                  validators={{
                    onDynamic: z
                      .string()
                      .trim()
                      .min(1, t('Enter a value'))
                      .regex(/^\d+$/, t('Enter a port number')),
                  }}
                >
                  {field => (
                    <field.Layout.Row label={t('SMTP Port')} required>
                      <field.Input
                        placeholder="25"
                        value={field.state.value}
                        onChange={field.handleChange}
                      />
                    </field.Layout.Row>
                  )}
                </form.AppField>
              )}
              {show('mail.username') && (
                <form.AppField name="mail.username">
                  {field => (
                    <field.Layout.Row label={t('SMTP Username')}>
                      <field.Input
                        value={field.state.value}
                        onChange={field.handleChange}
                      />
                    </field.Layout.Row>
                  )}
                </form.AppField>
              )}
              {show('mail.password') && (
                <form.AppField name="mail.password">
                  {field => (
                    <field.Layout.Row label={t('SMTP Password')}>
                      {/* A real password field would hide the value with no way to
                          reveal it, so the admin couldn't confirm it is right. */}
                      <field.Input
                        value={field.state.value}
                        onChange={field.handleChange}
                      />
                    </field.Layout.Row>
                  )}
                </form.AppField>
              )}
              {show('mail.use-tls') && (
                <form.AppField name="mail.use-tls">
                  {field => (
                    <field.Layout.Row label={t('Use STARTTLS? (exclusive with SSL)')}>
                      <field.Switch
                        checked={field.state.value}
                        onChange={field.handleChange}
                      />
                    </field.Layout.Row>
                  )}
                </form.AppField>
              )}
              {show('mail.use-ssl') && (
                <form.AppField name="mail.use-ssl">
                  {field => (
                    <field.Layout.Row label={t('Use SSL? (exclusive with STARTTLS)')}>
                      <field.Switch
                        checked={field.state.value}
                        onChange={field.handleChange}
                      />
                    </field.Layout.Row>
                  )}
                </form.AppField>
              )}
            </form.FieldGroup>
          )}

          {showSection('auth') && (
            <form.FieldGroup title={t('Authentication')}>
              {show('auth.allow-registration') && (
                <form.AppField name="auth.allow-registration">
                  {field => (
                    <field.Layout.Row
                      label={t('Allow Registration')}
                      hintText={t(
                        'Allow anyone to create an account and access this Sentry installation.'
                      )}
                    >
                      <field.Switch
                        checked={field.state.value}
                        onChange={field.handleChange}
                      />
                    </field.Layout.Row>
                  )}
                </form.AppField>
              )}
            </form.FieldGroup>
          )}

          {showSection('beacon') && (
            <form.FieldGroup title={t('Beacon')}>
              {show('beacon.anonymous') && (
                <form.AppField name="beacon.anonymous">
                  {field => (
                    <field.Layout.Stack
                      label={t('Usage Statistics')}
                      hintText={tct(
                        'If enabled, any stats reported to sentry.io will exclude identifying information (such as your administrative email address). By anonymizing your installation the Sentry team will be unable to contact you about security updates. For more information on what data is sent to Sentry, see the [link:documentation]. Note: This is separate from error-reporting for the self-hosted installer. The data reported to the beacon only includes usage stats from your running self-hosted instance.',
                        {
                          link: (
                            <ExternalLink href="https://develop.sentry.dev/self-hosted/" />
                          ),
                        }
                      )}
                      required
                    >
                      <field.RadioGroup
                        value={field.state.value}
                        onChange={field.handleChange}
                      >
                        {({Item}) => (
                          // Yes and no are inverted because the option is "anonymous".
                          <Stack gap="sm">
                            <Item value="false">
                              {t(
                                'Send my contact information along with usage statistics'
                              )}
                            </Item>
                            <Item value="true">
                              {t('Please keep my usage information anonymous')}
                            </Item>
                          </Stack>
                        )}
                      </field.RadioGroup>
                    </field.Layout.Stack>
                  )}
                </form.AppField>
              )}
              {show('beacon.record_cpu_ram_usage') && (
                <form.AppField name="beacon.record_cpu_ram_usage">
                  {field => (
                    <field.Layout.Stack
                      label={t('RAM/CPU usage')}
                      hintText={t(
                        'Recording CPU/RAM usage will greatly help our development team understand how self-hosted sentry is being typically used, and to keep track of improvements that we hope to bring you in the future.'
                      )}
                      required
                    >
                      <field.RadioGroup
                        value={field.state.value}
                        onChange={field.handleChange}
                      >
                        {({Item}) => (
                          <Stack gap="sm">
                            <Item value="true">
                              {t(
                                'Yes, I would love to help Sentry developers improve the experience of self-hosted by sending CPU/RAM usage'
                              )}
                            </Item>
                            <Item value="false">
                              {t('No, I would prefer to keep CPU/RAM usage private')}
                            </Item>
                          </Stack>
                        )}
                      </field.RadioGroup>
                    </field.Layout.Stack>
                  )}
                </form.AppField>
              )}
            </form.FieldGroup>
          )}

          <Flex justify="end">
            <form.SubmitButton>{t('Continue')}</form.SubmitButton>
          </Flex>
        </Stack>
      </Stack>
    </form.AppForm>
  );
}

// oxlint-disable-next-line @sentry/no-default-exports-outside-routes -- Existing lazy import outside routes.
export default function InstallWizard({onConfigured}: InstallWizardProps) {
  const {
    data: options,
    isPending,
    isError,
  } = useQuery(
    apiOptions.as<InstallWizardOptions>()('/internal/options/', {
      query: {query: 'is:required'},
      staleTime: 0,
    })
  );

  if (isPending) {
    return <LoadingIndicator />;
  }

  if (isError) {
    return (
      <Alert.Container>
        <Alert variant="danger">
          {t(
            'We were unable to load the required configuration from the Sentry server. Please take a look at the service logs.'
          )}
        </Alert>
      </Alert.Container>
    );
  }

  const version = ConfigStore.get('version');
  return (
    <SentryDocumentTitle noSuffix title={t('Setup Sentry')}>
      <Flex justify="center" padding="2xl">
        <Pattern />
        <Surface
          variant="overlay"
          elevation="high"
          width="100%"
          maxWidth="1000px"
          padding="3xl 3xl xl"
          containerType="inline-size"
        >
          <Grid
            flow="column"
            gap="md"
            justify="between"
            align="baseline"
            paddingBottom="xl"
          >
            <Heading as="h1">{t('Welcome to Sentry')}</Heading>
            <Text size="xl" bold>
              {version.current}
            </Text>
          </Grid>
          <InstallWizardForm options={options} onConfigured={onConfigured} />
        </Surface>
      </Flex>
    </SentryDocumentTitle>
  );
}

const fixedStyle = css`
  position: fixed;
  top: 0;
  right: 0;
  bottom: 0;
  left: 0;
`;

const Pattern = styled('div')`
  z-index: -1;

  &::before {
    ${fixedStyle}
    content: '';
    background-image: linear-gradient(
      to right,
      ${p => p.theme.tokens.background.transparent.accent.muted} 0%,
      ${p => p.theme.tokens.background.accent.vibrant} 100%
    );
    background-repeat: repeat-y;
  }

  &::after {
    ${fixedStyle}
    content: '';
    background: url(${sentryPattern});
    background-size: 400px;
    opacity: 0.8;
  }
`;
