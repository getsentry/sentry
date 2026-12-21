import {Fragment} from 'react';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {OutcomeRowFixture} from 'sentry-fixture/outcomeRow';
import {PageFiltersFixture} from 'sentry-fixture/pageFilters';

import {
  act,
  render,
  screen,
  userEvent,
  waitFor,
  waitForDrawerToHide,
  within,
} from 'sentry-test/reactTestingLibrary';

import {Button} from '@sentry/scraps/button';
import {GlobalDrawer} from '@sentry/scraps/drawer';
import {PictureInPictureProvider} from '@sentry/scraps/pictureInPicture';

import type {
  AnnotationListRow,
  TimeseriesAnnotation,
} from 'sentry/components/charts/annotations/timeseriesAnnotation';
import type {AnnotationKind} from 'sentry/components/charts/annotations/types';
import {PageFiltersStore} from 'sentry/components/pageFilters/store';
import {trackAnalytics} from 'sentry/utils/analytics';
import {DiscoverDatasets} from 'sentry/utils/discover/types';
import {SeerExplorerSidebarLayout} from 'sentry/views/seerExplorer/components/sidebar/seerExplorerSidebarLayout';
import {SeerExplorerChatStateProvider} from 'sentry/views/seerExplorer/seerExplorerChatStateContext';
import {SeerExplorerContextProvider} from 'sentry/views/seerExplorer/seerExplorerContextProvider';
import {SeerExplorerSessionsProvider} from 'sentry/views/seerExplorer/seerExplorerSessionContext';

import {useChartContextDrawer} from './useChartContextDrawer';

jest.mock('sentry/utils/analytics');

const organization = OrganizationFixture({
  features: [
    'explore-data-fidelity-annotations',
    'timeseries-annotations-usecase-feature-flag-change',
  ],
});

function mockDroppedData(count: number, statsPeriod: string) {
  const dropped = [OutcomeRowFixture({count})];
  const accepted = [OutcomeRowFixture({outcome: 'accepted', count: 90})];

  return MockApiClient.addMockResponse({
    url: `/organizations/${organization.slug}/events-dropped/`,
    match: [MockApiClient.matchQuery({statsPeriod})],
    body: {
      meta: {dataset: 'spans', start: 0, end: 0, interval: 0},
      droppedEvents: dropped,
      acceptedEvents: accepted,
    },
  });
}

function mockMultiOutcomeDroppedData() {
  return MockApiClient.addMockResponse({
    url: `/organizations/${organization.slug}/events-dropped/`,
    body: {
      meta: {dataset: 'spans', start: 0, end: 0, interval: 0},
      droppedEvents: [
        OutcomeRowFixture({outcome: 'client_discard', reason: 'before_send', count: 4}),
        OutcomeRowFixture({outcome: 'client_discard', reason: 'network_error', count: 6}),
        OutcomeRowFixture({
          outcome: 'filtered',
          reason: 'ignore_spans',
          count: 30,
          tags: ['intentional'],
        }),
      ],
      acceptedEvents: [OutcomeRowFixture({outcome: 'accepted', count: 60})],
    },
  });
}

function DroppedDataTrigger({
  dataset,
  annotationKinds,
  enabled,
  interval = '1h',
  projects,
  showAnnotationTabs,
  showDroppedDataTab,
}: {
  dataset: DiscoverDatasets;
  annotationKinds?: AnnotationKind[];
  enabled?: boolean;
  interval?: string;
  projects?: number[];
  showAnnotationTabs?: boolean;
  showDroppedDataTab?: boolean;
}) {
  const openContextDrawer = useChartContextDrawer(
    {dataset, interval, projects},
    {source: 'explore', annotationKinds, enabled, showAnnotationTabs, showDroppedDataTab}
  );
  return (
    <Fragment>
      <Button onClick={() => openContextDrawer()}>Open dropped data</Button>
      <Button onClick={() => openContextDrawer({tab: 'annotations'})}>
        Open annotations
      </Button>
    </Fragment>
  );
}

const ANNOTATION_KINDS: AnnotationKind[] = ['release', 'flag'];

describe('useChartContextDrawer', () => {
  beforeEach(() => {
    PageFiltersStore.onInitializeUrlState(
      PageFiltersFixture({datetime: {period: '14d', start: null, end: null, utc: false}})
    );
  });

  afterEach(() => {
    localStorage.clear();
  });

  it('adds the drawer to the URL when opened and removes it when closed', async () => {
    mockDroppedData(10, '14d');

    const {router} = render(<DroppedDataTrigger dataset={DiscoverDatasets.SPANS} />, {
      organization,
      initialRouterConfig: {location: {pathname: '/explore/traces/'}},
    });

    await userEvent.click(screen.getByRole('button', {name: 'Open dropped data'}));
    expect(await screen.findByText('10 dropped and filtered spans')).toBeInTheDocument();
    expect(router.location.query.droppedData).toBe('spans');
    expect(trackAnalytics).toHaveBeenCalledWith(
      'explore.dropped_data.drawer_opened',
      expect.objectContaining({dataset: DiscoverDatasets.SPANS, source: 'explore'})
    );

    await userEvent.click(screen.getByRole('button', {name: 'Close Drawer'}));
    await waitForDrawerToHide('Dropped and Filtered Spans');
    await waitFor(() => expect(router.location.query.droppedData).toBeUndefined());
  });

  it('shows the dropped total as a heading above a description', async () => {
    mockDroppedData(10, '14d');

    render(<DroppedDataTrigger dataset={DiscoverDatasets.SPANS} />, {
      organization,
      initialRouterConfig: {location: {pathname: '/explore/traces/'}},
    });

    await userEvent.click(screen.getByRole('button', {name: 'Open dropped data'}));
    expect(
      await screen.findByRole('heading', {name: '10 dropped and filtered spans'})
    ).toBeInTheDocument();
    expect(
      screen.getByText(/Your filtered events are broken down by category below/)
    ).toBeInTheDocument();
  });

  it('points to the docs instead of Seer when Seer Explorer is disabled', async () => {
    mockDroppedData(10, '14d');

    render(<DroppedDataTrigger dataset={DiscoverDatasets.SPANS} />, {
      organization,
      initialRouterConfig: {location: {pathname: '/explore/traces/'}},
    });

    await userEvent.click(screen.getByRole('button', {name: 'Open dropped data'}));
    expect(
      await screen.findByText(
        /Each reason links to docs with explanations and common fixes/
      )
    ).toBeInTheDocument();
    expect(screen.queryByText(/Use Seer/)).not.toBeInTheDocument();
  });

  it('mentions Seer when Seer Explorer is enabled', async () => {
    const seerOrganization = OrganizationFixture({
      openMembership: true,
      hideAiFeatures: false,
      features: ['explore-data-fidelity-annotations', 'seer-explorer'],
    });
    mockDroppedData(10, '14d');

    render(<DroppedDataTrigger dataset={DiscoverDatasets.SPANS} />, {
      organization: seerOrganization,
      initialRouterConfig: {location: {pathname: '/explore/traces/'}},
    });

    await userEvent.click(screen.getByRole('button', {name: 'Open dropped data'}));
    expect(
      await screen.findByText(/Use Seer to understand what each category means/)
    ).toBeInTheDocument();
    expect(screen.queryByText(/Each reason links to docs/)).not.toBeInTheDocument();
  });

  it('uses the singular heading for one dropped event', async () => {
    mockDroppedData(1, '14d');

    render(<DroppedDataTrigger dataset={DiscoverDatasets.SPANS} />, {
      organization,
      initialRouterConfig: {location: {pathname: '/explore/traces/'}},
    });

    await userEvent.click(screen.getByRole('button', {name: 'Open dropped data'}));
    expect(
      await screen.findByRole('heading', {name: '1 dropped and filtered span'})
    ).toBeInTheDocument();
  });

  it('shows an error with retry when the request fails', async () => {
    const failedRequest = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events-dropped/`,
      statusCode: 500,
      body: {detail: 'Internal Error'},
    });

    render(<DroppedDataTrigger dataset={DiscoverDatasets.SPANS} />, {
      organization,
      initialRouterConfig: {location: {pathname: '/explore/traces/'}},
    });

    await userEvent.click(screen.getByRole('button', {name: 'Open dropped data'}));
    expect(
      await screen.findByText('There was an error loading dropped events.')
    ).toBeInTheDocument();
    expect(failedRequest).toHaveBeenCalledTimes(1);

    MockApiClient.clearMockResponses();
    mockDroppedData(10, '14d');
    await userEvent.click(screen.getByRole('button', {name: 'Retry'}));

    expect(await screen.findByText('10 dropped and filtered spans')).toBeInTheDocument();
  });

  it('opens when the URL already has the drawer param', async () => {
    mockDroppedData(10, '14d');

    render(<DroppedDataTrigger dataset={DiscoverDatasets.SPANS} />, {
      organization,
      initialRouterConfig: {
        location: {pathname: '/explore/traces/', query: {droppedData: 'spans'}},
      },
    });

    expect(await screen.findByText('10 dropped and filtered spans')).toBeInTheDocument();
  });

  it('restores the width the drawer was resized to', async () => {
    mockDroppedData(10, '14d');
    localStorage.setItem('drawer-width:dropped-data-drawer', '70');

    render(<DroppedDataTrigger dataset={DiscoverDatasets.SPANS} />, {
      organization,
      initialRouterConfig: {location: {pathname: '/explore/traces/'}},
    });

    await userEvent.click(screen.getByRole('button', {name: 'Open dropped data'}));
    expect(await screen.findByText('10 dropped and filtered spans')).toBeInTheDocument();

    const drawer = screen.getByRole('complementary', {
      name: 'Dropped and Filtered Spans',
    });
    expect(drawer.style.getPropertyValue('--drawer-width')).toBe('70%');
  });

  it('does not open from the URL param when disabled', async () => {
    const droppedDataRequest = mockDroppedData(10, '14d');

    render(<DroppedDataTrigger dataset={DiscoverDatasets.SPANS} enabled={false} />, {
      organization,
      initialRouterConfig: {
        location: {pathname: '/discover/results/', query: {droppedData: 'spans'}},
      },
    });

    expect(
      await screen.findByRole('button', {name: 'Open dropped data'})
    ).toBeInTheDocument();
    expect(
      screen.queryByRole('complementary', {name: 'Dropped and Filtered Spans'})
    ).not.toBeInTheDocument();
    expect(droppedDataRequest).not.toHaveBeenCalled();
  });

  it('uses a public name in the URL param for internal datasets', async () => {
    mockDroppedData(10, '14d');

    const {router} = render(<DroppedDataTrigger dataset={DiscoverDatasets.OURLOGS} />, {
      organization,
      initialRouterConfig: {location: {pathname: '/explore/logs/'}},
    });

    await userEvent.click(screen.getByRole('button', {name: 'Open dropped data'}));
    expect(router.location.query.droppedData).toBe('logs');
  });

  it('does not open when the URL param names a different dataset', async () => {
    const droppedDataRequest = mockDroppedData(10, '14d');

    render(<DroppedDataTrigger dataset={DiscoverDatasets.SPANS} />, {
      organization,
      initialRouterConfig: {
        location: {pathname: '/explore/traces/', query: {droppedData: 'ourlogs'}},
      },
    });

    expect(
      await screen.findByRole('button', {name: 'Open dropped data'})
    ).toBeInTheDocument();
    expect(
      screen.queryByRole('complementary', {name: 'Dropped and Filtered Spans'})
    ).not.toBeInTheDocument();
    expect(droppedDataRequest).not.toHaveBeenCalled();
  });

  it('opens a single drawer when several charts use the hook', async () => {
    mockDroppedData(10, '14d');

    render(
      <div>
        <DroppedDataTrigger dataset={DiscoverDatasets.SPANS} />
        <DroppedDataTrigger dataset={DiscoverDatasets.SPANS} />
      </div>,
      {
        organization,
        initialRouterConfig: {
          location: {pathname: '/explore/traces/', query: {droppedData: 'spans'}},
        },
      }
    );

    expect(await screen.findByText('10 dropped and filtered spans')).toBeInTheDocument();
    expect(
      screen.getAllByRole('complementary', {name: 'Dropped and Filtered Spans'})
    ).toHaveLength(1);
  });

  it('closes when navigating back', async () => {
    mockDroppedData(10, '14d');

    const {router} = render(<DroppedDataTrigger dataset={DiscoverDatasets.SPANS} />, {
      organization,
      initialRouterConfig: {location: {pathname: '/explore/traces/'}},
    });

    await userEvent.click(screen.getByRole('button', {name: 'Open dropped data'}));
    expect(await screen.findByText('10 dropped and filtered spans')).toBeInTheDocument();

    router.navigate(-1);
    await waitForDrawerToHide('Dropped and Filtered Spans');
  });

  it('reopens when navigating forward', async () => {
    mockDroppedData(10, '14d');

    const {router} = render(<DroppedDataTrigger dataset={DiscoverDatasets.SPANS} />, {
      organization,
      initialRouterConfig: {location: {pathname: '/explore/traces/'}},
    });

    await userEvent.click(screen.getByRole('button', {name: 'Open dropped data'}));
    expect(await screen.findByText('10 dropped and filtered spans')).toBeInTheDocument();

    router.navigate(-1);
    await waitForDrawerToHide('Dropped and Filtered Spans');

    router.navigate(1);
    expect(
      await screen.findByRole('complementary', {name: 'Dropped and Filtered Spans'})
    ).toBeInTheDocument();
    expect(router.location.query.droppedData).toBe('spans');
  });

  it('stays open and refreshes when zooming changes the time range', async () => {
    mockDroppedData(10, '14d');
    mockDroppedData(3, '1h');

    const {router} = render(<DroppedDataTrigger dataset={DiscoverDatasets.SPANS} />, {
      organization,
      initialRouterConfig: {location: {pathname: '/explore/traces/'}},
    });

    await userEvent.click(screen.getByRole('button', {name: 'Open dropped data'}));
    expect(await screen.findByText('10 dropped and filtered spans')).toBeInTheDocument();

    act(() => {
      router.navigate('/explore/traces/?droppedData=spans&statsPeriod=1h');
      PageFiltersStore.updateDateTime({period: '1h', start: null, end: null, utc: false});
    });

    expect(await screen.findByText('3 dropped and filtered spans')).toBeInTheDocument();
  });

  it('fetches with the interval passed by the chart', async () => {
    const droppedDataRequest = mockDroppedData(10, '14d');

    render(<DroppedDataTrigger dataset={DiscoverDatasets.SPANS} interval="1d" />, {
      organization,
      initialRouterConfig: {location: {pathname: '/discover/results/'}},
    });

    await userEvent.click(screen.getByRole('button', {name: 'Open dropped data'}));
    expect(await screen.findByText('10 dropped and filtered spans')).toBeInTheDocument();
    expect(droppedDataRequest).toHaveBeenLastCalledWith(
      expect.any(String),
      expect.objectContaining({query: expect.objectContaining({interval: '1d'})})
    );
  });

  it('refetches in place when the chart interval changes', async () => {
    const droppedDataRequest = mockDroppedData(10, '14d');

    const {rerender} = render(
      <DroppedDataTrigger dataset={DiscoverDatasets.SPANS} interval="1d" />,
      {organization, initialRouterConfig: {location: {pathname: '/discover/results/'}}}
    );

    await userEvent.click(screen.getByRole('button', {name: 'Open dropped data'}));
    expect(await screen.findByText('10 dropped and filtered spans')).toBeInTheDocument();

    rerender(<DroppedDataTrigger dataset={DiscoverDatasets.SPANS} interval="4h" />);

    await waitFor(() =>
      expect(droppedDataRequest).toHaveBeenLastCalledWith(
        expect.any(String),
        expect.objectContaining({query: expect.objectContaining({interval: '4h'})})
      )
    );
    expect(
      screen.getByRole('complementary', {name: 'Dropped and Filtered Spans'})
    ).toBeInTheDocument();
  });

  it('refetches in place when the chart projects change', async () => {
    const droppedDataRequest = mockDroppedData(10, '14d');

    const {rerender} = render(
      <DroppedDataTrigger dataset={DiscoverDatasets.SPANS} projects={[2]} />,
      {organization, initialRouterConfig: {location: {pathname: '/explore/traces/'}}}
    );

    await userEvent.click(screen.getByRole('button', {name: 'Open dropped data'}));
    expect(await screen.findByText('10 dropped and filtered spans')).toBeInTheDocument();

    rerender(<DroppedDataTrigger dataset={DiscoverDatasets.SPANS} projects={[3]} />);

    await waitFor(() =>
      expect(droppedDataRequest).toHaveBeenLastCalledWith(
        expect.any(String),
        expect.objectContaining({query: expect.objectContaining({project: [3]})})
      )
    );
    expect(
      screen.getByRole('complementary', {name: 'Dropped and Filtered Spans'})
    ).toBeInTheDocument();
  });

  it('closes when navigating to another page', async () => {
    mockDroppedData(10, '14d');

    const {router} = render(<DroppedDataTrigger dataset={DiscoverDatasets.SPANS} />, {
      organization,
      initialRouterConfig: {location: {pathname: '/explore/traces/'}},
    });

    await userEvent.click(screen.getByRole('button', {name: 'Open dropped data'}));
    expect(await screen.findByText('10 dropped and filtered spans')).toBeInTheDocument();

    router.navigate('/issues/');
    await waitForDrawerToHide('Dropped and Filtered Spans');
  });

  describe('legend filtering', () => {
    beforeEach(() => {
      jest.spyOn(Element.prototype, 'clientWidth', 'get').mockReturnValue(1000);
    });

    afterEach(() => {
      jest.restoreAllMocks();
    });

    it('hides outcomes on the chart without filtering the total or outcome list', async () => {
      mockMultiOutcomeDroppedData();

      render(<DroppedDataTrigger dataset={DiscoverDatasets.SPANS} />, {
        organization,
        initialRouterConfig: {location: {pathname: '/explore/traces/'}},
      });

      await userEvent.click(screen.getByRole('button', {name: 'Open dropped data'}));
      await userEvent.click(
        await screen.findByRole('button', {name: 'Dropped outcomes'})
      );
      await userEvent.click(screen.getByRole('button', {name: 'Reset'}));
      expect(
        await screen.findByText('40 dropped and filtered spans')
      ).toBeInTheDocument();

      await userEvent.click(screen.getByRole('checkbox', {name: 'Inbound Filters'}));

      expect(trackAnalytics).toHaveBeenCalledWith(
        'explore.dropped_data.legend_outcome_toggled',
        expect.objectContaining({
          dataset: DiscoverDatasets.SPANS,
          source: 'explore',
          outcome: 'filtered',
          selected: false,
        })
      );
      expect(screen.getByRole('checkbox', {name: 'Inbound Filters'})).not.toBeChecked();
      expect(screen.getByText('40 dropped and filtered spans')).toBeInTheDocument();
      expect(screen.getByText('Dropped by ignored spans')).toBeInTheDocument();
    });

    it('lists unintentional and intentional drops under their headings', async () => {
      mockMultiOutcomeDroppedData();

      render(<DroppedDataTrigger dataset={DiscoverDatasets.SPANS} />, {
        organization,
        initialRouterConfig: {location: {pathname: '/explore/traces/'}},
      });

      await userEvent.click(screen.getByRole('button', {name: 'Open dropped data'}));
      await userEvent.click(
        await screen.findByRole('button', {name: 'Dropped outcomes'})
      );
      await userEvent.click(screen.getByRole('button', {name: 'Reset'}));
      const unexpectedHeading = await screen.findByRole('heading', {
        name: 'Unexpected Drops',
      });
      const expectedHeading = screen.getByRole('heading', {name: 'Expected Drops'});
      const isAfter = (heading: HTMLElement, text: string) =>
        Boolean(
          heading.compareDocumentPosition(screen.getByText(text)) &
          Node.DOCUMENT_POSITION_FOLLOWING
        );
      expect(isAfter(unexpectedHeading, 'Dropped by before send')).toBe(true);
      expect(isAfter(expectedHeading, 'Dropped by before send')).toBe(false);
      expect(isAfter(expectedHeading, 'Dropped by ignored spans')).toBe(true);
    });

    it('shows an empty chart when every outcome is deselected', async () => {
      mockMultiOutcomeDroppedData();

      render(<DroppedDataTrigger dataset={DiscoverDatasets.SPANS} />, {
        organization,
        initialRouterConfig: {location: {pathname: '/explore/traces/'}},
      });

      await userEvent.click(screen.getByRole('button', {name: 'Open dropped data'}));
      await userEvent.click(
        await screen.findByRole('checkbox', {name: 'Client Discard'})
      );

      expect(screen.getByText('No outcomes selected.')).toBeInTheDocument();
      expect(screen.getByText('Dropped by before send')).toBeInTheDocument();

      await userEvent.click(screen.getByRole('checkbox', {name: 'Client Discard'}));

      expect(screen.queryByText('No outcomes selected.')).not.toBeInTheDocument();
    });
  });

  describe('outcome filter', () => {
    beforeEach(() => {
      jest.spyOn(Element.prototype, 'clientWidth', 'get').mockReturnValue(1000);
    });

    afterEach(() => {
      jest.restoreAllMocks();
    });

    it('shows only unintentional drops by default', async () => {
      mockMultiOutcomeDroppedData();

      render(<DroppedDataTrigger dataset={DiscoverDatasets.SPANS} />, {
        organization,
        initialRouterConfig: {location: {pathname: '/explore/traces/'}},
      });

      await userEvent.click(screen.getByRole('button', {name: 'Open dropped data'}));
      expect(
        await screen.findByText('10 dropped and filtered spans')
      ).toBeInTheDocument();
      expect(screen.getByRole('button', {name: 'Dropped outcomes'})).toHaveTextContent(
        'Unexpected'
      );
      expect(screen.getByRole('checkbox', {name: 'Client Discard'})).toBeInTheDocument();
      expect(
        screen.queryByRole('checkbox', {name: 'Inbound Filters'})
      ).not.toBeInTheDocument();
      expect(screen.getByText('Dropped by before send')).toBeInTheDocument();
      expect(screen.queryByText('Dropped by ignored spans')).not.toBeInTheDocument();
      expect(screen.getByRole('heading', {name: 'Unexpected Drops'})).toBeInTheDocument();
      expect(
        screen.queryByRole('heading', {name: 'Expected Drops'})
      ).not.toBeInTheDocument();
      // 10 unintentional drops out of 60 accepted + 10 dropped.
      expect(screen.getByText('14.29%')).toBeInTheDocument();
    });

    it('recomputes shares when picking all drops and unexpected again', async () => {
      mockMultiOutcomeDroppedData();

      render(<DroppedDataTrigger dataset={DiscoverDatasets.SPANS} />, {
        organization,
        initialRouterConfig: {location: {pathname: '/explore/traces/'}},
      });

      await userEvent.click(screen.getByRole('button', {name: 'Open dropped data'}));
      expect(await screen.findByText('14.29%')).toBeInTheDocument();

      await userEvent.click(screen.getByRole('button', {name: 'Dropped outcomes'}));
      await userEvent.click(
        within(screen.getByRole('grid')).getByRole('row', {name: /All/})
      );

      expect(screen.getByRole('button', {name: 'Dropped outcomes'})).toHaveTextContent(
        'All'
      );
      expect(screen.getByText('40 dropped and filtered spans')).toBeInTheDocument();
      expect(screen.getByRole('checkbox', {name: 'Inbound Filters'})).toBeInTheDocument();
      expect(screen.getByRole('heading', {name: 'Expected Drops'})).toBeInTheDocument();
      // 10 unintentional drops out of 60 accepted + 40 dropped.
      expect(screen.getByText('10%')).toBeInTheDocument();
      expect(screen.queryByText('14.29%')).not.toBeInTheDocument();
      expect(trackAnalytics).toHaveBeenCalledWith(
        'explore.dropped_data.outcome_filter_changed',
        expect.objectContaining({
          dataset: DiscoverDatasets.SPANS,
          source: 'explore',
          scope: 'all',
          kinds: [],
        })
      );

      await userEvent.click(screen.getByRole('button', {name: 'Dropped outcomes'}));
      await userEvent.click(
        within(screen.getByRole('grid')).getByRole('row', {name: /Client Discard/})
      );

      expect(screen.getByRole('button', {name: 'Dropped outcomes'})).toHaveTextContent(
        'Unexpected'
      );
      expect(screen.getByText('10 dropped and filtered spans')).toBeInTheDocument();
      expect(screen.getByText('14.29%')).toBeInTheDocument();
      expect(
        screen.queryByRole('heading', {name: 'Expected Drops'})
      ).not.toBeInTheDocument();
    });

    it('filters the breakdown to the outcomes picked', async () => {
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/events-dropped/`,
        body: {
          meta: {dataset: 'spans', start: 0, end: 0, interval: 0},
          droppedEvents: [
            OutcomeRowFixture({
              outcome: 'client_discard',
              reason: 'before_send',
              count: 10,
            }),
            OutcomeRowFixture({count: 20}),
            OutcomeRowFixture({
              outcome: 'filtered',
              reason: 'ignore_spans',
              count: 30,
              tags: ['intentional'],
            }),
          ],
          acceptedEvents: [OutcomeRowFixture({outcome: 'accepted', count: 40})],
        },
      });

      render(<DroppedDataTrigger dataset={DiscoverDatasets.SPANS} />, {
        organization,
        initialRouterConfig: {location: {pathname: '/explore/traces/'}},
      });

      await userEvent.click(screen.getByRole('button', {name: 'Open dropped data'}));
      expect(
        await screen.findByText('30 dropped and filtered spans')
      ).toBeInTheDocument();

      await userEvent.click(screen.getByRole('button', {name: 'Dropped outcomes'}));
      await userEvent.click(screen.getByRole('checkbox', {name: 'Select Rate Limited'}));
      await userEvent.click(
        screen.getByRole('checkbox', {name: 'Select Inbound Filters'})
      );
      await userEvent.click(screen.getByRole('button', {name: 'Apply'}));

      const trigger = screen.getByRole('button', {name: 'Dropped outcomes'});
      expect(trigger).toHaveTextContent('Client Discard');
      expect(trigger).toHaveTextContent('+1');
      expect(screen.getByText('40 dropped and filtered spans')).toBeInTheDocument();
      expect(
        screen.queryByRole('checkbox', {name: 'Rate Limited'})
      ).not.toBeInTheDocument();
      expect(screen.getByText('Dropped by before send')).toBeInTheDocument();
      expect(screen.getByText('Dropped by ignored spans')).toBeInTheDocument();
      // Shares count expected drops once one is picked: 10 out of 40 accepted + 60 dropped.
      expect(screen.getAllByText('10%')).toHaveLength(2);
    });

    it('clears picks missing from the current range when picking all', async () => {
      const clientDiscard = OutcomeRowFixture({
        outcome: 'client_discard',
        reason: 'before_send',
        count: 10,
      });
      const mockDrops = (
        statsPeriod: string,
        droppedEvents: Array<ReturnType<typeof OutcomeRowFixture>>
      ) =>
        MockApiClient.addMockResponse({
          url: `/organizations/${organization.slug}/events-dropped/`,
          match: [MockApiClient.matchQuery({statsPeriod})],
          body: {
            meta: {dataset: 'spans', start: 0, end: 0, interval: 0},
            droppedEvents,
            acceptedEvents: [],
          },
        });
      mockDrops('14d', [clientDiscard, OutcomeRowFixture({count: 20})]);
      mockDrops('1h', [clientDiscard]);

      render(<DroppedDataTrigger dataset={DiscoverDatasets.SPANS} />, {
        organization,
        initialRouterConfig: {location: {pathname: '/explore/traces/'}},
      });

      await userEvent.click(screen.getByRole('button', {name: 'Open dropped data'}));
      await screen.findByText('30 dropped and filtered spans');
      await userEvent.click(screen.getByRole('button', {name: 'Dropped outcomes'}));
      await userEvent.click(
        within(screen.getByRole('grid')).getByRole('row', {name: /Rate Limited/})
      );
      expect(screen.getByText('20 dropped and filtered spans')).toBeInTheDocument();

      act(() =>
        PageFiltersStore.updateDateTime({
          period: '1h',
          start: null,
          end: null,
          utc: false,
        })
      );
      expect(
        await screen.findByText('10 dropped and filtered spans')
      ).toBeInTheDocument();
      await userEvent.click(screen.getByRole('button', {name: 'Dropped outcomes'}));
      await userEvent.click(
        within(screen.getByRole('grid')).getByRole('row', {name: /All/})
      );

      act(() =>
        PageFiltersStore.updateDateTime({
          period: '14d',
          start: null,
          end: null,
          utc: false,
        })
      );
      expect(
        await screen.findByText('30 dropped and filtered spans')
      ).toBeInTheDocument();
      expect(screen.getByRole('button', {name: 'Dropped outcomes'})).toHaveTextContent(
        'All'
      );
    });

    it('explains when every drop is expected and offers to show them', async () => {
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/events-dropped/`,
        body: {
          meta: {dataset: 'spans', start: 0, end: 0, interval: 0},
          droppedEvents: [
            OutcomeRowFixture({
              outcome: 'filtered',
              reason: 'ignore_spans',
              count: 30,
              tags: ['intentional'],
            }),
          ],
          acceptedEvents: [OutcomeRowFixture({outcome: 'accepted', count: 60})],
        },
      });

      render(<DroppedDataTrigger dataset={DiscoverDatasets.SPANS} />, {
        organization,
        initialRouterConfig: {location: {pathname: '/explore/traces/'}},
      });

      await userEvent.click(screen.getByRole('button', {name: 'Open dropped data'}));
      expect(
        await screen.findByRole('heading', {name: 'No unexpected drops.'})
      ).toBeInTheDocument();
      expect(screen.queryByText('Dropped by ignored spans')).not.toBeInTheDocument();

      await userEvent.click(screen.getByRole('button', {name: 'Show all drops'}));

      expect(screen.getByRole('button', {name: 'Dropped outcomes'})).toHaveTextContent(
        'All'
      );
      expect(screen.getByText('30 dropped and filtered spans')).toBeInTheDocument();
      expect(screen.getByText('Dropped by ignored spans')).toBeInTheDocument();
      expect(
        screen.queryByRole('heading', {name: 'No unexpected drops.'})
      ).not.toBeInTheDocument();
    });

    it('shows a plain empty state when nothing was dropped', async () => {
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/events-dropped/`,
        body: {
          meta: {dataset: 'spans', start: 0, end: 0, interval: 0},
          droppedEvents: [],
          acceptedEvents: [OutcomeRowFixture({outcome: 'accepted', count: 60})],
        },
      });

      render(<DroppedDataTrigger dataset={DiscoverDatasets.SPANS} />, {
        organization,
        initialRouterConfig: {location: {pathname: '/explore/traces/'}},
      });

      await userEvent.click(screen.getByRole('button', {name: 'Open dropped data'}));
      expect(
        await screen.findByRole('heading', {name: 'No dropped or filtered events.'})
      ).toBeInTheDocument();
      expect(
        screen.queryByRole('button', {name: 'Show all drops'})
      ).not.toBeInTheDocument();
    });
  });

  describe('annotation tabs', () => {
    beforeEach(() => {
      mockDroppedData(10, '14d');
      const bucketStart = Date.parse('2026-11-03T12:00:00Z') / 1000;
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/timeseries-annotations/stats/`,
        body: [
          {
            bucketStart,
            bucketEnd: bucketStart + 3600,
            releases: 2,
            feature_flag_change: 1,
          },
        ],
      });
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/timeseries-annotations/`,
        body: {
          data: [
            {
              id: '1',
              organizationId: '1',
              projectId: null,
              environmentId: null,
              startTimestamp: '2026-11-03T13:00:00Z',
              endTimestamp: null,
              intervalType: 'point',
              annotationType: 'feature_flag_change',
              scope: 'global',
              severity: 'low',
              pinned: false,
              title: 'new-checkout updated',
              description: "Feature flag 'new-checkout' updated via LaunchDarkly",
              tags: {flag: 'new-checkout', action: 'updated'},
              createdBy: null,
              createdByLabel: 'feature-flag-webhook',
              dateAdded: '2026-11-03T13:00:00Z',
              dateUpdated: '2026-11-03T13:00:00Z',
            } satisfies TimeseriesAnnotation,
            ...['ui@1.0.0', 'ui@1.1.0'].map((version, index): AnnotationListRow => ({
              id: String(900 + index),
              organizationId: '1',
              annotationType: 'releases',
              startTimestamp: `2026-11-0${index + 3}T12:00:00Z`,
              endTimestamp: null,
              intervalType: 'point',
              pinned: false,
              title: version,
              description: `Release '${version}' created`,
              dateAdded: `2026-11-0${index + 3}T12:00:00Z`,
            })),
          ],
        },
      });
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/timeseries-annotations/`,
        match: [MockApiClient.matchQuery({annotationType: ['releases']})],
        body: {data: []},
      });
    });

    it('shows a tab with a badge for dropped data and annotations', async () => {
      render(
        <DroppedDataTrigger
          dataset={DiscoverDatasets.SPANS}
          annotationKinds={ANNOTATION_KINDS}
          showAnnotationTabs
        />,
        {organization, initialRouterConfig: {location: {pathname: '/explore/traces/'}}}
      );

      await userEvent.click(screen.getByRole('button', {name: 'Open dropped data'}));

      expect(
        await screen.findByRole('complementary', {name: 'Chart Context'})
      ).toBeInTheDocument();
      const droppedDataTab = screen.getByRole('tab', {name: /Dropped Spans/});
      expect(droppedDataTab).toHaveAttribute('aria-selected', 'true');
      expect(await within(droppedDataTab).findByText('10%')).toBeInTheDocument();
      expect(
        await within(screen.getByRole('tab', {name: /Annotations/})).findByText('3')
      ).toBeInTheDocument();
      expect(screen.getByText('10 dropped and filtered spans')).toBeInTheDocument();
    });

    it('switches tabs and keeps the selected tab in the URL', async () => {
      const {router} = render(
        <DroppedDataTrigger
          dataset={DiscoverDatasets.SPANS}
          annotationKinds={ANNOTATION_KINDS}
          showAnnotationTabs
        />,
        {organization, initialRouterConfig: {location: {pathname: '/explore/traces/'}}}
      );

      await userEvent.click(screen.getByRole('button', {name: 'Open dropped data'}));
      await userEvent.click(await screen.findByRole('tab', {name: /Annotations/}));

      expect(
        await screen.findByRole('heading', {name: '3 annotations'})
      ).toBeInTheDocument();
      expect(screen.queryByText('10 dropped and filtered spans')).not.toBeInTheDocument();
      expect(
        screen.queryByRole('button', {name: 'Dropped outcomes'})
      ).not.toBeInTheDocument();
      expect(router.location.query.contextTab).toBe('annotations');
      expect(router.location.query.droppedData).toBe('spans');
      expect(trackAnalytics).toHaveBeenCalledWith(
        'explore.chart_context.tab_selected',
        expect.objectContaining({
          dataset: DiscoverDatasets.SPANS,
          source: 'explore',
          tab: 'annotations',
        })
      );

      await userEvent.click(screen.getByRole('tab', {name: /Dropped Spans/}));

      expect(
        await screen.findByText('10 dropped and filtered spans')
      ).toBeInTheDocument();
      expect(router.location.query.contextTab).toBeUndefined();
    });

    it('opens on the tab named in the URL', async () => {
      render(<DroppedDataTrigger dataset={DiscoverDatasets.SPANS} showAnnotationTabs />, {
        organization,
        initialRouterConfig: {
          location: {
            pathname: '/explore/traces/',
            query: {droppedData: 'spans', contextTab: 'annotations'},
          },
        },
      });

      expect(await screen.findByRole('tab', {name: /Annotations/})).toHaveAttribute(
        'aria-selected',
        'true'
      );
      expect(await screen.findByText('No annotations')).toBeInTheDocument();
    });

    it('lists the annotations of each layer that is on', async () => {
      const {rerender} = render(
        <DroppedDataTrigger
          dataset={DiscoverDatasets.SPANS}
          annotationKinds={ANNOTATION_KINDS}
          showAnnotationTabs
        />,
        {
          organization,
          initialRouterConfig: {
            location: {
              pathname: '/explore/traces/',
              query: {droppedData: 'spans', contextTab: 'annotations'},
            },
          },
        }
      );

      expect(await screen.findByText('new-checkout updated')).toBeInTheDocument();

      rerender(
        <DroppedDataTrigger
          dataset={DiscoverDatasets.SPANS}
          annotationKinds={['release']}
          showAnnotationTabs
        />
      );

      await waitFor(() =>
        expect(screen.queryByText('new-checkout updated')).not.toBeInTheDocument()
      );
      expect(screen.getByRole('heading', {name: '2 annotations'})).toBeInTheDocument();
      expect(
        within(screen.getByRole('tab', {name: /Annotations/})).getByText('2')
      ).toBeInTheDocument();
    });

    it('opens on the tab it is asked for', async () => {
      const {router} = render(
        <DroppedDataTrigger dataset={DiscoverDatasets.SPANS} showAnnotationTabs />,
        {organization, initialRouterConfig: {location: {pathname: '/explore/traces/'}}}
      );

      await userEvent.click(screen.getByRole('button', {name: 'Open annotations'}));

      expect(await screen.findByRole('tab', {name: /Annotations/})).toHaveAttribute(
        'aria-selected',
        'true'
      );
      expect(router.location.query.contextTab).toBe('annotations');
      expect(trackAnalytics).toHaveBeenCalledWith('explore.chart_context.drawer_opened', {
        organization,
        dataset: DiscoverDatasets.SPANS,
        source: 'explore',
        tab: 'annotations',
        focused: false,
      });
    });

    it('removes the tab and list state from the URL when closed', async () => {
      const {router} = render(
        <DroppedDataTrigger dataset={DiscoverDatasets.SPANS} showAnnotationTabs />,
        {
          organization,
          initialRouterConfig: {
            location: {
              pathname: '/explore/traces/',
              query: {
                droppedData: 'spans',
                contextTab: 'annotations',
                contextTypes: 'release',
                contextSort: 'kind',
                contextSortDir: 'asc',
                contextStart: '1000',
                contextEnd: '2000',
              },
            },
          },
        }
      );

      await screen.findByRole('tab', {name: /Annotations/});
      await userEvent.click(screen.getByRole('button', {name: 'Close Drawer'}));
      await waitForDrawerToHide('Chart Context');

      await waitFor(() => expect(router.location.query.droppedData).toBeUndefined());
      expect(router.location.query.contextTab).toBeUndefined();
      expect(router.location.query.contextTypes).toBeUndefined();
      expect(router.location.query.contextSort).toBeUndefined();
      expect(router.location.query.contextSortDir).toBeUndefined();
      expect(router.location.query.contextStart).toBeUndefined();
      expect(router.location.query.contextEnd).toBeUndefined();
    });

    it('opens on annotations when dropped data is not enabled', async () => {
      render(<DroppedDataTrigger dataset={DiscoverDatasets.SPANS} showAnnotationTabs />, {
        organization: OrganizationFixture(),
        initialRouterConfig: {
          location: {
            pathname: '/explore/traces/',
            query: {droppedData: 'spans', contextTab: 'dropped-data'},
          },
        },
      });

      expect(await screen.findByRole('tab', {name: /Annotations/})).toHaveAttribute(
        'aria-selected',
        'true'
      );
      expect(screen.queryByRole('tab', {name: /Dropped Spans/})).not.toBeInTheDocument();
      expect(await screen.findByText('No annotations')).toBeInTheDocument();
      expect(screen.queryByTestId('loading-indicator')).not.toBeInTheDocument();
    });

    it('leaves out the dropped data tab when the chart does not show dropped data', async () => {
      render(
        <DroppedDataTrigger
          dataset={DiscoverDatasets.SPANS}
          showAnnotationTabs
          showDroppedDataTab={false}
        />,
        {
          organization,
          initialRouterConfig: {
            location: {pathname: '/explore/traces/', query: {droppedData: 'spans'}},
          },
        }
      );

      expect(await screen.findByRole('tab', {name: /Annotations/})).toHaveAttribute(
        'aria-selected',
        'true'
      );
      expect(screen.queryByRole('tab', {name: /Dropped Spans/})).not.toBeInTheDocument();
    });

    it('shows only dropped data without annotation tabs', async () => {
      render(<DroppedDataTrigger dataset={DiscoverDatasets.SPANS} />, {
        organization,
        initialRouterConfig: {
          location: {
            pathname: '/explore/traces/',
            query: {droppedData: 'spans', contextTab: 'annotations'},
          },
        },
      });

      expect(
        await screen.findByText('10 dropped and filtered spans')
      ).toBeInTheDocument();
      expect(screen.queryByRole('tab')).not.toBeInTheDocument();
    });
  });

  it('hands off to Seer Explorer from a reason’s Ask Seer button', async () => {
    const seerOrganization = OrganizationFixture({
      openMembership: true,
      hideAiFeatures: false,
      features: ['explore-data-fidelity-annotations', 'seer-explorer'],
    });
    mockDroppedData(10, '14d');
    const chatUrl = `/organizations/${seerOrganization.slug}/seer/explorer-chat/`;
    MockApiClient.addMockResponse({url: chatUrl, method: 'GET', body: {session: null}});
    MockApiClient.addMockResponse({
      url: chatUrl,
      method: 'POST',
      body: {run_id: 1, message: {role: 'user', content: ''}},
    });
    MockApiClient.addMockResponse({
      url: `${chatUrl}1/`,
      method: 'GET',
      body: {session: {run_id: 1, blocks: [], status: 'completed'}},
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${seerOrganization.slug}/seer/runs/`,
      body: [],
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${seerOrganization.slug}/integrations/`,
      body: [],
    });

    const {router} = render(
      <SeerExplorerSessionsProvider>
        <SeerExplorerChatStateProvider>
          <PictureInPictureProvider>
            <GlobalDrawer>
              <SeerExplorerContextProvider>
                <SeerExplorerSidebarLayout>
                  <DroppedDataTrigger dataset={DiscoverDatasets.SPANS} />
                </SeerExplorerSidebarLayout>
              </SeerExplorerContextProvider>
            </GlobalDrawer>
          </PictureInPictureProvider>
        </SeerExplorerChatStateProvider>
      </SeerExplorerSessionsProvider>,
      {
        organization: seerOrganization,
        initialRouterConfig: {location: {pathname: '/explore/traces/'}},
      }
    );

    await userEvent.click(screen.getByRole('button', {name: 'Open dropped data'}));
    expect(await screen.findByText('10 dropped and filtered spans')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', {name: 'Ask Seer'}));

    expect(await screen.findByTestId('seer-explorer-input')).toBeInTheDocument();
    await waitFor(() => expect(router.location.query.droppedData).toBeUndefined());
    expect(screen.getByTestId('seer-explorer-input')).toBeInTheDocument();
    expect(trackAnalytics).toHaveBeenCalledWith(
      'explore.dropped_data.ask_seer_clicked',
      expect.objectContaining({
        dataset: DiscoverDatasets.SPANS,
        source: 'explore',
        outcome: 'rate_limited',
      })
    );
  });
});
