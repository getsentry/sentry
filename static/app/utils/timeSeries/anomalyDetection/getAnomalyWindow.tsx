import moment from 'moment-timezone';

import {getDiffInMinutes} from 'sentry/components/charts/utils';
import {t} from 'sentry/locale';
import type {PageFilterDatetime} from 'sentry/types/core';
import {getUtcDateString} from 'sentry/utils/dates';
import {intervalToMilliseconds} from 'sentry/utils/duration/intervalToMilliseconds';

const MINUTE_MS = 60_000;
const DAY_MINUTES = 24 * 60;

// Support 24h to 14d time ranges
const MIN_SPAN_MINUTES = DAY_MINUTES;
const MAX_SPAN_MINUTES = 14 * DAY_MINUTES;

// Seer needs at least 7 days of history. Two weeks lets Prophet see each weekday
// twice, and 1 day is added as a buffer for range cuts. Seer trims history past
// its limit for the interval (7 days at 5 minutes, up to 60 days at 6 hours).
const MIN_HISTORY_MINUTES = 15 * DAY_MINUTES;
const SEER_MIN_HISTORY_MINUTES = 7 * DAY_MINUTES;
const SEER_INTERVAL_MINUTES: ReadonlySet<number> = new Set([5, 10, 15, 30, 60, 180, 360]);

interface AnomalyChartState {
  datetime: PageFilterDatetime;
  groupBys: readonly string[];
  interval: string;
  retentionDays: number;
  yAxisCount: number;
}

export interface AnomalyWindow {
  /**
   * The history to fetch as UTC dates, up to where the chart's range starts.
   */
  historyRange: {end: string; start: string};
  intervalMinutes: number;
}

/**
 * Exactly one of the two is set, so callers read each without checking which
 */
export type AnomalyWindowResult =
  | {disabledReason: undefined; window: AnomalyWindow}
  | {disabledReason: string; window: null};

function disabled(disabledReason: string): AnomalyWindowResult {
  return {disabledReason, window: null};
}

/**
 * How much history in minutes to fetch for anomaly detection.
 */
function getHistoryMinutes(spanMinutes: number): number {
  return Math.max(spanMinutes + DAY_MINUTES, MIN_HISTORY_MINUTES);
}

/**
 * When the chart starts, and how many minutes it spans. A relative range ends
 * at now rounded down to the interval, so the history doesn't change between
 * renders within a bucket.
 */
function getChartRange(
  datetime: PageFilterDatetime,
  intervalMs: number,
  now: number
): {spanMinutes: number; start: number} {
  if (datetime.start && datetime.end) {
    const start = moment(datetime.start).valueOf();
    // Rounded so a picked day like 00:00 to 23:59:59 counts as a full day.
    const spanMinutes = Math.round((moment(datetime.end).valueOf() - start) / MINUTE_MS);
    return {start, spanMinutes};
  }
  const spanMinutes = getDiffInMinutes(datetime);
  const end = Math.floor(now / intervalMs) * intervalMs;
  return {start: end - spanMinutes * MINUTE_MS, spanMinutes};
}

/**
 * Given a chart state, return the window of history to fetch, or a reason
 * why anomaly detection is disabled for that chart.
 */
export function getAnomalyWindow({
  datetime,
  groupBys,
  interval,
  retentionDays,
  yAxisCount,
}: AnomalyChartState): AnomalyWindowResult {
  if (groupBys.some(groupBy => groupBy !== '')) {
    return disabled(t('Remove the group by to detect anomalies'));
  }
  if (yAxisCount !== 1) {
    return disabled(t('Plot a single function to detect anomalies'));
  }

  const intervalMinutes = intervalToMilliseconds(interval) / MINUTE_MS;
  if (!SEER_INTERVAL_MINUTES.has(intervalMinutes)) {
    return disabled(t('Select an interval between 5 minutes and 6 hours'));
  }

  const now = Date.now();
  const intervalMs = intervalMinutes * MINUTE_MS;
  const {start: chartStart, spanMinutes} = getChartRange(datetime, intervalMs, now);
  if (spanMinutes < MIN_SPAN_MINUTES || spanMinutes > MAX_SPAN_MINUTES) {
    return disabled(t('Select a time range between 1 and 14 days'));
  }
  if (chartStart >= now) {
    return disabled(t('Select a time range that has already started'));
  }

  // History older than the retention period is gone, so start it at the first
  // whole bucket that's kept
  const retentionStart =
    Math.ceil((now - retentionDays * DAY_MINUTES * MINUTE_MS) / intervalMs) * intervalMs;
  const historyStart = Math.max(
    chartStart - getHistoryMinutes(spanMinutes) * MINUTE_MS,
    retentionStart
  );
  if (chartStart - historyStart < SEER_MIN_HISTORY_MINUTES * MINUTE_MS) {
    return disabled(
      t(
        'Select a more recent time range, required history range falls outside of retention'
      )
    );
  }

  return {
    disabledReason: undefined,
    window: {
      intervalMinutes,
      historyRange: {
        start: getUtcDateString(historyStart),
        end: getUtcDateString(chartStart + intervalMs),
      },
    },
  };
}
