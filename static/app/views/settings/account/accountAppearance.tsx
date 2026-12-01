import {Fragment} from 'react';
import {z} from 'zod';

import {AutoSaveForm, FieldGroup} from '@sentry/scraps/form';

import {NotFound} from 'sentry/components/errors/notFound';
import {SentryDocumentTitle} from 'sentry/components/sentryDocumentTitle';
import {t} from 'sentry/locale';
import {useUserOptionsMutationOptions} from 'sentry/utils/useMutateUserOptions';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useUser} from 'sentry/utils/useUser';
import {SettingsPageHeader} from 'sentry/views/settings/components/settingsPageHeader';

import {themeSchema} from './accountDetails';
import {THEME_OPTIONS} from './themeOptions';
import {ThemeVariantPicker} from './themeVariantPicker';

const appearanceSchema = z.object({theme: themeSchema});

function AccountAppearance() {
  const organization = useOrganization({allowNull: true});
  const user = useUser();
  const mutationOptions = useUserOptionsMutationOptions();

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
          mutationOptions={mutationOptions}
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
        <ThemeVariantPicker />
      </FieldGroup>
    </Fragment>
  );
}

export default AccountAppearance;
