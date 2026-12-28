import {useState} from 'react';
import styled from '@emotion/styled';
import {parseDate} from '@internationalized/date';

import {Input, type InputProps} from '@sentry/scraps/input';
import {Container} from '@sentry/scraps/layout';

import {t} from 'sentry/locale';

import type {DateFieldProps, DatePickerProps, TimeFieldProps} from './types';
import {clampDate, fromCalendarDate, toCalendarDate} from './utils';

interface NativeInputProps extends Omit<InputProps, 'onChange' | 'value'> {
  onChange: (value: string) => void;
  value: string;
}

/**
 * Native inputs report an empty value while they're cleared or incomplete. Keep that
 * state in the input until it loses focus, then show the value that is actually used.
 */
function NativeInput({onChange, onBlur, value, ...props}: NativeInputProps) {
  const [draft, setDraft] = useState<string | null>(null);

  return (
    <PickerInput
      {...props}
      value={draft ?? value}
      onChange={e => {
        setDraft(e.target.value);
        if (e.target.value) {
          onChange(e.target.value);
        }
      }}
      onBlur={e => {
        setDraft(null);
        onBlur?.(e);
      }}
    />
  );
}

/**
 * Chrome opens its picker from an icon at the end of the input. Stretch the icon over
 * the whole input, so that tapping anywhere opens the picker like it does on phones.
 */
const PickerInput = styled(Input)`
  position: relative;
  min-width: 0;

  &::-webkit-calendar-picker-indicator {
    position: absolute;
    inset: 0;
    width: auto;
    height: auto;
    opacity: 0;
  }
`;

export function NativeDateField({
  date,
  minDate,
  maxDate,
  onChange,
  ...props
}: DateFieldProps) {
  const min = minDate && toCalendarDate(minDate);
  const max = maxDate && toCalendarDate(maxDate);

  return (
    <NativeInput
      {...props}
      type="date"
      value={date ? toCalendarDate(date).toString() : ''}
      min={min?.toString()}
      max={max?.toString()}
      // Not every platform picker enforces min and max
      onChange={value =>
        onChange(fromCalendarDate(clampDate(parseDate(value), min, max)))
      }
    />
  );
}

export function NativeDatePicker({
  'aria-label': ariaLabel = t('Date'),
  ...props
}: DatePickerProps) {
  return (
    <Container padding="lg">
      <NativeDateField {...props} aria-label={ariaLabel} />
    </Container>
  );
}

export function NativeTimeField({withSeconds, ...props}: TimeFieldProps) {
  return <NativeInput {...props} type="time" step={withSeconds ? 1 : undefined} />;
}
