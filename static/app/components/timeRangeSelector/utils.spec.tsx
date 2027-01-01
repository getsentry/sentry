import {Fragment} from 'react';
import {Temporal} from '@js-temporal/polyfill';
import {UserFixture} from 'sentry-fixture/user';

import {render, screen} from 'sentry-test/reactTestingLibrary';

import {DateTimeProvider} from '@sentry/scraps/dateTime';

import {ConfigStore} from 'sentry/stores/configStore';

import {
  getAbsoluteSummary,
  getArbitraryRelativePeriod,
  getDateRangeError,
  getRelativeSummary,
  parseStatsPeriod,
} from './utils';

describe('getArbitraryRelativePeriod', () => {
  it('parses a well-formed range of hours', () => {
    expect(getArbitraryRelativePeriod('2h')).toEqual({'2h': 'Last 2 hours'});
  });

  it('parses a well-formed range of days', () => {
    expect(getArbitraryRelativePeriod('14d')).toEqual({'14d': 'Last 14 days'});
  });

  it('rejects an malformed range', () => {
    expect(getArbitraryRelativePeriod('hello')).toEqual({});
  });

  it('rejects an unsupported range', () => {
    expect(getArbitraryRelativePeriod('14s')).toEqual({});
  });
});

describe('getRelativeSummary', () => {
  it('returns the label of a default period', () => {
    expect(getRelativeSummary('7d')).toBe('Last 7 days');
  });

  it('returns Invalid period when given an inherited object key', () => {
    expect(getRelativeSummary('constructor')).toBe('Invalid period');
  });
});

describe('parseStatsPeriod', () => {
  beforeEach(() => {
    jest.useFakeTimers().setSystemTime(new Date('2001-11-15T12:34:56.789Z'));
  });

  afterEach(() => {
    jest.useRealTimers();
  });

  it('parses a range of hours', () => {
    expect(parseStatsPeriod('2h', {utc: true})).toEqual({
      start: '2001-11-15T10:34:56',
      end: '2001-11-15T12:34:56',
    });
  });

  it('parses a range of seconds', () => {
    expect(parseStatsPeriod('3600s', {utc: true, withOffset: true})).toEqual({
      start: '2001-11-15T11:34:56Z',
      end: '2001-11-15T12:34:56Z',
    });
  });

  it('throws when the period is malformed', () => {
    expect(() => parseStatsPeriod('hello')).toThrow('Invalid stats period');
  });
});

describe('getAbsoluteSummary', () => {
  it('formats offset-less UTC page filters in UTC', () => {
    render(
      <Fragment>
        {getAbsoluteSummary('2025-01-01T01:00:00', '2025-01-02T02:00:00', true)}
      </Fragment>
    );

    expect(screen.getByText('Jan 1, 2025 1:00 AM UTC')).toBeInTheDocument();
    expect(screen.getByText('Jan 2, 2025 2:00 AM UTC')).toBeInTheDocument();
  });

  it('keeps a full UTC day date-only when the viewer uses another timezone', () => {
    const user = UserFixture();
    user.options.timezone = 'America/Los_Angeles';
    ConfigStore.set('user', user);

    render(
      <Fragment>
        {getAbsoluteSummary('2025-01-01T00:00:00', '2025-01-02T23:59:59', true)}
      </Fragment>
    );

    expect(screen.getByText('Jan 1, 2025')).toBeInTheDocument();
    expect(screen.getByText('Jan 2, 2025')).toBeInTheDocument();
  });

  it('checks full days in the provider timezone', () => {
    const user = UserFixture();
    user.options.timezone = 'America/Los_Angeles';
    ConfigStore.set('user', user);

    render(
      <DateTimeProvider value={{timezone: 'Asia/Tokyo'}}>
        {getAbsoluteSummary('2025-01-01T08:00:00', '2025-01-02T07:59:59')}
        {getAbsoluteSummary('2025-01-04T15:00:00', '2025-01-05T14:59:59')}
      </DateTimeProvider>
    );

    // A full day in the user's timezone is not a full day in Tokyo.
    expect(screen.getByText('Jan 1, 2025 5:00 PM')).toBeInTheDocument();
    expect(screen.getByText('Jan 2, 2025 4:59 PM')).toBeInTheDocument();
    // A full day in Tokyo shows only the dates.
    expect(screen.getAllByText('Jan 5, 2025')).toHaveLength(2);
  });

  it('converts offset-less UTC page filters to the viewer timezone', () => {
    render(
      <DateTimeProvider value={{timezone: 'America/Los_Angeles'}}>
        {getAbsoluteSummary('2025-01-01T01:00:00', '2025-01-02T02:00:00')}
      </DateTimeProvider>
    );

    expect(screen.getByText('Dec 31, 2024 5:00 PM')).toBeInTheDocument();
    expect(screen.getByText('Jan 1, 2025 6:00 PM')).toBeInTheDocument();
  });
});

describe('getDateRangeError', () => {
  it('measures days without daylight saving in UTC', () => {
    const start = Temporal.PlainDateTime.from('2017-11-04T00:00:00');
    const end = Temporal.PlainDateTime.from('2017-11-06T23:59:59');

    const getError = (maxDateRange: number, timezone: string) =>
      getDateRangeError(start, end, {maxDateRange, timezone});
    expect(getError(3, 'UTC')).toBeNull();
    expect(getError(2, 'UTC')).toBe('dates');
    // Page filters would reset this range, which is an hour longer than three days
    expect(getError(3, 'America/New_York')).toBe('dates');
  });
});
