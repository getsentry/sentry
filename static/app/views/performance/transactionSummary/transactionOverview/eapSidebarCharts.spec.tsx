import {OrganizationFixture} from 'sentry-fixture/organization';

import {render, screen, waitFor} from 'sentry-test/reactTestingLibrary';

import {
  webVitalScoreCountField,
  webVitalScoreField,
} from 'sentry/views/dashboards/utils/webVitalTraceMetricFields';
import {ORDER} from 'sentry/views/insights/browser/webVitals/types';

import {EAPSidebarCharts} from './eapSidebarCharts';

describe('EAPSidebarCharts', () => {
  beforeEach(() => {
    MockApiClient.clearMockResponses();

    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events/',
      body: {data: []},
    });

    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events-timeseries/',
      body: {
        timeSeries: [
          {
            yAxis: 'failure_rate()',
            values: [{timestamp: 1000000, value: 0.05}],
            meta: {interval: 3600, valueType: 'percentage', valueUnit: null},
          },
        ],
      },
    });
  });

  it('renders Performance Score widget when hasWebVitals is true', async () => {
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/dashboards/',
      body: [{id: '1', title: 'Test Dashboard'}],
    });

    render(<EAPSidebarCharts transactionName="test-txn" hasWebVitals />);
    expect(await screen.findByText('Performance Score')).toBeInTheDocument();
    expect(await screen.findByText('Failure Rate')).toBeInTheDocument();
  });

  it('does not render Performance Score widget when hasWebVitals is false', async () => {
    render(<EAPSidebarCharts transactionName="test-txn" hasWebVitals={false} />);
    expect(await screen.findByText('Failure Rate')).toBeInTheDocument();
    expect(screen.queryByText('Performance Score')).not.toBeInTheDocument();
  });

  it('renders performance score wheel widget', async () => {
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events/',
      body: {
        data: [
          {
            'performance_score(measurements.score.lcp)': 0.89,
            'performance_score(measurements.score.fcp)': 0.92,
            'performance_score(measurements.score.inp)': 0.75,
            'performance_score(measurements.score.cls)': 0.95,
            'performance_score(measurements.score.ttfb)': 0.88,
            'performance_score(measurements.score.total)': 0.87,
            'count_scores(measurements.score.total)': 100,
            'count_scores(measurements.score.lcp)': 100,
            'count_scores(measurements.score.fcp)': 100,
            'count_scores(measurements.score.inp)': 100,
            'count_scores(measurements.score.cls)': 100,
            'count_scores(measurements.score.ttfb)': 100,
          },
        ],
      },
      match: [
        (_url: string, options: Record<string, any>) =>
          Array.isArray(options.query?.field) &&
          options.query.field.includes('performance_score(measurements.score.total)'),
      ],
    });

    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events/',
      body: {data: [{'failure_rate()': 0.05}]},
      match: [
        (_url: string, options: Record<string, any>) =>
          Array.isArray(options.query?.field) &&
          options.query.field.includes('failure_rate()'),
      ],
    });

    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/dashboards/',
      body: [{id: '1', title: 'Test Dashboard'}],
    });

    render(<EAPSidebarCharts transactionName="test-txn" hasWebVitals />);

    // The wheel widget renders with the total score (0.87 * 100 = 87)
    expect(await screen.findByText('87')).toBeInTheDocument();
  });

  it('queries trace metrics for the score wheel when the flag is on', async () => {
    MockApiClient.addMockResponse({url: '/organizations/org-slug/dashboards/', body: []});
    const eventsMock = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events/',
      body: {
        data: [
          Object.fromEntries(
            ORDER.flatMap(vital => [
              [webVitalScoreField(vital), 0.9],
              [webVitalScoreCountField(vital), 100],
            ])
          ),
        ],
      },
    });

    render(<EAPSidebarCharts transactionName="test-txn" hasWebVitals />, {
      organization: OrganizationFixture({
        features: ['dashboards-web-vitals-trace-metrics'],
      }),
    });

    await waitFor(() => {
      expect(eventsMock).toHaveBeenCalledWith(
        '/organizations/org-slug/events/',
        expect.objectContaining({
          query: expect.objectContaining({
            dataset: 'tracemetrics',
            field: expect.arrayContaining([webVitalScoreField('lcp')]),
            query: 'transaction:test-txn',
          }),
        })
      );
    });
    expect(await screen.findByText('90')).toBeInTheDocument();
  });
});
