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
 * required field and both options are visible without opening a menu.
 */
export const DataResidencyField = withForm({
  ...signupFormOptions,
  props: defaultProps,
  render: function DataResidencyFieldRender({form, name}) {
    const localities = getSignupLocalities();

    return (
      <form.AppField name={name}>
        {field => (
          <Stack gap="sm">
            <Stack gap="xs">
              <field.Meta.Label required>{t('Data Residency')}</field.Meta.Label>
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
            <field.RadioGroup
              value={field.state.value ?? ''}
              onChange={field.handleChange}
            >
              {({Card}) => (
                <Grid flexGrow={1} columns="repeat(2, minmax(0, 1fr))" gap="md">
                  {localities.map(locality => (
                    <Card key={locality.value} value={locality.value} padding="md">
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
                    </Card>
                  ))}
                </Grid>
              )}
            </field.RadioGroup>
          </Stack>
        )}
      </form.AppField>
    );
  },
});
