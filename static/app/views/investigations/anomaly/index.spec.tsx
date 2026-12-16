import {OrganizationFixture} from 'sentry-fixture/organization';

import {render, screen, userEvent} from 'sentry-test/reactTestingLibrary';

import {testableWindowLocation} from 'sentry/utils/testableWindowLocation';

import {anomalyFixture, evaluationFixture, rootSeries} from './fixtures';
import AnomalyView from './index';

const options = {
  organization: OrganizationFixture({features: ['investigations'], openMembership: true}),
  initialRouterConfig: {
    location: {pathname: '/organizations/org-slug/seer/investigations/42/anomaly/'},
    route: '/organizations/:orgId/seer/investigations/:investigationId/anomaly/',
  },
};
const base = '/organizations/org-slug/anomaly-detection/';

function mockEvidence(body: typeof anomalyFixture) {
  MockApiClient.addMockResponse({
    url: `${base}anomaly/`,
    match: [MockApiClient.matchQuery({investigationId: '42'})],
    body,
  });
}

describe('Anomaly detail', () => {
  it('compares distinct nearby changes only within the triggering environment', async () => {
    mockEvidence(anomalyFixture);
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events/',
      body: {data: []},
    });
    const evaluation = evaluationFixture();
    const [root, db, endpoint] = evaluation.opens;
    evaluation.opens = [
      root!,
      {
        ...db!,
        series: {...db!.series, environment: 'staging', dimensionValue: 'staging-db'},
      },
      {
        ...db!,
        startedAt: evaluation.displayStart,
        series: {...db!.series, dimensionValue: 'earlier-db'},
      },
      db!,
      db!,
      endpoint!,
    ];
    const replay = MockApiClient.addMockResponse({
      url: `${base}series/evaluate/`,
      match: [
        MockApiClient.matchQuery({
          ...rootSeries,
          projectId: '7',
          detectedAt: anomalyFixture.detectedAt,
        }),
      ],
      body: evaluation,
    });
    for (const open of [db!, endpoint!]) {
      MockApiClient.addMockResponse({
        url: `${base}series/evaluate/`,
        match: [MockApiClient.matchQuery(open.series)],
        body: evaluationFixture(open.series, 138, 2),
      });
    }
    render(<AnomalyView />, options);
    expect(
      await screen.findByText('4 of 5 minutes flagged in the replay')
    ).toBeInTheDocument();
    expect(
      await screen.findByText('orders database · p95 latency · 6.9× slower')
    ).toBeInTheDocument();
    expect(
      screen.getByRole('img', {
        name: /Calls to payments.*At detection: 1.04s. Expected: 20ms. Normal range:/,
      })
    ).toBeInTheDocument();
    expect(screen.queryByText(/staging-db|earlier-db/)).not.toBeInTheDocument();
    expect(replay).toHaveBeenCalledTimes(1);
    expect(screen.getByRole('button', {name: 'Open investigation'})).toHaveAttribute(
      'href',
      '/organizations/org-slug/seer/investigations/42/'
    );
    await userEvent.click(screen.getByRole('button', {name: 'Chart & query'}));
    expect(screen.getByText(/p95\(span.duration\)/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', {name: 'Send to Claude'}));
    expect(testableWindowLocation.assign).toHaveBeenCalledWith(
      expect.stringMatching(/^claude:\/\/code\/new\?q=.*payments.example.com/)
    );
  });

  it('does not infer a verdict or duration from a reopened change point', async () => {
    mockEvidence({
      ...anomalyFixture,
      evidence: {
        ...anomalyFixture.evidence,
        signal: 'error_rate',
        metric: 'errors/req',
        changeType: 'change_point',
        startedAt: '2026-12-01T05:00:00Z',
        dimensionValue: null,
      },
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events/',
      body: {data: []},
    });
    const evaluation = evaluationFixture();
    MockApiClient.addMockResponse({
      url: `${base}series/evaluate/`,
      body: {
        ...evaluation,
        opens: [],
        minutes: evaluation.minutes.map(point => ({
          ...point,
          flagged: false,
          episodeOpen: false,
        })),
      },
    });
    render(<AnomalyView />, options);
    expect(
      await screen.findByText('This replay does not evaluate sustained shifts.')
    ).toBeInTheDocument();
    expect(screen.getByText('Group open')).toBeInTheDocument();
    expect(screen.queryByText(/minutes flagged/)).not.toBeInTheDocument();
    expect(screen.queryByText('Replayed episode')).not.toBeInTheDocument();
  });

  it('distinguishes an episode already open at the start of a replay from a new opening', async () => {
    mockEvidence(anomalyFixture);
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events/',
      body: {data: []},
    });
    const evaluation = evaluationFixture();
    MockApiClient.addMockResponse({
      url: `${base}series/evaluate/`,
      body: {
        ...evaluation,
        opens: [],
        minutes: evaluation.minutes.map(point => ({...point, episodeOpen: true})),
      },
    });
    render(<AnomalyView />, options);
    expect(
      await screen.findByText('No matching episode opening in this replay window.')
    ).toBeInTheDocument();
    expect(screen.getByText('Replayed episode')).toBeInTheDocument();
  });

  it('explains an inaccessible anomaly without exposing investigation details', async () => {
    MockApiClient.addMockResponse({url: `${base}anomaly/`, statusCode: 403});
    render(<AnomalyView />, options);
    expect(await screen.findByText(/This anomaly is unavailable/)).toBeInTheDocument();
    expect(
      screen.queryByRole('button', {name: 'Send to Claude'})
    ).not.toBeInTheDocument();
  });

  it('keeps the notebook snapshot usable without measurements or detector state', async () => {
    mockEvidence({
      ...anomalyFixture,
      isOpen: null,
      detectedAt: null,
      groupKey: null,
      urgency: null,
      seriesQuery: null,
      evidence: {
        ...anomalyFixture.evidence,
        actual: null,
        expected: null,
        startedAt: null,
        confidence: null,
      },
    });
    render(<AnomalyView />, options);
    expect(await screen.findByText('Status unknown')).toBeInTheDocument();
    expect(
      screen.getByText('No measurements available for this time range.')
    ).toBeInTheDocument();
    expect(screen.queryByText('Resolved')).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', {name: 'Mark noise'}));
    expect(screen.getByText('Noise')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', {name: 'Mark real'}));
    expect(screen.getByText('Real')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', {name: 'More assessment options'}));
    await userEvent.click(await screen.findByText('Clear assessment'));
    expect(screen.queryByText('Real')).not.toBeInTheDocument();
  });

  it('shows the impact threshold instead of treating a new issue as a measured series', async () => {
    mockEvidence({
      ...anomalyFixture,
      isOpen: false,
      evidence: {
        ...anomalyFixture.evidence,
        metric: 'users',
        signal: 'new_issue',
        changeType: 'new_failure_mode',
        dimensionValue: '123',
        actual: 5,
        expected: 0,
      },
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events/',
      body: {data: []},
    });
    render(<AnomalyView />, options);
    expect(await screen.findByText('Resolved')).toBeInTheDocument();
    expect(screen.getByText('(5 affected users vs 0 threshold)')).toBeInTheDocument();
    expect(
      await screen.findByText(/No events found for the lead issue/)
    ).toBeInTheDocument();
    expect(screen.queryByRole('heading', {name: 'What changed'})).not.toBeInTheDocument();
  });
});
