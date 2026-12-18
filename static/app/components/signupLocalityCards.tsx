import type * as React from 'react';

import {Container, Flex, Grid} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';
import {ToggleCard} from '@sentry/scraps/toggleCard';

import {t} from 'sentry/locale';
import {getSignupLocalities} from 'sentry/utils/cells';

const shortLocalityLabels: Partial<Record<string, string>> = {
  US: t('United States'),
  DE: t('European Union'),
};

interface SignupLocalityCardsProps {
  /**
   * The `Card` component from the `field.RadioGroup` render callback.
   */
  Card: (props: {
    children: React.ReactNode;
    value: string;
    padding?: 'md';
  }) => React.JSX.Element;
}

/**
 * Shows the signup localities as side-by-side radio cards, so both options are
 * visible without opening a menu. They stack when the container is too narrow
 * for both labels. Render it inside a `field.RadioGroup`.
 */
export function SignupLocalityCards({Card}: SignupLocalityCardsProps) {
  return (
    <Container containerType="inline-size">
      <Grid columns={{zero: 'minmax(0, 1fr)', xs: 'repeat(2, minmax(0, 1fr))'}} gap="md">
        {getSignupLocalities().map(locality => (
          <Card key={locality.value} value={locality.value} padding="md">
            <Flex align="center" gap="sm">
              <ToggleCard.Indicator />
              {typeof locality.leadingItems === 'function' ? null : locality.leadingItems}
              <Text ellipsis>
                {shortLocalityLabels[locality.value.toUpperCase()] ?? locality.label}
              </Text>
            </Flex>
          </Card>
        ))}
      </Grid>
    </Container>
  );
}
