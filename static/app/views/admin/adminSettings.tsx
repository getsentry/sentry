import {Fragment, useEffect} from 'react';
import {useQuery, useQueryClient} from '@tanstack/react-query';
import {z} from 'zod';

import {AutoSaveForm, FieldGroup} from '@sentry/scraps/form';
import {Stack} from '@sentry/scraps/layout';
import {ExternalLink} from '@sentry/scraps/link';

import {LoadingError} from 'sentry/components/loadingError';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {t, tct} from 'sentry/locale';
import {ConfigStore} from 'sentry/stores/configStore';
import {useLocation} from 'sentry/utils/useLocation';
import {BreadcrumbTitle} from 'sentry/views/settings/components/settingsBreadcrumb/breadcrumbTitle';

import {optionsQueryOptions, toFieldName, updateOptionMutationOptions} from './options';

const disabledReasons: Record<string, string> = {
  diskPriority: t(
    'This setting is defined in config.yml and may not be changed via the web UI.'
  ),
  smtpDisabled: t('SMTP mail has been disabled, so this option is unavailable'),
};

export default function AdminSettings() {
  return (
    <Fragment>
      <BreadcrumbTitle title={t('Settings')} />
      <AdminSettingsContent />
    </Fragment>
  );
}

function AdminSettingsContent() {
  const {data, isPending, isError} = useQuery(optionsQueryOptions);
  const queryClient = useQueryClient();
  const location = useLocation();

  useEffect(() => {
    if (isPending || !location.hash) {
      return;
    }
    let name: string;
    try {
      name = decodeURIComponent(location.hash.slice(1));
    } catch {
      return;
    }
    const row = document.getElementById(toFieldName(name));
    if (!row) {
      return;
    }
    row.scrollIntoView({block: 'center', behavior: 'smooth'});
    row.querySelector('input')?.focus({focusVisible: true});
    row.dataset.highlight = '';
    const clearHighlight = () => delete row.dataset.highlight;
    row.addEventListener('animationend', clearHighlight, {once: true});
    return () => row.removeEventListener('animationend', clearHighlight);
  }, [isPending, location.hash]);

  if (isError) {
    return <LoadingError />;
  }

  if (isPending) {
    return <LoadingIndicator />;
  }

  const disabled = (key: string) => {
    const meta = data[key]?.field;
    return meta?.disabled ? (disabledReasons[meta.disabledReason ?? ''] ?? true) : false;
  };

  return (
    <Stack gap="xl">
      <FieldGroup title={t('General')}>
        {data['system.url-prefix'] && (
          <AutoSaveForm
            name="system_url-prefix"
            schema={z.object({
              'system_url-prefix': z.url({
                protocol: /^https?$/,
                error: t('Enter a valid HTTP or HTTPS URL'),
              }),
            })}
            initialValue={String(
              data['system.url-prefix']?.value ??
                `${document.location.protocol}//${document.location.host}`
            )}
            mutationOptions={updateOptionMutationOptions(
              queryClient,
              'system.url-prefix'
            )}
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
                  disabled={disabled('system.url-prefix')}
                />
              </field.Layout.Row>
            )}
          </AutoSaveForm>
        )}
        {data['system.admin-email'] && (
          <AutoSaveForm
            name="system_admin-email"
            schema={z.object({
              'system_admin-email': z.email({
                pattern: z.regexes.html5Email,
                error: t('Enter a valid email address'),
              }),
            })}
            initialValue={String(
              data['system.admin-email']?.value ?? ConfigStore.get('user').email
            )}
            mutationOptions={updateOptionMutationOptions(
              queryClient,
              'system.admin-email'
            )}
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
                  disabled={disabled('system.admin-email')}
                />
              </field.Layout.Row>
            )}
          </AutoSaveForm>
        )}
        {data['system.support-email'] && (
          <AutoSaveForm
            name="system_support-email"
            schema={z.object({
              'system_support-email': z
                .email({
                  pattern: z.regexes.html5Email,
                  error: t('Enter a valid email address'),
                })
                .or(z.literal('')),
            })}
            initialValue={String(
              data['system.support-email']?.value ?? ConfigStore.get('user').email
            )}
            mutationOptions={updateOptionMutationOptions(
              queryClient,
              'system.support-email'
            )}
          >
            {field => (
              <field.Layout.Row
                label={t('Support Email')}
                hintText={t('The support contact for this Sentry installation.')}
              >
                <field.Input
                  type="email"
                  placeholder="support@example.com"
                  value={field.state.value}
                  onChange={field.handleChange}
                  disabled={disabled('system.support-email')}
                />
              </field.Layout.Row>
            )}
          </AutoSaveForm>
        )}
        {data['system.security-email'] && (
          <AutoSaveForm
            name="system_security-email"
            schema={z.object({
              'system_security-email': z
                .email({
                  pattern: z.regexes.html5Email,
                  error: t('Enter a valid email address'),
                })
                .or(z.literal('')),
            })}
            initialValue={String(
              data['system.security-email']?.value ?? ConfigStore.get('user').email
            )}
            mutationOptions={updateOptionMutationOptions(
              queryClient,
              'system.security-email'
            )}
          >
            {field => (
              <field.Layout.Row
                label={t('Security Email')}
                hintText={t('The security contact for this Sentry installation.')}
              >
                <field.Input
                  type="email"
                  placeholder="security@example.com"
                  value={field.state.value}
                  onChange={field.handleChange}
                  disabled={disabled('system.security-email')}
                />
              </field.Layout.Row>
            )}
          </AutoSaveForm>
        )}
      </FieldGroup>

      <FieldGroup title={t('Security & Abuse')}>
        {data['auth.allow-registration'] && (
          <AutoSaveForm
            name="auth_allow-registration"
            schema={z.object({'auth_allow-registration': z.boolean()})}
            initialValue={Boolean(data['auth.allow-registration']?.value)}
            mutationOptions={updateOptionMutationOptions(
              queryClient,
              'auth.allow-registration'
            )}
          >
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
                  disabled={disabled('auth.allow-registration')}
                />
              </field.Layout.Row>
            )}
          </AutoSaveForm>
        )}
        {data['auth.ip-rate-limit'] && (
          <AutoSaveForm
            name="auth_ip-rate-limit"
            schema={z.object({'auth_ip-rate-limit': z.string()})}
            initialValue={String(data['auth.ip-rate-limit']?.value ?? '')}
            mutationOptions={updateOptionMutationOptions(
              queryClient,
              'auth.ip-rate-limit'
            )}
          >
            {field => (
              <field.Layout.Row
                label={t('IP Rate Limit')}
                hintText={t(
                  'The maximum number of times an authentication attempt may be made by a single IP address in a 60 second window.'
                )}
              >
                <field.Input
                  placeholder="e.g. 10"
                  value={field.state.value}
                  onChange={field.handleChange}
                  disabled={disabled('auth.ip-rate-limit')}
                />
              </field.Layout.Row>
            )}
          </AutoSaveForm>
        )}
        {data['auth.user-rate-limit'] && (
          <AutoSaveForm
            name="auth_user-rate-limit"
            schema={z.object({'auth_user-rate-limit': z.string()})}
            initialValue={String(data['auth.user-rate-limit']?.value ?? '')}
            mutationOptions={updateOptionMutationOptions(
              queryClient,
              'auth.user-rate-limit'
            )}
          >
            {field => (
              <field.Layout.Row
                label={t('User Rate Limit')}
                hintText={t(
                  'The maximum number of times an authentication attempt may be made against a single account in a 60 second window.'
                )}
              >
                <field.Input
                  placeholder="e.g. 10"
                  value={field.state.value}
                  onChange={field.handleChange}
                  disabled={disabled('auth.user-rate-limit')}
                />
              </field.Layout.Row>
            )}
          </AutoSaveForm>
        )}
        {data['api.rate-limit.org-create'] && (
          <AutoSaveForm
            name="api_rate-limit_org-create"
            schema={z.object({'api_rate-limit_org-create': z.string()})}
            initialValue={String(data['api.rate-limit.org-create']?.value ?? '')}
            mutationOptions={updateOptionMutationOptions(
              queryClient,
              'api.rate-limit.org-create'
            )}
          >
            {field => (
              <field.Layout.Row
                label={t('Organization Creation Rate Limit')}
                hintText={t(
                  'The maximum number of organizations which may be created by a single account in a one hour window.'
                )}
              >
                <field.Input
                  placeholder="e.g. 5"
                  value={field.state.value}
                  onChange={field.handleChange}
                  disabled={disabled('api.rate-limit.org-create')}
                />
              </field.Layout.Row>
            )}
          </AutoSaveForm>
        )}
      </FieldGroup>

      <FieldGroup title={t('Beacon')}>
        {data['beacon.anonymous'] && (
          <AutoSaveForm
            name="beacon_anonymous"
            schema={z.object({beacon_anonymous: z.string()})}
            initialValue={String(data['beacon.anonymous']?.value ?? 'false')}
            mutationOptions={updateOptionMutationOptions(queryClient, 'beacon.anonymous')}
          >
            {field => (
              <field.Layout.Stack
                label={t('Usage Statistics')}
                hintText={tct(
                  'If enabled, any stats reported to sentry.io will exclude identifying information (such as your administrative email address). By anonymizing your installation the Sentry team will be unable to contact you about security updates. For more information on what data is sent to Sentry, see the [link:documentation]. Note: This is separate from error-reporting for the self-hosted installer. The data reported to the beacon only includes usage stats from your running self-hosted instance.',
                  {link: <ExternalLink href="https://develop.sentry.dev/self-hosted/" />}
                )}
                required
              >
                <field.RadioGroup
                  value={field.state.value}
                  onChange={field.handleChange}
                  disabled={disabled('beacon.anonymous')}
                >
                  {({Item}) => (
                    // Yes and no are inverted because the option is "anonymous".
                    <Stack gap="sm">
                      <Item value="false">
                        {t('Send my contact information along with usage statistics')}
                      </Item>
                      <Item value="true">
                        {t('Please keep my usage information anonymous')}
                      </Item>
                    </Stack>
                  )}
                </field.RadioGroup>
              </field.Layout.Stack>
            )}
          </AutoSaveForm>
        )}
      </FieldGroup>
    </Stack>
  );
}
