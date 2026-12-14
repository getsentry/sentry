import {useId} from 'react';

import type {CSS} from '@sentry/scraps/cssTypes';
import {Grid, Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';
import {ToggleCard} from '@sentry/scraps/toggleCard';

interface RadioCard<T extends string> {
  label: string;
  value: T;
  description?: string;
}

export function DetectorRadioCards<T extends string>({
  name,
  value,
  options,
  onChange,
  disabled,
  maxWidth = '840px',
  ...props
}: Pick<
  React.ComponentProps<'div'>,
  'aria-describedby' | 'aria-invalid' | 'aria-label' | 'id' | 'onBlur' | 'ref'
> & {
  name: string;
  onChange: (value: T) => void;
  options: Array<RadioCard<T>>;
  value: NoInfer<T>;
  disabled?: boolean;
  maxWidth?: CSS['maxWidth'];
}) {
  const groupId = useId();

  return (
    <Grid
      {...props}
      tabIndex={-1}
      flow={{zero: 'row', xl: 'column'}}
      autoColumns="minmax(0, 1fr)"
      autoRows="minmax(0, 1fr)"
      gap="md"
      padding="md 0"
      width="100%"
      maxWidth={maxWidth}
      role="radiogroup"
    >
      {options.map(option => {
        const descriptionId = `${groupId}-${option.value}`;
        return (
          <ToggleCard
            key={option.value}
            variant="radio"
            padding="md lg"
            name={name}
            value={option.value}
            aria-label={option.label}
            aria-describedby={option.description ? descriptionId : undefined}
            disabled={disabled}
            checked={value === option.value}
            onChange={() => onChange(option.value)}
          >
            <Stack gap="2xs">
              <Text bold>{option.label}</Text>
              {option.description && (
                <Text id={descriptionId} variant="secondary" size="sm">
                  {option.description}
                </Text>
              )}
            </Stack>
          </ToggleCard>
        );
      })}
    </Grid>
  );
}
