import {Fragment} from 'react';

import {withFieldGroup} from '@sentry/scraps/form';
import {Grid, Stack} from '@sentry/scraps/layout';

import {t} from 'sentry/locale';

const defaultValues: {name: string; organizationName: string} = {
  name: '',
  organizationName: '',
};

const defaultProps: {stacked?: boolean} = {};

/**
 * The name and organization name fields, side by side when there is room
 * unless `stacked` is set.
 */
export const SignupProfileFields = withFieldGroup({
  defaultValues,
  props: defaultProps,
  render: function SignupProfileFieldsRender({group, stacked}) {
    const fields = (
      <Fragment>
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
      </Fragment>
    );

    return stacked ? (
      <Stack gap="lg">{fields}</Stack>
    ) : (
      <Grid columns="repeat(auto-fit, minmax(min(100%, 150px), 1fr))" gap="lg">
        {fields}
      </Grid>
    );
  },
});
