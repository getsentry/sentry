import {Fragment, useEffect} from 'react';
import {mutationOptions, useQuery, useQueryClient} from '@tanstack/react-query';
import {z} from 'zod';

import {AutoSaveForm, FieldGroup} from '@sentry/scraps/form';
import {Stack} from '@sentry/scraps/layout';

import {LoadingError} from 'sentry/components/loadingError';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {t} from 'sentry/locale';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {fetchMutation} from 'sentry/utils/queryClient';
import {useLocation} from 'sentry/utils/useLocation';
import {BreadcrumbTitle} from 'sentry/views/settings/components/settingsBreadcrumb/breadcrumbTitle';

import type {OptionDefinition, OptionResponse} from './options';
import {getOption, getOptionSchema, isOptionRequired, toFieldName} from './options';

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

const optionGroups = [
  {
    title: t('General'),
    keys: [
      'system.url-prefix',
      'system.admin-email',
      'system.support-email',
      'system.security-email',
    ],
  },
  {
    title: t('Security & Abuse'),
    keys: [
      'auth.allow-registration',
      'auth.ip-rate-limit',
      'auth.user-rate-limit',
      'api.rate-limit.org-create',
    ],
  },
  {title: t('Beacon'), keys: ['beacon.anonymous']},
];

function useAdminOption(
  name: string,
  definition: OptionDefinition,
  option: OptionResponse | undefined
) {
  const queryClient = useQueryClient();
  const fieldName = toFieldName(name);
  const meta = option?.field;
  const initialValue =
    option?.value === undefined ? (definition.defaultValue?.() ?? '') : option.value;
  const disabled = meta?.disabled
    ? (disabledReasons[meta.disabledReason ?? ''] ?? true)
    : false;
  const required = meta
    ? isOptionRequired(definition, meta)
    : Boolean(definition.required);

  return {
    fieldName,
    initialValue,
    disabled,
    required,
    adminMutationOptions: mutationOptions({
      mutationFn: (data: Record<string, boolean | string | undefined>) =>
        fetchMutation({
          url: getApiUrl('/internal/options/'),
          method: 'PUT',
          data: {[name]: data[fieldName]},
        }),
      onSuccess: (_response, data) => {
        queryClient.setQueryData(optionsQueryOptions.queryKey, previous => {
          const value = data[fieldName];
          if (!previous || value === undefined) {
            return previous;
          }
          const previousOption = previous.json[name];
          if (!previousOption) {
            return previous;
          }
          return {
            ...previous,
            json: {...previous.json, [name]: {...previousOption, value}},
          };
        });
      },
    }),
  };
}

type AdminOptionFieldProps = {name: string; option: OptionResponse | undefined};

function AdminOptionField({name, option}: AdminOptionFieldProps) {
  const definition = getOption(name);
  const {fieldName, initialValue, disabled, required, adminMutationOptions} =
    useAdminOption(name, definition, option);

  return (
    <AutoSaveForm
      name={fieldName}
      schema={z.object({[fieldName]: getOptionSchema(definition, required)})}
      initialValue={
        definition.type === 'boolean' ? Boolean(initialValue) : String(initialValue)
      }
      mutationOptions={adminMutationOptions}
    >
      {field => {
        const value = field.state.value;
        let control: React.ReactNode;
        switch (definition.type) {
          case 'boolean':
            control = (
              <field.Switch
                checked={value === true}
                onChange={field.handleChange}
                disabled={disabled}
              />
            );
            break;
          case 'radio':
            control = (
              <field.RadioGroup
                value={typeof value === 'string' ? value : ''}
                onChange={field.handleChange}
                disabled={disabled}
              >
                {({Item}) => (
                  <Stack gap="sm">
                    {definition.choices.map(([choice, label]) => (
                      <Item key={choice} value={choice}>
                        {label}
                      </Item>
                    ))}
                  </Stack>
                )}
              </field.RadioGroup>
            );
            break;
          case 'text':
          case 'email':
          case 'url':
            control = (
              <field.Input
                value={typeof value === 'string' ? value : ''}
                onChange={field.handleChange}
                disabled={disabled}
                placeholder={definition.placeholder}
              />
            );
            break;
        }

        // Radio options have long labels, so they stack below the label
        // instead of sharing a row with it.
        const FieldLayout =
          definition.type === 'radio' ? field.Layout.Stack : field.Layout.Row;
        return (
          <FieldLayout
            label={definition.label}
            hintText={definition.help}
            required={required}
          >
            {control}
          </FieldLayout>
        );
      }}
    </AutoSaveForm>
  );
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

  return (
    <Stack gap="xl">
      {optionGroups.map(group => (
        <FieldGroup key={group.title} title={group.title}>
          {group.keys.map(key => (
            <AdminOptionField key={key} name={key} option={data[key]} />
          ))}
        </FieldGroup>
      ))}
    </Stack>
  );
}
