import {UserFixture} from 'sentry-fixture/user';

import {ConfigStore} from 'sentry/stores/configStore';

import {getTimeStampFromTableDateField, setDateToTime, shouldUse24Hours} from './dates';

describe('utils.dates', () => {
  describe('getTimeStampFromTableDateField', () => {
    it('returns seconds when given an ISO date string', () => {
      expect(getTimeStampFromTableDateField('2024-04-01T20:15:18+00:00')).toBe(
        1712002518
      );
    });

    it('returns undefined when given an unparseable date string', () => {
      expect(getTimeStampFromTableDateField('not a date')).toBeUndefined();
    });
  });

  describe('setDateToTime', () => {
    it('can set new time for current date', () => {
      const date = new Date();
      const newDate = setDateToTime(date, '11:11');
      expect(newDate).toEqual(new Date(1508238680000));
    });

    it('can set new time (including seconds) for current date', () => {
      const date = new Date();
      const newDate = setDateToTime(date, '11:11:11');
      expect(newDate).toEqual(new Date(1508238671000));
    });

    it('can set new time in local for current date', () => {
      const date = new Date();
      const newDate = setDateToTime(date, '11:11:11', {local: true});
      expect(newDate).toEqual(new Date(1508166671000));
    });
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
