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

import {renderOptionField} from './optionField';
import type {OptionDefinition, OptionKey, OptionResponse, OptionValue} from './options';
import {
  getOption,
  getOptionInitialValue,
  getOptionSchema,
  isOptionRequired,
  toFieldName,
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

const optionGroups: Array<{keys: OptionKey[]; title: string}> = [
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
  name: OptionKey,
  definition: OptionDefinition,
  option: OptionResponse
) {
  const queryClient = useQueryClient();
  const fieldName = toFieldName(name);
  const {field: meta} = option;

  return {
    fieldName,
    initialValue: getOptionInitialValue(definition, option),
    disabled: meta.disabled
      ? (disabledReasons[meta.disabledReason ?? ''] ?? true)
      : false,
    required: isOptionRequired(definition, meta),
    adminMutationOptions: mutationOptions({
      mutationFn: (data: Record<string, OptionValue | undefined>) =>
        fetchMutation({
          url: getApiUrl('/internal/options/'),
          method: 'PUT',
          data: {[name]: data[fieldName]},
        }),
      onSuccess: (_response, data) => {
        queryClient.setQueryData(optionsQueryOptions.queryKey, previous => {
          const value = data[fieldName];
          const previousOption = previous?.json[name];
          if (!previous || !previousOption || value === undefined) {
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

type AdminOptionFieldProps = {name: OptionKey; option: OptionResponse};

function AdminOptionField({name, option}: AdminOptionFieldProps) {
  const definition = getOption(name);
  const {fieldName, initialValue, disabled, required, adminMutationOptions} =
    useAdminOption(name, definition, option);

  return (
    <AutoSaveForm
      name={fieldName}
      schema={z.object({[fieldName]: getOptionSchema(definition, required)})}
      initialValue={initialValue}
      mutationOptions={adminMutationOptions}
    >
      {renderOptionField({definition, required, disabled})}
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
          {group.keys.map(key => {
            const option = data[key];
            return option ? (
              <AdminOptionField key={key} name={key} option={option} />
            ) : null;
          })}
        </FieldGroup>
      ))}
    </Stack>
  );
}
