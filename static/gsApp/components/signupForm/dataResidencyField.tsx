import {withForm} from '@sentry/scraps/form';
import {Flex, Grid, Stack} from '@sentry/scraps/layout';
import {ExternalLink} from '@sentry/scraps/link';
import {Text} from '@sentry/scraps/text';
import {ToggleCard} from '@sentry/scraps/toggleCard';

import {t, tct} from 'sentry/locale';
import {getSignupLocalities} from 'sentry/utils/cells';

import {signupFormOptions} from 'getsentry/components/signupForm/signupFormOptions';

const shortLocalityLabels: Partial<Record<string, string>> = {
  US: t('United States'),
  DE: t('European Union'),
};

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
    const localities = getSignupLocalities();

    return (
      <form.AppField name={name}>
        {/* eslint-disable-next-line @sentry/scraps/require-field-component -- field.RadioGroup and field.Base render the error status beside the control, which shrinks the cards. */}
        {field => (
          <Stack gap="md">
            <Flex align="center" justify="between" gap="md">
              <field.Meta.Label required>{t('Data Residency')}</field.Meta.Label>
              <field.Meta.Status />
            </Flex>
            <Grid
              role="radiogroup"
              aria-label={t('Data Residency')}
              columns="repeat(2, minmax(0, 1fr))"
              gap="md"
            >
              {localities.map(locality => (
                <ToggleCard
                  key={locality.value}
                  variant="radio"
                  padding="md"
                  name={field.name}
                  value={locality.value}
                  checked={field.state.value === locality.value}
                  aria-invalid={!field.state.meta.isValid}
                  onChange={() => field.handleChange(locality.value)}
                  onBlur={field.handleBlur}
                >
                  <Flex align="center" gap="sm">
                    <ToggleCard.Indicator />
                    {typeof locality.leadingItems === 'function'
                      ? null
                      : locality.leadingItems}
                    <Text ellipsis>
                      {shortLocalityLabels[locality.value.toUpperCase()] ??
                        locality.label}
                    </Text>
                  </Flex>
                </ToggleCard>
              ))}
            </Grid>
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
