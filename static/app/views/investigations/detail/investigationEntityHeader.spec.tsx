import {MemberFixture} from 'sentry-fixture/member';
import {UserFixture} from 'sentry-fixture/user';

import {render, screen, userEvent, within} from 'sentry-test/reactTestingLibrary';

import {
  InvestigationDetailFixture,
  InvestigationMetricSourceFixture,
} from 'sentry/views/investigations/fixtures';
import type {WorkflowReport} from 'sentry/views/investigations/types';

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

const commonProps = {
  investigation: InvestigationDetailFixture(),
  run: null,
  comments: null,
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
      {variant: 'running', statusLabel: 'Running…'},
      {variant: 'awaitingInput', statusLabel: 'Needs input'},
      {variant: 'failed', statusLabel: 'Failed'},
      {variant: 'complete', statusLabel: 'Complete'},
      {variant: 'cancelled', statusLabel: 'Cancelled'},
    ] as const)('tags the $variant run status', status => {
      render(
        <InvestigationEntityHeader
          {...commonProps}
          run={{
            status,
            timing: {key: 'run', seconds: null, ticking: false},
            isLoading: false,
          }}
        />
      );
      expect(screen.getByText(status.statusLabel)).toBeInTheDocument();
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
          run={{
            status: null,
            timing: {key: 'run', seconds: 72, ticking: false},
            isLoading: false,
          }}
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
          run={{
            status: null,
            timing: {key: 'run', seconds: null, ticking: false},
            isLoading: false,
          }}
        />
      );
      const stats = screen.getByRole('list', {name: 'Investigation stats'});
      expect(within(stats).getByText('Run time')).toBeInTheDocument();
      expect(within(stats).getByText('No data')).toBeInTheDocument();
    });

    it('holds a skeleton while the run loads', () => {
      render(
        <InvestigationEntityHeader
          {...commonProps}
          run={{
            status: null,
            timing: {key: 'run', seconds: null, ticking: false},
            isLoading: true,
          }}
        />
      );
      expect(screen.queryByText('Run time')).not.toBeInTheDocument();
      expect(screen.queryByText('No data')).not.toBeInTheDocument();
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

    it('shows the last update as relative time', () => {
      render(
        <InvestigationEntityHeader
          {...commonProps}
          investigation={InvestigationDetailFixture({
            dateUpdated: new Date(Date.now() - 5 * 60 * 1000).toISOString(),
          })}
        />
      );
      const metadata = screen.getByRole('list', {name: 'Investigation properties'});
      expect(within(metadata).getByText('Last update')).toBeInTheDocument();
      expect(within(metadata).getByText('5min ago')).toBeInTheDocument();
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
