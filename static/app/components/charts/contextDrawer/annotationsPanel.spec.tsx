import {CommitAuthorFixture} from 'sentry-fixture/commitAuthor';
import {DeployFixture} from 'sentry-fixture/deploy';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {PageFiltersFixture} from 'sentry-fixture/pageFilters';
import {ReleaseFixture} from 'sentry-fixture/release';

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
};

function change(id: string, start = 0, pinned = false): AnnotationItem {
  return {id, kind: 'timeseriesAnnotation', category: 'custom', start, title: id, pinned};
}

describe('AnnotationsPanel', () => {
  beforeEach(() => {
    PageFiltersStore.reset();
  });

  it('lists every annotation under a count', async () => {
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/releases/`,
      body: [],
    });

    render(
      <AnnotationsPanel
        dataset={DiscoverDatasets.SPANS}
        interval="1h"
        source="explore"
        items={[
          release,
          {
            id: 'flag:1',
            kind: 'flag',
            category: 'feature_flag_change',
            start: 0,
            title: 'new-checkout',
            action: 'updated',
          },
          {...change('Delayed ingestion'), category: 'sentry_outage'},
        ]}
      />,
      {organization}
    );

    expect(screen.getByRole('heading', {name: '3 annotations'})).toBeInTheDocument();
    expect(
      screen.getByText('Your releases, flag changes, and filters are listed below.')
    ).toBeInTheDocument();
    expect(await screen.findByText("Release '1.2.0'")).toBeInTheDocument();
    expect(screen.getByText('new-checkout')).toBeInTheDocument();
    expect(screen.getByText('Updated')).toBeInTheDocument();
    expect(screen.getByRole('img', {name: 'Sentry outage'})).toBeInTheDocument();
  });

  it('describes releases with their details', async () => {
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/releases/`,
      match: [
        MockApiClient.matchQuery({
          query: 'release:[frontend@1.2.0]',
          per_page: 1,
          status: '',
        }),
      ],
      body: [
        ReleaseFixture({
          version: 'frontend@1.2.0',
          lastDeploy: DeployFixture({environment: 'control'}),
          commitCount: 4,
          authors: [CommitAuthorFixture()],
        }),
      ],
    });

    render(
      <AnnotationsPanel
        dataset={DiscoverDatasets.SPANS}
        interval="1h"
        source="explore"
        items={[release]}
      />,
      {organization}
    );

    expect(
      await screen.findByText(
        "Release '1.2.0' deployed to control: 4 commits by 1 author"
      )
    ).toBeInTheDocument();
  });

  it('marks pinned annotations with a pin', () => {
    render(
      <AnnotationsPanel
        dataset={DiscoverDatasets.SPANS}
        interval="1h"
        source="explore"
        items={[change('pinned', 0, true), change('unpinned')]}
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
        items={items}
      />
    );

    expect(screen.queryByText('annotation-0')).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', {name: 'Next'}));

    expect(router.location.query.contextPage).toBe('1');
    expect(await screen.findByText('annotation-0')).toBeInTheDocument();
  });

  it('filters annotations by type', async () => {
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/releases/`,
      body: [],
    });

    const {router} = render(
      <AnnotationsPanel
        dataset={DiscoverDatasets.SPANS}
        interval="1h"
        source="explore"
        items={[
          {
            id: 'release:frontend@1.2.0',
            kind: 'release',
            category: 'release',
            start: 0,
            title: 'frontend@1.2.0',
          },
          change('deploy'),
          change('rollback'),
        ]}
      />
    );

    await userEvent.click(screen.getByRole('button', {name: 'All Annotations'}));
    await userEvent.click(screen.getByRole('option', {name: /Custom/}));

    expect(router.location.query.contextTypes).toBe('release');
    expect(
      await screen.findByRole('heading', {name: '1 annotation'})
    ).toBeInTheDocument();
    expect(screen.queryByText('deploy')).not.toBeInTheDocument();
    expect(trackAnalytics).toHaveBeenCalledWith(
      'explore.chart_context.annotation_types_changed',
      expect.objectContaining({categories: ['release']})
    );
  });

  it('highlights the clicked stretch in the chart and still lists every annotation', () => {
    const hour = 60 * 60 * 1000;
    const start = Date.now() - 3 * hour;
    const end = start + hour;
    render(
      <AnnotationsPanel
        dataset={DiscoverDatasets.SPANS}
        interval="1h"
        source="explore"
        items={[change('before'), change('inside', start), change('after', end)]}
      />,
      {
        initialRouterConfig: {
          location: {
            pathname: '/',
            query: {contextStart: String(start), contextEnd: String(end)},
          },
        },
      }
    );

    const {series} = jest.mocked(BaseChart).mock.calls.at(-1)![0];
    expect([series].flat().map(({id}: any) => id)).toContain('focus');
    expect(screen.getByRole('heading', {name: '3 annotations'})).toBeInTheDocument();
  });

  it('draws a marker for pinned annotations in the chart, without a band', () => {
    render(
      <AnnotationsPanel
        dataset={DiscoverDatasets.SPANS}
        interval="1h"
        source="explore"
        items={[change('outage', Date.now() - 60 * 60 * 1000, true), change('deploy')]}
      />
    );

    const {series} = jest.mocked(BaseChart).mock.calls.at(-1)![0];
    const seriesIds = [series].flat().map(({id}: any) => id);
    expect(seriesIds).toContain(ANNOTATION_MARKERS_SERIES_ID);
    expect(seriesIds).not.toContain(ANNOTATION_BAND_SERIES_ID);
  });

  it('colors each type the same in the chart and the list', () => {
    render(
      <AnnotationsPanel
        dataset={DiscoverDatasets.SPANS}
        interval="1h"
        source="explore"
        items={[
          {...change('Delayed ingestion'), category: 'sentry_outage'},
          change('deploy'),
        ]}
      />
    );

    const {series} = jest.mocked(BaseChart).mock.calls.at(-1)![0];
    const colorBySeries = Object.fromEntries(
      [series].flat().map(({name, color}: any) => [name, color])
    );
    const table = screen.getByRole('table', {name: 'Annotations'});
    expect(within(table).getByRole('img', {name: 'Sentry outage'})).toHaveStyle({
      color: colorBySeries['Sentry outage'],
    });
    expect(within(table).getByRole('img', {name: 'Custom'})).toHaveStyle({
      color: colorBySeries.Custom,
    });
    expect(colorBySeries['Sentry outage']).not.toEqual(colorBySeries.Custom);
  });

  it('says when no types are selected', async () => {
    render(
      <AnnotationsPanel
        dataset={DiscoverDatasets.SPANS}
        interval="1h"
        source="explore"
        items={[change('deploy')]}
      />
    );

    await userEvent.click(screen.getByRole('button', {name: 'All Annotations'}));
    await userEvent.click(screen.getByRole('option', {name: /Custom/}));

    expect(await screen.findByText('No annotation types selected.')).toBeInTheDocument();
    expect(screen.queryByRole('table', {name: 'Annotations'})).not.toBeInTheDocument();
  });

  it('sorts annotations by kind and flips the direction', async () => {
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/releases/`,
      body: [],
    });

    const {router} = render(
      <AnnotationsPanel
        dataset={DiscoverDatasets.SPANS}
        interval="1h"
        source="explore"
        items={[
          change('deploy', 2),
          {
            id: 'release:frontend@1.2.0',
            kind: 'release',
            category: 'release',
            start: 1,
            title: 'frontend@1.2.0',
          },
        ]}
      />
    );

    await userEvent.click(screen.getByRole('button', {name: /Sort by/}));
    await userEvent.click(screen.getByRole('option', {name: 'Kind'}));

    expect(router.location.query.contextSort).toBe('kind');
    const table = screen.getByRole('table', {name: 'Annotations'});
    await waitFor(() =>
      expect(within(table).getAllByRole('row')[0]).toHaveTextContent("Release '1.2.0'")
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

  it('shades the bucket of a hovered or focused row in the chart', async () => {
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

    render(
      <AnnotationsPanel
        dataset={DiscoverDatasets.SPANS}
        interval="1h"
        source="explore"
        items={[change('deploy', Date.parse('2026-01-01T02:30:00Z'))]}
      />
    );

    const hoverArea = () =>
      [jest.mocked(BaseChart).mock.calls.at(-1)![0].series]
        .flat()
        .find(({id}: any) => id === 'hover');
    const row = within(screen.getByRole('table', {name: 'Annotations'})).getByRole('row');

    await userEvent.hover(row);
    expect(hoverArea()?.data).toEqual([[Date.parse('2026-01-01T02:00:00Z')]]);

    await userEvent.unhover(row);
    expect(hoverArea()).toBeUndefined();

    act(() => row.focus());
    expect(hoverArea()?.data).toEqual([[Date.parse('2026-01-01T02:00:00Z')]]);
  });

  it('marks the annotations in the clicked stretch', () => {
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

    render(
      <AnnotationsPanel
        dataset={DiscoverDatasets.SPANS}
        interval="1h"
        source="explore"
        items={[
          change('inside', Date.parse('2026-01-01T02:10:00Z')),
          change('outside', Date.parse('2026-01-01T04:00:00Z')),
        ]}
      />,
      {
        initialRouterConfig: {
          location: {
            pathname: '/',
            query: {
              contextStart: String(Date.parse('2026-01-01T02:00:00Z')),
              contextEnd: String(Date.parse('2026-01-01T03:00:00Z')),
            },
          },
        },
      }
    );

    const table = screen.getByRole('table', {name: 'Annotations'});
    expect(within(table).getByRole('row', {name: /inside/})).toHaveAttribute(
      'data-selected'
    );
    expect(within(table).getByRole('row', {name: /outside/})).not.toHaveAttribute(
      'data-selected'
    );
  });

  it('focuses the bucket of a clicked bar', () => {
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

    render(
      <AnnotationsPanel
        dataset={DiscoverDatasets.SPANS}
        interval="1h"
        source="explore"
        items={[
          change('inside', Date.parse('2026-01-01T02:30:00Z')),
          change('outside', Date.parse('2026-01-01T04:00:00Z')),
        ]}
      />
    );

    const {series, onClick} = jest.mocked(BaseChart).mock.calls.at(-1)![0];
    const seriesIndex = [series].flat().findIndex(({name}: any) => name === 'Custom');
    act(() => onClick?.({seriesIndex, dataIndex: 2} as any, {} as any));

    const table = screen.getByRole('table', {name: 'Annotations'});
    expect(within(table).getByRole('row', {name: /inside/})).toHaveAttribute(
      'data-selected'
    );
    expect(within(table).getByRole('row', {name: /outside/})).not.toHaveAttribute(
      'data-selected'
    );
  });

  it('says when there are no annotations', () => {
    render(
      <AnnotationsPanel
        dataset={DiscoverDatasets.SPANS}
        interval="1h"
        source="explore"
        items={[]}
      />
    );

    expect(screen.getByText('No annotations')).toBeInTheDocument();
  });
});
