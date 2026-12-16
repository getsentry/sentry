import {OrganizationFixture} from 'sentry-fixture/organization';

import {makeTestQueryClient} from 'sentry-test/queryClient';
import {act, renderHookWithProviders, waitFor} from 'sentry-test/reactTestingLibrary';
import {setWindowLocation} from 'sentry-test/utils';

import {PageFiltersStore} from 'sentry/components/pageFilters/store';

import {useTrace} from './useTrace';

const organization = OrganizationFixture();
const queryClient = makeTestQueryClient();

describe('useTrace', () => {
  beforeEach(() => {
    queryClient.clear();
    jest.clearAllMocks();
    MockApiClient.clearMockResponses();
  });

  afterEach(() => {
    setWindowLocation('http://localhost/');
    act(() => PageFiltersStore.reset());
  });

  it('refreshes the trace on page filter changes and ignores span selection', async () => {
    PageFiltersStore.updateDateTime({period: '90d', start: null, end: null, utc: null});
    const props = {traceSlug: 'range-id'};
    const request = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/trace/range-id/',
      body: [{event_id: 'abc123', event_type: 'error'}],
    });
    setWindowLocation('http://localhost/');
    const {result, rerender} = renderHookWithProviders(useTrace, {initialProps: props});
    await waitFor(() => expect(result.current.status).toBe('success'));
    expect(request.mock.calls[0]![1].query.statsPeriod).toBe('14d');

    setWindowLocation('http://localhost/?node=span-550e8400e29b41d4a716446655440000');
    rerender(props);
    expect(request).toHaveBeenCalledTimes(1);

    setWindowLocation('http://localhost/?statsPeriod=2d');
    act(() => {
      PageFiltersStore.updateDateTime({period: '2d', start: null, end: null, utc: null});
    });
    await waitFor(() => expect(request).toHaveBeenCalledTimes(2));
    expect(request.mock.calls[1]![1].query.statsPeriod).toBe('2d');
  });

  it('requests the absolute range from a trace link without widening it', async () => {
    const start = '2026-01-01T00:00:00.000';
    const end = '2026-01-02T00:00:00.000';
    setWindowLocation(`http://localhost/?pageStart=${start}&pageEnd=${end}`);
    const request = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/trace/range-id/',
      body: [],
    });

    const {result} = renderHookWithProviders(useTrace, {
      initialProps: {traceSlug: 'range-id'},
    });
    await waitFor(() => expect(result.current.status).toBe('success'));
    expect(request).toHaveBeenCalledTimes(1);
    expect(request.mock.calls[0]![1].query).toEqual(
      expect.objectContaining({start, end})
    );
    expect(request.mock.calls[0]![1].query).not.toHaveProperty('statsPeriod');
  });

  describe('retry with wider period', () => {
    it('retries with 90d when initial response is empty', async () => {
      const initialMock = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/trace/test-trace-id/`,
        method: 'GET',
        match: [MockApiClient.matchQuery({statsPeriod: '14d'})],
        body: [],
      });

      const fallbackMock = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/trace/test-trace-id/`,
        method: 'GET',
        match: [MockApiClient.matchQuery({statsPeriod: '90d'})],
        body: [{event_id: 'abc123', event_type: 'error'}],
      });

      const {result} = renderHookWithProviders(useTrace, {
        initialProps: {traceSlug: 'test-trace-id'},
        initialRouterConfig: {
          location: {
            pathname: `/organizations/${organization.slug}/performance/trace/test-trace-id/`,
            query: {statsPeriod: '14d'},
          },
        },
      });

      await waitFor(() => expect(fallbackMock).toHaveBeenCalled());

      expect(initialMock).toHaveBeenCalledTimes(1);
      expect(fallbackMock).toHaveBeenCalledTimes(1);
      expect(result.current.data).toEqual(
        expect.arrayContaining([expect.objectContaining({event_id: 'abc123'})])
      );
    });

    it('does not retry when initial response has data', async () => {
      const initialMock = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/trace/test-trace-id/`,
        method: 'GET',
        match: [MockApiClient.matchQuery({statsPeriod: '14d'})],
        body: [{event_id: 'abc123', event_type: 'error'}],
      });

      const fallbackMock = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/trace/test-trace-id/`,
        method: 'GET',
        match: [MockApiClient.matchQuery({statsPeriod: '90d'})],
        body: [],
      });

      const {result} = renderHookWithProviders(useTrace, {
        initialProps: {traceSlug: 'test-trace-id'},
        initialRouterConfig: {
          location: {
            pathname: `/organizations/${organization.slug}/performance/trace/test-trace-id/`,
            query: {statsPeriod: '14d'},
          },
        },
      });

      await waitFor(() => expect(result.current.status).toBe('success'));

      expect(initialMock).toHaveBeenCalledTimes(1);
      expect(fallbackMock).not.toHaveBeenCalled();
      expect(result.current.data).toEqual(
        expect.arrayContaining([expect.objectContaining({event_id: 'abc123'})])
      );
    });

    it('does not retry when timestamp is set', async () => {
      const initialMock = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/trace/test-trace-id/`,
        method: 'GET',
        body: [],
      });

      const fallbackMock = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/trace/test-trace-id/`,
        method: 'GET',
        match: [MockApiClient.matchQuery({statsPeriod: '90d'})],
        body: [{event_id: 'abc123', event_type: 'error'}],
      });

      const {result} = renderHookWithProviders(useTrace, {
        initialProps: {traceSlug: 'test-trace-id', timestamp: 1234567890},
        initialRouterConfig: {
          location: {
            pathname: `/organizations/${organization.slug}/performance/trace/test-trace-id/`,
            query: {statsPeriod: '14d'},
          },
        },
      });

      await waitFor(() => expect(result.current.status).toBe('success'));

      expect(initialMock).toHaveBeenCalledTimes(1);
      expect(fallbackMock).not.toHaveBeenCalled();
      expect(result.current.data).toEqual([]);
    });
  });

  describe('tracing endpoint query params', () => {
    const validUUid = '550e8400e29b41d4a716446655440000';
    const invalidUUid = 'notAuuid';

    it.each([
      [`?targetId=${invalidUUid}`],
      ['?targetId='],
      ['?someOtherParam=foo'],
      [`?eventId=${invalidUUid}`],
      [`?node=span-${invalidUUid}`],
      [`?node=span-${invalidUUid}`],
      [`?node=error-${invalidUUid}`],
    ])('does NOT call EAP endpoint with errorId when URL has %s', async search => {
      // Set up mocked URL before hook runs
      window.history.pushState({}, '', `/some-path${search}`);

      const eapTraceMock = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/trace/test-trace-id/`,
        method: 'GET',
        body: [],
      });

      renderHookWithProviders(useTrace, {initialProps: {traceSlug: 'test-trace-id'}});

      // Wait for the hook to make the API call
      await waitFor(() => {
        expect(eapTraceMock).toHaveBeenCalled();
      });

      // Verify the API was called without errorId in the query params
      expect(eapTraceMock).toHaveBeenCalledWith(
        `/organizations/${organization.slug}/trace/test-trace-id/`,
        expect.objectContaining({
          query: expect.not.objectContaining({errorId: expect.anything()}),
        })
      );
    });

    it.each([
      {search: `?targetId=${validUUid}`, expectedParamKey: 'errorId'},
      {search: `?eventId=${validUUid}`, expectedParamKey: 'errorId'},
      {search: `?node=error-${validUUid}`, expectedParamKey: 'errorId'},
      {search: `?node=span-${validUUid}`, expectedParamKey: 'errorId'},
    ])(
      'calls tracing endpoint with query param options %s',
      async ({search, expectedParamKey}) => {
        // Mock URL before hook runs
        window.history.pushState({}, '', `/some-path${search}`);

        const eapTraceMock = MockApiClient.addMockResponse({
          url: `/organizations/${organization.slug}/trace/trace-test-id/`,
          method: 'GET',
          body: [],
        });

        renderHookWithProviders(useTrace, {initialProps: {traceSlug: 'trace-test-id'}});

        await waitFor(() => {
          expect(eapTraceMock).toHaveBeenCalled();
        });

        expect(eapTraceMock).toHaveBeenCalledWith(
          `/organizations/${organization.slug}/trace/trace-test-id/`,
          expect.objectContaining({
            query: expect.objectContaining({[expectedParamKey]: validUUid}),
          })
        );
      }
    );
  });
});
