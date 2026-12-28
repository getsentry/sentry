import {useEffect, useEffectEvent, useRef} from 'react';
import {type CalendarDate, createCalendar, parseDate} from '@internationalized/date';
import {useRangeCalendar} from '@react-aria/calendar';
import {useLocale} from '@react-aria/i18n';
import {type DateValue, useRangeCalendarState} from '@react-stately/calendar';

import {CalendarGrid} from './calendarGrid';
import type {DateRangePickerProps} from './types';
import {fromCalendarDate, toCalendarDate} from './utils';

// oxlint-disable-next-line @sentry/no-default-exports-outside-routes -- Existing lazy import outside routes.
export default function DateRangePicker({
  startDate,
  endDate,
  minDate,
  maxDate,
  maxDateRange,
  autoFocus,
  onChange,
}: DateRangePickerProps) {
  const ref = useRef<HTMLDivElement>(null);
  const {locale} = useLocale();

  const props = {
    autoFocus,
    value:
      startDate && endDate
        ? {start: toCalendarDate(startDate), end: toCalendarDate(endDate)}
        : null,
    minValue: minDate && toCalendarDate(minDate),
    maxValue: maxDate && toCalendarDate(maxDate),
    // Only limit the range once its first day is selected, so any day can start a range
    isDateUnavailable: maxDateRange
      ? (date: DateValue, anchor: CalendarDate | null) =>
          !!anchor &&
          (date.compare(anchor.subtract({days: maxDateRange})) < 0 ||
            date.compare(anchor.add({days: maxDateRange})) > 0)
      : undefined,
    onChange: ({start, end}: {end: CalendarDate; start: CalendarDate}) =>
      onChange({startDate: fromCalendarDate(start), endDate: fromCalendarDate(end)}),
  };
  const state = useRangeCalendarState({...props, locale, createCalendar});
  const calendar = useRangeCalendar(props, state, ref);

  // React Aria reports a range only after its last day is selected. Report the first
  // day as well, so that a single day can be applied without selecting it twice.
  const firstDay = state.isDragging ? undefined : state.anchorDate?.toString();
  const onSelectFirstDay = useEffectEvent((day: CalendarDate) =>
    props.onChange({start: day, end: day})
  );
  useEffect(() => {
    if (firstDay) {
      onSelectFirstDay(parseDate(firstDay));
    }
  }, [firstDay]);

  return <CalendarGrid {...calendar} state={state} ref={ref} />;
}
