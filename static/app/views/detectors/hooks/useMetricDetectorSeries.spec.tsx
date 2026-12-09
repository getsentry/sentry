import {OrganizationFixture} from 'sentry-fixture/organization';

import {renderHookWithProviders, waitFor} from 'sentry-test/reactTestingLibrary';

import {Dataset, EventTypes} from 'sentry/views/alerts/rules/metric/types';
import {DetectorDataset} from 'sentry/views/detectors/datasetConfig/types';

import {useMetricDetectorSeries} from './useMetricDetectorSeries';

const SERIES_PROPS = {
  detectorDataset: DetectorDataset.METRICS,
  dataset: Dataset.EVENTS_ANALYTICS_PLATFORM,
  aggregate: 'count(value)',
  interval: 3600,
  query: '',
  eventTypes: [EventTypes.TRACE_ITEM_METRIC],
  environment: undefined,
  projectId: '1',
  statsPeriod: '7d',
};

describe('useMetricDetectorSeries', () => {
  const organization = OrganizationFixture();
  const url = `/organizations/${organization.slug}/events-stats/`;

  beforeEach(() => {
    MockApiClient.clearMockResponses();
  });

  it('returns full accuracy data when the first scan is partial', async () => {
    MockApiClient.addMockResponse({
      url,
      match: [MockApiClient.matchQuery({sampling: 'NORMAL'})],
      body: {data: [[1, [{count: 0}]]], meta: {dataScanned: 'partial'}},
    });
    MockApiClient.addMockResponse({
      url,
      match: [MockApiClient.matchQuery({sampling: 'HIGHEST_ACCURACY'})],
      body: {data: [[1, [{count: 100}]]], meta: {dataScanned: 'full'}},
    });

    const {result} = renderHookWithProviders(
      () => useMetricDetectorSeries({...SERIES_PROPS, refetchPartialScans: true}),
      {organization}
    );

    await waitFor(() => expect(result.current.isLoadingFullAccuracy).toBe(false));
    await waitFor(() => expect(result.current.eventStats).toEqual([[1, [{count: 100}]]]));
    expect(result.current.isSampled).toBe(false);
  });

  it('does not refetch when the first scan is full', async () => {
    MockApiClient.addMockResponse({
      url,
      match: [MockApiClient.matchQuery({sampling: 'NORMAL'})],
      body: {data: [[1, [{count: 100}]]], meta: {dataScanned: 'full'}},
    });
    const fullAccuracyRequest = MockApiClient.addMockResponse({
      url,
      match: [MockApiClient.matchQuery({sampling: 'HIGHEST_ACCURACY'})],
      body: {data: []},
    });

    const {result} = renderHookWithProviders(
      () => useMetricDetectorSeries({...SERIES_PROPS, refetchPartialScans: true}),
      {organization}
    );

    await waitFor(() => expect(result.current.eventStats).toEqual([[1, [{count: 100}]]]));
    expect(fullAccuracyRequest).not.toHaveBeenCalled();
    expect(result.current.isLoadingFullAccuracy).toBe(false);
    expect(result.current.isSampled).toBe(false);
  });

  it('keeps sampled data when refetchPartialScans is not set', async () => {
    MockApiClient.addMockResponse({
      url,
      match: [MockApiClient.matchQuery({sampling: 'NORMAL'})],
      body: {data: [[1, [{count: 0}]]], meta: {dataScanned: 'partial'}},
    });
    const fullAccuracyRequest = MockApiClient.addMockResponse({
      url,
      match: [MockApiClient.matchQuery({sampling: 'HIGHEST_ACCURACY'})],
      body: {data: [[1, [{count: 100}]]], meta: {dataScanned: 'full'}},
    });

    const {result} = renderHookWithProviders(
      () => useMetricDetectorSeries(SERIES_PROPS),
      {organization}
    );

    await waitFor(() => expect(result.current.eventStats).toEqual([[1, [{count: 0}]]]));
    expect(fullAccuracyRequest).not.toHaveBeenCalled();
    expect(result.current.isSampled).toBe(true);
  });
});
