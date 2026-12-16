import {RegionFlag} from 'sentry/icons/regionFlag';
import {ConfigStore} from 'sentry/stores/configStore';
import type {Config} from 'sentry/types/system';
import {getLocalityUrlOptions, getSignupLocalities} from 'sentry/utils/cells';

describe('getLocalityUrlOptions', () => {
  let configstate: Config;

  beforeEach(() => {
    configstate = ConfigStore.getState();
  });

  afterEach(() => {
    ConfigStore.loadInitialData(configstate);
  });

  it('filters out excluded names', () => {
    ConfigStore.set('localities', [
      {name: 'us', url: 'https://us.sentry.io'},
      {name: 'de', url: 'https://de.sentry.io'},
      {name: 'ja', url: 'https://ja.sentry.io'},
    ]);

    const res = getLocalityUrlOptions([
      {name: 'us', url: 'https://us.sentry.io', displayName: 'us'},
    ]);
    expect(res).toHaveLength(2);
    expect(res[0]).toEqual({
      value: 'https://de.sentry.io',
      label: 'European Union (EU)',
      leadingItems: <RegionFlag region="eu" />,
    });
    expect(res[1]).toEqual({value: 'https://ja.sentry.io', label: 'ja'});
  });
});

describe('getSignupLocalities', () => {
  let configstate: Config;

  beforeEach(() => {
    configstate = ConfigStore.getState();
  });

  afterEach(() => {
    ConfigStore.loadInitialData(configstate);
  });
  it('returns options', () => {
    ConfigStore.set('signupLocalities', ['us', 'us2', 'de', 'ja']);
    ConfigStore.set('localities', [
      {name: 'us', url: 'https://us.sentry.io'},
      {name: 'us2', url: 'https://us2.sentry.io'},
      {name: 'de', url: 'https://de.sentry.io'},
      {name: 'ja', url: 'https://ja.sentry.io'},
    ]);

    const res = getSignupLocalities();
    expect(res).toHaveLength(4);

    expect(res[0]).toEqual({
      value: 'us',
      url: 'https://us.sentry.io',
      label: 'United States of America (US)',
      leadingItems: <RegionFlag region="us" />,
    });
    expect(res[1]).toEqual({
      value: 'us2',
      url: 'https://us2.sentry.io',
      label: 'United States of America (US2)',
      leadingItems: <RegionFlag region="us" />,
    });
    expect(res[2]).toEqual({
      value: 'de',
      url: 'https://de.sentry.io',
      label: 'European Union (EU)',
      leadingItems: <RegionFlag region="eu" />,
    });
    // No defined label name
    expect(res[3]).toEqual({value: 'ja', url: 'https://ja.sentry.io', label: 'ja'});
  });

  it('filters to signupLocalities', () => {
    ConfigStore.set('signupLocalities', ['us', 'de']);
    ConfigStore.set('localities', [
      {name: 'us', url: 'https://us.sentry.io'},
      {name: 'us2', url: 'https://us2.sentry.io'},
      {name: 'de', url: 'https://de.sentry.io'},
      {name: 'ja', url: 'https://ja.sentry.io'},
    ]);

    const res = getSignupLocalities();
    expect(res).toHaveLength(2);

    expect(res[0]).toEqual({
      value: 'us',
      url: 'https://us.sentry.io',
      label: 'United States of America (US)',
      leadingItems: <RegionFlag region="us" />,
    });
    expect(res[1]).toEqual({
      value: 'de',
      url: 'https://de.sentry.io',
      label: 'European Union (EU)',
      leadingItems: <RegionFlag region="eu" />,
    });
  });
});
