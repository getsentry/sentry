import {Fragment} from 'react';
import {Temporal} from '@js-temporal/polyfill';

import {DateTime, parseDate, useTimezone} from '@sentry/scraps/dateTime';

import {DEFAULT_RELATIVE_PERIODS} from 'sentry/constants';
import {t, tn} from 'sentry/locale';
import type {DateString} from 'sentry/types/core';
import {
  formatIsoDateTime,
  getDateFromTimestampAssumeUtc,
  getUserTimezone,
} from 'sentry/utils/dates';
import {DAY, SECOND} from 'sentry/utils/formatters';

import {TimeRangeItemLabel} from './timeRangeItemLabel';
import type {TimeRangeItem} from './types';

type PeriodUnit = 's' | 'm' | 'h' | 'd' | 'w';
type RelativePeriodUnit = Exclude<PeriodUnit, 's'>;

type RelativeUnitsMapping = Record<
  string,
  {convertToDaysMultiplier: number; label: (num: number) => string; searchKey: string}
>;

const STATS_PERIOD_REGEX = /^(\d+)([smhdw])$/;
const RELATIVE_PERIOD_REGEX = /^(\d+)([mhdw])$/;

const PERIOD_UNIT_TO_DURATION_UNIT = {
  s: 'seconds',
  m: 'minutes',
  h: 'hours',
  d: 'days',
  w: 'weeks',
} as const satisfies Record<PeriodUnit, keyof Temporal.DurationLike>;

const SUPPORTED_RELATIVE_PERIOD_UNITS: RelativeUnitsMapping = {
  m: {
    label: (num: number) => tn('Last minute', 'Last %s minutes', num),
    searchKey: t('minutes'),
    convertToDaysMultiplier: 1 / (60 * 24),
  },
  h: {
    label: (num: number) => tn('Last hour', 'Last %s hours', num),
    searchKey: t('hours'),
    convertToDaysMultiplier: 1 / 24,
  },
  d: {
    label: (num: number) => tn('Last day', 'Last %s days', num),
    searchKey: t('days'),
    convertToDaysMultiplier: 1,
  },
  w: {
    label: (num: number) => tn('Last week', 'Last %s weeks', num),
    searchKey: t('weeks'),
    convertToDaysMultiplier: 7,
  },
};

const SUPPORTED_RELATIVE_UNITS_LIST = Object.keys(
  SUPPORTED_RELATIVE_PERIOD_UNITS
) as RelativePeriodUnit[];

const parseStatsPeriodString = (statsPeriodString: string) => {
  const result = STATS_PERIOD_REGEX.exec(statsPeriodString);

  if (result === null) {
    throw new Error('Invalid stats period');
  }

  const value = parseInt(result[1]!, 10);
  const unit = result[2] as PeriodUnit;

  return {unit, value};
};

const parseRelativePeriodString = (relativePeriodString: string) => {
  const result = RELATIVE_PERIOD_REGEX.exec(relativePeriodString);

  if (result === null) {
    throw new Error('Invalid relative period');
  }

  const value = parseInt(result[1]!, 10);
  const unit = result[2] as RelativePeriodUnit;

  return {value, unit};
};

/**
 * Converts a relative stats period, e.g. `1h` to an object containing a start
 * and end date, with the end date as the current time and the start date as the
 * time that is the current time less the statsPeriod.
 *
 * @param statsPeriod Relative stats period
 * @param options.utc Return dates in UTC instead of the user's timezone
 * @param options.withOffset Include the UTC offset in the dates
 * @return Object containing start and end date as YYYY-MM-DDTHH:mm:ss
 *
 */
export function parseStatsPeriod(
  statsPeriod: string,
  {utc, withOffset}: {utc?: boolean; withOffset?: boolean} = {}
): {end: string; start: string} {
  const {value, unit} = parseStatsPeriodString(statsPeriod);

  const timezone = utc ? 'UTC' : (getUserTimezone() ?? Temporal.Now.timeZoneId());
  const end = Temporal.Instant.fromEpochMilliseconds(Date.now()).toZonedDateTimeISO(
    timezone
  );
  const start = end.subtract({[PERIOD_UNIT_TO_DURATION_UNIT[unit]]: value});

  const format = (date: Temporal.ZonedDateTime) =>
    withOffset
      ? formatIsoDateTime(date)
      : date.toPlainDateTime().toString({smallestUnit: 'second'});

  return {start: format(start), end: format(end)};
}

export function getDefaultRelativePeriodLabel(period: string): string | undefined {
  return Object.hasOwn(DEFAULT_RELATIVE_PERIODS, period)
    ? DEFAULT_RELATIVE_PERIODS[period as keyof typeof DEFAULT_RELATIVE_PERIODS]
    : undefined;
}

/**
 * Given a relative stats period, e.g. `1h`, return a pretty string if it
 * is a default stats period. Otherwise if it's a valid period (can be any number
 * followed by a single character s|m|h|d) display "Other" or "Invalid period" if invalid
 *
 * @param relative Relative stats period
 * @return either one of the default "Last x days" string, "Other" if period is valid on the backend, or "Invalid period" otherwise
 */
export function getRelativeSummary(relative: string): string {
  try {
    const defaultRelativePeriodString = getDefaultRelativePeriodLabel(relative);

    if (defaultRelativePeriodString) {
      return defaultRelativePeriodString;
    }

    const {value, unit} = parseRelativePeriodString(relative);

    return SUPPORTED_RELATIVE_PERIOD_UNITS[unit]!.label(value);
  } catch {
    return 'Invalid period';
  }
}

/**
 * Returns an absolute time range summary given the start and end timestamps. If the
 * start/end time coincides with the default day start/end time, then the returned
 * summary will include the date only (e.g. "Jan 1–Jan 2"). Otherwise, both the date and
 * time will be shown (e.g. "Jan 1, 1:00 AM–Jan 2, 11:00PM").
 */
export function getAbsoluteSummary(
  start: DateString,
  end: DateString,
  utc?: boolean | null
) {
  if (!start || !end) {
    return null;
  }
  return <AbsoluteRangeSummary start={start} end={end} utc={Boolean(utc)} />;
}

/**
 * Page filters serialize UTC without an offset.
 */
export function parsePageFilterDate(date: Date | string, timezone: string) {
  const instant = date instanceof Date ? date : getDateFromTimestampAssumeUtc(date);
  return instant && parseDate(instant, timezone);
}

function AbsoluteRangeSummary({
  start,
  end,
  utc,
}: {
  end: Date | string;
  start: Date | string;
  utc: boolean;
}) {
  // Use the timezone that renders the labels, so a DateTimeProvider timezone
  // override also decides whether the range covers full days.
  const viewerTimezone = useTimezone();
  const timezone = utc ? 'UTC' : viewerTimezone;
  const startDate = parsePageFilterDate(start, timezone);
  const endDate = parsePageFilterDate(end, timezone);
  if (!startDate || !endDate) {
    return t('Invalid period');
  }

  // Whole days start in the first second of a day and end in the last one
  const showDateOnly =
    startDate.epochMilliseconds - startDate.startOfDay().epochMilliseconds < SECOND &&
    endDate.startOfDay().add({days: 1}).epochMilliseconds - endDate.epochMilliseconds <=
      SECOND;

  return (
    <Fragment>
      <DateTime
        date={startDate.epochMilliseconds}
        mode={showDateOnly ? 'date' : 'dateTime'}
        timezone={timezone}
        showTimezone={!showDateOnly && utc}
      />
      {'–'}
      <DateTime
        date={endDate.epochMilliseconds}
        mode={showDateOnly ? 'date' : 'dateTime'}
        timezone={timezone}
        showTimezone={!showDateOnly && utc}
      />
    </Fragment>
  );
}

/**
 * Returns which part of a range has to change before it can be applied, if any.
 */
export function getDateRangeError(
  start: Temporal.PlainDateTime | undefined,
  end: Temporal.PlainDateTime | undefined,
  {maxDateRange, timezone}: {timezone: string; maxDateRange?: number}
): 'dates' | 'times' | null {
  if (!start || !end) {
    return null;
  }
  // Page filters reset ranges that are any longer than this, so measure the exact time.
  // Not every day in a timezone has 24 hours.
  const duration =
    end.toZonedDateTime(timezone).epochMilliseconds -
    start.toZonedDateTime(timezone).epochMilliseconds;
  const isTooLong = !!maxDateRange && duration > maxDateRange * DAY;
  if (isTooLong) {
    return 'dates';
  }
  if (Temporal.PlainDateTime.compare(start, end) > 0) {
    return start.toPlainDate().equals(end.toPlainDate()) ? 'times' : 'dates';
  }
  return null;
}

export function makeItem(
  amount: number,
  unit: string,
  label: (num: number) => string
): TimeRangeItem {
  return {
    value: `${amount}${unit}`,
    label: <TimeRangeItemLabel>{label(amount)}</TimeRangeItemLabel>,
    textValue: `${amount}${unit}`,
  };
}

function timePeriodIsWithinLimit<T extends RelativeUnitsMapping>({
  amount,
  unit,
  maxDays,
  supportedPeriods,
}: {
  amount: number;
  supportedPeriods: T;
  unit: keyof T & string;
  maxDays?: number;
}) {
  if (!maxDays) {
    return true;
  }

  const daysMultiplier = supportedPeriods[unit]!.convertToDaysMultiplier;
  const numberOfDays = amount * daysMultiplier;

  return numberOfDays <= maxDays;
}

function filterItems(items: TimeRangeItem[], inputValue: string): TimeRangeItem[] {
  return items.filter(item =>
    (typeof item.textValue === 'string' && item.textValue.length > 0
      ? item.textValue
      : item.value
    )
      .toLowerCase()
      .includes(inputValue.toLowerCase())
  );
}

/**
 * A custom autocomplete implementation for <TimeRangeSelector />
 * This function generates relative time ranges based on the user's input (not limited to those present in the initial set).
 *
 * When the user begins their input with a number, we provide all unit options for them to choose from:
 * "5" => ["Last 5 seconds", "Last 5 minutes", "Last 5 hours", "Last 5 days", "Last 5 weeks"]
 *
 * When the user adds text after the number, we filter those options to the matching unit:
 * "5d" => ["Last 5 days"]
 * "5 days" => ["Last 5 days"]
 *
 * If the input does not begin with a number, we do a simple filter of the preset options.
 */
export const _timeRangeAutoCompleteFilter = function <T extends RelativeUnitsMapping>(
  items: TimeRangeItem[] | null,
  filterValue: string,
  {
    supportedPeriods,
    supportedUnits,
    maxDays,
    maxDateRange,
  }: {
    supportedPeriods: T;
    supportedUnits: Array<keyof T & string>;
    maxDateRange?: number;
    maxDays?: number;
  }
): TimeRangeItem[] {
  if (!items) {
    return [];
  }

  const match = filterValue.match(/(?<digits>\d+)\s*(?<string>\w*)/);

  const userSuppliedAmount = Number(match?.groups?.digits);
  const userSuppliedUnits = (match?.groups?.string ?? '').trim().toLowerCase();

  const userSuppliedAmountIsValid = !isNaN(userSuppliedAmount) && userSuppliedAmount > 0;

  // If there is a number w/o units, show all unit options within limit
  if (userSuppliedAmountIsValid && !userSuppliedUnits) {
    return supportedUnits
      .filter(unit =>
        timePeriodIsWithinLimit({
          amount: userSuppliedAmount,
          unit,
          maxDays: maxDateRange ?? maxDays,
          supportedPeriods,
        })
      )
      .map(unit => makeItem(userSuppliedAmount, unit, supportedPeriods[unit]!.label));
  }

  // If there is a number followed by units, show the matching number/unit option
  if (userSuppliedAmountIsValid && userSuppliedUnits) {
    const matchingUnit = supportedUnits.find(unit => {
      if (userSuppliedUnits.length === 1) {
        return unit === userSuppliedUnits;
      }

      return supportedPeriods[unit]!.searchKey.startsWith(userSuppliedUnits);
    });

    if (
      matchingUnit &&
      timePeriodIsWithinLimit({
        amount: userSuppliedAmount,
        unit: matchingUnit,
        maxDays: maxDateRange ?? maxDays,
        supportedPeriods,
      })
    ) {
      return [
        makeItem(userSuppliedAmount, matchingUnit, supportedPeriods[matchingUnit]!.label),
      ];
    }
  }

  // Otherwise, do a normal filter search
  return filterItems(items, filterValue);
};

export const timeRangeAutoCompleteFilter = function (
  items: TimeRangeItem[] | null,
  filterValue: string,
  options: {maxDateRange?: number; maxDays?: number}
): TimeRangeItem[] {
  return _timeRangeAutoCompleteFilter(items, filterValue, {
    supportedPeriods: SUPPORTED_RELATIVE_PERIOD_UNITS,
    supportedUnits: SUPPORTED_RELATIVE_UNITS_LIST,
    ...options,
  });
};

/**
 * Returns an object whose key is the arbitrary period string and whose value is a
 * human-readable label for that period. E.g. '2h' returns {'2h': 'Last 2 hours'}.
 */
export function getArbitraryRelativePeriod(arbitraryPeriod?: string | null) {
  // If arbitraryPeriod is invalid
  if (!arbitraryPeriod || !RELATIVE_PERIOD_REGEX.exec(arbitraryPeriod)) {
    return {};
  }

  // Get the custom period label ("8D" --> "8 Days")
  const {value, unit} = parseRelativePeriodString(arbitraryPeriod);
  return {[arbitraryPeriod]: SUPPORTED_RELATIVE_PERIOD_UNITS[unit]!.label(value)};
}

function getPeriodDays(period: string) {
  const {value, unit} = parseRelativePeriodString(period);
  return value * SUPPORTED_RELATIVE_PERIOD_UNITS[unit]!.convertToDaysMultiplier;
}

/**
 * Returns an object with sorted relative time periods, where the period with the most
 * recent start time comes first (e.g. 1H — 2H - 1D — 7D…)
 */
export function getSortedRelativePeriods(
  relativePeriods: Record<string, React.ReactNode>
) {
  const entries = Object.entries(relativePeriods);

  const validPeriods = entries.filter(([period]) => !!RELATIVE_PERIOD_REGEX.exec(period));
  const invalidPeriods = entries.filter(
    ([period]) => !RELATIVE_PERIOD_REGEX.exec(period)
  );

  const sortedValidPeriods = validPeriods.sort((a, b) => {
    const [periodA] = a;
    const [periodB] = b;

    return getPeriodDays(periodA) - getPeriodDays(periodB);
  });
  return Object.fromEntries(invalidPeriods.concat(sortedValidPeriods));
}
