import {Fragment} from 'react';
import {mutationOptions} from '@tanstack/react-query';
import {z} from 'zod';

import {AutoSaveForm, FieldGroup} from '@sentry/scraps/form';

import {updateUser} from 'sentry/actionCreators/account';
import {NotFound} from 'sentry/components/errors/notFound';
import {SentryDocumentTitle} from 'sentry/components/sentryDocumentTitle';
import {t} from 'sentry/locale';
import type {User} from 'sentry/types/user';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {fetchMutation} from 'sentry/utils/queryClient';
import {removeBodyTheme} from 'sentry/utils/removeBodyTheme';
import {useUserOptionsMutationOptions} from 'sentry/utils/useMutateUserOptions';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useUser} from 'sentry/utils/useUser';
import {SettingsPageHeader} from 'sentry/views/settings/components/settingsPageHeader';

import {THEME_OPTIONS, themeSchema} from './accountDetails';

const appearanceSchema = z.object({theme: themeSchema});

// The toggle stands in for the dark theme picker during the internal rollout,
// so it saves Midnight as the dark theme, or goes back to the default one.
const experimentalThemeSchema = z.object({
  themeVariantDark: z
    .boolean()
    .transform(enabled => (enabled ? ('midnight' as const) : ('default' as const))),
});

const themeMutationOptions = mutationOptions({
  mutationFn: (options: Partial<User['options']>) => {
    return fetchMutation<User>({
      method: 'PUT',
      url: getApiUrl('/users/$userId/', {path: {userId: 'me'}}),
      data: {options},
    });
  },
  onSuccess: user => {
    updateUser(user);
    removeBodyTheme();
  },
});

export default function AccountAppearance() {
  const organization = useOrganization({allowNull: true});
  const user = useUser();
  const userOptionsMutationOptions = useUserOptionsMutationOptions();

  if (!organization?.features.includes('theme-variants')) {
    return <NotFound />;
  }

  return (
    <Fragment>
      <SentryDocumentTitle title={t('Appearance')} />
      <SettingsPageHeader title={t('Appearance')} />
      <FieldGroup title={t('Color scheme')}>
        <AutoSaveForm
          name="theme"
          schema={appearanceSchema}
          initialValue={user.options.theme}
          mutationOptions={themeMutationOptions}
        >
          {field => (
            <field.Layout.Row
              label={t('Theme')}
              hintText={t('Use light or dark mode, or match your system setting.')}
            >
              <field.Select
                value={field.state.value}
                onChange={field.handleChange}
                options={THEME_OPTIONS}
              />
            </field.Layout.Row>
          )}
        </AutoSaveForm>
      </FieldGroup>
      <FieldGroup title={t('Themes')}>
        <AutoSaveForm
          name="themeVariantDark"
          schema={experimentalThemeSchema}
          initialValue={user.options.themeVariantDark === 'midnight'}
          mutationOptions={userOptionsMutationOptions}
        >
          {field => (
            <field.Layout.Row
              label={t('Use experimental theme')}
              hintText={t('Try the new Midnight theme in dark mode.')}
            >
              <field.Switch checked={field.state.value} onChange={field.handleChange} />
            </field.Layout.Row>
          )}
        </AutoSaveForm>
      </FieldGroup>
    </Fragment>
  );
}
