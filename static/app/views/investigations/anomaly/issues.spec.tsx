import {OrganizationFixture} from 'sentry-fixture/organization';

import {render, screen, userEvent} from 'sentry-test/reactTestingLibrary';

import {AffectedUsers, AnomalyIssues} from './issues';
import type {Anomaly} from './types';

const organization = OrganizationFixture();
const url = `/organizations/${organization.slug}/events/`;
const anomaly: Anomaly = {
  detectedAt: '2026-01-01T10:04:00Z',
  detectorId: '12',
  environment: 'production',
  evidence: {
    signal: 'errors',
    changeType: 'spike',
    dimensionValue: null,
    metric: 'count',
    startedAt: '2026-01-01T10:00:00Z',
    actual: null,
    expected: null,
    confidence: null,
  },
  groupKey: null,
  investigationId: '3',
  isOpen: null,
  projectId: '42',
  urgency: null,
};
const issue = {
  'issue.id': 123,
  issue: 'PROJ-1',
  'any(title)': 'TypeError',
  'count()': 610,
  'count_unique(user)': 77,
};

describe('AnomalyIssues', () => {
  it('never queries an invalid lead ID and scopes user counts to the empty environment', async () => {
    const stats = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events-stats/`,
      match: [
        MockApiClient.matchQuery({
          query: 'issue.id:123 AND (!has:environment OR environment:"")',
          yAxis: 'count_unique(user)',
          project: '42',
        }),
      ],
      body: {data: []},
    });
    const evidence = {...anomaly.evidence, signal: 'new_issue', dimensionValue: '123'};
    const {rerender} = render(
      <AffectedUsers
        anomaly={{...anomaly, evidence: {...evidence, dimensionValue: '123 OR 456'}}}
      />,
      {organization}
    );
    expect(
      screen.queryByRole('heading', {name: 'Affected users'})
    ).not.toBeInTheDocument();
    expect(stats).not.toHaveBeenCalled();
    rerender(<AffectedUsers anomaly={{...anomaly, evidence, environment: ''}} />);
    expect(
      await screen.findByText(
        'No user counts available for the lead issue in this window.'
      )
    ).toBeInTheDocument();
  });

  it('compares the same issues by ID across equal windows including the firing minute', async () => {
    const scope = {project: '42', environment: 'production', dataset: 'errors'};
    MockApiClient.addMockResponse({
      url,
      match: [
        MockApiClient.matchQuery({
          ...scope,
          start: '2026-01-01T10:00:00.000Z',
          end: '2026-01-01T10:05:00.000Z',
        }),
      ],
      body: {
        data: [
          issue,
          {
            ...issue,
            'issue.id': 456,
            issue: 'PROJ-2',
            'count()': 505,
            'count_unique(user)': 1,
          },
        ],
      },
    });
    MockApiClient.addMockResponse({
      url,
      match: [
        MockApiClient.matchQuery({
          ...scope,
          start: '2026-01-01T09:55:00.000Z',
          end: '2026-01-01T10:00:00.000Z',
          query: 'issue.id:[123,456]',
        }),
      ],
      body: {data: [{'issue.id': '123', 'count()': 334}]},
    });

    render(<AnomalyIssues anomaly={anomaly} />, {organization});

    expect(
      await screen.findByText('122/min (was 66.8/min), 77 users')
    ).toBeInTheDocument();
    expect(screen.getByText('101/min (was 0/min), 1 user')).toBeInTheDocument();
    expect(screen.getByRole('link', {name: 'PROJ-1 · TypeError'})).toHaveAttribute(
      'href',
      expect.stringContaining(`/organizations/${organization.slug}/issues/123/`)
    );
  });

  it('scopes a new issue to its lead ID and events with no environment, even for a single minute', async () => {
    const evidence = {...anomaly.evidence, signal: 'new_issue', dimensionValue: '123'};
    MockApiClient.addMockResponse({
      url,
      match: [
        MockApiClient.matchQuery({
          query: 'issue.id:123 AND (!has:environment OR environment:"")',
        }),
      ],
      body: {data: [issue]},
    });
    MockApiClient.addMockResponse({
      url,
      match: [
        MockApiClient.matchQuery({
          query: 'issue.id:[123] AND (!has:environment OR environment:"")',
        }),
      ],
      statusCode: 500,
    });

    render(
      <AnomalyIssues
        anomaly={{...anomaly, evidence, environment: '', detectedAt: evidence.startedAt}}
      />,
      {organization}
    );

    expect(
      await screen.findByText('Previous rates are unavailable.')
    ).toBeInTheDocument();
    expect(screen.getByText('610/min, 77 users')).toBeInTheDocument();
  });

  it('does not broaden a missing window or invalid issue ID to a project-wide search', () => {
    const events = MockApiClient.addMockResponse({url, body: {data: [issue]}});
    const {rerender} = render(
      <AnomalyIssues anomaly={{...anomaly, detectedAt: null}} />,
      {organization}
    );
    expect(
      screen.getByText('Issue data is unavailable for this anomaly.')
    ).toBeInTheDocument();

    rerender(
      <AnomalyIssues
        anomaly={{
          ...anomaly,
          evidence: {
            ...anomaly.evidence,
            signal: 'new_issue',
            dimensionValue: '123 OR 456',
          },
        }}
      />
    );
    expect(
      screen.getByText('Issue data is unavailable for this anomaly.')
    ).toBeInTheDocument();
    expect(events).not.toHaveBeenCalled();
  });

  it('retries the scoped search without fetching a comparison for an empty result', async () => {
    MockApiClient.addMockResponse({url, statusCode: 500});
    render(<AnomalyIssues anomaly={anomaly} />, {organization});
    expect(await screen.findByText('Could not load issues.')).toBeInTheDocument();

    const events = MockApiClient.addMockResponse({url, body: {data: []}});
    await userEvent.click(screen.getByRole('button', {name: 'Retry'}));
    expect(
      await screen.findByText('No errors found during detection.')
    ).toBeInTheDocument();
    expect(events).toHaveBeenCalledTimes(1);
  });
});
