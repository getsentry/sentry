import type {PageFilterDatetime} from 'sentry/types/core';

import {getAnomalyWindow} from './getAnomalyWindow';

const NOW = new Date('2026-11-23T12:00:00Z').getTime();
const HOUR_MS = 60 * 60_000;
const DAY_MS = 24 * HOUR_MS;

function relative(period: string): PageFilterDatetime {
  return {period, start: null, end: null, utc: true};
}

function absolute(startMs: number, endMs: number): PageFilterDatetime {
  return {
    period: null,
    start: new Date(startMs).toISOString(),
    end: new Date(endMs).toISOString(),
    utc: true,
  };
}

function getWindow(
  datetime: PageFilterDatetime,
  interval: string,
  overrides: Partial<Parameters<typeof getAnomalyWindow>[0]> = {}
) {
  return getAnomalyWindow({
    datetime,
    interval,
    groupBys: [''],
    retentionDays: 90,
    yAxisCount: 1,
    ...overrides,
  });
}

describe('getAnomalyWindow', () => {
  beforeEach(() => {
    jest.useFakeTimers().setSystemTime(NOW);
  });

  afterEach(() => {
    try {
      jest.runOnlyPendingTimers();
    } finally {
      jest.useRealTimers();
    }
  });

  it.each([
    [
      'a group by',
      relative('7d'),
      '1h',
      {groupBys: ['span.op']},
      'Remove the group by to detect anomalies',
    ],
    [
      'several functions',
      relative('7d'),
      '1h',
      {yAxisCount: 2},
      'Plot a single function to detect anomalies',
    ],
    [
      'a 12h range',
      relative('12h'),
      '5m',
      {},
      'Select a time range between 1 and 14 days',
    ],
    [
      'a 1d interval',
      relative('14d'),
      '1d',
      {},
      'Select an interval between 5 minutes and 6 hours',
    ],
  ])('is disabled with %s', (_, datetime, interval, overrides, reason) => {
    expect(getWindow(datetime, interval, overrides)).toEqual({
      disabledReason: reason,
      window: null,
    });
  });

  it('fetches history before a relative range, from now rounded to the interval', () => {
    jest.setSystemTime(NOW + 20 * 60_000);
    expect(getWindow(relative('7d'), '1h')).toEqual({
      disabledReason: undefined,
      window: {
        intervalMinutes: 60,
        historyRange: {start: '2026-11-01T12:00:00', end: '2026-11-16T13:00:00'},
      },
    });
  });

  it('fetches history before an absolute range', () => {
    const end = NOW - 10 * DAY_MS;
    expect(getWindow(absolute(end - 14 * DAY_MS, end), '1h')).toEqual({
      disabledReason: undefined,
      window: {
        intervalMinutes: 60,
        historyRange: {start: '2026-10-15T12:00:00', end: '2026-10-30T13:00:00'},
      },
    });
  });

  it('only fetches history from within retention', () => {
    const end = NOW - 5 * DAY_MS;
    expect(
      getWindow(absolute(end - 14 * DAY_MS, end), '1h', {retentionDays: 30})
    ).toEqual({
      disabledReason: undefined,
      window: {
        intervalMinutes: 60,
        historyRange: {start: '2026-10-24T12:00:00', end: '2026-11-04T13:00:00'},
      },
    });
  });

  it('is disabled with under 7 days of retained history', () => {
    const end = NOW - 10 * DAY_MS;
    expect(
      getWindow(absolute(end - 14 * DAY_MS, end), '1h', {retentionDays: 30})
    ).toEqual({
      disabledReason:
        'Select a more recent time range, required history range falls outside of retention',
      window: null,
    });
  });

  it('counts a picked day ending at 23:59:59 as a full day', () => {
    const datetime = absolute(
      new Date('2026-11-20T00:00:00Z').getTime(),
      new Date('2026-11-20T23:59:59Z').getTime()
    );
    expect(getWindow(datetime, '5m').window).not.toBeNull();
  });

  it('is disabled when the range has not started', () => {
    expect(getWindow(absolute(NOW + HOUR_MS, NOW + 2 * DAY_MS), '1h')).toEqual({
      disabledReason: 'Select a time range that has already started',
      window: null,
    });
  });
});
