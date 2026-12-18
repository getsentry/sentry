import {OrganizationFixture} from 'sentry-fixture/organization';
import {PageFiltersFixture} from 'sentry-fixture/pageFilters';

import {
  act,
  render,
  screen,
  userEvent,
  waitFor,
  within,
} from 'sentry-test/reactTestingLibrary';

import type {AnnotationListRow} from 'sentry/components/charts/annotations/timeseriesAnnotation';
import type {
  AnnotationItem,
  AnnotationKind,
} from 'sentry/components/charts/annotations/types';
import {ANNOTATION_BAND_SERIES_ID} from 'sentry/components/charts/bands/useAnnotationBand';
import {BaseChart} from 'sentry/components/charts/baseChart';
import {ANNOTATION_MARKERS_SERIES_ID} from 'sentry/components/charts/markers/useAnnotationMarkers';
import {PageFiltersStore} from 'sentry/components/pageFilters/store';
import {trackAnalytics} from 'sentry/utils/analytics';
import {defined} from 'sentry/utils/defined';
import {DiscoverDatasets} from 'sentry/utils/discover/types';
import * as useDimensionsModule from 'sentry/utils/useDimensions';

import {AnnotationsPanel} from './annotationsPanel';

jest.mock('sentry/utils/analytics');
jest.mock('sentry/components/charts/baseChart', () => ({BaseChart: jest.fn(() => null)}));

const organization = OrganizationFixture();
const LIST_URL = `/organizations/${organization.slug}/timeseries-annotations/`;
const ALL_KINDS: AnnotationKind[] = ['release', 'flag', 'timeseriesAnnotation'];

const release: AnnotationItem = {
  id: 'release:frontend@1.2.0',
  kind: 'release',
  category: 'release',
  start: 0,
  title: 'frontend@1.2.0',
  description: "Release '1.2.0' created",
};

function change(id: string, start = 0, pinned = false): AnnotationItem {
  return {id, kind: 'timeseriesAnnotation', category: 'custom', start, title: id, pinned};
}

function listRow(item: AnnotationItem): AnnotationListRow {
  const timestamp = new Date(item.start).toISOString();
  return {
    id: item.id,
    organizationId: '1',
    projectId: null,
    environmentId: null,
    annotationType: item.category === 'release' ? 'releases' : item.category,
    startTimestamp: timestamp,
    endTimestamp: typeof item.end === 'number' ? new Date(item.end).toISOString() : null,
    intervalType: defined(item.end) ? 'range' : 'point',
    scope: 'global',
    severity: 'low',
    pinned: item.pinned ?? false,
    title: item.title,
    description: item.description ?? '',
    tags: null,
    createdBy: null,
    createdByLabel: null,
    dateAdded: timestamp,
    dateUpdated: timestamp,
  } as AnnotationListRow;
}

function mockList(items: AnnotationItem[], query?: Record<string, string | string[]>) {
  return MockApiClient.addMockResponse({
    url: LIST_URL,
    ...(query ? {match: [MockApiClient.matchQuery(query)]} : {}),
    body: {data: items.map(listRow)},
  });
}

function annotations(items: AnnotationItem[]) {
  mockList(items);
  return {
    annotationKinds: ALL_KINDS,
    counts: items.map(({category, start}) => ({category, start, count: 1})),
    pinned: items.filter(item => item.pinned),
  };
}

function setSixHourRange() {
  PageFiltersStore.onInitializeUrlState(
    PageFiltersFixture({
      datetime: {
        start: '2026-01-01T00:00:00Z',
        end: '2026-01-01T06:00:00Z',
        period: null,
        utc: true,
      },
    })
  );
}

const selectedStretch = {
  pathname: '/',
  query: {
    contextStart: String(Date.parse('2026-01-01T02:00:00Z')),
    contextEnd: String(Date.parse('2026-01-01T03:00:00Z')),
  },
};

describe('AnnotationsPanel', () => {
  beforeEach(() => {
    PageFiltersStore.reset();
  });

  afterEach(() => {
    jest.restoreAllMocks();
  });

  it('lists the title and description of every annotation under a count', async () => {
    render(
      <AnnotationsPanel
        dataset={DiscoverDatasets.SPANS}
        interval="1h"
        source="explore"
        {...annotations([
          release,
          {
            id: 'flag:1',
            kind: 'flag',
            category: 'feature_flag_change',
            start: 0,
            title: 'new-checkout updated',
            description: 'Roll out to 10% of users',
          },
          {...change('Delayed ingestion'), description: 'Delayed ingestion'},
        ])}
      />,
      {organization}
    );

    expect(screen.getByRole('heading', {name: '3 annotations'})).toBeInTheDocument();
    expect(
      screen.getByText('Your releases, flag changes, and filters are listed below.')
    ).toBeInTheDocument();
    expect(await screen.findByText('frontend@1.2.0')).toBeInTheDocument();
    expect(screen.getByText("Release '1.2.0' created")).toBeInTheDocument();
    expect(screen.getByText('new-checkout updated')).toBeInTheDocument();
    expect(screen.getByText('Roll out to 10% of users')).toBeInTheDocument();
    expect(screen.getByText('Delayed ingestion')).toBeInTheDocument();
  });

  it('counts annotations from the stats, not the listed rows', () => {
    render(
      <AnnotationsPanel
        dataset={DiscoverDatasets.SPANS}
        interval="1h"
        source="explore"
        {...annotations([release])}
        counts={[{category: 'release', start: 0, count: 5}]}
      />,
      {organization}
    );

    expect(screen.getByRole('heading', {name: '5 annotations'})).toBeInTheDocument();
  });

  it('marks pinned annotations with a pin', async () => {
    render(
      <AnnotationsPanel
        dataset={DiscoverDatasets.SPANS}
        interval="1h"
        source="explore"
        {...annotations([change('pinned', 0, true), change('unpinned')])}
      />
    );

    const [pinnedRow, unpinnedRow] = within(
      await screen.findByRole('table', {name: 'Annotations'})
    ).getAllByRole('row');
    expect(within(pinnedRow!).getByRole('img', {name: 'Pinned'})).toBeInTheDocument();
    expect(
      within(unpinnedRow!).queryByRole('img', {name: 'Pinned'})
    ).not.toBeInTheDocument();
  });

  it('pages forward with the server cursors and back again', async () => {
    const firstPage = change('first page');
    const secondPage = change('second page');
    const props = annotations([firstPage]);
    MockApiClient.addMockResponse({
      url: LIST_URL,
      body: {data: [listRow(firstPage)], releaseCursor: 'next-releases'},
    });
    let loadSecondPage!: () => void;
    const nextPageRequest = MockApiClient.addMockResponse({
      url: LIST_URL,
      match: [MockApiClient.matchQuery({releaseCursor: 'next-releases'})],
      body: {data: [listRow(secondPage)]},
      asyncDelay: new Promise<void>(resolve => {
        loadSecondPage = resolve;
      }),
    });

    render(
      <AnnotationsPanel
        dataset={DiscoverDatasets.SPANS}
        interval="1h"
        source="explore"
        {...props}
      />
    );

    expect(await screen.findByText('first page')).toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'Previous'})).toBeDisabled();
    await userEvent.click(screen.getByRole('button', {name: 'Next'}));

    // The first page stays, faded, until the next one arrives
    expect(screen.getByRole('table', {name: 'Annotations'})).toHaveAttribute(
      'aria-busy',
      'true'
    );
    expect(screen.getByText('first page')).toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'Previous'})).toBeDisabled();
    act(() => loadSecondPage());

    expect(await screen.findByText('second page')).toBeInTheDocument();
    // A missing cursor means that source is finished, so it isn't sent back
    expect(nextPageRequest.mock.calls[0][1].query).not.toHaveProperty('annotationCursor');
    expect(screen.getByRole('button', {name: 'Next'})).toBeDisabled();
    expect(trackAnalytics).toHaveBeenLastCalledWith(
      'explore.chart_context.annotation_page_changed',
      expect.objectContaining({direction: 'next', page: 2, focused: false})
    );

    await userEvent.click(screen.getByRole('button', {name: 'Previous'}));

    expect(await screen.findByText('first page')).toBeInTheDocument();
    expect(trackAnalytics).toHaveBeenLastCalledWith(
      'explore.chart_context.annotation_page_changed',
      expect.objectContaining({direction: 'previous', page: 1, focused: false})
    );
  });

  it('keeps Previous when Next lands on an empty page', async () => {
    const props = annotations([change('first page')]);
    MockApiClient.addMockResponse({
      url: LIST_URL,
      body: {data: [listRow(change('first page'))], releaseCursor: 'next-releases'},
    });
    mockList([], {releaseCursor: 'next-releases'});

    render(
      <AnnotationsPanel
        dataset={DiscoverDatasets.SPANS}
        interval="1h"
        source="explore"
        {...props}
      />
    );

    await userEvent.click(await screen.findByRole('button', {name: 'Next'}));
    expect(await screen.findByText('No more annotations.')).toBeInTheDocument();
    expect(screen.queryByText('first page')).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', {name: 'Previous'}));

    expect(await screen.findByText('first page')).toBeInTheDocument();
  });

  it('labels the type and sort controls', () => {
    render(
      <AnnotationsPanel
        dataset={DiscoverDatasets.SPANS}
        interval="1h"
        source="explore"
        {...annotations([change('deploy')])}
      />
    );

    expect(screen.getByRole('button', {name: 'Annotation types'})).toHaveTextContent(
      'All'
    );
    expect(screen.getByRole('button', {name: /^Sort By/})).toBeInTheDocument();
  });

  it('selects only the clicked type', async () => {
    const {router} = render(
      <AnnotationsPanel
        dataset={DiscoverDatasets.SPANS}
        interval="1h"
        source="explore"
        {...annotations([release, change('deploy'), change('rollback')])}
      />
    );

    await userEvent.click(screen.getByRole('button', {name: 'Annotation types'}));
    await userEvent.click(
      within(screen.getByRole('grid')).getByRole('row', {name: /Custom/})
    );

    expect(router.location.query.contextTypes).toBe('custom');
    expect(trackAnalytics).toHaveBeenCalledWith(
      'explore.chart_context.annotation_types_changed',
      expect.objectContaining({categories: ['custom']})
    );
  });

  it('toggles a type with its checkbox', async () => {
    const {router} = render(
      <AnnotationsPanel
        dataset={DiscoverDatasets.SPANS}
        interval="1h"
        source="explore"
        {...annotations([
          release,
          change('deploy'),
          {...change('outage'), category: 'infrastructure_change'},
        ])}
      />,
      {initialRouterConfig: {location: {pathname: '/', query: {contextTypes: 'release'}}}}
    );

    await userEvent.click(screen.getByRole('button', {name: 'Annotation types'}));
    await userEvent.click(screen.getByRole('checkbox', {name: 'Select Custom'}));
    await userEvent.click(screen.getByRole('button', {name: 'Apply'}));

    expect(router.location.query.contextTypes).toBe('release,custom');
  });

  it('hides a type from the chart, list and type menu with its legend item', async () => {
    // Wide enough for every legend item, which jsdom gives no width
    jest
      .spyOn(useDimensionsModule, 'useDimensions')
      .mockReturnValue({ref: jest.fn(), width: 1000, height: 24});
    const props = annotations([release, change('deploy')]);
    mockList([release], {annotationType: ['releases']});

    const {router} = render(
      <AnnotationsPanel
        dataset={DiscoverDatasets.SPANS}
        interval="1h"
        source="explore"
        {...props}
      />
    );

    await userEvent.click(screen.getByRole('button', {name: 'Toggle Custom'}));

    expect(router.location.query.contextTypes).toBe('release');
    expect(trackAnalytics).toHaveBeenCalledWith(
      'explore.chart_context.annotation_types_changed',
      expect.objectContaining({categories: ['release']})
    );
    expect(screen.getByRole('checkbox', {name: 'Custom'})).not.toBeChecked();
    expect(screen.getByRole('button', {name: 'Annotation types'})).toHaveTextContent(
      'Release'
    );
    await waitFor(() =>
      expect(
        within(screen.getByRole('table', {name: 'Annotations'})).queryByRole('row', {
          name: /deploy/,
        })
      ).not.toBeInTheDocument()
    );
    expect(screen.getByRole('row', {name: /frontend@1\.2\.0/})).toBeInTheDocument();
    const series = [jest.mocked(BaseChart).mock.calls.at(-1)![0].series].flat();
    expect(series.map(({name}: any) => name)).not.toContain('Custom');
  });

  it('shows no types once the last legend item is unchecked', async () => {
    jest
      .spyOn(useDimensionsModule, 'useDimensions')
      .mockReturnValue({ref: jest.fn(), width: 1000, height: 24});

    const {router} = render(
      <AnnotationsPanel
        dataset={DiscoverDatasets.SPANS}
        interval="1h"
        source="explore"
        {...annotations([release])}
      />
    );

    expect(await screen.findByText('frontend@1.2.0')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', {name: 'Toggle Release'}));

    expect(router.location.query.contextTypes).toBe('');
    expect(screen.getByRole('checkbox', {name: 'Release'})).not.toBeChecked();
    expect(screen.getByRole('button', {name: 'Annotation types'})).toHaveTextContent(
      'None'
    );
    // Once above the empty chart, once above the empty list
    expect(screen.getAllByText('No annotation types selected.')).toHaveLength(2);
    expect(screen.getByRole('table', {name: 'Annotations'})).toHaveAttribute(
      'aria-busy',
      'false'
    );

    await userEvent.click(screen.getByRole('button', {name: 'Show all types'}));

    expect(router.location.query.contextTypes).toBeUndefined();
    expect(await screen.findByText('frontend@1.2.0')).toBeInTheDocument();
  });

  it('resets a type filter with no annotations in range', async () => {
    const {router} = render(
      <AnnotationsPanel
        dataset={DiscoverDatasets.SPANS}
        interval="1h"
        source="explore"
        {...annotations([release])}
      />,
      {initialRouterConfig: {location: {pathname: '/', query: {contextTypes: 'custom'}}}}
    );

    await userEvent.click(screen.getByRole('button', {name: 'Annotation types'}));
    await userEvent.click(screen.getByRole('button', {name: 'Reset'}));

    expect(router.location.query.contextTypes).toBeUndefined();
  });

  it('offers to show all types when the selected types have no annotations', async () => {
    const props = annotations([release]);
    mockList([]);

    const {router} = render(
      <AnnotationsPanel
        dataset={DiscoverDatasets.SPANS}
        interval="1h"
        source="explore"
        {...props}
      />,
      {initialRouterConfig: {location: {pathname: '/', query: {contextTypes: 'custom'}}}}
    );

    expect(
      await screen.findByText('No annotations match these types.')
    ).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', {name: 'Show all types'}));

    expect(router.location.query.contextTypes).toBeUndefined();
  });

  it('offers to show all types when none of the selected types can be listed', async () => {
    const listRequest = mockList([release]);

    const {router} = render(
      <AnnotationsPanel
        dataset={DiscoverDatasets.SPANS}
        interval="1h"
        source="explore"
        {...annotations([release])}
        annotationKinds={['release']}
      />,
      {initialRouterConfig: {location: {pathname: '/', query: {contextTypes: 'custom'}}}}
    );

    expect(
      await screen.findByText('No annotations match these types.')
    ).toBeInTheDocument();
    expect(listRequest).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole('button', {name: 'Show all types'}));

    expect(router.location.query.contextTypes).toBeUndefined();
    expect(await screen.findByText('frontend@1.2.0')).toBeInTheDocument();
  });

  it('keeps the type filter when the menu closes unchanged', async () => {
    setSixHourRange();

    const {router} = render(
      <AnnotationsPanel
        dataset={DiscoverDatasets.SPANS}
        interval="1h"
        source="explore"
        {...annotations([
          change('deploy', Date.parse('2026-01-01T02:10:00Z')),
          {
            ...change('outage', Date.parse('2026-01-01T04:00:00Z')),
            category: 'infrastructure_change',
          },
        ])}
      />,
      {
        initialRouterConfig: {
          location: {
            ...selectedStretch,
            query: {...selectedStretch.query, contextTypes: 'custom'},
          },
        },
      }
    );

    await userEvent.click(screen.getByRole('button', {name: 'Annotation types'}));
    await userEvent.click(document.body);

    expect(router.location.query.contextTypes).toBe('custom');
  });

  it('lists only the clicked stretch while the chart keeps every annotation', async () => {
    setSixHourRange();
    const inside = change('inside', Date.parse('2026-01-01T02:10:00Z'));
    const props = annotations([
      inside,
      change('outside', Date.parse('2026-01-01T04:00:00Z')),
    ]);
    mockList([inside], {start: '2026-01-01T02:00:00', end: '2026-01-01T03:00:00'});

    render(
      <AnnotationsPanel
        dataset={DiscoverDatasets.SPANS}
        interval="1h"
        source="explore"
        {...props}
      />,
      {initialRouterConfig: {location: selectedStretch}}
    );

    expect(screen.getByRole('heading', {name: '2 annotations'})).toBeInTheDocument();
    const table = await screen.findByRole('table', {name: 'Annotations'});
    expect(within(table).getByRole('row', {name: /inside/})).toBeInTheDocument();
    expect(within(table).queryByRole('row', {name: /outside/})).not.toBeInTheDocument();

    const series = [jest.mocked(BaseChart).mock.calls.at(-1)![0].series].flat();
    expect(series.map(({id}: any) => id)).toContain('focus');
    const custom: any = series.find(({name}: any) => name === 'Custom');
    expect(custom.data.filter(({value: [, count]}: any) => count > 0)).toHaveLength(2);
  });

  it('offers to clear the selected stretch when it has no annotations', async () => {
    setSixHourRange();
    const props = annotations([change('outside', Date.parse('2026-01-01T04:00:00Z'))]);
    mockList([], {start: '2026-01-01T02:00:00', end: '2026-01-01T03:00:00'});

    const {router} = render(
      <AnnotationsPanel
        dataset={DiscoverDatasets.SPANS}
        interval="1h"
        source="explore"
        {...props}
      />,
      {initialRouterConfig: {location: selectedStretch}}
    );

    expect(
      await screen.findByText('No annotations in the selected stretch.')
    ).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', {name: 'Clear selection'}));

    expect(router.location.query.contextStart).toBeUndefined();
    expect(router.location.query.contextEnd).toBeUndefined();
    expect(await screen.findByText('outside')).toBeInTheDocument();
  });

  it('counts only the clicked stretch in the type selector', async () => {
    setSixHourRange();

    render(
      <AnnotationsPanel
        dataset={DiscoverDatasets.SPANS}
        interval="1h"
        source="explore"
        {...annotations([
          change('deploy', Date.parse('2026-01-01T02:10:00Z')),
          change('rollback', Date.parse('2026-01-01T02:20:00Z')),
          {
            ...change('outage', Date.parse('2026-01-01T04:00:00Z')),
            category: 'infrastructure_change',
          },
        ])}
      />,
      {initialRouterConfig: {location: selectedStretch}}
    );

    await userEvent.click(screen.getByRole('button', {name: 'Annotation types'}));

    expect(
      within(screen.getByRole('grid')).getByRole('row', {name: /Custom/})
    ).toHaveTextContent('2');
    expect(
      within(screen.getByRole('grid')).queryByRole('row', {name: /Infrastructure change/})
    ).not.toBeInTheDocument();
  });

  it('draws a marker for pinned annotations in the chart, without a band', () => {
    render(
      <AnnotationsPanel
        dataset={DiscoverDatasets.SPANS}
        interval="1h"
        source="explore"
        {...annotations([
          change('outage', Date.now() - 60 * 60 * 1000, true),
          change('deploy'),
        ])}
      />
    );

    const {series} = jest.mocked(BaseChart).mock.calls.at(-1)![0];
    const seriesIds = [series].flat().map(({id}: any) => id);
    expect(seriesIds).toContain(ANNOTATION_MARKERS_SERIES_ID);
    expect(seriesIds).not.toContain(ANNOTATION_BAND_SERIES_ID);
  });

  it('colors each type the same in the chart and the list', async () => {
    render(
      <AnnotationsPanel
        dataset={DiscoverDatasets.SPANS}
        interval="1h"
        source="explore"
        {...annotations([
          {...change('flag'), category: 'feature_flag_change'},
          {...change('filter'), category: 'inbound_filter_change'},
        ])}
      />
    );

    const table = await screen.findByRole('table', {name: 'Annotations'});
    const {series} = jest.mocked(BaseChart).mock.calls.at(-1)![0];
    const colorBySeries = Object.fromEntries(
      [series].flat().map(({name, color}: any) => [name, color])
    );
    expect(within(table).getByRole('img', {name: 'Feature flags'})).toHaveStyle({
      color: colorBySeries['Feature flags'],
    });
    expect(within(table).getByRole('img', {name: 'Inbound filter change'})).toHaveStyle({
      color: colorBySeries['Inbound filter change'],
    });
  });

  it('sorts annotations by kind and flips the direction', async () => {
    const deploy = change('deploy', 2);
    const props = annotations([deploy, release]);
    mockList([release, deploy], {sort: '-annotationType'});
    mockList([deploy, release], {sort: 'annotationType'});

    const {router} = render(
      <AnnotationsPanel
        dataset={DiscoverDatasets.SPANS}
        interval="1h"
        source="explore"
        {...props}
      />
    );

    await userEvent.click(screen.getByRole('button', {name: /Sort By/}));
    await userEvent.click(screen.getByRole('option', {name: 'Kind'}));

    expect(router.location.query.contextSort).toBe('kind');
    const table = await screen.findByRole('table', {name: 'Annotations'});
    await waitFor(() =>
      expect(within(table).getAllByRole('row')[0]).toHaveTextContent('frontend@1.2.0')
    );

    await userEvent.click(screen.getByRole('button', {name: 'Sort ascending'}));

    expect(router.location.query.contextSortDir).toBe('asc');
    await waitFor(() =>
      expect(within(table).getAllByRole('row')[0]).toHaveTextContent('deploy')
    );
    expect(trackAnalytics).toHaveBeenLastCalledWith(
      'explore.chart_context.annotation_sort_changed',
      expect.objectContaining({sort: 'kind', direction: 'asc'})
    );
  });

  it('focuses the bucket of a clicked bar', async () => {
    setSixHourRange();
    const inside = change('inside', Date.parse('2026-01-01T02:30:00Z'));
    const props = annotations([
      inside,
      change('outside', Date.parse('2026-01-01T04:00:00Z')),
    ]);
    mockList([inside], {start: '2026-01-01T02:00:00', end: '2026-01-01T03:00:00'});

    render(
      <AnnotationsPanel
        dataset={DiscoverDatasets.SPANS}
        interval="1h"
        source="explore"
        {...props}
      />
    );

    expect(await screen.findByText('outside')).toBeInTheDocument();
    const {series, onClick} = jest.mocked(BaseChart).mock.calls.at(-1)![0];
    const seriesIndex = [series].flat().findIndex(({name}: any) => name === 'Custom');
    act(() => onClick?.({seriesIndex, dataIndex: 2} as any, {} as any));

    await waitFor(() => expect(screen.queryByText('outside')).not.toBeInTheDocument());
    expect(screen.getByText('inside')).toBeInTheDocument();
  });

  it('shows when each annotation started, relative to now', async () => {
    const start = Date.now() - 40 * 60 * 1000;

    render(
      <AnnotationsPanel
        dataset={DiscoverDatasets.SPANS}
        interval="1h"
        source="explore"
        {...annotations([change('deploy', start)])}
      />
    );

    const time = await screen.findByText('40min ago');
    expect(time.tagName).toBe('TIME');
    expect(time).toHaveAttribute('dateTime', new Date(start).toISOString());
  });

  it('shows how long a range annotation lasted, or that it is ongoing', async () => {
    render(
      <AnnotationsPanel
        dataset={DiscoverDatasets.SPANS}
        interval="1h"
        source="explore"
        {...annotations([
          {...change('incident'), end: 45 * 60 * 1000},
          {...change('outage', 1), end: 'ongoing'},
        ])}
      />
    );

    expect(await screen.findByText('for 45m')).toBeInTheDocument();
    expect(screen.getByText('Ongoing')).toBeInTheDocument();
  });

  it('links a release to its page in the selected project', async () => {
    PageFiltersStore.onInitializeUrlState(PageFiltersFixture({projects: [2]}));

    render(
      <AnnotationsPanel
        dataset={DiscoverDatasets.SPANS}
        interval="1h"
        source="explore"
        {...annotations([release, change('deploy')])}
      />,
      {organization}
    );

    expect(await screen.findByRole('link', {name: 'frontend@1.2.0'})).toHaveAttribute(
      'href',
      `/organizations/${organization.slug}/explore/releases/frontend%401.2.0/?project=2`
    );
    expect(screen.getAllByRole('link')).toHaveLength(1);
  });

  it('tracks a click on a release link with the page and focus it was on', async () => {
    setSixHourRange();
    const {router} = render(
      <AnnotationsPanel
        dataset={DiscoverDatasets.SPANS}
        interval="1h"
        source="explore"
        {...annotations([release])}
      />,
      {organization, initialRouterConfig: {location: selectedStretch}}
    );

    await userEvent.click(await screen.findByRole('link', {name: 'frontend@1.2.0'}));

    expect(router.location.pathname).toBe(
      `/organizations/${organization.slug}/explore/releases/frontend%401.2.0/`
    );
    expect(trackAnalytics).toHaveBeenCalledWith(
      'explore.chart_context.annotation_release_clicked',
      {
        organization,
        dataset: DiscoverDatasets.SPANS,
        source: 'explore',
        page: 1,
        focused: true,
      }
    );
  });

  it('links a release without a project when all projects are selected', async () => {
    PageFiltersStore.onInitializeUrlState(PageFiltersFixture({projects: [-1]}));

    render(
      <AnnotationsPanel
        dataset={DiscoverDatasets.SPANS}
        interval="1h"
        source="explore"
        {...annotations([release])}
      />,
      {organization}
    );

    expect(await screen.findByRole('link', {name: 'frontend@1.2.0'})).toHaveAttribute(
      'href',
      `/organizations/${organization.slug}/explore/releases/frontend%401.2.0/`
    );
  });

  it('shows a spinner while the list loads', async () => {
    render(
      <AnnotationsPanel
        dataset={DiscoverDatasets.SPANS}
        interval="1h"
        source="explore"
        {...annotations([release])}
      />
    );

    expect(screen.getByTestId('loading-indicator')).toBeInTheDocument();
    expect(await screen.findByText('frontend@1.2.0')).toBeInTheDocument();
    expect(screen.queryByTestId('loading-indicator')).not.toBeInTheDocument();
  });

  it('shows a spinner instead of the chart and list while the stats load', () => {
    render(
      <AnnotationsPanel
        dataset={DiscoverDatasets.SPANS}
        interval="1h"
        source="explore"
        {...annotations([])}
        isLoading
      />
    );

    expect(screen.getByTestId('loading-indicator')).toBeInTheDocument();
    expect(screen.queryByText('No annotations')).not.toBeInTheDocument();
  });

  it('shows an error with retry when the stats fail', async () => {
    const onRetry = jest.fn();
    render(
      <AnnotationsPanel
        dataset={DiscoverDatasets.SPANS}
        interval="1h"
        source="explore"
        {...annotations([])}
        isError
        onRetry={onRetry}
      />
    );

    expect(
      screen.getByText('There was an error loading annotations.')
    ).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', {name: 'Retry'}));
    expect(onRetry).toHaveBeenCalled();
  });

  it('says when there are no annotations', () => {
    render(
      <AnnotationsPanel
        dataset={DiscoverDatasets.SPANS}
        interval="1h"
        source="explore"
        {...annotations([])}
      />
    );

    expect(screen.getByText('No annotations')).toBeInTheDocument();
  });
});
