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

  const start = startDate && toCalendarDate(startDate);
  const end = endDate && toCalendarDate(endDate);

  const props = {
    autoFocus,
    // The dates can be out of order while they're entered in separate fields
    value: start && end && start.compare(end) <= 0 ? {start, end} : null,
    minValue: minDate && toCalendarDate(minDate),
    maxValue: maxDate && toCalendarDate(maxDate),
    // Only limit the range once its first day is selected, so any day can start a range
    isDateUnavailable: maxDateRange
      ? (date: DateValue, anchor: CalendarDate | null) =>
          !!anchor &&
          (date.compare(anchor.subtract({days: maxDateRange})) < 0 ||
            date.compare(anchor.add({days: maxDateRange})) > 0)
      : undefined,
    onChange: (range: {end: CalendarDate; start: CalendarDate}) =>
      onChange({
        startDate: fromCalendarDate(range.start),
        endDate: fromCalendarDate(range.end),
      }),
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

  // Show the month of a date that was changed outside of the calendar
  const startDay = start?.toString();
  const endDay = end?.toString();
  const previousDays = useRef({startDay, endDay});
  const showDay = useEffectEvent((day: string) => {
    const date = parseDate(day);
    const {start: firstVisible, end: lastVisible} = state.visibleRange;
    if (date.compare(firstVisible) < 0 || date.compare(lastVisible) > 0) {
      state.setFocusedDate(date);
    }
  });
  useEffect(() => {
    const previous = previousDays.current;
    previousDays.current = {startDay, endDay};
    if (startDay && startDay !== previous.startDay) {
      showDay(startDay);
    } else if (endDay && endDay !== previous.endDay) {
      showDay(endDay);
    }
  }, [startDay, endDay]);

  return <CalendarGrid {...calendar} state={state} ref={ref} />;
}
