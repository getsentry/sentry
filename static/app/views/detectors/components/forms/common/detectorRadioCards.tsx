import type {CSS} from '@sentry/scraps/cssTypes';
import {Grid} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';
import type {ToggleCardProps} from '@sentry/scraps/toggleCard';

interface RadioCardOption<T extends string> {
  label: string;
  value: T;
  description?: string;
}

/**
 * Lays out the cards of a `field.RadioGroup`: side by side on wide screens,
 * stacked on narrow ones.
 */
export function DetectorRadioCards<T extends string>({
  Card,
  options,
  maxWidth = '840px',
}: {
  Card: (props: {
    children: React.ReactNode;
    value: T;
    description?: React.ReactNode;
    padding?: ToggleCardProps['padding'];
  }) => React.JSX.Element;
  options: ReadonlyArray<RadioCardOption<T>>;
  maxWidth?: CSS['maxWidth'];
}) {
  return (
    <Grid
      flow={{zero: 'row', xl: 'column'}}
      autoColumns="minmax(0, 1fr)"
      autoRows="minmax(0, 1fr)"
      gap="md"
      padding="md 0"
      width="100%"
      maxWidth={maxWidth}
    >
      {options.map(option => (
        <Card
          key={option.value}
          value={option.value}
          description={option.description}
          padding="md lg"
        >
          <Text bold>{option.label}</Text>
        </Card>
      ))}
    </Grid>
  );
}
