import {MemberFixture} from 'sentry-fixture/member';
import {UserFixture} from 'sentry-fixture/user';

import {render, screen, userEvent, within} from 'sentry-test/reactTestingLibrary';

import {
  InvestigationDetailFixture,
  InvestigationMetricSourceFixture,
  InvestigationOrchestrationFixture,
} from 'sentry/views/investigations/fixtures';
import type {WorkflowReport} from 'sentry/views/investigations/types';

import {
  InvestigationEntityHeader,
  getViewerPresentation,
} from './investigationEntityHeader';

const presenceUrl = '/organizations/org-slug/notebooks/investigation-1/presence/';
const pathname = '/organizations/org-slug/seer/investigations/investigation-1/';

function mockPresence(
  viewers: Array<{active: boolean; lastSeen: string; userId: string}> = [],
  total = viewers.length
) {
  MockApiClient.addMockResponse({
    url: presenceUrl,
    method: 'PUT',
    body: {heartbeatIntervalMs: 5000, total, viewers},
  });
}

function workflowReport(overrides: Partial<WorkflowReport> = {}): WorkflowReport {
  return {
    active: false,
    activity: [],
    hypotheses: [],
    hypothesisBlockKeys: [],
    runId: 'run-1',
    summary: null,
    ...overrides,
  };
}

function scrollTarget() {
  const element = document.createElement('div');
  element.scrollIntoView = jest.fn();
  element.focus = jest.fn();
  return element;
}

const hiddenComments = {count: 0, hasMore: false, show: false};

const commonProps = {
  investigation: InvestigationDetailFixture(),
  orchestration: undefined,
  runStatus: null,
  comments: hiddenComments,
  composerRef: {current: null},
  activityRef: {current: null},
  titleType: 'text' as const,
};

describe('InvestigationEntityHeader', () => {
  beforeEach(() => {
    mockPresence();
  });

  describe('title', () => {
    it('shows the investigation title as a heading', () => {
      render(<InvestigationEntityHeader {...commonProps} />);
      expect(
        screen.getByRole('heading', {
          level: 2,
          name: 'Investigation, Investigate database latency',
        })
      ).toBeInTheDocument();
      expect(
        screen.queryByRole('link', {name: /Investigate database latency/})
      ).not.toBeInTheDocument();
    });

    it('links to the investigation in the preview', () => {
      render(<InvestigationEntityHeader {...commonProps} titleType="link" />);
      expect(
        screen.getByRole('link', {name: 'Investigation, Investigate database latency'})
      ).toHaveAttribute('href', pathname);
    });

    it('prefers the title a workflow is still writing', () => {
      render(
        <InvestigationEntityHeader
          {...commonProps}
          investigation={InvestigationDetailFixture({
            workflowReport: workflowReport({titlePreview: 'Checkout latency spike'}),
          })}
        />
      );
      expect(
        screen.getByRole('heading', {name: 'Investigation, Checkout latency spike'})
      ).toBeInTheDocument();
    });

    it.each([
      {variant: 'running', statusLabel: 'Running…'},
      {variant: 'awaitingInput', statusLabel: 'Needs input'},
      {variant: 'failed', statusLabel: 'Failed'},
      {variant: 'complete', statusLabel: 'Complete'},
      {variant: 'cancelled', statusLabel: 'Cancelled'},
    ] as const)('tags the $variant run status', runStatus => {
      render(<InvestigationEntityHeader {...commonProps} runStatus={runStatus} />);
      expect(screen.getByText(runStatus.statusLabel)).toBeInTheDocument();
    });
  });

  describe('run time', () => {
    it('is left out without a run', () => {
      render(<InvestigationEntityHeader {...commonProps} />);
      expect(screen.queryByText('Run time')).not.toBeInTheDocument();
    });

    it('shows the duration of a finished workflow', () => {
      render(
        <InvestigationEntityHeader
          {...commonProps}
          investigation={InvestigationDetailFixture({
            workflowReport: workflowReport({activeSeconds: 72, clockRunning: false}),
          })}
        />
      );
      const stats = screen.getByRole('list', {name: 'Investigation stats'});
      expect(within(stats).getByText('Run time')).toBeInTheDocument();
      expect(within(stats).getByText('1m 12s')).toBeInTheDocument();
    });

    it('shows no data while the elapsed time is unknown', () => {
      render(
        <InvestigationEntityHeader
          {...commonProps}
          investigation={InvestigationDetailFixture({
            workflowReport: workflowReport({queued: true, elapsedSeconds: null}),
          })}
        />
      );
      const stats = screen.getByRole('list', {name: 'Investigation stats'});
      expect(within(stats).getByText('Run time')).toBeInTheDocument();
      expect(within(stats).getByText('No data')).toBeInTheDocument();
    });

    it('shows the active time of an orchestration', () => {
      const orchestration = InvestigationOrchestrationFixture({
        status: 'completed',
        startedAt: '2025-01-01T00:00:00Z',
        finishedAt: '2025-01-01T00:06:00Z',
        activeSince: null,
        activeTimeElapsedSeconds: 34.5,
        serverTime: '2025-01-01T00:06:10Z',
      });
      render(
        <InvestigationEntityHeader
          {...commonProps}
          investigation={InvestigationDetailFixture({
            orchestration: {
              phase: 'complete',
              status: 'completed',
              heartbeatAt: '2025-01-01T00:06:00Z',
              notebookRevision: 5,
            },
          })}
          orchestration={orchestration}
        />
      );
      expect(screen.getByText('34.5s')).toBeInTheDocument();
    });
  });

  describe('comments', () => {
    it('is left out when hidden', () => {
      render(<InvestigationEntityHeader {...commonProps} />);
      expect(screen.queryByText('Comments')).not.toBeInTheDocument();
    });

    it('counts comments, with a plus when there are more', () => {
      render(
        <InvestigationEntityHeader
          {...commonProps}
          comments={{count: 50, hasMore: true, show: true}}
        />
      );
      expect(screen.getByText('Comments')).toBeInTheDocument();
      expect(screen.getByRole('link', {name: '50+'})).toBeInTheDocument();
    });

    it('scrolls to and focuses the composer without following the link', async () => {
      const composer = scrollTarget();
      const activity = scrollTarget();
      const {router} = render(
        <InvestigationEntityHeader
          {...commonProps}
          comments={{count: 3, hasMore: false, show: true}}
          composerRef={{current: composer}}
          activityRef={{current: activity}}
        />,
        {initialRouterConfig: {location: {pathname}}}
      );

      await userEvent.click(screen.getByRole('link', {name: '3'}));

      expect(composer.scrollIntoView).toHaveBeenCalledTimes(1);
      expect(composer.focus).toHaveBeenCalledWith({preventScroll: true});
      expect(activity.scrollIntoView).not.toHaveBeenCalled();
      expect(router.location.hash).toBe('');
      expect(router.location.pathname).toBe(pathname);
    });

    it('scrolls to the activity of an archived investigation', async () => {
      const composer = scrollTarget();
      const activity = scrollTarget();
      const {router} = render(
        <InvestigationEntityHeader
          {...commonProps}
          investigation={InvestigationDetailFixture({status: 'archived'})}
          comments={{count: 2, hasMore: false, show: true}}
          composerRef={{current: composer}}
          activityRef={{current: activity}}
        />,
        {initialRouterConfig: {location: {pathname}}}
      );

      await userEvent.click(screen.getByRole('link', {name: '2'}));

      expect(activity.scrollIntoView).toHaveBeenCalledTimes(1);
      expect(composer.scrollIntoView).not.toHaveBeenCalled();
      expect(composer.focus).not.toHaveBeenCalled();
      expect(router.location.hash).toBe('');
    });
  });

  describe('metadata', () => {
    it('links the source to its issue', () => {
      render(
        <InvestigationEntityHeader
          {...commonProps}
          investigation={InvestigationDetailFixture({
            sourceType: 'metric_open_period',
            source: InvestigationMetricSourceFixture(),
          })}
        />
      );
      expect(screen.getByRole('link', {name: /Checkout error rate/})).toHaveAttribute(
        'href',
        '/organizations/org-slug/issues/123/'
      );
    });

    it('names the source type without an issue', () => {
      render(<InvestigationEntityHeader {...commonProps} />);
      expect(screen.getByText('Manual investigation')).toBeInTheDocument();
    });

    it('shows the last update', () => {
      render(<InvestigationEntityHeader {...commonProps} />);
      const metadata = screen.getByRole('list', {name: 'Investigation properties'});
      expect(within(metadata).getByText('Last update')).toBeInTheDocument();
      expect(within(metadata).getByText(/Aug 13, 2026/)).toBeInTheDocument();
    });

    it('lists two participants with avatars and collapses the rest', async () => {
      render(
        <InvestigationEntityHeader
          {...commonProps}
          investigation={InvestigationDetailFixture({
            workflowReport: workflowReport({
              participants: [
                {name: 'Sam Lee'},
                {name: 'Alex Chen', email: 'alex@example.com'},
                {name: '', email: 'jo@example.com'},
              ],
            }),
          })}
        />
      );
      const participants = screen.getByRole('list', {name: 'Participants'});
      expect(within(participants).getByText('Sam Lee')).toBeInTheDocument();
      expect(within(participants).getByText('Alex Chen')).toBeInTheDocument();
      expect(within(participants).queryByText('jo@example.com')).not.toBeInTheDocument();
      expect(within(participants).getAllByTestId('letter_avatar-avatar')).toHaveLength(2);

      await userEvent.click(within(participants).getByRole('button', {name: '+1 more'}));
      expect(within(participants).getByText('jo@example.com')).toBeInTheDocument();
      expect(within(participants).getAllByTestId('letter_avatar-avatar')).toHaveLength(3);
    });

    it("shows a participant's email in a tooltip beside their name", async () => {
      render(
        <InvestigationEntityHeader
          {...commonProps}
          investigation={InvestigationDetailFixture({
            workflowReport: workflowReport({
              participants: [{name: 'Alex Chen', email: 'alex@example.com'}],
            }),
          })}
        />
      );
      await userEvent.hover(screen.getByText('Alex Chen'));
      expect(await screen.findByText('alex@example.com')).toBeInTheDocument();
    });

    it('leaves out participants when there are none', () => {
      render(
        <InvestigationEntityHeader
          {...commonProps}
          investigation={InvestigationDetailFixture({
            workflowReport: workflowReport({participants: []}),
          })}
        />
      );
      expect(screen.queryByRole('list', {name: 'Participants'})).not.toBeInTheDocument();
    });
  });

  describe('viewers', () => {
    it('names who is viewing now, who viewed earlier, and everyone else', async () => {
      const alice = UserFixture({
        id: '2',
        name: 'Alice Smith',
        email: 'alice@example.com',
      });
      const bob = UserFixture({id: '3', name: 'Bob Diaz', email: 'bob@example.com'});
      mockPresence(
        [
          {userId: alice.id, lastSeen: new Date().toISOString(), active: true},
          {
            userId: bob.id,
            lastSeen: new Date(Date.now() - 2 * 60 * 60 * 1000).toISOString(),
            active: false,
          },
        ],
        4
      );
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/members/',
        body: [MemberFixture({user: alice}), MemberFixture({user: bob})],
      });

      render(<InvestigationEntityHeader {...commonProps} />);

      expect(
        await screen.findByText(
          'Viewed by: Alice Smith (viewing now), Bob Diaz (viewed 2 hours ago), and 2 others'
        )
      ).toBeInTheDocument();
    });
  });
});

describe('getViewerPresentation', () => {
  it('emphasizes a viewer who is viewing now', () => {
    expect(
      getViewerPresentation({active: true, lastSeen: new Date().toISOString()})
    ).toEqual({status: {description: 'viewing now'}, tooltipTime: 'Now'});
  });

  it('mutes an earlier viewer and says when they viewed', () => {
    expect(
      getViewerPresentation({
        active: false,
        lastSeen: new Date(Date.now() - 2 * 60 * 60 * 1000).toISOString(),
      })
    ).toEqual({
      status: {variant: 'muted', description: 'viewed 2 hours ago'},
      tooltipTime: '2 hours ago',
    });
  });
});
