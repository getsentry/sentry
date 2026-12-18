import {OrganizationFixture} from 'sentry-fixture/organization';

import {render, screen} from 'sentry-test/reactTestingLibrary';

import AnomaliesPage from 'sentry/views/explore/anomalies';

const event = {
  id: '1',
  investigationId: '77',
  groupKey: 'g1',
  projectId: '1',
  environment: 'prod',
  signal: 'endpoints',
  metric: 'p95_duration',
  dimensionValue: '/api/checkout',
  changeType: 'slowdown',
  actual: 900,
  expected: 300,
  title: 'Endpoint latency increased',
  urgency: 'high',
  reason: null,
  detectedAt: new Date().toISOString(),
  startedAt: new Date().toISOString(),
  resolvedAt: null,
};

describe('Anomalies', () => {
  const organization = OrganizationFixture();
  const url = `/organizations/${organization.slug}/anomaly-detection/events/`;

  it('lists ongoing, resolved and ruled out anomalies by status', async () => {
    MockApiClient.addMockResponse({
      url,
      match: [MockApiClient.matchQuery({status: 'open'})],
      body: [{...event, status: 'open'}],
      headers: {'X-Hits': '1'},
    });
    MockApiClient.addMockResponse({
      url,
      match: [MockApiClient.matchQuery({status: 'resolved'})],
      body: [],
      headers: {'X-Hits': '0'},
    });
    MockApiClient.addMockResponse({
      url,
      match: [MockApiClient.matchQuery({status: 'ruled_out'})],
      body: [
        {
          ...event,
          id: '2',
          investigationId: null,
          status: 'ruled_out',
          reason: 'routine',
          urgency: null,
        },
      ],
      headers: {'X-Hits': '1'},
    });

    render(<AnomaliesPage />, {organization});

    expect(
      await screen.findByText('Endpoint latency increased · /api/checkout')
    ).toBeInTheDocument();
    expect(
      screen.getByRole('link', {name: 'Endpoint latency increased · /api/checkout'})
    ).toHaveAttribute(
      'href',
      `/organizations/${organization.slug}/seer/investigations/77/anomaly/`
    );
    expect(screen.getByRole('tab', {name: /Ongoing 1/})).toBeInTheDocument();
    expect(screen.getByRole('tab', {name: /Ruled out 1/})).toBeInTheDocument();
  });

  it('shows an error when the events request fails', async () => {
    MockApiClient.addMockResponse({url, statusCode: 500, body: {}});
    render(<AnomaliesPage />, {organization});
    expect(await screen.findByText(/Could not load anomalies/)).toBeInTheDocument();
  });
});
