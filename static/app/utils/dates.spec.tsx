import {Temporal} from '@js-temporal/polyfill';
import {UserFixture} from 'sentry-fixture/user';

import {ConfigStore} from 'sentry/stores/configStore';

import {formatIsoDateTime, shouldUse24Hours} from './dates';

describe('utils.dates', () => {
  it.each([
    ['UTC', '2026-12-10T05:00:00Z'],
    ['America/New_York', '2026-12-10T00:00:00-05:00'],
  ])('formats a date with the offset of %s', (timezone, expected) => {
    const date = Temporal.Instant.from('2026-12-10T05:00:00.789Z');
    expect(formatIsoDateTime(date.toZonedDateTimeISO(timezone))).toBe(expected);
  });

  describe('user clock preferences', () => {
    afterEach(() => {
      ConfigStore.set('user', UserFixture());
    });

    describe('shouldUse24Hours()', () => {
      it('returns false if user preference is 12 hour clock', () => {
        const user = UserFixture();
        user.options.clock24Hours = false;
        ConfigStore.set('user', user);
        expect(shouldUse24Hours()).toBe(false);
      });

      it('returns true if user preference is 24 hour clock', () => {
        const user = UserFixture();
        user.options.clock24Hours = true;
        ConfigStore.set('user', user);
        expect(shouldUse24Hours()).toBe(true);
      });
    });
  });
});
