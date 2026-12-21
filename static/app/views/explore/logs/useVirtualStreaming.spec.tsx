import type {InfiniteData} from '@tanstack/react-query';
import {initializeLogsTest, LogFixture} from 'sentry-fixture/log';

import {renderHookWithProviders, waitFor} from 'sentry-test/reactTestingLibrary';

import {LogsAnalyticsPageSource} from 'sentry/utils/analytics/logsAnalyticsEvent';
import type {ApiResponse} from 'sentry/utils/api/apiFetch';
import {
  LOGS_AUTO_REFRESH_KEY,
  type AutoRefreshState,
} from 'sentry/views/explore/contexts/logs/logsAutoRefreshContext';

import {LogsQueryParamsProvider} from './logsQueryParamsProvider';
import type {EventsLogsResult, OurLogsResponseItem} from './types';
import {OurLogKnownFieldKey} from './types';
import {
  prepareLogRows,
  updateVirtualStreamingTimestamp,
  useVirtualStreaming,
} from './useVirtualStreaming';

describe('useVirtualStreaming', () => {
  let requestAnimationFrameSpy: jest.SpyInstance<number, [FrameRequestCallback]>;
  let cancelAnimationFrameSpy: jest.SpyInstance<void, [number]>;

  const {organization, project, setupPageFilters} = initializeLogsTest();

  setupPageFilters();

  beforeEach(() => {
    jest.resetAllMocks();

    requestAnimationFrameSpy = jest
      .spyOn(window, 'requestAnimationFrame')
      .mockImplementation((_callback: FrameRequestCallback): number => {
        return 1;
      });
    cancelAnimationFrameSpy = jest.spyOn(window, 'cancelAnimationFrame');
  });

  afterEach(() => {
    requestAnimationFrameSpy.mockRestore();
    cancelAnimationFrameSpy.mockRestore();
  });

  const additionalWrapper = ({children}: {children: React.ReactNode}) => (
    <LogsQueryParamsProvider
      analyticsPageSource={LogsAnalyticsPageSource.EXPLORE_LOGS}
      source="location"
    >
      {children}
    </LogsQueryParamsProvider>
  );

  function getRouterConfig(autoRefresh: AutoRefreshState) {
    return {
      location: {
        pathname: `/organizations/${organization.slug}/explore/logs/`,
        query: {[LOGS_AUTO_REFRESH_KEY]: autoRefresh},
      },
      route: '/organizations/:orgId/explore/logs/',
    };
  }

  it('should initialize virtual timestamp to the latest timestamp before the ingest delay', async () => {
    const now = Date.now();
    const mockData = createMockData([
      // Data should be sorted by timestamp, so the first one should be the latest
      LogFixture({
        [OurLogKnownFieldKey.ID]: '4',
        [OurLogKnownFieldKey.PROJECT_ID]: project.id,
        [OurLogKnownFieldKey.ORGANIZATION_ID]: Number(organization.id),
        // 42 seconds ago in nanoseconds
        [OurLogKnownFieldKey.TIMESTAMP_PRECISE]: String(BigInt(now - 42000) * 1_000_000n),
      }),
      LogFixture({
        [OurLogKnownFieldKey.ID]: '3',
        [OurLogKnownFieldKey.PROJECT_ID]: project.id,
        [OurLogKnownFieldKey.ORGANIZATION_ID]: Number(organization.id),
        // 45 seconds ago in nanoseconds
        [OurLogKnownFieldKey.TIMESTAMP_PRECISE]: String(BigInt(now - 44000) * 1_000_000n),
      }),
      LogFixture({
        [OurLogKnownFieldKey.ID]: '2',
        [OurLogKnownFieldKey.PROJECT_ID]: project.id,
        [OurLogKnownFieldKey.ORGANIZATION_ID]: Number(organization.id),
        // 50 seconds ago in nanoseconds
        [OurLogKnownFieldKey.TIMESTAMP_PRECISE]: String(BigInt(now - 46000) * 1_000_000n),
      }),
      LogFixture({
        [OurLogKnownFieldKey.ID]: '1',
        [OurLogKnownFieldKey.PROJECT_ID]: project.id,
        [OurLogKnownFieldKey.ORGANIZATION_ID]: Number(organization.id),
        // 55 seconds ago in nanoseconds
        [OurLogKnownFieldKey.TIMESTAMP_PRECISE]: String(BigInt(now - 55000) * 1_000_000n),
      }),
    ]);

    const {result} = renderHookWithProviders(
      () => useVirtualStreaming({data: mockData}),
      {additionalWrapper, organization, initialRouterConfig: getRouterConfig('enabled')}
    );

    await waitFor(() => {
      expect(result.current.virtualStreamedTimestamp).toBeDefined();
    });

    // With MAX_LOG_INGEST_DELAY of 40 seconds and default refresh interval of 5 seconds,
    // The target timestamp would be now - 40000 - 5000 = now - 45000.
    // Since there is no row exactly at 45000, it should select the first row before that (46 seconds ago).
    expect(result.current.virtualStreamedTimestamp).toBe(now - 46000);
  });

  it('should reset virtual timestamp when auto refresh transitions from enabled to idle', async () => {
    const mockData = createMockData([
      LogFixture({
        [OurLogKnownFieldKey.ID]: '1',
        [OurLogKnownFieldKey.PROJECT_ID]: project.id,
        [OurLogKnownFieldKey.ORGANIZATION_ID]: Number(organization.id),
        [OurLogKnownFieldKey.TIMESTAMP_PRECISE]: '1000000000000000000',
      }),
    ]);

    const {result, router} = renderHookWithProviders(
      () => useVirtualStreaming({data: mockData}),
      {additionalWrapper, organization, initialRouterConfig: getRouterConfig('enabled')}
    );

    await waitFor(() => {
      expect(result.current.virtualStreamedTimestamp).toBeDefined();
    });

    router.navigate({
      pathname: `/organizations/${organization.slug}/explore/logs/`,
      search: `?${LOGS_AUTO_REFRESH_KEY}=idle`,
    });

    await waitFor(() => {
      expect(result.current.virtualStreamedTimestamp).toBeUndefined();
    });
  });

  it('should start RAF when auto refresh is enabled', async () => {
    const mockData = createMockData([
      LogFixture({
        [OurLogKnownFieldKey.ID]: '1',
        [OurLogKnownFieldKey.PROJECT_ID]: project.id,
        [OurLogKnownFieldKey.ORGANIZATION_ID]: Number(organization.id),
        [OurLogKnownFieldKey.TIMESTAMP_PRECISE]: '1000000000000000000',
      }),
    ]);

    renderHookWithProviders(() => useVirtualStreaming({data: mockData}), {
      additionalWrapper,
      organization,
      initialRouterConfig: getRouterConfig('enabled'),
    });

    await waitFor(() => {
      expect(requestAnimationFrameSpy).toHaveBeenCalled();
    });
  });

  it('should stop RAF when auto refresh is disabled', async () => {
    const mockData = createMockData([
      LogFixture({
        [OurLogKnownFieldKey.ID]: '1',
        [OurLogKnownFieldKey.PROJECT_ID]: project.id,
        [OurLogKnownFieldKey.ORGANIZATION_ID]: Number(organization.id),
        [OurLogKnownFieldKey.TIMESTAMP_PRECISE]: '1000000000000000000',
      }),
    ]);

    const {router} = renderHookWithProviders(
      () => useVirtualStreaming({data: mockData}),
      {additionalWrapper, organization, initialRouterConfig: getRouterConfig('enabled')}
    );

    await waitFor(() => {
      expect(requestAnimationFrameSpy).toHaveBeenCalled();
    });

    router.navigate({
      pathname: `/organizations/${organization.slug}/explore/logs/`,
      search: `?${LOGS_AUTO_REFRESH_KEY}=idle`,
    });

    await waitFor(() => {
      expect(cancelAnimationFrameSpy).toHaveBeenCalled();
    });
  });
});

describe('prepareLogRows', () => {
  const ids = {'organization.id': 1, 'project.id': '1'};

  it('uses millisecond precision and falls back to the timestamp field', () => {
    const row = LogFixture({...ids, id: '1', timestamp_precise: '2000999999'});
    const fallback = LogFixture({
      ...ids,
      id: '2',
      timestamp_precise: '',
      timestamp: '1970-01-01T00:00:03.000Z',
    });
    const {pages} = createMockData([row, fallback]);
    expect(prepareLogRows(pages, false).rowsAt(undefined)).toEqual([row, fallback]);

    const {rowsAt} = prepareLogRows(pages, true);
    expect(rowsAt(1999)).toEqual([]);
    expect(rowsAt(2000)).toEqual([row]);
    expect(rowsAt(3000)).toEqual([row, fallback]);
  });

  it('keeps the first visible copy and its page hint as the stream advances', () => {
    const newer = LogFixture({...ids, id: '1', timestamp_precise: '3000000000'});
    const older = LogFixture({...ids, id: '1', timestamp_precise: '1000000000'});
    const other = LogFixture({...ids, id: '2', timestamp_precise: '2000000000'});
    const first = createMockData([newer, other]).pages[0]!;
    const second = createMockData([older, {...other}]).pages[0]!;
    first.json.meta!.routingHint = 'first';
    second.json.meta!.routingHint = 'second';
    const {rowsAt, routingHintsByRow} = prepareLogRows([first, second], true);

    expect(rowsAt(2000)).toEqual([other, older]);
    expect(routingHintsByRow.get(older)).toBe('second');
    expect(rowsAt(3000)).toEqual([newer, other]);
    expect(routingHintsByRow.get(newer)).toBe('first');

    // Removing the time cutoff must not reveal the superseded copy.
    expect(rowsAt(undefined)).toEqual([newer, other]);
    expect(rowsAt(0)).toEqual([newer, other]);
  });
});

describe('updateVirtualStreamingTimestamp', () => {
  it('should catch up proportionally when significantly behind', () => {
    const currentTimestamp = 1000;
    const mostRecentPageDataTimestamp = 5000; // 4 seconds behind
    const targetVirtualTime = 6000;

    const result = updateVirtualStreamingTimestamp({
      currentTimestamp,
      mostRecentPageDataTimestamp,
      targetVirtualTime,
    });

    // timeBehind = 4000ms, which is > 2 * VIRTUAL_STREAMED_INTERVAL_MS (2 * 250 = 500)
    // Should use proportional catch-up
    // proportionalCatchUp = min(4000 * 0.1, 250 * 3) = min(400, 750) = 400
    // newTimestamp = 1000 + 400 = 1400
    expect(result).toBe(1400);
  });

  it('should use normal progression when not significantly behind', () => {
    const currentTimestamp = 1000;
    const mostRecentPageDataTimestamp = 1500; // Only 0.5 seconds behind
    const targetVirtualTime = 6000;

    const result = updateVirtualStreamingTimestamp({
      currentTimestamp,
      mostRecentPageDataTimestamp,
      targetVirtualTime,
    });

    // timeBehind = 500ms, which is exactly 2 * VIRTUAL_STREAMED_INTERVAL_MS (2 * 250 = 500)
    // Since timeBehind (500) is NOT > 500, it uses normal progression
    // newTimestamp = 1000 + 250 = 1250
    expect(result).toBe(1250);
  });

  it('should not exceed target virtual time', () => {
    const currentTimestamp = 5500;
    const mostRecentPageDataTimestamp = 6000;
    const targetVirtualTime = 5800; // Lower than what would normally be calculated

    const result = updateVirtualStreamingTimestamp({
      currentTimestamp,
      mostRecentPageDataTimestamp,
      targetVirtualTime,
    });

    // timeBehind = 500ms, which equals 2 * VIRTUAL_STREAMED_INTERVAL_MS
    // Since timeBehind (500) is NOT > 500, it uses normal progression
    // newTimestamp = 5500 + 250 = 5750, which is less than targetVirtualTime
    expect(result).toBe(5750);
  });

  it('should not change timestamp when ahead of target virtual time', () => {
    const currentTimestamp = 7000;
    const mostRecentPageDataTimestamp = 6000;
    const targetVirtualTime = 6000;

    const result = updateVirtualStreamingTimestamp({
      currentTimestamp,
      mostRecentPageDataTimestamp,
      targetVirtualTime,
    });

    // Should not change when ahead of target
    expect(result).toBe(7000);
  });
});

function createMockData(logFixtures: OurLogsResponseItem[]) {
  const mockData: InfiniteData<ApiResponse<EventsLogsResult>> = {
    pages: [{json: {data: logFixtures, meta: {fields: {}, units: {}}}, headers: {}}],
    pageParams: [null],
  };
  return mockData;
}
