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

import type {AnnotationItem} from 'sentry/components/charts/annotations/types';
import {ANNOTATION_BAND_SERIES_ID} from 'sentry/components/charts/bands/useAnnotationBand';
import {BaseChart} from 'sentry/components/charts/baseChart';
import {ANNOTATION_MARKERS_SERIES_ID} from 'sentry/components/charts/markers/useAnnotationMarkers';
import {PageFiltersStore} from 'sentry/components/pageFilters/store';
import {trackAnalytics} from 'sentry/utils/analytics';
import {DiscoverDatasets} from 'sentry/utils/discover/types';

import {AnnotationsPanel} from './annotationsPanel';

jest.mock('sentry/utils/analytics');
jest.mock('sentry/components/charts/baseChart', () => ({BaseChart: jest.fn(() => null)}));

const organization = OrganizationFixture();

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

function annotations(items: AnnotationItem[]) {
  return {
    items,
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

  it('lists the title and description of every annotation under a count', () => {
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
    expect(screen.getByText('frontend@1.2.0')).toBeInTheDocument();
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
        items={[release]}
        counts={[{category: 'release', start: 0, count: 5}]}
        pinned={[]}
      />,
      {organization}
    );

    expect(screen.getByRole('heading', {name: '5 annotations'})).toBeInTheDocument();
  });

  it('marks pinned annotations with a pin', () => {
    render(
      <AnnotationsPanel
        dataset={DiscoverDatasets.SPANS}
        interval="1h"
        source="explore"
        {...annotations([change('pinned', 0, true), change('unpinned')])}
      />
    );

    const [pinnedRow, unpinnedRow] = within(
      screen.getByRole('table', {name: 'Annotations'})
    ).getAllByRole('row');
    expect(within(pinnedRow!).getByRole('img', {name: 'Pinned'})).toBeInTheDocument();
    expect(
      within(unpinnedRow!).queryByRole('img', {name: 'Pinned'})
    ).not.toBeInTheDocument();
  });

  it('pages through annotations 15 at a time', async () => {
    const items = Array.from({length: 16}, (_, index) =>
      change(`annotation-${index}`, index)
    );

    const {router} = render(
      <AnnotationsPanel
        dataset={DiscoverDatasets.SPANS}
        interval="1h"
        source="explore"
        {...annotations(items)}
      />
    );

    expect(screen.queryByText('annotation-0')).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', {name: 'Next'}));

    expect(router.location.query.contextPage).toBe('1');
    expect(await screen.findByText('annotation-0')).toBeInTheDocument();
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

  it('lists only the clicked stretch while the chart keeps every annotation', () => {
    setSixHourRange();

    render(
      <AnnotationsPanel
        dataset={DiscoverDatasets.SPANS}
        interval="1h"
        source="explore"
        {...annotations([
          change('inside', Date.parse('2026-01-01T02:10:00Z')),
          change('outside', Date.parse('2026-01-01T04:00:00Z')),
        ])}
      />,
      {initialRouterConfig: {location: selectedStretch}}
    );

    expect(screen.getByRole('heading', {name: '2 annotations'})).toBeInTheDocument();
    const table = screen.getByRole('table', {name: 'Annotations'});
    expect(within(table).getByRole('row', {name: /inside/})).toBeInTheDocument();
    expect(within(table).queryByRole('row', {name: /outside/})).not.toBeInTheDocument();

    const series = [jest.mocked(BaseChart).mock.calls.at(-1)![0].series].flat();
    expect(series.map(({id}: any) => id)).toContain('focus');
    const custom: any = series.find(({name}: any) => name === 'Custom');
    expect(custom.data.filter(({value: [, count]}: any) => count > 0)).toHaveLength(2);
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

  it('colors each type the same in the chart and the list, with a readable inbound filter icon', () => {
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

    const {series} = jest.mocked(BaseChart).mock.calls.at(-1)![0];
    const colorBySeries = Object.fromEntries(
      [series].flat().map(({name, color}: any) => [name, color])
    );
    const table = screen.getByRole('table', {name: 'Annotations'});
    expect(within(table).getByRole('img', {name: 'Feature flags'})).toHaveStyle({
      color: colorBySeries['Feature flags'],
    });
    expect(
      within(table).getByRole('img', {name: 'Inbound filter change'})
    ).not.toHaveStyle({color: colorBySeries['Inbound filter change']});
  });

  it('sorts annotations by kind and flips the direction', async () => {
    const {router} = render(
      <AnnotationsPanel
        dataset={DiscoverDatasets.SPANS}
        interval="1h"
        source="explore"
        {...annotations([
          change('deploy', 2),
          {
            id: 'release:frontend@1.2.0',
            kind: 'release',
            category: 'release',
            start: 1,
            title: 'frontend@1.2.0',
          },
        ])}
      />
    );

    await userEvent.click(screen.getByRole('button', {name: /Sort By/}));
    await userEvent.click(screen.getByRole('option', {name: 'Kind'}));

    expect(router.location.query.contextSort).toBe('kind');
    const table = screen.getByRole('table', {name: 'Annotations'});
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

  it('focuses the bucket of a clicked bar', () => {
    setSixHourRange();

    render(
      <AnnotationsPanel
        dataset={DiscoverDatasets.SPANS}
        interval="1h"
        source="explore"
        {...annotations([
          change('inside', Date.parse('2026-01-01T02:30:00Z')),
          change('outside', Date.parse('2026-01-01T04:00:00Z')),
        ])}
      />
    );

    const {series, onClick} = jest.mocked(BaseChart).mock.calls.at(-1)![0];
    const seriesIndex = [series].flat().findIndex(({name}: any) => name === 'Custom');
    act(() => onClick?.({seriesIndex, dataIndex: 2} as any, {} as any));

    expect(screen.getByText('inside')).toBeInTheDocument();
    expect(screen.queryByText('outside')).not.toBeInTheDocument();
  });

  it('shows when each annotation started, relative to now', () => {
    const start = Date.now() - 40 * 60 * 1000;

    render(
      <AnnotationsPanel
        dataset={DiscoverDatasets.SPANS}
        interval="1h"
        source="explore"
        {...annotations([change('deploy', start)])}
      />
    );

    const time = screen.getByText('40min ago');
    expect(time.tagName).toBe('TIME');
    expect(time).toHaveAttribute('dateTime', new Date(start).toISOString());
  });

  it('shows how long a range annotation lasted, or that it is ongoing', () => {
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

    expect(screen.getByText('for 45m')).toBeInTheDocument();
    expect(screen.getByText('Ongoing')).toBeInTheDocument();
  });

  it('links a release to its page in the selected project', () => {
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

    expect(screen.getByRole('link', {name: 'frontend@1.2.0'})).toHaveAttribute(
      'href',
      `/organizations/${organization.slug}/explore/releases/frontend%401.2.0/?project=2`
    );
    expect(screen.getAllByRole('link')).toHaveLength(1);
  });

  it('links a release without a project when all projects are selected', () => {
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

    expect(screen.getByRole('link', {name: 'frontend@1.2.0'})).toHaveAttribute(
      'href',
      `/organizations/${organization.slug}/explore/releases/frontend%401.2.0/`
    );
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
