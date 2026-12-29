import {withForm} from '@sentry/scraps/form';
import {ExternalLink} from '@sentry/scraps/link';

import {SignupLocalityCards} from 'sentry/components/signupLocalityCards';
import {t, tct} from 'sentry/locale';

import {signupFormOptions} from 'getsentry/components/signupForm/signupFormOptions';

const defaultProps: {name: 'dataStorageLocation'} = {name: 'dataStorageLocation'};

/**
 * Shows the signup localities as side-by-side cards, so the choice reads as a
 * required field and both options are visible without opening a menu.
 */
export const DataResidencyField = withForm({
  ...signupFormOptions,
  props: defaultProps,
  render: function DataResidencyFieldRender({form, name}) {
    return (
      <form.AppField name={name}>
        {field => (
          <field.RadioGroup value={field.state.value ?? ''} onChange={field.handleChange}>
            {({Card}) => (
              <field.Layout.Stack
                label={t('Data Residency')}
                hintText={tct(
                  'Choose where to store your organization’s data. Your selection is permanent once the organization is created. [learnMore:Learn more]',
                  {
                    learnMore: (
                      <ExternalLink href="https://docs.sentry.io/organization/data-storage-location/" />
                    ),
                  }
                )}
                required
              >
                <SignupLocalityCards Card={Card} />
              </field.Layout.Stack>
            )}
          </field.RadioGroup>
        )}
      </form.AppField>
    );
  },
});
