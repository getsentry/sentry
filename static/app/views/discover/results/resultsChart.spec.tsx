import {LocationFixture} from 'sentry-fixture/locationFixture';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {OutcomeRowFixture} from 'sentry-fixture/outcomeRow';
import {PageFiltersFixture} from 'sentry-fixture/pageFilters';

import {act, render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';

import {PageFiltersStore} from 'sentry/components/pageFilters/store';
import {EventView} from 'sentry/utils/discover/eventView';
import {DiscoverDatasets, DisplayModes} from 'sentry/utils/discover/types';

import {ResultsChartContainer} from './resultsChart';

describe('Discover > ResultsChart', () => {
  const features = ['discover-basic'];
  const location = LocationFixture({query: {query: 'tag:value'}, pathname: '/'});

  const organization = OrganizationFixture({features});

  const eventView = EventView.fromSavedQueryOrLocation(undefined, location);

  beforeEach(() => {
    PageFiltersStore.reset();
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/releases/stats/',
      body: [],
    });

    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events-stats/',
      body: [],
    });
  });

  it('allows only Total Period, Previous Period, Total Daily and Bar Chart when more than one y-axis is charted', async () => {
    const groupedLocation = LocationFixture({
      pathname: '/',
      query: {query: 'tag:value', field: ['transaction', 'count()', 'failure_count()']},
    });
    render(
      <ResultsChartContainer
        organization={OrganizationFixture({features: [...features, 'discover-query']})}
        eventView={EventView.fromSavedQueryOrLocation(undefined, groupedLocation)}
        location={groupedLocation}
        onAxisChange={() => {}}
        onIntervalChange={() => {}}
        onDisplayChange={() => {}}
        total={1}
        confirmedQuery
        yAxis={['count()', 'failure_count()']}
        onTopEventsChange={() => {}}
      />
    );

    await userEvent.click(screen.getByText(/Display/));

    for (const label of ['Total Period', 'Previous Period', 'Total Daily', 'Bar Chart']) {
      expect(screen.getByRole('option', {name: label})).not.toHaveAttribute(
        'aria-disabled',
        'true'
      );
    }
    for (const label of ['Top Period', 'Top Daily']) {
      expect(screen.getByRole('option', {name: label})).toHaveAttribute(
        'aria-disabled',
        'true'
      );
    }
  });

  it('does not display a chart if no y axis is selected', async () => {
    render(
      <ResultsChartContainer
        organization={organization}
        eventView={eventView}
        location={location}
        onAxisChange={() => {}}
        onDisplayChange={() => {}}
        onIntervalChange={() => {}}
        total={1}
        confirmedQuery
        yAxis={[]}
        onTopEventsChange={() => {}}
      />
    );

    expect(await screen.findByText(/No Y-Axis selected/)).toBeInTheDocument();
  });

  it('uses the selected interval for bar charts', async () => {
    const barLocation = LocationFixture({
      pathname: '/',
      query: {
        display: DisplayModes.BAR,
        interval: '1h',
        statsPeriod: '30d',
        yAxis: 'count()',
      },
    });
    const barEventView = EventView.fromSavedQueryOrLocation(undefined, barLocation);
    const hourlyRequest = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events-stats/',
      body: [],
      match: [MockApiClient.matchQuery({interval: '1h'})],
    });
    const dailyRequest = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events-stats/',
      body: [],
      match: [MockApiClient.matchQuery({interval: '1d'})],
    });

    render(
      <ResultsChartContainer
        organization={organization}
        eventView={barEventView}
        location={barLocation}
        onAxisChange={() => {}}
        onDisplayChange={() => {}}
        onIntervalChange={() => {}}
        total={1}
        confirmedQuery
        yAxis={['count()']}
        onTopEventsChange={() => {}}
      />
    );

    await waitFor(() => expect(hourlyRequest).toHaveBeenCalled());
    expect(dailyRequest).not.toHaveBeenCalled();
  });

  it('uses a low-fidelity interval for bar charts without a selected interval', async () => {
    const barLocation = LocationFixture({
      pathname: '/',
      query: {display: DisplayModes.BAR, statsPeriod: '30d', yAxis: 'count()'},
    });
    const barEventView = EventView.fromSavedQueryOrLocation(undefined, barLocation);
    const dailyRequest = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events-stats/',
      body: [],
      match: [MockApiClient.matchQuery({interval: '1d'})],
    });

    render(
      <ResultsChartContainer
        organization={organization}
        eventView={barEventView}
        location={barLocation}
        onAxisChange={() => {}}
        onDisplayChange={() => {}}
        onIntervalChange={() => {}}
        total={1}
        confirmedQuery
        yAxis={['count()']}
        onTopEventsChange={() => {}}
      />
    );

    await waitFor(() => expect(dailyRequest).toHaveBeenCalled());
  });

  describe('dropped data', () => {
    const droppedDataOrganization = OrganizationFixture({
      features: [...features, 'explore-data-fidelity-annotations'],
    });

    beforeEach(() => {
      PageFiltersStore.onInitializeUrlState(PageFiltersFixture());
    });

    function mockDroppedData({
      asyncDelay,
      statsPeriod,
    }: {asyncDelay?: Promise<void>; statsPeriod?: string} = {}) {
      return MockApiClient.addMockResponse({
        url: '/organizations/org-slug/events-dropped/',
        method: 'GET',
        match: [
          MockApiClient.matchQuery({
            referrer: 'api.explore.dropped-data-annotations',
            ...(statsPeriod ? {statsPeriod} : {}),
          }),
        ],
        body: {
          meta: {dataset: 'errors', start: 0, end: 0, interval: 0},
          droppedEvents: [OutcomeRowFixture({category: 'error'})],
          acceptedEvents: [],
        },
        asyncDelay,
      });
    }

    function deferred() {
      let resolve!: () => void;
      const promise = new Promise<void>(r => {
        resolve = r;
      });
      return {promise, resolve};
    }

    function chartElement(dataset: DiscoverDatasets, statsPeriod = '14d') {
      const datasetLocation = LocationFixture({
        pathname: '/',
        query: {dataset, interval: '1h', statsPeriod, yAxis: 'count()'},
      });
      return (
        <ResultsChartContainer
          organization={droppedDataOrganization}
          eventView={EventView.fromSavedQueryOrLocation(undefined, datasetLocation)}
          location={datasetLocation}
          onAxisChange={() => {}}
          onDisplayChange={() => {}}
          onIntervalChange={() => {}}
          total={1}
          confirmedQuery
          yAxis={['count()']}
          onTopEventsChange={() => {}}
        />
      );
    }

    function renderChart(dataset: DiscoverDatasets) {
      return render(chartElement(dataset), {organization: droppedDataOrganization});
    }

    it('keeps the loading placeholder until the dropped data arrives', async () => {
      const droppedData = deferred();
      mockDroppedData({asyncDelay: droppedData.promise});
      const eventsStatsMock = MockApiClient.addMockResponse({
        url: '/organizations/org-slug/events-stats/',
        body: [],
      });

      renderChart(DiscoverDatasets.ERRORS);

      await waitFor(() => expect(eventsStatsMock).toHaveBeenCalled());
      expect(screen.getByTestId('events-request-loading')).toBeInTheDocument();

      await act(async () => {
        droppedData.resolve();
        await droppedData.promise;
      });

      await waitFor(() =>
        expect(screen.queryByTestId('events-request-loading')).not.toBeInTheDocument()
      );
    });

    it('keeps the drawn chart under the loading mask when the time range changes', async () => {
      const initialDroppedDataMock = mockDroppedData();
      const {rerender} = renderChart(DiscoverDatasets.ERRORS);
      await waitFor(() => expect(initialDroppedDataMock).toHaveBeenCalled());
      await waitFor(() =>
        expect(screen.queryByTestId('events-request-loading')).not.toBeInTheDocument()
      );

      const droppedData = deferred();
      mockDroppedData({asyncDelay: droppedData.promise, statsPeriod: '7d'});
      const eventsStatsMock = MockApiClient.addMockResponse({
        url: '/organizations/org-slug/events-stats/',
        body: [],
        match: [MockApiClient.matchQuery({statsPeriod: '7d'})],
      });

      act(() => {
        PageFiltersStore.updateDateTime({
          period: '7d',
          start: null,
          end: null,
          utc: null,
        });
      });
      rerender(chartElement(DiscoverDatasets.ERRORS, '7d'));

      await waitFor(() => expect(eventsStatsMock).toHaveBeenCalled());
      expect(screen.getByTestId('loading-placeholder')).toBeInTheDocument();
      expect(screen.queryByTestId('events-request-loading')).not.toBeInTheDocument();

      await act(async () => {
        droppedData.resolve();
        await droppedData.promise;
      });

      await waitFor(() =>
        expect(screen.queryByTestId('loading-placeholder')).not.toBeInTheDocument()
      );
      expect(screen.queryByTestId('events-request-loading')).not.toBeInTheDocument();
    });

    it('requests dropped errors without a Layers control', async () => {
      const droppedDataMock = mockDroppedData();

      renderChart(DiscoverDatasets.ERRORS);

      await waitFor(() =>
        expect(droppedDataMock).toHaveBeenCalledWith(
          '/organizations/org-slug/events-dropped/',
          expect.objectContaining({
            query: expect.objectContaining({dataset: 'errors', interval: '1h'}),
          })
        )
      );
      expect(screen.queryByLabelText('Chart layers')).not.toBeInTheDocument();
    });

    it('requests errors-scoped annotations', async () => {
      mockDroppedData();
      const statsMock = MockApiClient.addMockResponse({
        url: '/organizations/org-slug/timeseries-annotations/stats/',
        body: [],
      });

      render(chartElement(DiscoverDatasets.ERRORS), {
        organization: OrganizationFixture({
          features: [...droppedDataOrganization.features, 'timeseries-annotations'],
        }),
      });

      await waitFor(() =>
        expect(statsMock).toHaveBeenCalledWith(
          '/organizations/org-slug/timeseries-annotations/stats/',
          expect.objectContaining({
            query: expect.objectContaining({scope: ['errors', 'global']}),
          })
        )
      );
    });

    it('does not request dropped data for other datasets', async () => {
      const droppedDataMock = mockDroppedData();

      renderChart(DiscoverDatasets.TRANSACTIONS);

      expect(await screen.findByText(/Display/)).toBeInTheDocument();
      expect(droppedDataMock).not.toHaveBeenCalled();
    });
  });
});
