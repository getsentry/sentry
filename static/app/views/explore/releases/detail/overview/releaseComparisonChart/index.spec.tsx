import type {OnUrlUpdateFunction} from 'nuqs/adapters/testing';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {ProjectFixture} from 'sentry-fixture/project';
import {ReleaseFixture} from 'sentry-fixture/release';
import {
  SessionUserCountByStatus2Fixture,
  SessionUserCountByStatusFixture,
} from 'sentry-fixture/sessions';

import {render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';
import type {RouterConfig} from 'sentry-test/reactTestingLibrary';

import {type ReleaseProject, ReleaseComparisonChartType} from 'sentry/types/release';
import {DiscoverDatasets} from 'sentry/utils/discover/types';
import {ReleaseComparisonChart} from 'sentry/views/explore/releases/detail/overview/releaseComparisonChart';

import {ReleaseEventsChart} from './releaseEventsChart';

describe('Releases > Detail > Overview > ReleaseComparison', () => {
  const organization = OrganizationFixture();
  const rawProject = ProjectFixture();
  const release = ReleaseFixture();
  const initialRouterConfig: RouterConfig = {
    location: {
      pathname: `/organizations/${organization.slug}/releases/${release.version}/`,
      query: {},
    },
    routes: ['/organizations/:orgId/releases/:release/'],
  };
  const api = new MockApiClient();
  const releaseSessions = SessionUserCountByStatusFixture();
  const allSessions = SessionUserCountByStatus2Fixture();

  beforeEach(() => {
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events/`,
      body: {data: []},
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/issues-count/`,
      body: 0,
    });
  });

  const project: ReleaseProject = {
    ...rawProject,
    id: parseInt(rawProject.id, 10),
    newGroups: 0,
    platform: 'java',
    platforms: ['java'],
  };

  it('displays correct all/release/change data', async () => {
    render(
      <ReleaseComparisonChart
        release={release}
        releaseSessions={releaseSessions}
        allSessions={allSessions}
        loading={false}
        reloading={false}
        errored={false}
        project={project}
        api={api}
        hasHealthData
      />,
      {organization, initialRouterConfig}
    );

    await waitFor(() =>
      expect(screen.getByTestId('release-comparison-table')).toHaveTextContent('95.006%')
    );

    expect(screen.getByLabelText('Chart Title')).toHaveTextContent(
      'Crash Free Session Rate'
    );
    expect(screen.getByLabelText('Chart Value')).toHaveTextContent(/95\.006% 4\.51%/);

    expect(screen.getAllByRole('radio')).toHaveLength(3);

    // lazy way to make sure that all percentages are calculated correctly
    expect(
      screen.getByTestId('release-comparison-table').textContent
    ).toMatchInlineSnapshot(
      '"DescriptionAll ReleasesThis ReleaseChangeCrash Free Session Rate0 handled issues0 unhandled issues99.516%95.006%4.51% Crash Free User Rate99.908%75%24.908% Failure Rate———Show 4 Others"'
    );
  });

  it('can change chart by clicking on a row', async () => {
    const onNuqsUrlUpdate = jest.fn<
      ReturnType<OnUrlUpdateFunction>,
      Parameters<OnUrlUpdateFunction>
    >();
    const {router} = render(
      <ReleaseComparisonChart
        release={release}
        releaseSessions={releaseSessions}
        allSessions={allSessions}
        loading={false}
        reloading={false}
        errored={false}
        project={project}
        api={api}
        hasHealthData
      />,
      {organization, initialRouterConfig, onNuqsUrlUpdate}
    );

    await userEvent.click(screen.getByLabelText(/crash free user rate/i));

    await waitFor(() =>
      expect(router.location.query).toEqual(
        expect.objectContaining({chart: 'crashFreeUsers'})
      )
    );
    expect(onNuqsUrlUpdate).toHaveBeenCalledWith(
      expect.objectContaining({options: expect.objectContaining({history: 'push'})})
    );

    expect(screen.getByLabelText('Chart Title')).toHaveTextContent(
      'Crash Free User Rate'
    );
    expect(screen.getByLabelText('Chart Value')).toHaveTextContent(/75% 24\.908%/);
  });

  it('can expand row to show more charts', async () => {
    render(
      <ReleaseComparisonChart
        release={release}
        releaseSessions={releaseSessions}
        allSessions={allSessions}
        loading={false}
        reloading={false}
        errored={false}
        project={project}
        api={api}
        hasHealthData
      />,
      {organization, initialRouterConfig}
    );

    for (const toggle of screen.getAllByLabelText(/toggle chart/i)) {
      await userEvent.click(toggle);
    }

    await userEvent.click(screen.getByLabelText(/toggle additional/i));

    expect(screen.getAllByRole('radio')).toHaveLength(17);
    // lazy way to make sure that all percentages are calculated correctly
    expect(
      screen.getByTestId('release-comparison-table').textContent
    ).toMatchInlineSnapshot(
      '"DescriptionAll ReleasesThis ReleaseChangeCrash Free Session Rate0 handled issues0 unhandled issues99.516%95.006%4.51% Healthy98.564%94.001%4.563% Abnormal0%0%0% Errored0.953%1.005%0.052% Unhandled0%0%0% Crashed Session Rate0.484%4.994%4.511% Crash Free User Rate99.908%75%24.908% Healthy98.994%72.022%26.972% Abnormal0%0%0% Errored0.914%2.493%1.579% Unhandled0%0%0% Crashed User Rate0.092%25.485%25.393% Failure Rate———Session Count205K9.8K—User Count100K361—Error Count———Transaction Count———Hide 4 Others"'
    );

    // toggle back
    for (const toggle of screen.getAllByLabelText(/toggle chart/i)) {
      await userEvent.click(toggle);
    }
    await userEvent.click(screen.getByLabelText(/toggle additional/i));

    expect(screen.getAllByRole('radio')).toHaveLength(3);
  });

  it('does not show expanders if there is no health data', async () => {
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events-stats/`,
      body: [],
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events/`,
      body: [],
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/issues-count/`,
      body: 0,
    });
    const noHealthDataOrganization = OrganizationFixture({
      features: [...organization.features, 'discover-basic'],
    });

    render(
      <ReleaseComparisonChart
        release={release}
        releaseSessions={null}
        allSessions={null}
        loading={false}
        reloading={false}
        errored={false}
        project={project}
        api={api}
        hasHealthData={false}
      />,
      {organization: noHealthDataOrganization, initialRouterConfig}
    );

    expect(await screen.findAllByRole('radio')).toHaveLength(3);
    expect(screen.queryByLabelText(/toggle chart/i)).not.toBeInTheDocument();
    expect(screen.queryByLabelText(/toggle additional/i)).not.toBeInTheDocument();
  });

  it('queries the spans dataset for transaction totals', async () => {
    const performanceOrganization = OrganizationFixture({
      features: [...organization.features],
    });

    MockApiClient.addMockResponse({
      url: `/organizations/${performanceOrganization.slug}/events-stats/`,
      body: {},
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${performanceOrganization.slug}/issues-count/`,
      body: {},
    });
    const eventsRequest = MockApiClient.addMockResponse({
      url: `/organizations/${performanceOrganization.slug}/events/`,
      body: {
        data: [{'failure_rate()': 0.1, 'count()': 100}],
        meta: {fields: {'failure_rate()': 'percentage', 'count()': 'integer'}},
      },
    });

    render(
      <ReleaseComparisonChart
        release={release}
        releaseSessions={releaseSessions}
        allSessions={allSessions}
        loading={false}
        reloading={false}
        errored={false}
        project={project}
        api={api}
        hasHealthData
      />,
      {organization: performanceOrganization, initialRouterConfig}
    );

    await waitFor(() => {
      expect(eventsRequest).toHaveBeenCalledWith(
        `/organizations/${performanceOrganization.slug}/events/`,
        expect.objectContaining({
          query: expect.objectContaining({
            dataset: DiscoverDatasets.SPANS,
            query: expect.stringContaining('is_transaction:true'),
          }),
        })
      );
    });
  });

  it.each([
    [ReleaseComparisonChartType.FAILURE_RATE, 2],
    [ReleaseComparisonChartType.TRANSACTION_COUNT, 1],
  ])('queries the spans dataset for the %s timeseries', async (chartType, callCount) => {
    const eventsStatsRequest = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events-stats/`,
      body: {data: []},
    });

    render(
      <ReleaseEventsChart
        release={release}
        project={project}
        chartType={chartType}
        value={null}
        diff={null}
        period="14d"
      />,
      {organization, initialRouterConfig}
    );

    await waitFor(() => {
      expect(eventsStatsRequest).toHaveBeenCalledTimes(callCount);
    });

    for (const [, options] of eventsStatsRequest.mock.calls) {
      expect(options).toEqual(
        expect.objectContaining({
          query: expect.objectContaining({
            dataset: DiscoverDatasets.SPANS,
            query: expect.stringContaining('is_transaction:true'),
          }),
        })
      );
    }
  });
});
