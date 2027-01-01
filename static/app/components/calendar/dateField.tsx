import {useRef, useState} from 'react';
import {type CalendarDate, createCalendar} from '@internationalized/date';
import {useDateField} from '@react-aria/datepicker';
import {useLocale} from '@react-aria/i18n';
import {useDateFieldState} from '@react-stately/datepicker';

import {SegmentedField} from './segmentedField';
import type {DateFieldProps} from './types';
import {clampDate, fromCalendarDate, toCalendarDate} from './utils';

// oxlint-disable-next-line @sentry/no-default-exports-outside-routes -- Lazy import outside routes.
export default function DateField({
  date,
  minDate,
  maxDate,
  onChange,
  size = 'md',
  'aria-invalid': isInvalid,
  'aria-label': ariaLabel,
}: DateFieldProps) {
  const ref = useRef<HTMLDivElement>(null);
  const {locale} = useLocale();
  // Typing a year goes through years like 0002, so keep days that can't be selected here
  // until the field loses focus
  const [draft, setDraft] = useState<CalendarDate | null>(null);
  const minValue = minDate && toCalendarDate(minDate);
  const maxValue = maxDate && toCalendarDate(maxDate);

  const props = {
    'aria-label': ariaLabel,
    value: draft ?? (date ? toCalendarDate(date) : null),
    minValue,
    maxValue,
    shouldForceLeadingZeros: true,
    isInvalid,
    onChange: (value: CalendarDate | null) => {
      if (!value) {
        return;
      }
      setDraft(value);
      if (clampDate(value, minValue, maxValue) === value) {
        onChange(fromCalendarDate(value));
      }
    },
    onBlur: () => {
      if (draft) {
        const selectable = clampDate(draft, minValue, maxValue);
        if (selectable !== draft) {
          onChange(fromCalendarDate(selectable));
        }
        setDraft(null);
      }
      // Show the day that is actually used instead of leaving cleared segments empty
      if (state.segments.some(segment => segment.isPlaceholder)) {
        state.setValue(state.value);
      }
    },
  };
  const state = useDateFieldState({...props, locale, createCalendar});
  const {fieldProps} = useDateField(props, state, ref);

  return (
    <SegmentedField
      {...fieldProps}
      ref={ref}
      size={size}
      state={state}
      aria-invalid={state.isInvalid || undefined}
    />
  );
}
