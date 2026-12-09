import {OrganizationFixture} from 'sentry-fixture/organization';

import {render, screen, waitFor} from 'sentry-test/reactTestingLibrary';

import {Dataset, EventTypes} from 'sentry/views/alerts/rules/metric/types';
import {DetectorDataset} from 'sentry/views/detectors/datasetConfig/types';

import {MetricDetectorChart} from './metricDetectorChart';

function ApplicationMetricsChart({aggregate}: {aggregate: string}) {
  return (
    <MetricDetectorChart
      detectorDataset={DetectorDataset.METRICS}
      dataset={Dataset.EVENTS_ANALYTICS_PLATFORM}
      aggregate={aggregate}
      interval={3600}
      query=""
      eventTypes={[EventTypes.TRACE_ITEM_METRIC]}
      environment={undefined}
      projectId="1"
      conditions={[]}
      detectionType="static"
      comparisonDelta={undefined}
      sensitivity={undefined}
      thresholdType={undefined}
    />
  );
}

describe('MetricDetectorChart', () => {
  const organization = OrganizationFixture();

  beforeEach(() => {
    MockApiClient.clearMockResponses();
  });

  it('prompts for an equation without querying when the equation is empty', () => {
    const eventsStatsRequest = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events-stats/`,
      body: {data: []},
    });

    render(<ApplicationMetricsChart aggregate="equation|" />, {organization});

    expect(screen.getByText('Enter an equation to preview results')).toBeInTheDocument();
    expect(screen.queryByText('Error loading chart data')).not.toBeInTheDocument();
    expect(eventsStatsRequest).not.toHaveBeenCalled();
  });

  it('queries the equation when it has an expression', async () => {
    const eventsStatsRequest = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events-stats/`,
      body: {data: []},
    });

    render(
      <ApplicationMetricsChart aggregate="equation|sum(value,metric.a,counter,-) * 2" />,
      {organization}
    );

    await waitFor(() => expect(eventsStatsRequest).toHaveBeenCalled());
    expect(
      screen.queryByText('Enter an equation to preview results')
    ).not.toBeInTheDocument();
  });

  it('refetches at full accuracy when the first scan is partial', async () => {
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events-stats/`,
      match: [MockApiClient.matchQuery({sampling: 'NORMAL'})],
      body: {data: [[1, [{count: 0}]]], meta: {dataScanned: 'partial'}},
    });
    const fullAccuracyRequest = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events-stats/`,
      match: [MockApiClient.matchQuery({sampling: 'HIGHEST_ACCURACY'})],
      body: {data: [[1, [{count: 100}]]], meta: {dataScanned: 'full'}},
    });

    render(<ApplicationMetricsChart aggregate="count(value)" />, {organization});

    await waitFor(() => expect(fullAccuracyRequest).toHaveBeenCalled());
    await waitFor(() =>
      expect(
        screen.queryByText('Showing sampled data, loading full data...')
      ).not.toBeInTheDocument()
    );
    expect(
      screen.queryByText(
        'Showing sampled data, which may differ from what the monitor evaluates'
      )
    ).not.toBeInTheDocument();
  });

  it('does not refetch when the first scan is full', async () => {
    const normalRequest = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events-stats/`,
      match: [MockApiClient.matchQuery({sampling: 'NORMAL'})],
      body: {data: [[1, [{count: 100}]]], meta: {dataScanned: 'full'}},
    });
    const fullAccuracyRequest = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events-stats/`,
      match: [MockApiClient.matchQuery({sampling: 'HIGHEST_ACCURACY'})],
      body: {data: []},
    });

    render(<ApplicationMetricsChart aggregate="count(value)" />, {organization});

    await waitFor(() => expect(normalRequest).toHaveBeenCalled());
    expect(fullAccuracyRequest).not.toHaveBeenCalled();
    expect(screen.queryByText(/Showing sampled data/)).not.toBeInTheDocument();
  });

  it('labels the preview as sampled when the full accuracy query fails', async () => {
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events-stats/`,
      match: [MockApiClient.matchQuery({sampling: 'NORMAL'})],
      body: {data: [[1, [{count: 0}]]], meta: {dataScanned: 'partial'}},
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events-stats/`,
      match: [MockApiClient.matchQuery({sampling: 'HIGHEST_ACCURACY'})],
      statusCode: 400,
      body: {detail: 'Query timed out'},
    });

    render(<ApplicationMetricsChart aggregate="count(value)" />, {organization});

    expect(
      await screen.findByText(
        'Showing sampled data, which may differ from what the monitor evaluates'
      )
    ).toBeInTheDocument();
  });
});
