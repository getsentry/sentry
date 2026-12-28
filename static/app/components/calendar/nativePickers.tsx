import {useState} from 'react';
import styled from '@emotion/styled';
import {type CalendarDate, parseDate} from '@internationalized/date';

import {Input, type InputProps} from '@sentry/scraps/input';
import {Grid, Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {t} from 'sentry/locale';

import type {DatePickerProps, DateRangePickerProps, TimeFieldProps} from './types';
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

interface NativeDateInputProps {
  'aria-label': string;
  max: CalendarDate | undefined;
  min: CalendarDate | undefined;
  onChange: (date: CalendarDate) => void;
  value: CalendarDate | undefined;
}

function NativeDateInput({value, min, max, onChange, ...props}: NativeDateInputProps) {
  return (
    <NativeInput
      {...props}
      type="date"
      value={value?.toString() ?? ''}
      min={min?.toString()}
      max={max?.toString()}
      // Not every platform picker enforces min and max
      onChange={date => onChange(clampDate(parseDate(date), min, max))}
    />
  );
}

export function NativeDatePicker({
  date,
  minDate,
  maxDate,
  onChange,
  'aria-label': ariaLabel = t('Date'),
}: DatePickerProps) {
  return (
    <Stack padding="lg">
      <NativeDateInput
        aria-label={ariaLabel}
        value={date && toCalendarDate(date)}
        min={minDate && toCalendarDate(minDate)}
        max={maxDate && toCalendarDate(maxDate)}
        onChange={newDate => onChange(fromCalendarDate(newDate))}
      />
    </Stack>
  );
}

export function NativeDateRangePicker({
  startDate,
  endDate,
  minDate,
  maxDate,
  maxDateRange,
  onChange,
}: DateRangePickerProps) {
  const start = startDate && toCalendarDate(startDate);
  const end = endDate && toCalendarDate(endDate);
  const bounds = {
    min: minDate && toCalendarDate(minDate),
    max: maxDate && toCalendarDate(maxDate),
  };

  const handleChange = (newStart: CalendarDate, newEnd: CalendarDate) =>
    onChange({startDate: fromCalendarDate(newStart), endDate: fromCalendarDate(newEnd)});

  return (
    <Grid columns="repeat(2, minmax(0, 1fr))" gap="md" minWidth="300px" padding="lg">
      <Stack gap="xs">
        <Text size="sm" variant="muted" aria-hidden>
          {t('Start')}
        </Text>
        <NativeDateInput
          {...bounds}
          aria-label={t('Start date')}
          value={start}
          // Move the end along when it would be before the start or too far after it
          onChange={date =>
            handleChange(
              date,
              clampDate(
                end ?? date,
                date,
                maxDateRange ? date.add({days: maxDateRange}) : undefined
              )
            )
          }
        />
      </Stack>
      <Stack gap="xs">
        <Text size="sm" variant="muted" aria-hidden>
          {t('End')}
        </Text>
        <NativeDateInput
          {...bounds}
          aria-label={t('End date')}
          value={end}
          onChange={date =>
            handleChange(
              clampDate(
                start ?? date,
                maxDateRange ? date.subtract({days: maxDateRange}) : undefined,
                date
              ),
              date
            )
          }
        />
      </Stack>
    </Grid>
  );
}

export function NativeTimeField({withSeconds, ...props}: TimeFieldProps) {
  return <NativeInput {...props} type="time" step={withSeconds ? 1 : undefined} />;
}
