import {getNextCronFiring, getNextCronFiringBulk} from './utils';

describe('getNextCronFiring', () => {
  // A Friday
  const now = new Date('2026-10-23T09:00:00Z');

  it('returns undefined for a crontab that cannot be read', () => {
    expect(getNextCronFiring('', 'UTC', now)).toBeUndefined();
    expect(getNextCronFiring('every day', 'UTC', now)).toBeUndefined();
    // Four and six fields
    expect(getNextCronFiring('0 10 * *', 'UTC', now)).toBeUndefined();
    expect(getNextCronFiring('0 0 10 * * *', 'UTC', now)).toBeUndefined();
    // Out of range values and a zero step
    expect(getNextCronFiring('60 10 * * *', 'UTC', now)).toBeUndefined();
    expect(getNextCronFiring('0 24 * * *', 'UTC', now)).toBeUndefined();
    expect(getNextCronFiring('*/0 * * * *', 'UTC', now)).toBeUndefined();
  });

  it('returns undefined for an unknown timezone', () => {
    expect(getNextCronFiring('0 10 * * *', 'Not/AZone', now)).toBeUndefined();
  });

  it('returns undefined for a schedule that never fires', () => {
    // February 31st never happens
    expect(getNextCronFiring('0 0 31 2 *', 'UTC', now)).toBeUndefined();
  });

  it.each([
    ['later the same day', '0 10 * * *', '2026-10-23T10:00:00.000Z'],
    ['the next day once today has passed', '0 8 * * *', '2026-10-24T08:00:00.000Z'],
    ['strictly after now', '0 9 * * *', '2026-10-24T09:00:00.000Z'],
    ['a list of hours', '0 6,22 * * *', '2026-10-23T22:00:00.000Z'],
    ['a step of minutes', '*/15 * * * *', '2026-10-23T09:15:00.000Z'],
    ['a value with a step', '5/20 * * * *', '2026-10-23T09:05:00.000Z'],
    ['a range of weekdays', '0 8 * * 1-5', '2026-10-26T08:00:00.000Z'],
    ['a named weekday', '0 0 * * sun', '2026-10-25T00:00:00.000Z'],
    ['Sunday written as 7', '0 0 * * 7', '2026-10-25T00:00:00.000Z'],
    ['a day of the month', '0 0 1 * *', '2026-11-01T00:00:00.000Z'],
    ['a named month', '0 0 1 JAN *', '2027-01-01T00:00:00.000Z'],
    ['a leap day', '0 0 29 2 *', '2028-02-29T00:00:00.000Z'],
  ])('finds %s', (_, crontab, expected) => {
    expect(getNextCronFiring(crontab, 'UTC', now)?.toISOString()).toBe(expected);
  });

  it('fires on either day when day of month and day of week are both set', () => {
    // The 1st, or any Monday. The next Monday comes first
    expect(getNextCronFiring('0 0 1 * 1', 'UTC', now)?.toISOString()).toBe(
      '2026-10-26T00:00:00.000Z'
    );
  });

  it('fires only on days matching both when a day field starts with a wildcard', () => {
    // Every third day of the month, and a Monday. Sunday the 25th and Monday the
    // 26th each match only one, so the next firing is Monday November 16th
    expect(getNextCronFiring('0 0 */3 * 1', 'UTC', now)?.toISOString()).toBe(
      '2026-11-16T00:00:00.000Z'
    );
  });

  it('evaluates the crontab in its timezone', () => {
    // New York is UTC-4 during daylight saving
    expect(getNextCronFiring('0 9 * * *', 'America/New_York', now)?.toISOString()).toBe(
      '2026-10-23T13:00:00.000Z'
    );
    // And UTC-5 after it ends on November 1st
    expect(
      getNextCronFiring(
        '0 9 * * *',
        'America/New_York',
        new Date('2026-11-02T00:00:00Z')
      )?.toISOString()
    ).toBe('2026-11-02T14:00:00.000Z');
  });

  it('fires a time that daylight saving removes when the clocks change', () => {
    // 2:30 AM does not exist in New York on March 8th 2026, so it fires at 3:00 AM
    expect(
      getNextCronFiring(
        '30 2 * * *',
        'America/New_York',
        new Date('2026-03-08T05:00:00Z')
      )?.toISOString()
    ).toBe('2026-03-08T07:00:00.000Z');
  });
});

describe('getNextCronFiringBulk', () => {
  afterEach(() => {
    try {
      jest.runOnlyPendingTimers();
    } finally {
      jest.useRealTimers();
    }
  });

  it('returns undefined without a schedule that can fire', () => {
    jest.useFakeTimers({now: new Date('2026-10-23T09:00:00Z')});

    expect(getNextCronFiringBulk(undefined)).toBeUndefined();
    expect(getNextCronFiringBulk([])).toBeUndefined();
    expect(getNextCronFiringBulk(['every day', '0 0 31 2 *'])).toBeUndefined();
    expect(getNextCronFiringBulk(['0 10 * * *'], 'Not/AZone')).toBeUndefined();
  });

  it.each([
    ['before 10:00', '2026-10-23T09:59:59Z', '2026-10-23T10:00:00.000Z'],
    ['at 10:00', '2026-10-23T10:00:00Z', '2026-10-23T22:00:00.000Z'],
    ['between 10:00 and 22:00', '2026-10-23T15:30:00Z', '2026-10-23T22:00:00.000Z'],
    ['at 22:00', '2026-10-23T22:00:00Z', '2026-10-24T10:00:00.000Z'],
    ['after 22:00', '2026-10-23T23:15:00Z', '2026-10-24T10:00:00.000Z'],
    [
      'after 22:00 at the end of a month',
      '2026-10-31T23:00:00Z',
      '2026-11-01T10:00:00.000Z',
    ],
    [
      'after 22:00 at the end of a year',
      '2026-12-31T23:00:00Z',
      '2027-01-01T10:00:00.000Z',
    ],
  ])('uses the current time %s UTC', (_, now, expected) => {
    jest.useFakeTimers({now: new Date(now)});

    expect(getNextCronFiringBulk(['0 10,22 * * *'])?.toISOString()).toBe(expected);
  });

  it('picks the closest firing across schedules', () => {
    jest.useFakeTimers({now: new Date('2026-10-23T09:00:00Z')});

    expect(
      getNextCronFiringBulk(['0 18 * * *', '30 11 * * *', '0 0 1 * *'])?.toISOString()
    ).toBe('2026-10-23T11:30:00.000Z');
  });

  it('evaluates every crontab in the shared timezone', () => {
    jest.useFakeTimers({now: new Date('2026-10-23T09:00:00Z')});

    // It is 6 PM in Tokyo. 8 PM there is 11:00 UTC, before 9 AM the next day
    expect(
      getNextCronFiringBulk(['0 9 * * *', '0 20 * * *'], 'Asia/Tokyo')?.toISOString()
    ).toBe('2026-10-23T11:00:00.000Z');
  });

  it('ignores schedules that cannot fire', () => {
    jest.useFakeTimers({now: new Date('2026-10-23T09:00:00Z')});

    expect(getNextCronFiringBulk(['every day', '0 18 * * *'])?.toISOString()).toBe(
      '2026-10-23T18:00:00.000Z'
    );
  });
});
