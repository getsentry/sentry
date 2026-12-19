import {Fragment} from 'react';

import {withFieldGroup} from '@sentry/scraps/form';
import {ExternalLink} from '@sentry/scraps/link';

import {t, tct} from 'sentry/locale';

const defaultValues: {iAgree: boolean; subscribe: boolean} = {
  iAgree: false,
  subscribe: false,
};

/**
 * The terms agreement and email updates checkboxes that every signup asks for.
 */
export const SignupAgreementFields = withFieldGroup({
  defaultValues,
  render: function SignupAgreementFieldsRender({group}) {
    return (
      <Fragment>
        <group.AppField name="iAgree">
          {field => (
            <field.Checkbox
              checked={field.state.value}
              onChange={field.handleChange}
              required
              label={tct(
                'I agree to the [terms:Terms of Service] and the [privacy:Privacy Policy].',
                {
                  terms: <ExternalLink href="https://sentry.io/terms/" />,
                  privacy: <ExternalLink href="https://sentry.io/privacy/" />,
                }
              )}
            />
          )}
        </group.AppField>
        <group.AppField name="subscribe">
          {field => (
            <field.Checkbox
              checked={field.state.value}
              onChange={field.handleChange}
              label={t('I would like to receive updates via email.')}
            />
          )}
        </group.AppField>
      </Fragment>
    );
  },
});
