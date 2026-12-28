import {CalendarDate} from '@internationalized/date';

/**
 * The pickers exchange plain `Date` objects and only read their system-timezone
 * calendar day, so callers can pass "internal" dates (see `getInternalDate`).
 */
export function toCalendarDate(date: Date): CalendarDate {
  return new CalendarDate(date.getFullYear(), date.getMonth() + 1, date.getDate());
}

/**
 * Returns midnight of the calendar day in the system timezone.
 */
export function fromCalendarDate({year, month, day}: CalendarDate): Date {
  return new Date(year, month - 1, day);
}

export function clampDate(date: CalendarDate, min?: CalendarDate, max?: CalendarDate) {
  if (min && date.compare(min) < 0) {
    return min;
  }
  return max && date.compare(max) > 0 ? max : date;
}
