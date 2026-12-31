import {MemberFixture} from 'sentry-fixture/member';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {UserFixture} from 'sentry-fixture/user';

import {render, screen, userEvent, within} from 'sentry-test/reactTestingLibrary';

import {
  InvestigationDetailFixture,
  InvestigationMetricSourceFixture,
} from 'sentry/views/investigations/fixtures';
import type {
  InvestigationDetail,
  WorkflowReport,
} from 'sentry/views/investigations/types';

import {InvestigationEntityHeader} from './investigationEntityHeader';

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

const commonProps = {investigation: InvestigationDetailFixture(), comments: null};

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
      render(<InvestigationEntityHeader {...commonProps} titleTo={pathname} />);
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
      {status: 'running', label: 'Running…'},
      {status: 'awaiting_input', label: 'Awaiting input'},
      {status: 'failed', label: 'Failed'},
      {status: 'succeeded', label: 'Completed'},
      {status: 'cancelled', label: 'Cancelled'},
    ] as const)('tags a $status run', ({status, label}) => {
      render(
        <InvestigationEntityHeader
          {...commonProps}
          investigation={InvestigationDetailFixture({
            workflowReport: workflowReport({status}),
          })}
        />
      );
      expect(screen.getByText(label)).toBeInTheDocument();
    });
  });

  describe('run time', () => {
    it('is left out without a run', () => {
      render(<InvestigationEntityHeader {...commonProps} />);
      expect(screen.queryByText('Run time')).not.toBeInTheDocument();
    });

    it('shows the run duration', () => {
      render(
        <InvestigationEntityHeader
          {...commonProps}
          investigation={InvestigationDetailFixture({
            workflowReport: workflowReport({status: 'succeeded', activeSeconds: 72}),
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
            workflowReport: workflowReport({status: 'succeeded'}),
          })}
        />
      );
      const stats = screen.getByRole('list', {name: 'Investigation stats'});
      expect(within(stats).getByText('Run time')).toBeInTheDocument();
      expect(within(stats).getByText('No data')).toBeInTheDocument();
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
          comments={{count: 50, hasMore: true, isLoading: false, onClick: jest.fn()}}
        />
      );
      expect(screen.getByText('Comments')).toBeInTheDocument();
      expect(screen.getByRole('link', {name: '50+'})).toBeInTheDocument();
    });

    it('holds a skeleton while the comments load', () => {
      render(
        <InvestigationEntityHeader
          {...commonProps}
          comments={{count: null, hasMore: false, isLoading: true, onClick: jest.fn()}}
        />
      );
      expect(screen.queryByText('Comments')).not.toBeInTheDocument();
      expect(screen.queryByRole('link', {name: '0'})).not.toBeInTheDocument();
    });

    it('shows no data when the count is unknown', () => {
      render(
        <InvestigationEntityHeader
          {...commonProps}
          comments={{count: null, hasMore: false, isLoading: false, onClick: jest.fn()}}
        />
      );
      expect(screen.getByText('Comments')).toBeInTheDocument();
      expect(screen.getByText('No data')).toBeInTheDocument();
    });

    it('calls onClick once without following the link', async () => {
      const onClick = jest.fn();
      const {router} = render(
        <InvestigationEntityHeader
          {...commonProps}
          comments={{count: 3, hasMore: false, isLoading: false, onClick}}
        />,
        {initialRouterConfig: {location: {pathname}}}
      );

      await userEvent.click(screen.getByRole('link', {name: '3'}));

      expect(onClick).toHaveBeenCalledTimes(1);
      expect(router.location.hash).toBe('');
      expect(router.location.pathname).toBe(pathname);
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

    const automationTrigger: InvestigationDetail['trigger'] = {
      type: 'automation',
      automation: {id: '7', name: null, strategy: 'breached_metric_investigation'},
      runId: '42',
    };

    it('links the automation that started it, beside its source issue', () => {
      render(
        <InvestigationEntityHeader
          {...commonProps}
          investigation={InvestigationDetailFixture({
            sourceType: 'metric_open_period',
            source: InvestigationMetricSourceFixture(),
            trigger: automationTrigger,
          })}
        />,
        {organization: OrganizationFixture({features: ['seer-automations']})}
      );
      expect(
        screen.getByRole('link', {name: 'Automation Breached Metrics'})
      ).toHaveAttribute('href', '/organizations/org-slug/seer/automations/7/');
      expect(
        screen.getByRole('link', {name: 'Source Checkout error rate'})
      ).toBeInTheDocument();
    });

    it('names an automation the organization cannot open without a link', () => {
      render(
        <InvestigationEntityHeader
          {...commonProps}
          investigation={InvestigationDetailFixture({trigger: automationTrigger})}
        />
      );
      expect(screen.getByText('Breached Metrics')).toBeInTheDocument();
      expect(screen.queryByRole('link')).not.toBeInTheDocument();
    });

    it('links the monitor that started it instead of naming the source type', () => {
      render(
        <InvestigationEntityHeader
          {...commonProps}
          investigation={InvestigationDetailFixture({
            sourceType: 'detector',
            trigger: {
              type: 'detector',
              detector: {id: '9', name: 'Checkout latency', type: 'anomaly_detection'},
            },
          })}
        />
      );
      expect(
        screen.getByRole('link', {name: 'Monitor Checkout latency'})
      ).toHaveAttribute('href', '/organizations/org-slug/monitors/9/');
      expect(screen.queryByText('Detector')).not.toBeInTheDocument();
    });

    it('does not link a deleted monitor', () => {
      render(
        <InvestigationEntityHeader
          {...commonProps}
          investigation={InvestigationDetailFixture({
            trigger: {type: 'detector', detector: {id: '9', name: null, type: null}},
          })}
        />
      );
      expect(screen.getByText('Deleted')).toBeInTheDocument();
      expect(screen.queryByRole('link')).not.toBeInTheDocument();
    });

    it('names the user who started it', () => {
      render(
        <InvestigationEntityHeader
          {...commonProps}
          investigation={InvestigationDetailFixture({
            trigger: {type: 'user', user: UserFixture({name: 'Ivy Sanders Schneider'})},
          })}
        />
      );
      expect(screen.getByText('User')).toBeInTheDocument();
      expect(screen.getByText('Ivy Sanders Schneider')).toBeInTheDocument();
    });

    it("shows a manual investigation's prompt in a tooltip beside who started it", async () => {
      render(
        <InvestigationEntityHeader
          {...commonProps}
          investigation={InvestigationDetailFixture({
            source: {
              type: 'manual',
              ref: {},
              revision: null,
              prompt: 'Why is checkout slow?',
            },
            trigger: {type: 'user', user: UserFixture({name: 'Ivy Sanders Schneider'})},
          })}
        />
      );
      expect(screen.getByText('Ivy Sanders Schneider')).toBeInTheDocument();
      await userEvent.hover(screen.getByText('Manual investigation'));
      expect(await screen.findByText('Why is checkout slow?')).toBeInTheDocument();
    });

    it('falls back to the source type for a trigger type it does not know', () => {
      render(
        <InvestigationEntityHeader
          {...commonProps}
          investigation={InvestigationDetailFixture({
            trigger: {type: 'webhook'} as unknown as InvestigationDetail['trigger'],
          })}
        />
      );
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
                {name: 'Jo Park', email: 'jo@example.com'},
              ],
            }),
          })}
        />
      );
      const participants = screen.getByRole('list', {name: 'Participants'});
      expect(within(participants).getByText('Sam Lee')).toBeInTheDocument();
      expect(within(participants).getByText('Alex Chen')).toBeInTheDocument();
      expect(within(participants).queryByText('Jo Park')).not.toBeInTheDocument();
      expect(within(participants).getAllByTestId('letter_avatar-avatar')).toHaveLength(2);

      await userEvent.click(within(participants).getByRole('button', {name: '+1 more'}));
      expect(within(participants).getByText('Jo Park')).toBeInTheDocument();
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
