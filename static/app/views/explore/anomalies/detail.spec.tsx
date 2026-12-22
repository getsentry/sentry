import {OrganizationFixture} from 'sentry-fixture/organization';

import {render, screen, userEvent} from 'sentry-test/reactTestingLibrary';

import AnomalyEventView from './detail';

const anomaly = {
  eventId: '5',
  status: 'ruled_out',
  reason: 'routine',
  groupKey: 'seed|1',
  projectId: '1',
  detectorId: '9',
  investigationId: null,
  environment: 'prod',
  urgency: 'low',
  isOpen: null,
  detectedAt: '2026-12-08T09:33:00+00:00',
  evidence: {
    signal: 'endpoints',
    changeType: 'slowdown',
    metric: 'p95',
    dimensionValue: '/api/search',
    startedAt: '2026-12-08T09:30:00+00:00',
    actual: 900,
    expected: 300,
    confidence: null,
  },
};

describe('Anomaly event detail', () => {
  const organization = OrganizationFixture({
    features: ['investigations'],
    openMembership: true,
  });
  const base = `/organizations/${organization.slug}/anomaly-detection`;

  beforeEach(() => {
    MockApiClient.clearMockResponses();
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/notebooks/77/`,
      body: {id: '77', summary: null, summaryDescription: null, actionRequests: []},
    });
    MockApiClient.addMockResponse({url: `${base}/events/5/`, body: anomaly});
    MockApiClient.addMockResponse({
      url: `${base}/series/evaluate/`,
      statusCode: 404,
      body: {},
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events/`,
      body: {data: []},
    });
  });

  it('offers to launch an investigation for a ruled out anomaly', async () => {
    const launch = MockApiClient.addMockResponse({
      url: `${base}/events/5/investigate/`,
      method: 'POST',
      statusCode: 202,
      body: {},
    });
    render(<AnomalyEventView />, {
      organization,
      initialRouterConfig: {
        location: {pathname: `/organizations/${organization.slug}/explore/anomalies/5/`},
        route: '/organizations/:orgId/explore/anomalies/:anomalyId/',
      },
    });

    expect(await screen.findByText('Ruled out')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', {name: 'Launch investigation'}));
    expect(launch).toHaveBeenCalled();
  });

  it('links an investigated anomaly to its investigation', async () => {
    MockApiClient.addMockResponse({
      url: `${base}/events/5/`,
      body: {...anomaly, status: 'resolved', isOpen: false, investigationId: '77'},
    });
    render(<AnomalyEventView />, {
      organization,
      initialRouterConfig: {
        location: {pathname: `/organizations/${organization.slug}/explore/anomalies/5/`},
        route: '/organizations/:orgId/explore/anomalies/:anomalyId/',
      },
    });

    expect(
      await screen.findByRole('button', {name: 'View investigation'})
    ).toHaveAttribute(
      'href',
      `/organizations/${organization.slug}/seer/investigations/77/`
    );
  });
});
