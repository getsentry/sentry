import {Fragment, useState} from 'react';
import {useInfiniteQuery} from '@tanstack/react-query';
import {OrganizationFixture} from 'sentry-fixture/organization';

import {
  act,
  cleanup,
  render,
  screen,
  userEvent,
  waitFor,
  within,
} from 'sentry-test/reactTestingLibrary';

import {DiffFileType} from 'sentry/components/events/autofix/types';
import type {
  AutofixExplorerStep,
  ExplorerAutofixState,
} from 'sentry/components/events/autofix/useExplorerAutofix';
import {AutofixChatProvider} from 'sentry/components/seer/autofixChatContext';
import {SeerMarkdown} from 'sentry/components/seer/markdown';
import type {SeerOutOfCreditsCtaProps} from 'sentry/components/seer/outOfCredits/seerOutOfCreditsCta';
import {registerOverride} from 'sentry/overrideRegistry';
import type {Group} from 'sentry/types/group';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import type {SeerCreditDenialReason} from 'sentry/utils/seer/useSeerCreditCheck';
import {useOrganization} from 'sentry/utils/useOrganization';
import type {Artifact} from 'sentry/views/seerExplorer/types';

import {AutofixRef} from './autofix';

const organization = OrganizationFixture({slug: 'org-slug'});
const GROUP_ID = '1337';

function makeRun(status: ExplorerAutofixState['status']): ExplorerAutofixState {
  const finished = status !== 'processing';

  return {
    run_id: 42,
    status,
    updated_at: '2026-01-01T00:00:00Z',
    blocks: [
      {
        id: 'block-1',
        timestamp: '2026-01-01T00:00:00Z',
        loading: !finished,
        message: {
          role: 'assistant',
          // 'Thinking...' is what keeps an unfinished section out of the
          // completed state; any other assistant content closes the section.
          content: finished ? 'Here is what went wrong' : 'Thinking...',
          metadata: {step: 'root_cause'},
        },
        artifacts: finished
          ? [
              {
                key: 'artifact-1',
                reason: 'Found a root cause',
                data: {
                  one_line_description: 'The cache key collides across orgs',
                  five_whys: ['The key omits the org slug'],
                },
              },
            ]
          : [],
      },
    ],
  };
}

/**
 * A run parked in `processing` so the embed keeps polling, whose code_changes
 * section already reads as completed. `withPullRequest` adds the PR state that
 * makes `findStepSection` swap a `pr_iteration` embed off that section.
 */
function makePrIterationRun({
  withPullRequest,
}: {
  withPullRequest: boolean;
}): ExplorerAutofixState {
  return {
    run_id: 42,
    status: 'processing',
    updated_at: '2026-01-01T00:00:00Z',
    blocks: [
      {
        id: 'block-1',
        timestamp: '2026-01-01T00:00:00Z',
        message: {
          role: 'assistant',
          content: 'Applied the patch',
          metadata: {step: 'code_changes'},
        },
      },
    ],
    ...(withPullRequest
      ? {
          repo_pr_states: {
            'getsentry/sentry': {
              branch_name: 'seer/fix',
              commit_sha: 'abc123',
              pr_creation_error: null,
              pr_creation_status: 'completed',
              pr_id: 1,
              pr_number: 1,
              pr_url: 'https://github.com/getsentry/sentry/pull/1',
              repo_name: 'getsentry/sentry',
              title: 'Fix the cache key',
            },
          } satisfies ExplorerAutofixState['repo_pr_states'],
        }
      : {}),
  };
}

/**
 * Stands in for a page the chat panel slides over: it holds an issue-list query
 * open so the refetch triggered by a finished step is observable.
 */
function InboxBehindThePanel({step = 'root_cause'}: {step?: string}) {
  const org = useOrganization();

  useInfiniteQuery(
    apiOptions.asInfinite<Group[]>()('/organizations/$organizationIdOrSlug/issues/', {
      path: {organizationIdOrSlug: org.slug},
      query: {query: 'issue.progress:diagnosed is:unresolved'},
      staleTime: 0,
    })
  );

  return (
    <AutofixRef
      name="autofixRef"
      level="block"
      data={{id: GROUP_ID, shortId: 'JAVASCRIPT-1', runId: 42, step}}
    />
  );
}

const STEP_ORDER: AutofixExplorerStep[] = ['root_cause', 'solution', 'code_changes'];

const STEP_ARTIFACTS: Partial<Record<AutofixExplorerStep, Record<string, unknown>>> = {
  root_cause: {one_line_description: 'The cache key collides across orgs', five_whys: []},
  solution: {
    one_line_summary: 'Seed the reduction with an initial accumulator',
    steps: [],
  },
};

/**
 * A run that has got as far as `lastStep`, with every step up to it recorded.
 * The last step is the one the run is on, so `status: 'error'` fails that step.
 * `pullRequest` adds a repo PR state; a failed create carries no PR number,
 * as the backend reports it.
 */
function makeRunThrough(
  lastStep: AutofixExplorerStep,
  {
    status = 'completed',
    pullRequest,
  }: {
    pullRequest?: 'creating' | 'completed' | 'error';
    status?: ExplorerAutofixState['status'];
  } = {}
): ExplorerAutofixState {
  const steps = STEP_ORDER.slice(0, STEP_ORDER.indexOf(lastStep) + 1);

  return {
    run_id: 42,
    status,
    updated_at: '2026-01-01T00:00:00Z',
    blocks: steps.map((step, index) => {
      const data = STEP_ARTIFACTS[step];
      return {
        id: `block-${index}`,
        timestamp: '2026-01-01T00:00:00Z',
        message: {
          role: 'assistant' as const,
          content: `Finished ${step}`,
          metadata: {step},
        },
        ...(data ? {artifacts: [{key: `artifact-${index}`, reason: 'Done', data}]} : {}),
      };
    }),
    ...(pullRequest
      ? {
          repo_pr_states: {
            'getsentry/sentry': {
              branch_name: 'seer/fix',
              commit_sha: 'abc123',
              pr_creation_error: pullRequest === 'error' ? 'Push rejected' : null,
              pr_creation_status: pullRequest,
              pr_id: pullRequest === 'error' ? null : 1,
              pr_number: pullRequest === 'error' ? null : 1,
              pr_url:
                pullRequest === 'error'
                  ? null
                  : 'https://github.com/getsentry/sentry/pull/1',
              repo_name: 'getsentry/sentry',
              title: 'Fix the cache key',
            },
          } satisfies ExplorerAutofixState['repo_pr_states'],
        }
      : {}),
  };
}

function mockRun(run: ExplorerAutofixState, asyncDelay?: Promise<void>) {
  return MockApiClient.addMockResponse({
    url: `/organizations/${organization.slug}/issues/${GROUP_ID}/autofix/`,
    body: {autofix: run},
    asyncDelay,
  });
}

function AutofixRefFor({step}: {step: AutofixExplorerStep}) {
  return (
    <AutofixRef
      name="autofixRef"
      level="block"
      data={{id: GROUP_ID, shortId: 'JAVASCRIPT-1', runId: 42, step}}
    />
  );
}

/**
 * Two embeds of the same step, as a conversation that revisited the issue ends
 * up holding. `isBusy` lives in state so it can flip without a remount, the way
 * the chat provider flips it when the agent stops working.
 */
function DuplicateEmbeds({
  step,
  initiallyBusy = false,
}: {
  step: AutofixExplorerStep;
  initiallyBusy?: boolean;
}) {
  const [isBusy, setIsBusy] = useState(initiallyBusy);
  return (
    <Fragment>
      <button onClick={() => setIsBusy(false)}>agent settled</button>
      <AutofixChatProvider isBusy={isBusy} sendMessage={jest.fn()}>
        <AutofixRefFor step={step} />
        <AutofixRefFor step={step} />
      </AutofixChatProvider>
    </Fragment>
  );
}

/**
 * The embed shell renders collapsed, and a collapsed disclosure hides its
 * contents from role queries. Open every embed before looking for buttons.
 */
async function expandAll(count: number) {
  const triggers = await screen.findAllByRole('button', {expanded: false});
  expect(triggers).toHaveLength(count);
  for (const trigger of triggers) {
    await userEvent.click(trigger);
  }
}

function getButtons(name: string) {
  return screen.queryAllByRole('button', {name});
}

async function settleAgent() {
  await userEvent.click(screen.getByRole('button', {name: 'agent settled'}));
}

/**
 * Each step's embed offers one way forward. A step's copies must agree on it,
 * and stop offering it once the run holds the work it would start.
 */
const FORWARD_ACTIONS = [
  {
    step: 'root_cause',
    button: 'Continue: Plan',
    notStarted: () => makeRunThrough('root_cause'),
    started: () => makeRunThrough('solution'),
  },
  {
    step: 'solution',
    button: 'Continue: Code Changes',
    notStarted: () => makeRunThrough('solution'),
    started: () => makeRunThrough('code_changes'),
  },
  {
    step: 'code_changes',
    button: 'Draft a pull request',
    notStarted: () => makeRunThrough('code_changes'),
    started: () => makeRunThrough('code_changes', {pullRequest: 'completed'}),
  },
] as const;

describe('AutofixRef embed', () => {
  let issuesMock: jest.Mock;

  beforeEach(() => {
    MockApiClient.clearMockResponses();

    issuesMock = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/issues/`,
      body: [],
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/issues/${GROUP_ID}/pull-requests/`,
      body: {pullRequests: []},
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/issues-count/`,
      body: {},
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/seer/autofix-overview/`,
      body: {runsByMilestone: {}},
    });
  });

  describe('polling', () => {
    beforeEach(() => {
      jest.useFakeTimers();
    });

    afterEach(async () => {
      try {
        cleanup();
        await act(() => jest.runOnlyPendingTimersAsync());
      } finally {
        jest.useRealTimers();
      }
    });

    it('refreshes the page behind it when the step result lands', async () => {
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/issues/${GROUP_ID}/autofix/`,
        body: {autofix: makeRun('processing')},
      });

      render(<InboxBehindThePanel />, {organization});

      expect(await screen.findByText('Finding the root cause…')).toBeInTheDocument();
      await waitFor(() => expect(issuesMock).toHaveBeenCalledTimes(1));

      // The run finishes while the panel is open; the embed polls it up.
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/issues/${GROUP_ID}/autofix/`,
        body: {autofix: makeRun('completed')},
      });

      await act(() => jest.advanceTimersByTimeAsync(1000));
      expect(
        await screen.findByText('The cache key collides across orgs')
      ).toBeInTheDocument();
      await waitFor(() => expect(issuesMock).toHaveBeenCalledTimes(2));
    });

    it('leaves the page alone while the step is still running', async () => {
      const autofixMock = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/issues/${GROUP_ID}/autofix/`,
        body: {autofix: makeRun('processing')},
      });

      render(<InboxBehindThePanel />, {organization});

      expect(await screen.findByText('Finding the root cause…')).toBeInTheDocument();

      // Let the 1s status poll come round more than once: a partial result must
      // not yank the list out from under whoever is reading it.
      await act(() => jest.advanceTimersByTimeAsync(2000));
      expect(autofixMock).toHaveBeenCalledTimes(3);
      expect(issuesMock).toHaveBeenCalledTimes(1);
    });

    it('refreshes again when a pr_iteration embed swaps onto the PR section', async () => {
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/issues/${GROUP_ID}/autofix/`,
        body: {autofix: makePrIterationRun({withPullRequest: false})},
      });

      render(<InboxBehindThePanel step="pr_iteration" />, {organization});

      // With no PR yet, the embed falls back to the completed code_changes
      // section, so it refreshes once on that.
      await waitFor(() => expect(issuesMock).toHaveBeenCalledTimes(2));

      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/issues/${GROUP_ID}/autofix/`,
        body: {autofix: makePrIterationRun({withPullRequest: true})},
      });

      // The PR section is `completed` too, so only the section identity changes.
      // Keying the effect on status alone would sit still right here.
      // Queried by text, not role: the disclosure panel renders collapsed, so role
      // queries skip its contents as inaccessible.
      await act(() => jest.advanceTimersByTimeAsync(1000));
      expect(await screen.findByText('View getsentry/sentry#1')).toBeInTheDocument();
      await waitFor(() => expect(issuesMock).toHaveBeenCalledTimes(3));
    });
  });

  describe.each(FORWARD_ACTIONS)(
    'duplicate $step embeds',
    ({step, button, notStarted, started}) => {
      it('offers the next action from every copy until it starts', async () => {
        mockRun(notStarted());
        render(<DuplicateEmbeds step={step} />, {organization});
        await expandAll(2);

        const buttons = getButtons(button);
        expect(buttons).toHaveLength(2);
        for (const each of buttons) {
          expect(each).toBeEnabled();
        }
      });

      it('offers it from no copy once the run holds that work', async () => {
        mockRun(started());
        render(<DuplicateEmbeds step={step} />, {organization});
        await expandAll(2);

        expect(getButtons(button)).toHaveLength(0);
      });

      // The agent starts the work in the backend, so the run state still reads
      // as it did before the click. Without this the other copies stay live and
      // each click queues another prompt for work already underway.
      it('disables every copy while the agent is working', async () => {
        mockRun(notStarted());
        render(<DuplicateEmbeds step={step} initiallyBusy />, {organization});
        await expandAll(2);

        const buttons = getButtons(button);
        expect(buttons).toHaveLength(2);
        for (const each of buttons) {
          expect(each).toBeDisabled();
        }
      });

      // Between the agent settling and the refetch landing, the cached run state
      // still offers the work the agent just started.
      it('keeps every copy disabled until the post-agent refetch lands', async () => {
        mockRun(notStarted());
        render(<DuplicateEmbeds step={step} initiallyBusy />, {organization});
        await expandAll(2);

        let land!: () => void;
        mockRun(
          started(),
          new Promise(resolve => {
            land = resolve;
          })
        );
        await settleAgent();

        const buttons = getButtons(button);
        expect(buttons).toHaveLength(2);
        for (const each of buttons) {
          expect(each).toBeDisabled();
        }

        land();
        await waitFor(() => expect(getButtons(button)).toHaveLength(0));
      });
    }
  );

  it('offers the pull request again from every copy after a failed create', async () => {
    mockRun(makeRunThrough('code_changes', {pullRequest: 'error'}));
    render(<DuplicateEmbeds step="code_changes" />, {organization});
    await expandAll(2);

    const buttons = getButtons('Draft a pull request');
    expect(buttons).toHaveLength(2);
    for (const each of buttons) {
      expect(each).toBeEnabled();
    }
  });

  it('offers the pull request from no copy while one is being created', async () => {
    mockRun(makeRunThrough('code_changes', {pullRequest: 'creating'}));
    render(<DuplicateEmbeds step="code_changes" />, {organization});
    await expandAll(2);

    expect(getButtons('Draft a pull request')).toHaveLength(0);
  });

  it.each(STEP_ORDER)(
    'keeps a retry of a failed %s step in sync across copies',
    async step => {
      mockRun(makeRunThrough(step, {status: 'error'}));
      render(<DuplicateEmbeds step={step} initiallyBusy />, {organization});
      await expandAll(2);

      // Retried from one copy: both wait on the agent.
      const retries = getButtons('Try again');
      expect(retries).toHaveLength(2);
      for (const each of retries) {
        expect(each).toBeDisabled();
      }

      // The retry succeeds; once the agent settles, neither copy offers it.
      mockRun(makeRunThrough(step));
      await settleAgent();
      await waitFor(() => expect(getButtons('Try again')).toHaveLength(0));
    }
  );

  describe('single run that stopped early', () => {
    const stopArtifact = {
      key: 'stop',
      reason: 'stop',
      data: {
        reason: 'The error comes from a flaky upstream. It recovers on retry.',
        suggestion: 'Ignore the issue until it escalates.',
      },
    };

    function makeStoppedRun(artifacts: Artifact[]): ExplorerAutofixState {
      return {
        run_id: 42,
        feature_id: 'autofix_single_run',
        status: 'completed',
        updated_at: '2026-01-01T00:00:00Z',
        blocks: [
          {
            id: 'block-0',
            timestamp: '2026-01-01T00:00:00Z',
            message: {role: 'assistant', content: 'done', metadata: {step: 'single_run'}},
            artifacts,
          },
        ],
      };
    }

    it('shows the stop outside the collapsed root cause block', async () => {
      mockRun(
        makeStoppedRun([
          {
            key: 'single_run_root_cause',
            reason: 'found',
            data: {headline: 'Divides by zero', cause: 'Empty weights.'},
          },
          stopArtifact,
        ])
      );

      render(<AutofixRefFor step="root_cause" />, {organization});

      expect(await screen.findByTestId('autofix-single-run-stop')).toHaveTextContent(
        'The error comes from a flaky upstream.'
      );
      expect(
        within(screen.getByTestId('seer-autofix-embed')).queryByTestId(
          'autofix-single-run-stop'
        )
      ).not.toBeInTheDocument();
    });

    it('shows only the stop when the run stopped before a root cause', async () => {
      mockRun(makeStoppedRun([stopArtifact]));

      render(<AutofixRefFor step="root_cause" />, {organization});

      expect(await screen.findByTestId('autofix-single-run-stop')).toHaveTextContent(
        'Ignore the issue until it escalates.'
      );
      expect(screen.queryByTestId('seer-autofix-embed')).not.toBeInTheDocument();
    });

    it.each([
      ['processing', undefined, /Finding the root cause/, 0],
      ['error', undefined, /This one is on us/, 1],
      ['error', 'out_of_credits', /Seer stopped before finishing the root cause/, 1],
    ] as const)(
      'replaces an old stop when the run is %s (%s)',
      async (status, failure_reason, message, retryCount) => {
        mockRun({...makeStoppedRun([stopArtifact]), status, failure_reason});

        render(<AutofixRefFor step="root_cause" />, {organization});
        await expandAll(1);

        expect(await screen.findByText(message)).toBeInTheDocument();
        expect(getButtons('Try again')).toHaveLength(retryCount);
        expect(screen.queryByTestId('autofix-single-run-stop')).not.toBeInTheDocument();
      }
    );
  });

  describe('out of credits', () => {
    const creditsOrganization = OrganizationFixture({
      slug: 'org-slug',
      features: ['token-billed-seer-enabled'],
    });
    const retryTooltip = 'Your organization does not have enough Seer credits for this.';

    function mockCreditCheck(
      operation: string,
      hasEnoughCredits: boolean,
      denialReason: SeerCreditDenialReason | null = null
    ) {
      return MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/seer/credit-check/`,
        match: [MockApiClient.matchQuery({operation})],
        body: {hasEnoughCredits, denialReason},
      });
    }

    // While the check is in flight the button is natively disabled. Once it
    // settles it is only aria-disabled, so it stays focusable and its tooltip
    // can say why.
    async function expectDisabledForCredits(button: HTMLElement, tooltip = retryTooltip) {
      await waitFor(() => expect(button).toBeEnabled());
      expect(button).toHaveAttribute('aria-disabled', 'true');
      await userEvent.hover(button);
      expect(await screen.findByText(tooltip)).toBeInTheDocument();
    }

    function makeStoppedRun(step: AutofixExplorerStep): ExplorerAutofixState {
      const run = makeRunThrough(step, {status: 'error'});
      return {
        ...run,
        failure_reason: 'out_of_credits',
        blocks: [
          ...run.blocks,
          {
            id: 'error-1',
            timestamp: '2026-01-01T00:00:00Z',
            message: {
              role: 'assistant',
              content: "Your organization doesn't have enough Seer credits for this.",
            },
          },
        ],
      };
    }

    function withOutOfCreditsPR(run: ExplorerAutofixState): ExplorerAutofixState {
      const prState = run.repo_pr_states!['getsentry/sentry']!;
      return {
        ...run,
        repo_pr_states: {
          'getsentry/sentry': {...prState, pr_creation_error_code: 'out_of_credits'},
        },
      };
    }

    it.each([
      [
        'root_cause',
        'autofix_root_cause',
        'Seer stopped before finishing the root cause',
      ],
      ['solution', 'autofix_solution', 'Seer stopped before finishing the plan'],
      [
        'code_changes',
        'autofix_code_changes',
        'Seer stopped before finishing the code changes',
      ],
    ] as const)(
      'keeps what the %s step wrote and disables Try again while out of credits',
      async (step, operation, message) => {
        mockRun(makeStoppedRun(step));
        mockCreditCheck(operation, false);
        render(
          <AutofixChatProvider sendMessage={jest.fn()}>
            <AutofixRefFor step={step} />
          </AutofixChatProvider>,
          {organization: creditsOrganization}
        );
        await expandAll(1);

        expect(screen.getByText(`Finished ${step}`)).toBeInTheDocument();
        expect(screen.getByText(new RegExp(message))).toBeInTheDocument();
        expect(screen.queryByText(/This one is on us/)).not.toBeInTheDocument();
        expect(
          screen.queryByText(/doesn't have enough Seer credits/)
        ).not.toBeInTheDocument();
        expect(getButtons('Draft a pull request')).toHaveLength(0);
        await expectDisabledForCredits(screen.getByRole('button', {name: 'Try again'}));
      }
    );

    it('retries a step that stopped for credits once the organization can afford it', async () => {
      mockRun(makeStoppedRun('code_changes'));
      mockCreditCheck('autofix_code_changes', true);
      const sendMessage = jest.fn();
      render(
        <AutofixChatProvider sendMessage={sendMessage}>
          <AutofixRefFor step="code_changes" />
        </AutofixChatProvider>,
        {organization: creditsOrganization}
      );
      await expandAll(1);

      await waitFor(() =>
        expect(screen.getByRole('button', {name: 'Try again'})).toHaveAttribute(
          'aria-disabled',
          'false'
        )
      );
      await userEvent.click(screen.getByRole('button', {name: 'Try again'}));
      expect(sendMessage).toHaveBeenCalledWith(
        'Retry the Code Changes step for JAVASCRIPT-1.'
      );
    });

    it('checks the single-run price before retrying a stopped single run', async () => {
      mockRun({
        ...makeStoppedRun('root_cause'),
        feature_id: 'autofix_single_run',
        billing_feature: 3,
      });
      const singleRunCheck = mockCreditCheck('autofix_single_run', true);
      const rootCauseCheck = mockCreditCheck('autofix_root_cause', true);
      render(
        <AutofixChatProvider sendMessage={jest.fn()}>
          <AutofixRefFor step="root_cause" />
        </AutofixChatProvider>,
        {
          organization: OrganizationFixture({
            slug: 'org-slug',
            features: ['token-billed-seer-enabled', 'autofix-single-run'],
          }),
        }
      );
      await expandAll(1);

      await waitFor(() =>
        expect(screen.getByRole('button', {name: 'Try again'})).toHaveAttribute(
          'aria-disabled',
          'false'
        )
      );
      expect(singleRunCheck).toHaveBeenCalledWith(
        expect.anything(),
        expect.objectContaining({
          query: expect.not.objectContaining({billing_feature: expect.anything()}),
        })
      );
      expect(rootCauseCheck).not.toHaveBeenCalled();
    });

    function makeReplyStoppedRun(): ExplorerAutofixState {
      const run = makeStoppedRun('root_cause');
      const userBlock = (id: string) => ({
        id,
        timestamp: '2026-01-01T00:00:00Z',
        message: {role: 'user' as const, content: 'Look again'},
      });
      return {
        ...run,
        feature_id: 'autofix_single_run',
        billing_feature: 3,
        blocks: [userBlock('user-1'), ...run.blocks, userBlock('user-2')],
      };
    }

    it('disables Try again on a single run stopped on a reply while the reply is unaffordable', async () => {
      mockRun(makeReplyStoppedRun());
      mockCreditCheck('autofix_single_run_reply', false);
      const singleRunCheck = mockCreditCheck('autofix_single_run', true);
      render(
        <AutofixChatProvider sendMessage={jest.fn()}>
          <AutofixRefFor step="root_cause" />
        </AutofixChatProvider>,
        {
          organization: OrganizationFixture({
            slug: 'org-slug',
            features: ['token-billed-seer-enabled', 'autofix-single-run'],
          }),
        }
      );
      await expandAll(1);

      await expectDisabledForCredits(screen.getByRole('button', {name: 'Try again'}));
      expect(singleRunCheck).not.toHaveBeenCalled();
    });

    it('checks the reply price under the run billing feature before resending a reply', async () => {
      mockRun(makeReplyStoppedRun());
      const replyCheck = mockCreditCheck('autofix_single_run_reply', true);
      const singleRunCheck = mockCreditCheck('autofix_single_run', true);
      const sendMessage = jest.fn();
      render(
        <AutofixChatProvider sendMessage={sendMessage}>
          <AutofixRefFor step="root_cause" />
        </AutofixChatProvider>,
        {
          organization: OrganizationFixture({
            slug: 'org-slug',
            features: ['token-billed-seer-enabled', 'autofix-single-run'],
          }),
        }
      );
      await expandAll(1);

      await waitFor(() =>
        expect(screen.getByRole('button', {name: 'Try again'})).toHaveAttribute(
          'aria-disabled',
          'false'
        )
      );
      expect(replyCheck).toHaveBeenCalledWith(
        expect.anything(),
        expect.objectContaining({query: expect.objectContaining({billing_feature: 3})})
      );
      expect(singleRunCheck).not.toHaveBeenCalled();
      await userEvent.click(screen.getByRole('button', {name: 'Try again'}));
      expect(sendMessage).toHaveBeenCalled();
    });

    it('checks the PR iteration price under the run billing feature for a single run stopped on PR feedback', async () => {
      const timestamp = '2026-01-01T00:00:00Z';
      mockRun({
        run_id: 42,
        feature_id: 'autofix_single_run',
        billing_feature: 3,
        status: 'error',
        failure_reason: 'out_of_credits',
        updated_at: timestamp,
        blocks: [
          {
            id: 'user-1',
            timestamp,
            message: {role: 'user', content: 'Fix it', metadata: {step: 'single_run'}},
          },
          {
            id: 'block-1',
            timestamp,
            message: {role: 'assistant', content: 'Fixed'},
            artifacts: [
              {
                key: 'single_run_root_cause',
                reason: 'found',
                data: {headline: 'Divides by zero', cause: 'Empty weights.'},
              },
            ],
            merged_file_patches: [
              {
                repo_name: 'getsentry/sentry',
                diff: 'diff',
                patch: {
                  added: 1,
                  removed: 0,
                  path: 'a.py',
                  source_file: 'a.py',
                  target_file: 'a.py',
                  type: DiffFileType.MODIFIED,
                  hunks: [],
                },
              },
            ],
          },
          {
            id: 'user-2',
            timestamp,
            message: {
              role: 'user',
              content: 'Rename the helper',
              metadata: {step: 'pr_iteration'},
            },
          },
        ],
      });
      const prIterationCheck = mockCreditCheck('autofix_pr_iteration', true);
      const replyCheck = mockCreditCheck('autofix_single_run_reply', true);
      render(
        <AutofixChatProvider sendMessage={jest.fn()}>
          <AutofixRefFor step="code_changes" />
        </AutofixChatProvider>,
        {
          organization: OrganizationFixture({
            slug: 'org-slug',
            features: ['token-billed-seer-enabled', 'autofix-single-run'],
          }),
        }
      );

      await waitFor(() =>
        expect(prIterationCheck).toHaveBeenCalledWith(
          expect.anything(),
          expect.objectContaining({query: expect.objectContaining({billing_feature: 3})})
        )
      );
      expect(replyCheck).not.toHaveBeenCalled();
    });

    it('does not check credits for a stopped step in a read-only conversation', async () => {
      mockRun(makeStoppedRun('code_changes'));
      const creditCheck = mockCreditCheck('autofix_code_changes', false);
      render(<AutofixRefFor step="code_changes" />, {organization: creditsOrganization});
      await expandAll(1);

      expect(
        screen.getByText(/Seer stopped before finishing the code changes/)
      ).toBeInTheDocument();
      expect(creditCheck).not.toHaveBeenCalled();
    });

    it.each([
      [
        'daily_cap_exceeded',
        'Seer stopped before finishing the code changes because your organization hit its daily usage limit.',
      ],
      [
        'a_future_reason',
        'Seer stopped before finishing the code changes because your organization does not have enough credits.',
      ],
    ])('says why a step stopped when denied for %s', async (denialReason, message) => {
      mockRun({
        ...makeStoppedRun('code_changes'),
        credit_denial_reason: denialReason as SeerCreditDenialReason,
      });
      render(<AutofixRefFor step="code_changes" />, {organization: creditsOrganization});
      await expandAll(1);

      expect(screen.getByText(message)).toBeInTheDocument();
    });

    it.each([
      ['not_enough_credits', retryTooltip],
      ['daily_cap_exceeded', 'Your organization hit its daily usage limit.'],
    ] as const)(
      'disables drafting the pull request again while denied for credits (%s)',
      async (denialReason, tooltip) => {
        mockRun(
          withOutOfCreditsPR(makeRunThrough('code_changes', {pullRequest: 'error'}))
        );
        mockCreditCheck('autofix_open_pr', false, denialReason);
        render(
          <AutofixChatProvider sendMessage={jest.fn()}>
            <AutofixRefFor step="code_changes" />
          </AutofixChatProvider>,
          {organization: creditsOrganization}
        );
        await expandAll(1);

        await expectDisabledForCredits(
          screen.getByRole('button', {name: 'Draft a pull request'}),
          tooltip
        );
      }
    );

    it('drafts the pull request again once the organization can afford it', async () => {
      mockRun(withOutOfCreditsPR(makeRunThrough('code_changes', {pullRequest: 'error'})));
      mockCreditCheck('autofix_open_pr', true);
      const sendMessage = jest.fn();
      render(
        <AutofixChatProvider sendMessage={sendMessage}>
          <AutofixRefFor step="code_changes" />
        </AutofixChatProvider>,
        {organization: creditsOrganization}
      );
      await expandAll(1);

      await waitFor(() =>
        expect(
          screen.getByRole('button', {name: 'Draft a pull request'})
        ).toHaveAttribute('aria-disabled', 'false')
      );
      await userEvent.click(screen.getByRole('button', {name: 'Draft a pull request'}));
      expect(sendMessage).toHaveBeenCalledWith('Draft a pull request for JAVASCRIPT-1.');
    });

    it('says the pull request step failed for credits', async () => {
      mockRun(withOutOfCreditsPR(makeRunThrough('code_changes', {pullRequest: 'error'})));
      render(<AutofixRefFor step="pr_iteration" />, {organization: creditsOrganization});
      await expandAll(1);

      expect(
        screen.getByText(
          "Seer couldn't open a pull request in getsentry/sentry because your organization does not have enough credits."
        )
      ).toBeInTheDocument();
      expect(screen.queryByText(/This one is on us/)).not.toBeInTheDocument();
    });

    it('says the pull request step hit the daily usage limit', async () => {
      const run = withOutOfCreditsPR(
        makeRunThrough('code_changes', {pullRequest: 'error'})
      );
      mockRun({
        ...run,
        repo_pr_states: {
          'getsentry/sentry': {
            ...run.repo_pr_states!['getsentry/sentry']!,
            credit_denial_reason: 'daily_cap_exceeded',
          },
        },
      });
      render(<AutofixRefFor step="pr_iteration" />, {organization: creditsOrganization});
      await expandAll(1);

      expect(
        screen.getByText(
          "Seer couldn't open a pull request in getsentry/sentry because your organization hit its daily usage limit."
        )
      ).toBeInTheDocument();
    });
  });

  // One embed per step, as a conversation that walked the whole run holds.
  // Only the action the run has not taken yet is on offer, from one place.
  it('offers only the untaken action across a conversation spanning every step', async () => {
    mockRun(makeRunThrough('code_changes'));
    render(
      <AutofixChatProvider sendMessage={jest.fn()}>
        {STEP_ORDER.map(step => (
          <AutofixRefFor key={step} step={step} />
        ))}
      </AutofixChatProvider>,
      {organization}
    );
    await expandAll(3);

    expect(getButtons('Continue: Plan')).toHaveLength(0);
    expect(getButtons('Continue: Code Changes')).toHaveLength(0);
    expect(getButtons('Draft a pull request')).toHaveLength(1);
  });

  describe('out of Seer credits', () => {
    const creditCheckOrganization = OrganizationFixture({
      slug: 'org-slug',
      features: ['token-billed-seer-enabled'],
    });
    const creditCheckUrl = `/organizations/${organization.slug}/seer/credit-check/`;

    // getsentry fills in the CTA; this stand-in shows what it was asked for.
    function StubOutOfCreditsCta({
      reason,
      variant = 'warning',
    }: SeerOutOfCreditsCtaProps) {
      return <div data-test-id="seer-out-of-credits-cta">{`${variant} ${reason}`}</div>;
    }

    beforeEach(() => {
      registerOverride('component:seer-out-of-credits-cta', () => StubOutOfCreditsCta);
    });

    it.each([
      {step: 'root_cause', button: 'Continue: Plan', operation: 'autofix_solution'},
      {
        step: 'solution',
        button: 'Continue: Code Changes',
        operation: 'autofix_code_changes',
      },
      {
        step: 'code_changes',
        button: 'Draft a pull request',
        operation: 'autofix_open_pr',
      },
    ] as const)(
      'outside the Explorer chat, shows the CTA above a disabled $button',
      async ({step, button, operation}) => {
        mockRun(makeRunThrough(step));
        const creditCheck = MockApiClient.addMockResponse({
          url: creditCheckUrl,
          match: [MockApiClient.matchQuery({operation})],
          body: {hasEnoughCredits: false},
        });

        render(
          <AutofixChatProvider sendMessage={jest.fn()}>
            <AutofixRefFor step={step} />
          </AutofixChatProvider>,
          {organization: creditCheckOrganization}
        );
        await expandAll(1);

        const cta = await screen.findByTestId('seer-out-of-credits-cta');
        expect(cta).toHaveTextContent('muted autofix-continue');
        expect(getButtons(button)).toHaveLength(1);
        expect(getButtons(button)[0]).toBeDisabled();
        expect(
          cta.compareDocumentPosition(getButtons(button)[0]!) &
            Node.DOCUMENT_POSITION_FOLLOWING
        ).toBeTruthy();
        expect(creditCheck).toHaveBeenCalledTimes(1);
      }
    );

    it('keeps the step result visible', async () => {
      mockRun(makeRunThrough('root_cause'));
      MockApiClient.addMockResponse({
        url: creditCheckUrl,
        body: {hasEnoughCredits: false},
      });

      render(
        <AutofixChatProvider sendMessage={jest.fn()}>
          <AutofixRefFor step="root_cause" />
        </AutofixChatProvider>,
        {organization: creditCheckOrganization}
      );
      await expandAll(1);

      expect(await screen.findByTestId('seer-out-of-credits-cta')).toBeInTheDocument();
      expect(screen.getByText('The cache key collides across orgs')).toBeInTheDocument();
    });

    it('offers the next step when the org can afford it', async () => {
      mockRun(makeRunThrough('root_cause'));
      MockApiClient.addMockResponse({
        url: creditCheckUrl,
        body: {hasEnoughCredits: true},
      });

      render(
        <AutofixChatProvider sendMessage={jest.fn()}>
          <AutofixRefFor step="root_cause" />
        </AutofixChatProvider>,
        {organization: creditCheckOrganization}
      );
      await expandAll(1);

      await waitFor(() => expect(getButtons('Continue: Plan')[0]).toBeEnabled());
      expect(screen.queryByTestId('seer-out-of-credits-cta')).not.toBeInTheDocument();
    });

    it('leaves the CTA to the Explorer chat, where the composer shows it', async () => {
      mockRun(makeRunThrough('root_cause'));
      MockApiClient.addMockResponse({
        url: creditCheckUrl,
        body: {hasEnoughCredits: false},
      });
      const reportOutOfCredits = jest.fn();

      const {unmount} = render(
        <AutofixChatProvider
          sendMessage={jest.fn()}
          reportOutOfCredits={reportOutOfCredits}
        >
          <AutofixRefFor step="root_cause" />
        </AutofixChatProvider>,
        {organization: creditCheckOrganization}
      );
      await expandAll(1);

      await waitFor(() =>
        expect(reportOutOfCredits).toHaveBeenLastCalledWith(
          expect.any(String),
          true,
          null
        )
      );
      expect(getButtons('Continue: Plan')[0]).toBeDisabled();
      expect(screen.queryByTestId('seer-out-of-credits-cta')).not.toBeInTheDocument();

      // A card that leaves the chat takes its report with it.
      const [embedId] = reportOutOfCredits.mock.lastCall!;
      unmount();
      expect(reportOutOfCredits).toHaveBeenLastCalledWith(embedId, false, null);
    });

    it('reports nothing to the Explorer chat when the org can afford the step', async () => {
      mockRun(makeRunThrough('root_cause'));
      MockApiClient.addMockResponse({
        url: creditCheckUrl,
        body: {hasEnoughCredits: true},
      });
      const reportOutOfCredits = jest.fn();

      render(
        <AutofixChatProvider
          sendMessage={jest.fn()}
          reportOutOfCredits={reportOutOfCredits}
        >
          <AutofixRefFor step="root_cause" />
        </AutofixChatProvider>,
        {organization: creditCheckOrganization}
      );
      await expandAll(1);

      await waitFor(() => expect(getButtons('Continue: Plan')[0]).toBeEnabled());
      expect(reportOutOfCredits).not.toHaveBeenCalledWith(expect.any(String), true, null);
    });

    it('offers no next step for a single run, so checks nothing', async () => {
      mockRun({
        run_id: 42,
        feature_id: 'autofix_single_run',
        status: 'completed',
        updated_at: '2026-01-01T00:00:00Z',
        blocks: [
          {
            id: 'block-0',
            timestamp: '2026-01-01T00:00:00Z',
            message: {role: 'assistant', content: 'done', metadata: {step: 'single_run'}},
            artifacts: [
              {
                key: 'single_run_root_cause',
                reason: 'found',
                data: {headline: 'Divides by zero', cause: 'Empty weights.'},
              },
            ],
          },
        ],
      });
      const creditCheck = MockApiClient.addMockResponse({
        url: creditCheckUrl,
        body: {hasEnoughCredits: false},
      });
      const reportOutOfCredits = jest.fn();

      render(
        <AutofixChatProvider
          sendMessage={jest.fn()}
          reportOutOfCredits={reportOutOfCredits}
        >
          <AutofixRefFor step="root_cause" />
        </AutofixChatProvider>,
        {organization: creditCheckOrganization}
      );
      await expandAll(1);

      expect(await screen.findByText('Divides by zero')).toBeInTheDocument();
      expect(getButtons('Continue: Plan')).toHaveLength(0);
      expect(creditCheck).not.toHaveBeenCalled();
      expect(reportOutOfCredits).not.toHaveBeenCalledWith(expect.any(String), true, null);
    });

    it('does not check credits in a read-only conversation', async () => {
      mockRun(makeRunThrough('root_cause'));
      const creditCheck = MockApiClient.addMockResponse({
        url: creditCheckUrl,
        body: {hasEnoughCredits: false},
      });

      render(<AutofixRefFor step="root_cause" />, {
        organization: creditCheckOrganization,
      });
      await expandAll(1);

      expect(getButtons('Continue: Plan')).toHaveLength(1);
      expect(screen.queryByTestId('seer-out-of-credits-cta')).not.toBeInTheDocument();
      expect(creditCheck).not.toHaveBeenCalled();
    });
  });
});

const ISSUE = {id: '6789012345', shortId: 'CHECKOUT-42'};

function renderAutofixEmbed(data: Record<string, unknown>) {
  const tag = `{% autofix %}${JSON.stringify({...ISSUE, ...data})}{% /autofix %}`;
  return render(<SeerMarkdown raw={tag} />);
}

async function expand(name: string) {
  await userEvent.click(screen.getByRole('button', {name: new RegExp(name)}));
}

describe('autofix embed', () => {
  it('renders in the shared block shell', () => {
    renderAutofixEmbed({
      step: 'root_cause',
      result: 'The cart total throws on an empty cart.',
    });

    expect(screen.getByTestId('seer-autofix-embed')).toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'Root Cause'})).toHaveAttribute(
      'aria-expanded',
      'false'
    );
    expect(screen.getByRole('link', {name: 'CHECKOUT-42'})).toHaveAttribute(
      'href',
      `/organizations/${organization.slug}/issues/${ISSUE.id}/`
    );
    expect(
      screen.queryByText('The cart total throws on an empty cart.')
    ).not.toBeVisible();
  });

  it('renders the root cause sections a live run shows', async () => {
    renderAutofixEmbed({
      step: 'root_cause',
      result: '`CartService.total()` reduces line items without an initial accumulator.',
      fiveWhys: [
        '`POST /api/checkout/quote` returned a 500 for every empty cart.',
        'The empty-cart path was never exercised by a test.',
      ],
      reproductionSteps: ['Empty the cart.', 'Open `/checkout`.'],
    });

    await expand('Root Cause');

    expect(
      screen.getByText(/reduces line items without an initial accumulator/)
    ).toBeInTheDocument();

    expect(screen.getByText('Why did this happen?')).toBeInTheDocument();
    expect(screen.getByText(/returned a 500 for every empty cart/)).toBeInTheDocument();

    expect(screen.getByText('Reproduction Steps')).toBeInTheDocument();
    expect(screen.getByText('Empty the cart.')).toBeInTheDocument();
  });

  it('renders long plan content across multiple list items', async () => {
    const longFilename =
      'src/components/checkout/ThisFilenameIsLongEnoughToOverflowTheAutofixContentPanel.tsx';
    renderAutofixEmbed({
      step: 'solution',
      result: `Update ${longFilename}.`,
      steps: [
        {
          title: 'Pass an initial accumulator',
          description: `Add the guard in ${longFilename}.`,
        },
        {title: 'Cover the regression', description: `Add a test for ${longFilename}.`},
      ],
    });

    await expand('Plan');

    expect(screen.getByText('Steps to Resolve')).toBeInTheDocument();
    const list = screen.getByText('Pass an initial accumulator').closest('ol');
    expect(list).toContainElement(screen.getByText('Cover the regression'));
    expect(screen.getByText(`Update ${longFilename}.`).closest('p')).toBeInTheDocument();
    expect(screen.getByText(`Add the guard in ${longFilename}.`)).toBeInTheDocument();
  });

  // Seer writes this embed itself, so the structured fields can be absent even
  // on a step that normally carries them.
  it('renders the summary alone when no structured detail is sent', async () => {
    renderAutofixEmbed({
      step: 'root_cause',
      result: 'The cart total throws on an empty cart.',
    });

    await expand('Root Cause');

    expect(
      screen.getByText('The cart total throws on an empty cart.')
    ).toBeInTheDocument();
    expect(screen.queryByText('Why did this happen?')).not.toBeInTheDocument();
    expect(screen.queryByText('Reproduction Steps')).not.toBeInTheDocument();
  });
});
