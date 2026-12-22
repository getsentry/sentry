import {useState, type ReactNode} from 'react';
import {QueryClient, QueryClientProvider, skipToken} from '@tanstack/react-query';

import {Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import type {
  ExplorerAutofixState,
  useExplorerAutofix,
} from 'sentry/components/events/autofix/useExplorerAutofix';
import * as Storybook from 'sentry/stories';
import type {Group} from 'sentry/types/group';
import {safeParseQueryKey} from 'sentry/utils/api/apiQueryKey';
import {OrganizationContext} from 'sentry/utils/organizationContext';
import {useOrganization} from 'sentry/utils/useOrganization';
import type {useAiConfig} from 'sentry/views/issueDetails/hooks/useAiConfig';
import type {
  Block,
  ExplorerFilePatch,
  RepoPRState,
} from 'sentry/views/seerExplorer/types';

import {SeerDrawerBody} from './body';
import {SeerDrawerContent} from './content';
import {SeerDrawerHeader} from './header';

const noop = () => {};

const GROUP = {
  id: '1',
  shortId: 'CHECKOUT-42',
  project: {id: '1', slug: 'checkout'},
} as unknown as Group;

const AI_CONFIG: ReturnType<typeof useAiConfig> = {
  areAiFeaturesAllowed: true,
  hasAutofix: true,
  hasAutofixQuota: true,
  hasGithubIntegration: true,
  hasResources: false,
  hasSummary: true,
  isAutofixSetupLoading: false,
  orgNeedsGenAiAcknowledgement: false,
  refetchAutofixSetup: noop,
  seerReposLinked: true,
};

const TIMESTAMP = '2026-10-07T12:00:00Z';

function stepBlock(step: string, rest: Partial<Block>): Block {
  return {
    id: step,
    timestamp: TIMESTAMP,
    loading: false,
    message: {role: 'assistant', content: 'Step complete', metadata: {step}},
    ...rest,
  };
}

const ROOT_CAUSE = stepBlock('root_cause', {
  artifacts: [
    {
      key: 'root_cause',
      reason: 'Found the root cause',
      data: {
        one_line_description:
          '`CartService.total()` reduces the line items without an initial accumulator, so an empty cart throws and `POST /api/checkout/quote` 500s.',
        five_whys: [
          '`POST /api/checkout/quote` returned a 500 for every request carrying an empty cart.',
          '`CartService.total()` threw `TypeError: Reduce of empty array with no initial value`.',
          '`items.reduce((sum, item) => sum + item.price)` is called without a second argument.',
        ],
        reproduction_steps: [
          'Add one item to the cart, then remove it.',
          'Open `/checkout`, which requests a quote on mount.',
        ],
      },
    },
  ],
});

const SOLUTION = stepBlock('solution', {
  artifacts: [
    {
      key: 'solution',
      reason: 'Made a plan',
      data: {
        one_line_summary:
          'Seed the reduction with `0` so an empty cart totals to zero instead of throwing.',
        steps: [
          {
            title: 'Pass an initial accumulator to `CartService.total()`',
            description: 'Pass `0` as the second argument to `items.reduce`.',
          },
          {
            title: 'Cover the empty cart in `cartService.test.ts`',
            description: 'Assert `total()` returns `0` for an empty cart.',
          },
        ],
      },
    },
  ],
});

const PATCH = {
  repo_name: 'acme/checkout',
  diff: '',
  patch: {
    path: 'src/checkout/cartService.ts',
    added: 1,
    removed: 1,
    source_file: 'src/checkout/cartService.ts',
    target_file: 'src/checkout/cartService.ts',
    type: 'M',
    hunks: [
      {
        section_header: 'total(items: LineItem[]) {',
        source_start: 12,
        source_length: 3,
        target_start: 12,
        target_length: 3,
        lines: [
          {
            line_type: ' ',
            value: '  total(items: LineItem[]) {',
            source_line_no: 12,
            target_line_no: 12,
            diff_line_no: null,
          },
          {
            line_type: '-',
            value: '    return items.reduce((sum, item) => sum + item.price);',
            source_line_no: 13,
            target_line_no: null,
            diff_line_no: null,
          },
          {
            line_type: '+',
            value: '    return items.reduce((sum, item) => sum + item.price, 0);',
            source_line_no: null,
            target_line_no: 13,
            diff_line_no: null,
          },
        ],
      },
    ],
  },
} as ExplorerFilePatch;

const CODE_CHANGES = stepBlock('code_changes', {merged_file_patches: [PATCH]});

const PULL_REQUEST: RepoPRState = {
  repo_name: 'acme/checkout',
  branch_name: 'seer/empty-cart-total',
  commit_sha: 'a1b2c3d',
  pr_creation_error: null,
  pr_creation_status: 'completed',
  pr_id: 4821,
  pr_number: 4821,
  pr_url: 'https://github.com/acme/checkout/pull/4821',
  title: 'fix(checkout): Total an empty cart to zero',
};

const OPEN_PR = {[PULL_REQUEST.repo_name]: PULL_REQUEST};

/**
 * A PR iteration driven by feedback typed in the drawer.
 */
function prIterationBlock(iterationIndex: number, text: string): Block {
  return {
    id: `pr-iteration-${iterationIndex}`,
    timestamp: TIMESTAMP,
    loading: false,
    message: {
      role: 'user',
      content: text,
      metadata: {
        step: 'pr_iteration',
        iteration_index: String(iterationIndex),
        feedback: JSON.stringify({text, source: {type: 'user-ui'}}),
      },
    },
  };
}

function replyBlock(id: string, content: string): Block {
  return {
    id,
    timestamp: TIMESTAMP,
    loading: false,
    message: {role: 'assistant', content},
  };
}

const PR_ITERATION_BLOCKS = [
  ROOT_CAUSE,
  SOLUTION,
  CODE_CHANGES,
  prIterationBlock(0, 'Add a regression test for an empty cart'),
  replyBlock('pr-iteration-0-reply', 'Added a test for an empty cart.'),
];

// The iteration Seer stopped partway, ending with the block it appends for credits.
const STOPPED_PR_ITERATION_BLOCKS = [
  ...PR_ITERATION_BLOCKS,
  prIterationBlock(1, 'Rename total to subtotal'),
  replyBlock('pr-iteration-1-reply', 'Renaming `total` in `cartService.ts`.'),
  {
    id: 'error-out-of-credits-1',
    timestamp: TIMESTAMP,
    loading: false,
    message: {
      role: 'assistant' as const,
      content:
        "Your organization doesn't have enough Seer credits for this, so I stopped here. Add credits to continue.",
    },
  },
];

const STOPPED_RUN: Partial<ExplorerAutofixState> = {
  status: 'error',
  failure_reason: 'out_of_credits',
  repo_pr_states: OPEN_PR,
  pr_iteration_out_of_credits: {unfinished_action: 'agent_turn', denial_reason: null},
};

const QUEUED_FEEDBACK = [
  {text: 'Also cover a cart with one free item', source: {type: 'user-ui' as const}},
];

function makeAutofix(
  runState: ExplorerAutofixState | null
): ReturnType<typeof useExplorerAutofix> {
  return {
    runState,
    autofixFormatted: null,
    isLoading: false,
    isWaitingForRun: false,
    isPolling: false,
    isProcessing: false,
    // Async no-ops: the stories only show which triggers are on offer.
    startStep: () => Promise.resolve({runId: 0, isSingleRun: false}),
    createPR: () => Promise.resolve(),
    reset: noop,
    triggerCodingAgentHandoff: () => Promise.resolve(),
    codingAgentErrors: [],
    dismissCodingAgentError: noop,
    warnings: [],
  };
}

function makeRun(
  blocks: Block[],
  overrides: Partial<ExplorerAutofixState> = {}
): ExplorerAutofixState {
  return {
    run_id: 123,
    blocks,
    status: 'completed',
    updated_at: TIMESTAMP,
    billing_feature: 1,
    ...overrides,
  };
}

/**
 * A single run that found the root cause and was one file into the fix when
 * the organization ran out of credits.
 */
const SINGLE_RUN_STOPPED_FOR_CREDITS = makeRun(
  [
    // Seer adds this for the request that began the run.
    {
      id: 'request',
      timestamp: TIMESTAMP,
      loading: false,
      message: {role: 'user', content: 'Fix issue', metadata: {step: 'single_run'}},
    },
    {
      id: 'single-run',
      timestamp: TIMESTAMP,
      loading: false,
      message: {
        role: 'assistant',
        content:
          'Seeding the reduction with `0` in `cartService.ts`. Next I was going to cover the empty cart in `cartService.test.ts`.',
        metadata: {step: 'single_run'},
      },
      artifacts: [
        {
          key: 'single_run_root_cause',
          reason: 'Found the root cause',
          data: {
            headline:
              '`CartService.total()` reduces the line items without an initial accumulator, so an empty cart throws.',
            cause:
              '`items.reduce((sum, item) => sum + item.price)` is called without a second argument.',
          },
        },
      ],
      merged_file_patches: [PATCH],
    },
    // Seer appends this when it stops a run for credits.
    {
      id: 'error-1',
      timestamp: TIMESTAMP,
      loading: false,
      message: {
        role: 'assistant',
        content:
          "Your organization doesn't have enough Seer credits for this, so I stopped here.",
      },
    },
  ],
  {feature_id: 'autofix_single_run', status: 'error', failure_reason: 'out_of_credits'}
);

/**
 * Answers the credit check with the given balance, and the other requests the
 * drawer makes with empty results, so each story is the same on every load.
 */
class SimulatedCreditsQueryClient extends QueryClient {
  hasEnoughCredits: boolean;

  constructor(hasEnoughCredits: boolean) {
    super({defaultOptions: {queries: {retry: false}}});
    this.hasEnoughCredits = hasEnoughCredits;
  }

  override defaultQueryOptions: QueryClient['defaultQueryOptions'] = options => {
    const defaulted = super.defaultQueryOptions(options);
    if (defaulted.queryFn === skipToken) {
      return defaulted;
    }

    const url = safeParseQueryKey(defaulted.queryKey)?.url ?? '';
    let json: unknown = [];
    if (url.includes('/seer/credit-check/')) {
      json = {hasEnoughCredits: this.hasEnoughCredits};
    } else if (url.includes('/autofix/repos/')) {
      json = {repos: []};
    } else if (url.includes('/coding-agents/')) {
      json = {integrations: []};
    }

    const queryFn = () => Promise.resolve({json, headers: {}});
    return {...defaulted, queryFn: queryFn as never};
  };
}

interface DrawerStoryProps {
  description: ReactNode;
  runState: ExplorerAutofixState | null;
  hasEnoughCredits?: boolean;
}

/**
 * The real drawer content for an org with credit checks on, in a stand-in for
 * the Seer drawer so the CTA sits at the drawer's width.
 */
function DrawerStory({
  description,
  runState,
  hasEnoughCredits = false,
}: DrawerStoryProps) {
  const organization = useOrganization();
  const [queryClient] = useState(() => new SimulatedCreditsQueryClient(hasEnoughCredits));

  return (
    <Stack gap="md">
      <Text size="sm" variant="muted">
        {description}
      </Text>
      <OrganizationContext.Provider
        value={{
          ...organization,
          features: [...organization.features, 'token-billed-seer-enabled'],
        }}
      >
        <QueryClientProvider client={queryClient}>
          <Stack
            borderColor="primary"
            radius="md"
            background="secondary"
            overflow="hidden"
            minWidth="0"
            maxWidth="640px"
          >
            <SeerDrawerHeader />
            <SeerDrawerBody>
              <SeerDrawerContent
                aiConfig={AI_CONFIG}
                autofix={makeAutofix(runState)}
                group={GROUP}
              />
            </SeerDrawerBody>
          </Stack>
        </QueryClientProvider>
      </OrganizationContext.Provider>
    </Stack>
  );
}

const SINGLE_RUN_STOP = {
  key: 'stop',
  reason: 'stop',
  data: {
    reason:
      'The `TypeError` comes from the payments provider returning an empty body during its outage window. Retries already succeed, and the checkout code handles the error correctly, so a code change would not prevent it.',
    suggestion:
      'Resolve the issue in Sentry and set an alert on the payments provider status instead.',
  },
};

function makeStoppedSingleRun(withRootCause: boolean): ExplorerAutofixState {
  return makeRun(
    [
      stepBlock('single_run', {
        id: 'single-run',
        message: {
          role: 'assistant',
          content: 'Seer stopped before changing code.',
          metadata: {step: 'single_run'},
        },
        artifacts: [
          ...(withRootCause
            ? [
                {
                  key: 'single_run_root_cause',
                  reason: 'found',
                  data: {
                    headline: 'The payments provider returned an empty body',
                    cause:
                      '`parseCharge()` reads `response.json()` on a 502 with no body, which throws `TypeError`.',
                  },
                },
              ]
            : []),
          SINGLE_RUN_STOP,
        ],
      }),
    ],
    {feature_id: 'autofix_single_run'}
  );
}

export default Storybook.story('SeerDrawerContent', story => {
  story('Legacy run: restart from the current step', () => (
    <DrawerStory
      description="An unattributed run from before billing-feature persistence is read-only. The warning offers to restart from the root-cause step in a new attributed run."
      runState={makeRun([ROOT_CAUSE], {billing_feature: null})}
      hasEnoughCredits
    />
  ));

  story('Single run: stopped early after the root cause', () => (
    <DrawerStory
      description="A single run wrote a root cause, then stopped before changing code. A “Seer stopped early” card below the root cause card shows the next step and why Seer stopped."
      runState={makeStoppedSingleRun(true)}
      hasEnoughCredits
    />
  ));

  story('Single run: stopped before a root cause', () => (
    <DrawerStory
      description="A single run stopped without naming a root cause. The drawer shows only the notice, instead of an empty root cause card."
      runState={makeStoppedSingleRun(false)}
      hasEnoughCredits
    />
  ));

  story('Out of credits: before a run', () => (
    <DrawerStory
      description="No run yet. The autofix-start alert sits at the top; the start card stays below it with Start Analysis disabled (autofix_root_cause)."
      runState={null}
    />
  ));

  story('Out of credits: after the root cause', () => (
    <DrawerStory
      description="The autofix-continue alert sits above the root cause. “Are you happy with this root cause?” stays at the bottom with No and Yes, make a plan disabled (autofix_solution). The coding agent menu stays available."
      runState={makeRun([ROOT_CAUSE])}
    />
  ));

  story('Out of credits: after the plan', () => (
    <DrawerStory
      description="The alert sits above the root cause and plan. No and Yes, write a code fix are disabled (autofix_code_changes)."
      runState={makeRun([ROOT_CAUSE, SOLUTION])}
    />
  ));

  story('Out of credits: Create PR', () => (
    <DrawerStory
      description="The alert sits above every result so far, code changes included. No and Yes, draft a PR are disabled (autofix_open_pr)."
      runState={makeRun([ROOT_CAUSE, SOLUTION, CODE_CHANGES])}
    />
  ));

  story('Out of credits: PR iteration', () => (
    <DrawerStory
      description="The PR is open. The alert sits at the top, and the feedback form that would iterate on the PR is disabled (autofix_pr_iteration)."
      runState={makeRun([ROOT_CAUSE, SOLUTION, CODE_CHANGES], {
        repo_pr_states: {[PULL_REQUEST.repo_name]: PULL_REQUEST},
      })}
    />
  ));

  story('Out of credits: PR iteration feedback waiting', () => (
    <DrawerStory
      description="Feedback was refused for credits and waits in the queue. It shows as waiting, the card says how many items wait, and the feedback form is disabled."
      runState={makeRun(PR_ITERATION_BLOCKS, {
        repo_pr_states: OPEN_PR,
        queued_feedback: QUEUED_FEEDBACK,
        pr_iteration_out_of_credits: {unfinished_action: null, denial_reason: null},
      })}
    />
  ));

  story('Out of credits: PR iteration stopped partway', () => (
    <DrawerStory
      description="Seer ran out of credits partway through an iteration. The iteration fails with the card's stop line, and Continue and the feedback form are disabled."
      runState={makeRun(STOPPED_PR_ITERATION_BLOCKS, STOPPED_RUN)}
    />
  ));

  story('Out of credits: PR iteration stopped partway with feedback queued', () => (
    <DrawerStory
      description="The same stop with feedback queued behind it. The queued feedback shows as waiting, and the card shows only the stop line."
      runState={makeRun(STOPPED_PR_ITERATION_BLOCKS, {
        ...STOPPED_RUN,
        queued_feedback: QUEUED_FEEDBACK,
      })}
    />
  ));

  story('Out of credits: PR iteration push waiting', () => (
    <DrawerStory
      description="Sentry refused to push the latest iteration for credits. The iteration shows as waiting instead of pushed, and the next iteration pushes it."
      runState={makeRun(PR_ITERATION_BLOCKS, {
        repo_pr_states: OPEN_PR,
        pr_iteration_out_of_credits: {unfinished_action: 'push', denial_reason: null},
      })}
    />
  ));

  story('Out of credits: PR iteration push failed', () => (
    <DrawerStory
      description="Seer's push failed for credits. The iteration shows as waiting, and the Pull Requests card offers Retry PR, disabled until the organization has credits."
      runState={makeRun(PR_ITERATION_BLOCKS, {
        repo_pr_states: {
          [PULL_REQUEST.repo_name]: {
            ...PULL_REQUEST,
            pr_creation_status: 'error',
            pr_creation_error_code: 'out_of_credits',
            pr_creation_error: "Your organization doesn't have enough Seer credits.",
          },
        },
        pr_iteration_out_of_credits: {unfinished_action: 'push', denial_reason: null},
      })}
    />
  ));

  story('Out of credits: PR iteration retry waiting', () => (
    <DrawerStory
      description="New commits landed on the PR, and the retry on top of them was refused for credits. The iteration shows as waiting, and the next iteration redoes it. The Pull Requests card still offers Retry PR, which isn't gated on credits and force-pushes over the newer commits."
      runState={makeRun(PR_ITERATION_BLOCKS, {
        repo_pr_states: {
          [PULL_REQUEST.repo_name]: {
            ...PULL_REQUEST,
            pr_creation_status: 'error',
            pr_creation_error_code: 'branch_moved',
            pr_creation_error:
              "The pull request's branch has commits newer than the code Seer edited, so pushing would have to force-push over them.",
          },
        },
        pr_iteration_out_of_credits: {
          unfinished_action: 'branch_moved_retry',
          denial_reason: null,
        },
      })}
    />
  ));

  story('Out of credits: a step that stopped', () => (
    <DrawerStory
      description="The plan step stopped for credits after the root cause. The autofix-continue alert sits at the top (autofix_solution), and the plan card says why it stopped, with Re-run disabled."
      runState={makeRun([ROOT_CAUSE, SOLUTION], {
        status: 'error',
        failure_reason: 'out_of_credits',
      })}
    />
  ));

  story('Out of credits: a single run that stopped', () => (
    <DrawerStory
      description="A single run found the root cause and stopped part way through the fix. The autofix-continue alert sits at the top. The code changes card keeps the partial diff and says why the run stopped; its Re-run would start a new single run, so it waits on autofix_root_cause and is disabled (hover it for why)."
      runState={SINGLE_RUN_STOPPED_FOR_CREDITS}
    />
  ));

  story('With credits: a single run that stopped', () => (
    <DrawerStory
      description="For comparison: the same run once the org can afford a new one. No alert, and Re-run is enabled."
      runState={SINGLE_RUN_STOPPED_FOR_CREDITS}
      hasEnoughCredits
    />
  ));

  story('With credits: before a run', () => (
    <DrawerStory
      description="For comparison: no alert, and Start Analysis is enabled."
      runState={null}
      hasEnoughCredits
    />
  ));

  story('With credits: PR iteration feedback waiting', () => (
    <DrawerStory
      description="The waiting feedback after a top-up. It still shows as waiting, since nothing has drained yet, but the feedback form is enabled. Sending feedback drains the queue, so the waiting feedback runs with it."
      runState={makeRun(PR_ITERATION_BLOCKS, {
        repo_pr_states: OPEN_PR,
        queued_feedback: QUEUED_FEEDBACK,
        pr_iteration_out_of_credits: {unfinished_action: null, denial_reason: null},
      })}
      hasEnoughCredits
    />
  ));

  story('With credits: PR iteration stopped partway', () => (
    <DrawerStory
      description="The stopped iteration after a top-up. Continue and the feedback form are enabled. Seer still has the stopped feedback, so either can tell it to continue."
      runState={makeRun(STOPPED_PR_ITERATION_BLOCKS, STOPPED_RUN)}
      hasEnoughCredits
    />
  ));

  story('With credits: after the root cause', () => (
    <DrawerStory
      description="For comparison: the same run when the org can afford the next step."
      runState={makeRun([ROOT_CAUSE])}
      hasEnoughCredits
    />
  ));
});
