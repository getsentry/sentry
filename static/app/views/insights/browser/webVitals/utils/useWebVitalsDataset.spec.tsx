import {OrganizationFixture} from 'sentry-fixture/organization';

import {renderHookWithProviders} from 'sentry-test/reactTestingLibrary';

import {DiscoverDatasets} from 'sentry/utils/discover/types';

import {useWebVitalsDataset} from './useWebVitalsDataset';

describe('useWebVitalsDataset', () => {
  it('reads spans without the flag', () => {
    const {result} = renderHookWithProviders(useWebVitalsDataset);
    expect(result.current).toBe(DiscoverDatasets.SPANS);
  });

  it('reads trace metrics with the flag', () => {
    const {result} = renderHookWithProviders(useWebVitalsDataset, {
      organization: OrganizationFixture({
        features: ['dashboards-web-vitals-trace-metrics'],
      }),
    });
    expect(result.current).toBe(DiscoverDatasets.TRACEMETRICS);
  });
});
