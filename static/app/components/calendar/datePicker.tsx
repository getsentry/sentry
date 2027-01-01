import {useState} from 'react';
import {createCalendar, getLocalTimeZone, today} from '@internationalized/date';
import {useCalendar} from '@react-aria/calendar';
import {useLocale} from '@react-aria/i18n';
import {useCalendarState} from '@react-stately/calendar';

import {CalendarGrid} from './calendarGrid';
import type {DatePickerProps} from './types';
import {fromCalendarDate, toCalendarDate} from './utils';

// oxlint-disable-next-line @sentry/no-default-exports-outside-routes -- Existing lazy import outside routes.
export default function DatePicker({
  date,
  minDate,
  maxDate,
  onChange,
  'aria-label': ariaLabel,
}: DatePickerProps) {
  const {locale} = useLocale();
  const value = date ? toCalendarDate(date) : null;

  // Show the month of the new value when it changes, e.g. while typing a date in search
  const [focusedDate, setFocusedDate] = useState(value ?? today(getLocalTimeZone()));
  const [previousValue, setPreviousValue] = useState(value);
  if (value?.toString() !== previousValue?.toString()) {
    setPreviousValue(value);
    setFocusedDate(value ?? focusedDate);
  }

  const props = {
    'aria-label': ariaLabel,
    value,
    minValue: minDate && toCalendarDate(minDate),
    maxValue: maxDate && toCalendarDate(maxDate),
    focusedValue: focusedDate,
    onFocusChange: setFocusedDate,
    onChange: (newValue: ReturnType<typeof toCalendarDate>) =>
      onChange(fromCalendarDate(newValue)),
  };
  const state = useCalendarState({...props, locale, createCalendar});
  const calendar = useCalendar(props, state);

  return <CalendarGrid {...calendar} state={state} />;
}
