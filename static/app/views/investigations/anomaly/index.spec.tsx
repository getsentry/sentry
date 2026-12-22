import {OrganizationFixture} from 'sentry-fixture/organization';

import {act, cleanup, render, screen, userEvent} from 'sentry-test/reactTestingLibrary';

import {formatDateTime} from '@sentry/scraps/dateTime';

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
    url: '/organizations/org-slug/notebooks/42/',
    body: {id: '42', summary: null, summaryDescription: null, actionRequests: []},
  });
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
      ...['inventory', 'delivery', 'tax'].map(name => ({
        ...root!,
        series: {...rootSeries, dimensionValue: `${name}.example.com`},
      })),
      {...root!, series: {...rootSeries, metric: 'failure_rate'}},
    ];
    const replay = MockApiClient.addMockResponse({
      url: `${base}series/evaluate/`,
      match: [
        MockApiClient.matchQuery({
          ...rootSeries,
          projectId: '7',
          detectedAt: anomalyFixture.detectedAt,
          startedAt: anomalyFixture.evidence.startedAt,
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
    expect(
      screen.getByText(/6 other metrics changed within five minutes/)
    ).toBeInTheDocument();
    expect(screen.getByText('inventory.example.com')).toBeInTheDocument();
    expect(screen.getByText('delivery.example.com')).toBeInTheDocument();
    expect(screen.getByText('tax.example.com')).toBeInTheDocument();
    expect(screen.getAllByText('payments.example.com')).toHaveLength(1);
    expect(screen.getAllByText('Concurrent')).toHaveLength(4);
    expect(replay).toHaveBeenCalledTimes(1);
    expect(screen.getByRole('button', {name: 'View investigation'})).toHaveAttribute(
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

  it('keeps the same replay window when more minutes settle and live data is opened', async () => {
    mockEvidence(anomalyFixture);
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events/',
      body: {data: []},
    });
    const evaluation = evaluationFixture();
    const partial = {
      ...evaluation,
      opens: [],
      minutes: evaluation.minutes.slice(0, 14),
      replayedTo: evaluation.minutes[14]!.timestamp,
    };
    MockApiClient.addMockResponse({url: `${base}series/evaluate/`, body: partial});
    const current = MockApiClient.addMockResponse({
      url: `${base}series/current/`,
      match: [MockApiClient.matchQuery({...rootSeries, projectId: '7'})],
      body: {minutes: evaluation.minutes, evaluatedTo: evaluation.replayedTo},
    });
    const windowLabel = `from ${formatDateTime(Date.parse(evaluation.displayStart))} to ${formatDateTime(Date.parse(evaluation.displayEnd))}`;
    const first = render(<AnomalyView />, options);
    expect(
      await screen.findByRole('img', {name: /Calls to payments/})
    ).toHaveAccessibleName(expect.stringContaining(windowLabel));
    expect(screen.getByText(/Replayed up to/)).toBeInTheDocument();
    expect(current).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole('button', {name: 'View live'}));
    expect(
      await screen.findByText('Live: Calls to payments.example.com')
    ).toBeInTheDocument();
    expect(
      screen.getByRole('img', {name: /Calls to payments.*At detection/})
    ).toHaveAccessibleName(expect.stringContaining(windowLabel));
    await userEvent.click(screen.getByRole('button', {name: 'Hide live chart'}));
    expect(screen.queryByText(/Live: Calls/)).not.toBeInTheDocument();
    first.unmount();

    MockApiClient.addMockResponse({
      url: `${base}series/evaluate/`,
      body: {...evaluation, opens: [], replayedTo: evaluation.displayEnd},
    });
    render(<AnomalyView />, options);
    expect(
      await screen.findByRole('img', {name: /Calls to payments/})
    ).toHaveAccessibleName(expect.stringContaining(windowLabel));
    expect(screen.queryByText(/Replayed up to/)).not.toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'View live'})).toBeInTheDocument();
  });

  describe('refreshing measurements', () => {
    beforeEach(() => {
      jest.useFakeTimers();
      mockEvidence({...anomalyFixture, isOpen: false});
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/events/',
        body: {data: []},
      });
    });

    afterEach(async () => {
      try {
        cleanup();
        await act(() => jest.runOnlyPendingTimersAsync());
      } finally {
        jest.useRealTimers();
      }
    });

    it('shows current measurements without a replay and clears them when the series disappears', async () => {
      const user = userEvent.setup({advanceTimers: jest.advanceTimersByTime});
      MockApiClient.addMockResponse({url: `${base}series/evaluate/`, statusCode: 404});
      const {minutes, replayedTo} = evaluationFixture();
      MockApiClient.addMockResponse({
        url: `${base}series/current/`,
        body: {minutes, evaluatedTo: replayedTo},
      });
      render(<AnomalyView />, options);
      expect(
        await screen.findByText('No measurements available for this time range.')
      ).toBeInTheDocument();
      await user.click(screen.getByRole('button', {name: 'View live'}));
      expect(await screen.findByText(/Live: Calls to payments/)).toBeInTheDocument();
      MockApiClient.addMockResponse({url: `${base}series/current/`, statusCode: 404});
      await act(() => jest.advanceTimersByTimeAsync(60_000));
      expect(
        await screen.findByText('No live measurements available.')
      ).toBeInTheDocument();
      expect(screen.queryByText(/Live: Calls to payments/)).not.toBeInTheDocument();
    });

    it('retains the last replay and stops polling after a terminal refresh failure', async () => {
      MockApiClient.addMockResponse({
        url: `${base}series/evaluate/`,
        body: {...evaluationFixture(), opens: []},
      });
      render(<AnomalyView />, options);
      expect(await screen.findByText(/Replayed up to/)).toBeInTheDocument();
      const missing = MockApiClient.addMockResponse({
        url: `${base}series/evaluate/`,
        statusCode: 404,
      });
      await act(() => jest.advanceTimersByTimeAsync(150_000));
      expect(await screen.findByText(/Could not refresh the replay/)).toBeInTheDocument();
      expect(
        screen.getByRole('img', {name: /Calls to payments.*At detection/})
      ).toBeInTheDocument();
      await act(() => jest.advanceTimersByTimeAsync(300_000));
      expect(missing).toHaveBeenCalledTimes(1);
    });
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
      detectedAt: '2000-12-08T09:33:00Z',
      evidence: {
        ...anomalyFixture.evidence,
        startedAt: '2000-12-08T09:30:00Z',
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
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events-stats/',
      match: [
        MockApiClient.matchQuery({
          dataset: 'errors',
          project: '7',
          environment: 'production',
          query: 'issue.id:123',
          start: '2000-12-08T09:00:00.000Z',
          end: '2000-12-08T10:03:00.000Z',
          interval: '1m',
          yAxis: 'count_unique(user)',
        }),
      ],
      body: {
        data: [
          [Date.parse('2000-12-08T09:30:00Z') / 1000, [{count: 4}]],
          [Date.parse('2000-12-08T09:31:00Z') / 1000, [{count: 3}]],
        ],
      },
    });
    render(<AnomalyView />, options);
    expect(
      await screen.findByText('Unique users per minute · Peak: 4')
    ).toBeInTheDocument();
    expect(
      screen.getByRole('img', {name: /Unique users per minute/})
    ).toHaveAccessibleName(
      expect.stringContaining(
        `Peak: 4 at ${formatDateTime(Date.parse('2000-12-08T09:30:00Z'))}`
      )
    );
    expect(await screen.findByText('Resolved')).toBeInTheDocument();
    expect(screen.getByText('(5 affected users vs 0 threshold)')).toBeInTheDocument();
    expect(
      await screen.findByText(/No events found for the lead issue/)
    ).toBeInTheDocument();
    expect(screen.queryByRole('heading', {name: 'What changed'})).not.toBeInTheDocument();
  });
});
