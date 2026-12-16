import {withForm} from '@sentry/scraps/form';
import {Flex, Stack} from '@sentry/scraps/layout';
import {ExternalLink} from '@sentry/scraps/link';

import {SignupLocalityCards} from 'sentry/components/signupLocalityCards';
import {t, tct} from 'sentry/locale';

import {signupFormOptions} from 'getsentry/components/signupForm/signupFormOptions';

const defaultProps: {name: 'dataStorageLocation'} = {name: 'dataStorageLocation'};

/**
 * Shows the signup localities as side-by-side cards, so the choice reads as a
 * required field and both options are visible without opening a menu. The
 * cards are composed here instead of with `field.RadioGroup` so the error
 * status sits beside the label rather than shrinking the cards.
 */
export const DataResidencyField = withForm({
  ...signupFormOptions,
  props: defaultProps,
  render: function DataResidencyFieldRender({form, name}) {
    return (
      <form.AppField name={name}>
        {/* eslint-disable-next-line @sentry/scraps/require-field-component -- field.RadioGroup and field.Base render the error status beside the control, which shrinks the cards. */}
        {field => (
          <Stack gap="md">
            <Flex align="center" justify="between" gap="md">
              <field.Meta.Label required>{t('Data Residency')}</field.Meta.Label>
              <field.Meta.Status />
            </Flex>
            <SignupLocalityCards
              aria-label={t('Data Residency')}
              name={field.name}
              value={field.state.value}
              invalid={!field.state.meta.isValid}
              onChange={field.handleChange}
              onBlur={field.handleBlur}
            />
            <field.Meta.HintText>
              {tct(
                'Choose where to store your organization’s data. Your selection is permanent once the organization is created. [learnMore:Learn more]',
                {
                  learnMore: (
                    <ExternalLink href="https://docs.sentry.io/organization/data-storage-location/" />
                  ),
                }
              )}
            </field.Meta.HintText>
          </Stack>
        )}
      </form.AppField>
    );
  },
});
