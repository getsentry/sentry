import moment from 'moment-timezone';

import {parseStatsPeriod} from 'sentry/components/pageFilters/parse';
import type {DataCategory, IntervalPeriod} from 'sentry/types/core';
import {getUserTimezone, getUtcDateString, shouldUse24Hours} from 'sentry/utils/dates';
import {parsePeriodToHours} from 'sentry/utils/duration/parsePeriodToHours';
import {formatUsageWithUnits} from 'sentry/views/organizationStats/utils';

/**
 * Avoid changing "MMM D" format as X-axis labels on UsageChart are naively
 * truncated by date.slice(0, 6). This avoids "..." when truncating by ECharts.
 */
export const FORMAT_DATETIME_DAILY = 'MMM D';
export const FORMAT_DATETIME_HOURLY = 'MMM D LT';
export const FORMAT_DATETIME_HOURLY_24H = 'MMM D HH:mm';

/**
 * Used to generate X-axis data points and labels for UsageChart
 * Ensure that this method is idempotent and doesn't change the moment object
 * that is passed in
 *
 * Use the `useUtc` parameter to get the UTC date for the provided
 * moment instance.
 */
export function getDateFromMoment(
  m: moment.Moment,
  interval: IntervalPeriod = '1d',
  useUtc = false
) {
  // Convert interval to days
  const days = parsePeriodToHours(interval) / 24;

  // For intervals >= 1 day, use daily format
  if (days >= 1) {
    const format = FORMAT_DATETIME_DAILY;
    return useUtc ? moment.utc(m).format(format) : m.format(format);
  }

  // For sub-daily intervals, use hourly format
  const parsedInterval = parseStatsPeriod(interval);
  const datetime = useUtc
    ? moment(m).utc()
    : moment(m).tz(getUserTimezone() ?? moment.tz.guess());

  const use24Hours = shouldUse24Hours();
  const intervalFormat = use24Hours ? FORMAT_DATETIME_HOURLY_24H : FORMAT_DATETIME_HOURLY;

  return parsedInterval
    ? `${datetime.format(intervalFormat)} - ${datetime
        .add(parsedInterval.period, parsedInterval.periodLength)
        .format(use24Hours ? 'HH:mm (Z)' : 'LT (Z)')}`
    : datetime.format(intervalFormat);
}

export function getXAxisDates(
  dateStart: moment.MomentInput,
  dateEnd: moment.MomentInput,
  dateUtc = false,
  interval: IntervalPeriod = '1d'
): string[] {
  const range: string[] = [];
  let startOfUnit: moment.unitOfTime.StartOf = 'h';
  if (interval <= '6h') {
    startOfUnit = 'm';
  }
  const start = moment(dateStart).startOf(startOfUnit);
  const end = moment(dateEnd).startOf(startOfUnit);

  if (!start.isValid() || !end.isValid()) {
    return range;
  }

  const {period, periodLength} = parseStatsPeriod(interval) ?? {
    period: 1,
    periodLength: 'd',
  };

  while (!start.isAfter(end)) {
    range.push(getDateFromMoment(start, interval, dateUtc));
    start.add(period, periodLength);
  }

  return range;
}

/**
 * Converts a range of selected x-axis indices into the dates that the
 * selected bars cover. The end date includes the whole last bar.
 */
export function getZoomDateRange({
  startIndex,
  endIndex,
  dateStart,
  interval,
}: {
  dateStart: moment.MomentInput;
  endIndex: number;
  interval: IntervalPeriod;
  startIndex: number;
}): {end: string; start: string} | null {
  const parsedInterval = parseStatsPeriod(interval);
  const base = moment.utc(dateStart);
  if (!parsedInterval || !base.isValid()) {
    return null;
  }

  const period = Number(parsedInterval.period);
  const firstBar = Math.max(0, Math.round(startIndex));
  const lastBar = Math.max(firstBar, Math.round(endIndex));

  return {
    start: getUtcDateString(
      moment(base).add(firstBar * period, parsedInterval.periodLength)
    ),
    end: getUtcDateString(
      moment(base).add((lastBar + 1) * period, parsedInterval.periodLength)
    ),
  };
}

export function getTooltipFormatter(dataCategory: DataCategory) {
  return (val = 0) => formatUsageWithUnits(val, dataCategory, {useUnitScaling: true});
}

const MAX_NUMBER_OF_LABELS = 10;

/**
 * Determines which X-axis labels should be visible based on data period and intervals.
 *
 * @param dataPeriod - Quantity of hours covered by the data
 * @param intervals - Intervals to be displayed on the X-axis
 * @returns An object containing an array indicating visibility of each X-axis label
 */
export function getXAxisLabelVisibility(dataPeriod: number, intervals: string[]) {
  if (dataPeriod <= 24) {
    return {
      xAxisLabelVisibility: Array.from<boolean>({length: intervals.length}).fill(false),
    };
  }

  const uniqueLabels = new Set<string>();
  const labelToPositionMap = new Map<string, number>();
  const labelVisibility = Array.from<boolean>({length: intervals.length}).fill(false);

  // Collect unique labels and their positions
  intervals.forEach((label, index) => {
    if (index === 0 || label.slice(0, 6) !== intervals[index - 1]!.slice(0, 6)) {
      uniqueLabels.add(label);
      labelToPositionMap.set(label, index);
    }
  });

  const totalUniqueLabels = uniqueLabels.size;

  // Determine which labels should be visible
  if (totalUniqueLabels <= MAX_NUMBER_OF_LABELS) {
    uniqueLabels.forEach(label => {
      const position = labelToPositionMap.get(label);
      if (position !== undefined) {
        labelVisibility[position] = true;
      }
    });
    return {xAxisLabelVisibility: labelVisibility};
  }

  const interval = Math.floor(totalUniqueLabels / MAX_NUMBER_OF_LABELS);

  let i = 0;
  uniqueLabels.forEach(label => {
    if (i % interval === 0) {
      const position = labelToPositionMap.get(label);
      if (position !== undefined) {
        labelVisibility[position] = true;
      }
    }
    i++;
  });

  return {xAxisLabelVisibility: labelVisibility};
}
