import {OrganizationFixture} from 'sentry-fixture/organization';
import {PageFiltersFixture} from 'sentry-fixture/pageFilters';

import {act, renderHookWithProviders, waitFor} from 'sentry-test/reactTestingLibrary';

import type {TimeseriesAnnotation} from 'sentry/components/charts/annotations/timeseriesAnnotation';
import type {AnnotationKind} from 'sentry/components/charts/annotations/types';
import {PageFiltersStore} from 'sentry/components/pageFilters/store';
import {DiscoverDatasets} from 'sentry/utils/discover/types';

import {useAnnotationListRows} from './useAnnotationListRows';

const organization = OrganizationFixture({
  features: ['timeseries-annotations-usecase-feature-flag-change'],
});
const LIST_URL = `/organizations/${organization.slug}/timeseries-annotations/`;
const ALL_KINDS: AnnotationKind[] = ['release', 'flag', 'timeseriesAnnotation'];

function flagChange(id: string): TimeseriesAnnotation {
  return {
    id,
    organizationId: '1',
    projectId: null,
    environmentId: null,
    startTimestamp: '2026-01-01T02:00:00Z',
    endTimestamp: null,
    intervalType: 'point',
    annotationType: 'feature_flag_change',
    scope: 'global',
    severity: 'low',
    pinned: false,
    title: `flag ${id}`,
    description: '',
    tags: null,
    createdBy: null,
    createdByLabel: null,
    dateAdded: '2026-01-01T02:00:00Z',
    dateUpdated: '2026-01-01T02:00:00Z',
  };
}

function renderListRows({
  annotationKinds = ALL_KINDS,
  query = {},
}: {annotationKinds?: AnnotationKind[]; query?: Record<string, string>} = {}) {
  return renderHookWithProviders(
    () =>
      useAnnotationListRows({
        annotationKinds,
        dataset: DiscoverDatasets.SPANS,
        focus: null,
        interval: '1h',
      }),
    {organization, initialRouterConfig: {location: {pathname: '/', query}}}
  );
}

describe('useAnnotationListRows', () => {
  beforeEach(() => {
    MockApiClient.clearMockResponses();
    PageFiltersStore.onInitializeUrlState(
      PageFiltersFixture({datetime: {period: '14d', start: null, end: null, utc: false}})
    );
  });

  it('requests the first page of enabled types, newest and pinned first', async () => {
    const request = MockApiClient.addMockResponse({
      url: LIST_URL,
      body: {data: [flagChange('1')]},
    });

    const {result} = renderListRows();

    await waitFor(() =>
      expect(result.current.rows).toEqual([expect.objectContaining({id: 'flag:1'})])
    );
    const {query} = request.mock.calls[0][1];
    expect(query).toMatchObject({
      statsPeriod: '14d',
      scope: ['spans', 'global'],
      annotationType: ['releases', 'feature_flag_change'],
      sort: '-timestamp',
      pin: 'pinned',
      pageSize: 15,
    });
    expect(query).not.toHaveProperty('annotationCursor');
    expect(query).not.toHaveProperty('releaseCursor');
  });

  it('requests only the shown layers, the selected types and the sort', async () => {
    const request = MockApiClient.addMockResponse({url: LIST_URL, body: {data: []}});

    renderListRows({
      annotationKinds: ['release', 'flag'],
      query: {
        contextTypes: 'feature_flag_change',
        contextSort: 'kind',
        contextSortDir: 'asc',
      },
    });

    await waitFor(() => expect(request).toHaveBeenCalled());
    const {query} = request.mock.calls[0][1];
    expect(query).toMatchObject({
      annotationType: ['feature_flag_change'],
      sort: 'annotationType',
    });
  });

  it('requests nothing when no type is left to list', () => {
    const request = MockApiClient.addMockResponse({url: LIST_URL, body: {data: []}});

    const {result} = renderListRows({annotationKinds: ['timeseriesAnnotation']});

    expect(request).not.toHaveBeenCalled();
    expect(result.current.rows).toEqual([]);
  });

  it('starts over on the first page when the sort changes, and when it changes back', async () => {
    MockApiClient.addMockResponse({
      url: LIST_URL,
      body: {data: [flagChange('1')], annotationCursor: 'next-annotations'},
    });
    MockApiClient.addMockResponse({
      url: LIST_URL,
      match: [MockApiClient.matchQuery({annotationCursor: 'next-annotations'})],
      body: {data: [flagChange('2')]},
    });

    const {result, router} = renderListRows();
    await waitFor(() => expect(result.current.hasNext).toBe(true));
    act(() => result.current.goToPage(1));
    await waitFor(() => expect(result.current.hasPrevious).toBe(true));

    act(() => result.current.setSort('time', 'asc'));

    await waitFor(() => expect(router.location.query.contextSortDir).toBe('asc'));
    expect(result.current.hasPrevious).toBe(false);
    await waitFor(() =>
      expect(result.current.rows).toEqual([expect.objectContaining({id: 'flag:1'})])
    );

    act(() => result.current.setSort('time', 'desc'));

    await waitFor(() => expect(router.location.query.contextSortDir).toBeUndefined());
    expect(result.current.hasPrevious).toBe(false);
  });
});
