import {withFieldGroup} from '@sentry/scraps/form';
import {Grid} from '@sentry/scraps/layout';

import {t} from 'sentry/locale';

const defaultValues: {name: string; organizationName: string} = {
  name: '',
  organizationName: '',
};

/**
 * The name and organization name fields, side by side when there is room.
 */
export const SignupProfileFields = withFieldGroup({
  defaultValues,
  render: function SignupProfileFieldsRender({group}) {
    return (
      <Grid columns="repeat(auto-fit, minmax(min(100%, 150px), 1fr))" gap="lg">
        <group.AppField name="name">
          {field => (
            <field.Layout.Stack label={t('Name')} required>
              <field.Input
                value={field.state.value}
                onChange={field.handleChange}
                autoComplete="name"
                placeholder={t('John Doe')}
              />
            </field.Layout.Stack>
          )}
        </group.AppField>
        <group.AppField name="organizationName">
          {field => (
            <field.Layout.Stack label={t('Organization Name')} required>
              <field.Input
                value={field.state.value}
                onChange={field.handleChange}
                autoComplete="organization"
                data-1p-ignore
                placeholder={t('e.g. My Company')}
              />
            </field.Layout.Stack>
          )}
        </group.AppField>
      </Grid>
    );
  },
});
