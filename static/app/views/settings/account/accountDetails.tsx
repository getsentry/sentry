import {Fragment} from 'react';
import {useQuery, mutationOptions, useQueryClient} from '@tanstack/react-query';
import {z} from 'zod';

import {AutoSaveForm, FieldGroup, FormSearch} from '@sentry/scraps/form';

import {updateUser} from 'sentry/actionCreators/account';
import {AvatarChooser} from 'sentry/components/avatarChooser';
import {LoadingError} from 'sentry/components/loadingError';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {SentryDocumentTitle} from 'sentry/components/sentryDocumentTitle';
import {languages} from 'sentry/data/languages';
import {timezoneOptions} from 'sentry/data/timezones';
import {t} from 'sentry/locale';
import {StacktraceOrder, type User} from 'sentry/types/user';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {fetchMutation} from 'sentry/utils/queryClient';
import {removeBodyTheme} from 'sentry/utils/removeBodyTheme';
import {useOrganization} from 'sentry/utils/useOrganization';
import {SettingsPageHeader} from 'sentry/views/settings/components/settingsPageHeader';
import {getSettingsScopeTitle} from 'sentry/views/settings/settingsScope';

// The avatar endpoint ("/users/me/avatar/") returns a User-like type without `options` and other properties that are present in User
export type ChangeAvatarUser = Omit<
  User,
  'canReset2fa' | 'flags' | 'identities' | 'isAuthenticated' | 'options' | 'permissions'
> &
  Partial<
    Pick<
      User,
      | 'canReset2fa'
      | 'flags'
      | 'identities'
      | 'isAuthenticated'
      | 'options'
      | 'permissions'
    >
  >;

const USER_ENDPOINT = getApiUrl('/users/$userId/', {path: {userId: 'me'}});

const accountDetailsSchema = z.object({
  name: z.string().min(1, 'Name is required'),
  username: z.string().min(1, 'Username is required'),
  id: z.string(),
});

const languageCodes = languages.map(([code]) => code);
type Language = (typeof languageCodes)[number];

const themeSchema = z.enum(['light', 'dark', 'system']);

const preferencesSchema = z.object({
  theme: themeSchema,
  language: z.enum(languageCodes),
  timezone: z.string(),
  stacktraceOrder: z.string(),
  defaultIssueEvent: z.string(),
  clock24Hours: z.boolean(),
});

type Preferences = z.infer<typeof preferencesSchema>;

const experimentalDarkModeSchema = z.object({experimentalDarkMode: z.boolean()});

const THEME_OPTIONS: Array<{label: string; value: User['options']['theme']}> = [
  {value: 'light', label: t('Light')},
  {value: 'dark', label: t('Dark')},
  {value: 'system', label: t('Default to system')},
];

const LANGUAGE_OPTIONS = languages.map(([value, label]) => ({value, label}));

const STACKTRACE_ORDER_OPTIONS = [
  {value: String(StacktraceOrder.DEFAULT), label: t('Default')},
  {value: String(StacktraceOrder.MOST_RECENT_LAST), label: t('Oldest first')},
  {value: String(StacktraceOrder.MOST_RECENT_FIRST), label: t('Newest first')},
];

const DEFAULT_ISSUE_EVENT_OPTIONS = [
  {value: 'recommended', label: t('Recommended')},
  {value: 'latest', label: t('Latest')},
  {value: 'oldest', label: t('Oldest')},
];

const userOptions = apiOptions.as<User>()('/users/$userId/', {
  path: {userId: 'me'},
  staleTime: 0,
});

export default function AccountDetails() {
  const organization = useOrganization({allowNull: true});
  const hasThemeVariants = organization?.features.includes('theme-variants') ?? false;
  const queryClient = useQueryClient();
  const {data: user, isPending, isError, refetch} = useQuery(userOptions);

  if (isPending) {
    return (
      <Fragment>
        <SettingsPageHeader title={t('General')} />
        <LoadingIndicator />
      </Fragment>
    );
  }

  if (isError) {
    return <LoadingError onRetry={refetch} />;
  }

  const handleSubmitSuccess = (userData: User | ChangeAvatarUser) => {
    // the updateUser method updates our Config Store
    // No components listen to the ConfigStore, they just access it directly
    updateUser(userData);
    // We need to update the state, because AvatarChooser is using it,
    // otherwise it will flick.
    // Use an updater function to merge with existing data because the avatar
    // endpoint returns a partial `User` without `options` and other fields.
    queryClient.setQueryData(userOptions.queryKey, response => {
      if (!response) {
        return {json: userData as User, headers: {}};
      }
      return {
        ...response,
        json: {
          ...response.json,
          ...userData,
          options: {...response.json.options, ...userData.options},
        },
      };
    });
  };

  const userMutationOptions = mutationOptions({
    mutationFn: (data: Partial<User>) => {
      return fetchMutation<User>({method: 'PUT', url: USER_ENDPOINT, data});
    },
    onSuccess: data => {
      handleSubmitSuccess(data);
    },
  });

  const userOptionsMutationOptions = mutationOptions({
    mutationFn: (data: Partial<Preferences>) => {
      return fetchMutation<User>({
        method: 'PUT',
        url: USER_ENDPOINT,
        data: {options: data},
      });
    },
    onSuccess: data => {
      handleSubmitSuccess(data);
    },
  });

  const themeMutationOptions = mutationOptions({
    mutationFn: (data: Partial<Preferences>) => {
      return fetchMutation<User>({
        method: 'PUT',
        url: USER_ENDPOINT,
        data: {options: data},
      });
    },
    onSuccess: data => {
      handleSubmitSuccess(data);
      removeBodyTheme();
    },
  });

  const experimentalDarkModeMutationOptions = mutationOptions({
    mutationFn: ({experimentalDarkMode}: {experimentalDarkMode: boolean}) => {
      return fetchMutation<User>({
        method: 'PUT',
        url: USER_ENDPOINT,
        data: {
          options: {themeVariantDark: experimentalDarkMode ? 'midnight' : 'default'},
        },
      });
    },
    onSuccess: data => {
      handleSubmitSuccess(data);
    },
  });

  return (
    <Fragment>
      <SentryDocumentTitle title={getSettingsScopeTitle('account')} />
      <SettingsPageHeader title={t('General')} />
      <FormSearch route="/settings/account/details/">
        <FieldGroup title={t('Account Details')}>
          <AutoSaveForm
            name="name"
            schema={accountDetailsSchema}
            initialValue={user.name}
            mutationOptions={userMutationOptions}
          >
            {field => (
              <field.Layout.Row label={t('Name')} hintText={t('Your full name')} required>
                <field.Input
                  value={field.state.value}
                  onChange={field.handleChange}
                  placeholder="e.g. John Doe"
                />
              </field.Layout.Row>
            )}
          </AutoSaveForm>

          {user.email !== user.username && (
            <AutoSaveForm
              name="username"
              schema={accountDetailsSchema}
              initialValue={user.username}
              mutationOptions={userMutationOptions}
            >
              {field => (
                <field.Layout.Row label={t('Username')} required>
                  <field.Input
                    value={field.state.value}
                    onChange={field.handleChange}
                    placeholder="e.g. name@example.com"
                    disabled={user.isManaged}
                  />
                </field.Layout.Row>
              )}
            </AutoSaveForm>
          )}

          <AutoSaveForm
            name="id"
            schema={accountDetailsSchema}
            initialValue={user.id}
            mutationOptions={userMutationOptions}
          >
            {field => (
              <field.Layout.Row
                label={t('User ID')}
                hintText={t(
                  'The unique identifier for your account. It cannot be modified.'
                )}
              >
                <field.Input
                  value={field.state.value}
                  onChange={field.handleChange}
                  disabled
                />
              </field.Layout.Row>
            )}
          </AutoSaveForm>
        </FieldGroup>

        <FieldGroup title={t('Preferences')}>
          <AutoSaveForm
            name="theme"
            schema={preferencesSchema}
            initialValue={user.options.theme}
            mutationOptions={themeMutationOptions}
          >
            {field => (
              <field.Layout.Row
                label={t('Theme')}
                hintText={t(
                  "Select your theme preference. It can be synced to your system's theme, always light mode, or always dark mode."
                )}
              >
                <field.Select
                  value={field.state.value}
                  onChange={field.handleChange}
                  options={THEME_OPTIONS}
                />
              </field.Layout.Row>
            )}
          </AutoSaveForm>

          {hasThemeVariants && (
            <AutoSaveForm
              name="experimentalDarkMode"
              schema={experimentalDarkModeSchema}
              initialValue={user.options.themeVariantDark === 'midnight'}
              mutationOptions={experimentalDarkModeMutationOptions}
            >
              {field => (
                <field.Layout.Row
                  label={t('Use experimental dark mode')}
                  hintText={t('Switches dark mode to the new Midnight theme.')}
                >
                  <field.Switch
                    checked={field.state.value}
                    onChange={field.handleChange}
                  />
                </field.Layout.Row>
              )}
            </AutoSaveForm>
          )}

          <AutoSaveForm
            name="language"
            schema={preferencesSchema}
            initialValue={user.options.language as Language}
            mutationOptions={userOptionsMutationOptions}
          >
            {field => (
              <field.Layout.Row label={t('Language')}>
                <field.Select
                  value={field.state.value}
                  onChange={field.handleChange}
                  options={LANGUAGE_OPTIONS}
                />
              </field.Layout.Row>
            )}
          </AutoSaveForm>

          <AutoSaveForm
            name="timezone"
            schema={preferencesSchema}
            initialValue={user.options.timezone}
            mutationOptions={userOptionsMutationOptions}
          >
            {field => (
              <field.Layout.Row label={t('Timezone')}>
                <field.Select
                  value={field.state.value}
                  onChange={field.handleChange}
                  options={timezoneOptions}
                />
              </field.Layout.Row>
            )}
          </AutoSaveForm>

          <AutoSaveForm
            name="clock24Hours"
            schema={preferencesSchema}
            initialValue={user.options.clock24Hours}
            mutationOptions={userOptionsMutationOptions}
          >
            {field => (
              <field.Layout.Row label={t('Use a 24-hour clock')}>
                <field.Switch checked={field.state.value} onChange={field.handleChange} />
              </field.Layout.Row>
            )}
          </AutoSaveForm>

          <AutoSaveForm
            name="stacktraceOrder"
            schema={preferencesSchema}
            initialValue={String(user.options.stacktraceOrder)}
            mutationOptions={userOptionsMutationOptions}
          >
            {field => (
              <field.Layout.Row
                label={t('Stack Trace Order')}
                hintText={t('Choose the default ordering of frames in stack traces')}
              >
                <field.Select
                  value={field.state.value}
                  onChange={field.handleChange}
                  options={STACKTRACE_ORDER_OPTIONS}
                />
              </field.Layout.Row>
            )}
          </AutoSaveForm>

          <AutoSaveForm
            name="defaultIssueEvent"
            schema={preferencesSchema}
            initialValue={user.options.defaultIssueEvent}
            mutationOptions={userOptionsMutationOptions}
          >
            {field => (
              <field.Layout.Row
                label={t('Default Issue Event')}
                hintText={t('Choose what event gets displayed by default')}
              >
                <field.Select
                  value={field.state.value}
                  onChange={field.handleChange}
                  options={DEFAULT_ISSUE_EVENT_OPTIONS}
                />
              </field.Layout.Row>
            )}
          </AutoSaveForm>
        </FieldGroup>
      </FormSearch>
      <AvatarChooser
        endpoint="/users/me/avatar/"
        supportedTypes={['letter_avatar', 'gravatar', 'upload']}
        model={user}
        type="user"
        onSave={resp => handleSubmitSuccess(resp as ChangeAvatarUser)}
      />
    </Fragment>
  );
}
