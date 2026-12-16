import {renderHookWithProviders} from 'sentry-test/reactTestingLibrary';

import {DiscoverDatasets} from 'sentry/utils/discover/types';

import {useShouldSkipTimeseriesCache} from './useShouldSkipTimeseriesCache';

function renderWithQuery(dataset: DiscoverDatasets, query: Record<string, string>) {
  return renderHookWithProviders(() => useShouldSkipTimeseriesCache(dataset), {
    initialRouterConfig: {location: {pathname: '/', query}},
  });
}

describe('useShouldSkipTimeseriesCache', () => {
  it.each([
    DiscoverDatasets.SPANS,
    DiscoverDatasets.OURLOGS,
    DiscoverDatasets.TRACEMETRICS,
  ])('is true for cacheable dataset %s when skipCache is set', dataset => {
    expect(renderWithQuery(dataset, {skipCache: '1'}).result.current).toBe(true);
    expect(renderWithQuery(dataset, {skipCache: 'true'}).result.current).toBe(true);
  });

  it('is false without the param or with another value', () => {
    expect(renderWithQuery(DiscoverDatasets.SPANS, {}).result.current).toBe(false);
    expect(renderWithQuery(DiscoverDatasets.SPANS, {skipCache: '0'}).result.current).toBe(
      false
    );
  });

  it.each([DiscoverDatasets.ERRORS, DiscoverDatasets.TRANSACTIONS])(
    'is false for non-cacheable dataset %s',
    dataset => {
      expect(renderWithQuery(dataset, {skipCache: '1'}).result.current).toBe(false);
    }
  );
});
