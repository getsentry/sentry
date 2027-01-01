import {CalendarDate} from '@internationalized/date';
import {Temporal} from '@js-temporal/polyfill';

/**
 * React Aria has its own date type, which only the inside of the pickers uses.
 */
export function toCalendarDate({year, month, day}: Temporal.PlainDate): CalendarDate {
  return new CalendarDate(year, month, day);
}

export function fromCalendarDate(date: CalendarDate): Temporal.PlainDate {
  return Temporal.PlainDate.from(date.toString());
}

export function clampDate(date: CalendarDate, min?: CalendarDate, max?: CalendarDate) {
  if (min && date.compare(min) < 0) {
    return min;
  }
  return max && date.compare(max) > 0 ? max : date;
}
