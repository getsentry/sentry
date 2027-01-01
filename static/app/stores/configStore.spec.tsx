import {ConfigFixture} from 'sentry-fixture/config';
import {UserFixture} from 'sentry-fixture/user';

import {mockMatchMedia} from 'sentry-test/utils';

import type {Config} from 'sentry/types/system';

import {ConfigStore} from './configStore';

describe('ConfigStore', () => {
  let configState: Config;
  beforeEach(() => {
    configState = ConfigStore.getState();
  });

  afterEach(() => {
    jest.restoreAllMocks();
    ConfigStore.loadInitialData(configState);
  });

  it('should have regionUrl and organizationUrl', () => {
    const links = ConfigStore.get('links');
    expect(links).toEqual({
      organizationUrl: undefined,
      regionUrl: undefined,
      sentryUrl: 'https://sentry.io',
    });
  });

  it('should have cookie names', () => {
    const csrfCookieName = ConfigStore.get('csrfCookieName');
    expect(csrfCookieName).toBe('csrf-test-cookie');

    const superUserCookieName = ConfigStore.get('superUserCookieName');
    expect(superUserCookieName).toBe('su-test-cookie');
  });

  it('should have customerDomain', () => {
    expect(ConfigStore.get('customerDomain')).toBeNull();
  });

  it('notifies subscribers when a value is set', () => {
    const listener = jest.fn();
    const unsubscribe = ConfigStore.subscribe(listener);

    ConfigStore.set('theme', 'dark');

    expect(ConfigStore.get('theme')).toBe('dark');
    expect(listener).toHaveBeenCalledTimes(1);
    unsubscribe();
  });

  it('returns a stable reference from getState()', () => {
    ConfigStore.set('theme', 'dark');
    const state = ConfigStore.getState();
    expect(Object.is(state, ConfigStore.getState())).toBe(true);
  });

  it.each([
    {setting: 'system', prefersDark: true, expected: 'dark'},
    {setting: 'system', prefersDark: false, expected: 'light'},
    {setting: 'light', prefersDark: true, expected: 'light'},
    {setting: 'dark', prefersDark: false, expected: 'dark'},
  ] as const)(
    'loads the $expected theme for $setting when prefers dark is $prefersDark',
    ({setting, prefersDark, expected}) => {
      mockMatchMedia(prefersDark);
      const user = UserFixture();

      ConfigStore.loadInitialData(
        ConfigFixture({user: {...user, options: {...user.options, theme: setting}}})
      );

      expect(ConfigStore.get('theme')).toBe(expected);
    }
  );
});
