import {Fragment, useEffect} from 'react';
import {mutationOptions, useQuery, useQueryClient} from '@tanstack/react-query';
import {z} from 'zod';

import {AutoSaveForm, FieldGroup} from '@sentry/scraps/form';
import {Stack} from '@sentry/scraps/layout';
import {ExternalLink} from '@sentry/scraps/link';

import {LoadingError} from 'sentry/components/loadingError';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {t, tct} from 'sentry/locale';
import {ConfigStore} from 'sentry/stores/configStore';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {fetchMutation} from 'sentry/utils/queryClient';
import {useLocation} from 'sentry/utils/useLocation';
import {BreadcrumbTitle} from 'sentry/views/settings/components/settingsBreadcrumb/breadcrumbTitle';

import type {OptionResponse, OptionValue} from './options';
import {
  emailSchema,
  getBooleanValue,
  getStringValue,
  isOptionRequired,
  textSchema,
  toFieldName,
  urlSchema,
} from './options';

const optionsQueryOptions = apiOptions.as<Record<string, OptionResponse>>()(
  '/internal/options/',
  {staleTime: 0}
);

const disabledReasons: Record<string, string> = {
  diskPriority: t(
    'This setting is defined in config.yml and may not be changed via the web UI.'
  ),
  smtpDisabled: t('SMTP mail has been disabled, so this option is unavailable'),
};

function useSaveOption() {
  const queryClient = useQueryClient();

  return (key: string) =>
    mutationOptions({
      mutationFn: (data: Record<string, OptionValue>) =>
        fetchMutation({
          url: getApiUrl('/internal/options/'),
          method: 'PUT',
          data: {[key]: data[toFieldName(key)]},
        }),
      onSuccess: (_response, data) => {
        queryClient.setQueryData(optionsQueryOptions.queryKey, previous => {
          const value = data[toFieldName(key)];
          const previousOption = previous?.json[key];
          if (!previous || !previousOption || value === undefined) {
            return previous;
          }
          return {
            ...previous,
            json: {...previous.json, [key]: {...previousOption, value}},
          };
        });
      },
    });
}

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
  const saveOption = useSaveOption();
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

  const required = (key: string) => isOptionRequired(data[key]);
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
              'system_url-prefix': urlSchema(required('system.url-prefix')),
            })}
            initialValue={getStringValue(
              data['system.url-prefix'],
              `${document.location.protocol}//${document.location.host}`
            )}
            mutationOptions={saveOption('system.url-prefix')}
          >
            {field => (
              <field.Layout.Row
                label={t('Root URL')}
                hintText={t(
                  'The root web address which is used to communicate with the Sentry backend.'
                )}
                required={required('system.url-prefix')}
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
              'system_admin-email': emailSchema(required('system.admin-email')),
            })}
            initialValue={getStringValue(
              data['system.admin-email'],
              ConfigStore.get('user').email
            )}
            mutationOptions={saveOption('system.admin-email')}
          >
            {field => (
              <field.Layout.Row
                label={t('Admin Email')}
                hintText={t('The technical contact for this Sentry installation.')}
                required={required('system.admin-email')}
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
              'system_support-email': emailSchema(required('system.support-email')),
            })}
            initialValue={getStringValue(
              data['system.support-email'],
              ConfigStore.get('user').email
            )}
            mutationOptions={saveOption('system.support-email')}
          >
            {field => (
              <field.Layout.Row
                label={t('Support Email')}
                hintText={t('The support contact for this Sentry installation.')}
                required={required('system.support-email')}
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
              'system_security-email': emailSchema(required('system.security-email')),
            })}
            initialValue={getStringValue(
              data['system.security-email'],
              ConfigStore.get('user').email
            )}
            mutationOptions={saveOption('system.security-email')}
          >
            {field => (
              <field.Layout.Row
                label={t('Security Email')}
                hintText={t('The security contact for this Sentry installation.')}
                required={required('system.security-email')}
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
            initialValue={getBooleanValue(data['auth.allow-registration'])}
            mutationOptions={saveOption('auth.allow-registration')}
          >
            {field => (
              <field.Layout.Row
                label={t('Allow Registration')}
                hintText={t(
                  'Allow anyone to create an account and access this Sentry installation.'
                )}
                required={required('auth.allow-registration')}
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
            schema={z.object({
              'auth_ip-rate-limit': textSchema(required('auth.ip-rate-limit')),
            })}
            initialValue={getStringValue(data['auth.ip-rate-limit'])}
            mutationOptions={saveOption('auth.ip-rate-limit')}
          >
            {field => (
              <field.Layout.Row
                label={t('IP Rate Limit')}
                hintText={t(
                  'The maximum number of times an authentication attempt may be made by a single IP address in a 60 second window.'
                )}
                required={required('auth.ip-rate-limit')}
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
            schema={z.object({
              'auth_user-rate-limit': textSchema(required('auth.user-rate-limit')),
            })}
            initialValue={getStringValue(data['auth.user-rate-limit'])}
            mutationOptions={saveOption('auth.user-rate-limit')}
          >
            {field => (
              <field.Layout.Row
                label={t('User Rate Limit')}
                hintText={t(
                  'The maximum number of times an authentication attempt may be made against a single account in a 60 second window.'
                )}
                required={required('auth.user-rate-limit')}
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
            schema={z.object({
              'api_rate-limit_org-create': textSchema(
                required('api.rate-limit.org-create')
              ),
            })}
            initialValue={getStringValue(data['api.rate-limit.org-create'])}
            mutationOptions={saveOption('api.rate-limit.org-create')}
          >
            {field => (
              <field.Layout.Row
                label={t('Organization Creation Rate Limit')}
                hintText={t(
                  'The maximum number of organizations which may be created by a single account in a one hour window.'
                )}
                required={required('api.rate-limit.org-create')}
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
            initialValue={getStringValue(data['beacon.anonymous'], 'false')}
            mutationOptions={saveOption('beacon.anonymous')}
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
