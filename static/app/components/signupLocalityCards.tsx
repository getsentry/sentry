import {Flex, Grid} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';
import {ToggleCard} from '@sentry/scraps/toggleCard';

import {t} from 'sentry/locale';
import {getSignupLocalities} from 'sentry/utils/cells';

const shortLocalityLabels: Partial<Record<string, string>> = {
  US: t('United States'),
  DE: t('European Union'),
};

interface SignupLocalityCardsProps {
  'aria-label': string;
  invalid: boolean;
  name: string;
  onBlur: () => void;
  onChange: (locality: string) => void;
  value: string | null;
}

/**
 * Shows the signup localities as side-by-side radio cards, so both options are
 * visible without opening a menu.
 */
export function SignupLocalityCards({
  'aria-label': ariaLabel,
  invalid,
  name,
  onBlur,
  onChange,
  value,
}: SignupLocalityCardsProps) {
  return (
    <Grid
      role="radiogroup"
      aria-label={ariaLabel}
      columns="repeat(2, minmax(0, 1fr))"
      gap="md"
    >
      {getSignupLocalities().map(locality => (
        <ToggleCard
          key={locality.value}
          variant="radio"
          padding="md"
          name={name}
          value={locality.value}
          checked={value === locality.value}
          aria-invalid={invalid}
          onChange={() => onChange(locality.value)}
          onBlur={onBlur}
        >
          <Flex align="center" gap="sm">
            <ToggleCard.Indicator />
            {typeof locality.leadingItems === 'function' ? null : locality.leadingItems}
            <Text ellipsis>
              {shortLocalityLabels[locality.value.toUpperCase()] ?? locality.label}
            </Text>
          </Flex>
        </ToggleCard>
      ))}
    </Grid>
  );
}
