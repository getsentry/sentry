import {OrganizationFixture} from 'sentry-fixture/organization';
import {OutcomeRowFixture} from 'sentry-fixture/outcomeRow';
import {PageFiltersFixture} from 'sentry-fixture/pageFilters';

import {act, renderHookWithProviders, waitFor} from 'sentry-test/reactTestingLibrary';

import {PageFiltersStore} from 'sentry/components/pageFilters/store';
import {DiscoverDatasets} from 'sentry/utils/discover/types';

import type {OutcomeRow} from './types';
import {useDroppedDataLayer} from './useDroppedDataLayer';

const organization = OrganizationFixture({
  features: ['explore-data-fidelity-annotations'],
});

const droppedEvents = [OutcomeRowFixture({count: 10})];
const acceptedEvents = [OutcomeRowFixture({outcome: 'accepted', count: 90})];

function mockDroppedData(dropped: OutcomeRow[] = droppedEvents) {
  return MockApiClient.addMockResponse({
    url: `/organizations/${organization.slug}/events-dropped/`,
    body: {
      meta: {dataset: 'spans', start: 0, end: 0, interval: 0},
      droppedEvents: dropped,
      acceptedEvents,
    },
  });
}

describe('useDroppedDataLayer', () => {
  beforeEach(() => {
    PageFiltersStore.onInitializeUrlState(PageFiltersFixture());
  });

  it('returns the band and filter note when data was dropped', async () => {
    mockDroppedData();

    const {result} = renderHookWithProviders(
      () =>
        useDroppedDataLayer(
          {dataset: DiscoverDatasets.SPANS, interval: '1h'},
          {source: 'explore'}
        ),
      {organization}
    );

    await waitFor(() => expect(result.current.band).toBeDefined());
    expect(result.current.band).toEqual({
      dataset: DiscoverDatasets.SPANS,
      droppedEvents,
      acceptedEvents,
      onClick: expect.any(Function),
    });
    expect(result.current.filterNote).toEqual({dataset: DiscoverDatasets.SPANS});
  });

  it('reports loading until the dropped data arrives', async () => {
    mockDroppedData();

    const {result} = renderHookWithProviders(
      () =>
        useDroppedDataLayer(
          {dataset: DiscoverDatasets.SPANS, interval: '1h'},
          {source: 'explore'}
        ),
      {organization}
    );

    expect(result.current.isLoading).toBe(true);
    expect(result.current.isLoaded).toBe(false);
    await waitFor(() => expect(result.current.isLoading).toBe(false));
    expect(result.current.isLoaded).toBe(true);
    expect(result.current.band).toBeDefined();
  });

  it('does not report loading when the band is hidden', () => {
    mockDroppedData();

    const {result} = renderHookWithProviders(
      () =>
        useDroppedDataLayer(
          {dataset: DiscoverDatasets.SPANS, interval: '1h'},
          {source: 'explore', hidden: true}
        ),
      {organization}
    );

    expect(result.current.isLoading).toBe(false);
  });

  it('opens the drawer from the band', async () => {
    mockDroppedData();

    const {result, router} = renderHookWithProviders(
      () =>
        useDroppedDataLayer(
          {dataset: DiscoverDatasets.SPANS, interval: '1h'},
          {source: 'explore'}
        ),
      {organization}
    );

    await waitFor(() => expect(result.current.band).toBeDefined());
    act(() => result.current.band!.onClick!());

    await waitFor(() => expect(router.location.query.droppedData).toBe('spans'));
  });

  it('hides the band and filter note when hidden', async () => {
    const request = mockDroppedData();

    const {result} = renderHookWithProviders(
      () =>
        useDroppedDataLayer(
          {dataset: DiscoverDatasets.SPANS, interval: '1h'},
          {source: 'explore', hidden: true}
        ),
      {organization}
    );

    await waitFor(() => expect(result.current.isLoaded).toBe(true));
    expect(request).toHaveBeenCalled();
    expect(result.current.band).toBeUndefined();
    expect(result.current.filterNote).toBeUndefined();
  });

  it('draws no band when nothing significant was dropped', async () => {
    mockDroppedData([]);

    const {result} = renderHookWithProviders(
      () =>
        useDroppedDataLayer(
          {dataset: DiscoverDatasets.SPANS, interval: '1h'},
          {source: 'explore'}
        ),
      {organization}
    );

    await waitFor(() => expect(result.current.isLoaded).toBe(true));
    expect(result.current.band).toBeUndefined();
    expect(result.current.filterNote).toBeUndefined();
  });

  it('does not request dropped data when disabled', () => {
    const request = mockDroppedData();

    const {result} = renderHookWithProviders(
      () =>
        useDroppedDataLayer(
          {dataset: DiscoverDatasets.SPANS, interval: '1h'},
          {source: 'explore', enabled: false}
        ),
      {organization}
    );

    expect(request).not.toHaveBeenCalled();
    expect(result.current).toEqual({
      band: undefined,
      filterNote: undefined,
      isLoaded: false,
      isLoading: false,
      openContextDrawer: expect.any(Function),
    });
  });

  it('does not request dropped data for unsupported datasets', () => {
    const request = mockDroppedData();

    const {result} = renderHookWithProviders(
      () =>
        useDroppedDataLayer(
          {dataset: DiscoverDatasets.TRANSACTIONS, interval: '1h'},
          {source: 'explore'}
        ),
      {organization}
    );

    expect(request).not.toHaveBeenCalled();
    expect(result.current).toEqual({
      band: undefined,
      filterNote: undefined,
      isLoaded: false,
      isLoading: false,
      openContextDrawer: expect.any(Function),
    });
  });
});
