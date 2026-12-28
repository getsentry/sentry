import type {ReactNode} from 'react';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {PageFiltersFixture} from 'sentry-fixture/pageFilters';

import {renderHookWithProviders} from 'sentry-test/reactTestingLibrary';

import {PageFiltersStore} from 'sentry/components/pageFilters/store';
import {LogsAnalyticsPageSource} from 'sentry/utils/analytics/logsAnalyticsEvent';

import {LogsQueryParamsProvider} from './logsQueryParamsProvider';
import {useLogsTimeseriesRequest} from './useLogsTimeseriesRequest';

function Wrapper({children}: {children: ReactNode}) {
  return (
    <LogsQueryParamsProvider
      analyticsPageSource={LogsAnalyticsPageSource.EXPLORE_LOGS}
      source="location"
    >
      {children}
    </LogsQueryParamsProvider>
  );
}

const aggregateFields = [
  {yAxes: ['count(message)'], transformations: ['fill(zero)']},
  {yAxes: ['count(message)'], transformations: ['smooth(sma,3)']},
  {yAxes: ['count(message)'], transformations: ['fill(zero)']},
].map(field => JSON.stringify(field));

describe('useLogsTimeseriesRequest', () => {
  beforeEach(() => {
    PageFiltersStore.onInitializeUrlState(PageFiltersFixture());
  });

  it('deduplicates transformations and adds a raw count', () => {
    const {result} = renderHookWithProviders(
      () => useLogsTimeseriesRequest({enabled: true, timeseriesIngestDelay: 0n}),
      {
        organization: OrganizationFixture(),
        additionalWrapper: Wrapper,
        initialRouterConfig: {
          location: {pathname: '/', query: {aggregateField: aggregateFields}},
        },
      }
    );

    expect(result.current.enabled).toBe(true);
    expect(result.current.yAxis).toEqual([
      'count(message)',
      'count(message)',
      'count(message)',
    ]);
    expect(result.current.transformations).toEqual([
      ['fill(zero)'],
      ['smooth(sma,3)'],
      [],
    ]);
  });

  it('requests raw overrides independently of visible transformations', () => {
    const {result} = renderHookWithProviders(
      () =>
        useLogsTimeseriesRequest({
          enabled: true,
          timeseriesIngestDelay: 0n,
          yAxesOverride: ['count(message)'],
        }),
      {
        organization: OrganizationFixture({}),
        additionalWrapper: Wrapper,
        initialRouterConfig: {
          location: {pathname: '/', query: {aggregateField: aggregateFields}},
        },
      }
    );

    expect(result.current.yAxis).toEqual(['count(message)']);
    expect(result.current.transformations).toEqual([[]]);
  });
});
