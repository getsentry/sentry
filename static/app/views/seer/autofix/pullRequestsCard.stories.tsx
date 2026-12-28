import type {ReactNode} from 'react';

import {Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import type {
  AutofixSection,
  ExplorerAutofixState,
  useExplorerAutofix,
} from 'sentry/components/events/autofix/useExplorerAutofix';
import {SeerCreditCheckStub} from 'sentry/components/seer/outOfCredits/__stories__/seerCreditCheckStub';
import * as Storybook from 'sentry/stories';
import type {RepoPRState} from 'sentry/views/seerExplorer/types';

import {SeerDrawerBody} from './body';
import {SeerDrawerHeader} from './header';
import {PullRequestsCard} from './pullRequestsCard';

const noop = () => {};

const REPO = 'org/repo';

// The three shapes `repo_pr_states` takes across a PR's life. `creating` covers
// both the first push and a later iteration — `pr_number` is what tells them
// apart, and is what switches the row between "Creating" and "Updating".
function creatingPR(repoName = REPO): RepoPRState {
  return {
    repo_name: repoName,
    pr_creation_status: 'creating',
    pr_number: null,
    pr_url: null,
    pr_id: null,
    branch_name: null,
    commit_sha: null,
    pr_creation_error: null,
    title: null,
  };
}

function updatingPR(prNumber: number, repoName = REPO): RepoPRState {
  return {
    ...creatingPR(repoName),
    pr_number: prNumber,
    pr_url: `https://github.com/${repoName}/pull/${prNumber}`,
    pr_id: 900 + prNumber,
    branch_name: 'seer/fix-null-user',
    commit_sha: 'abc1234',
    title: 'Guard against a null user before dereferencing',
  };
}

function completedPR(prNumber: number, repoName = REPO): RepoPRState {
  return {...updatingPR(prNumber, repoName), pr_creation_status: 'completed'};
}

function failedPR(repoName = REPO): RepoPRState {
  return {
    ...creatingPR(repoName),
    pr_creation_status: 'error',
    pr_creation_error: 'GitHub rejected the push: branch is protected.',
  };
}

// What the backend records when the LLM calls behind a PR (description, commit
// message) run out of credits.
function outOfCreditsPR(repoName = REPO): RepoPRState {
  return {
    ...creatingPR(repoName),
    pr_creation_status: 'error',
    pr_creation_error: "Your organization doesn't have enough Seer credits for this.",
    pr_creation_error_code: 'out_of_credits',
  };
}

function makeSection(pullRequests: RepoPRState[]): AutofixSection {
  return {
    step: 'pull_request',
    status: pullRequests.some(pr => pr.pr_creation_status === 'creating')
      ? 'processing'
      : 'completed',
    blocks: [],
    artifacts: [pullRequests],
  };
}

function makeAutofix(): ReturnType<typeof useExplorerAutofix> {
  const runState: ExplorerAutofixState = {
    run_id: 123,
    blocks: [],
    status: 'completed',
    updated_at: '2026-07-20T00:00:00Z',
    queued_feedback: [],
  };

  return {
    runState,
    autofixFormatted: null,
    isLoading: false,
    isWaitingForRun: false,
    isPolling: false,
    isProcessing: false,
    // Async no-ops — none of these are invoked by the static examples below.
    startStep: () => Promise.resolve({runId: 0, isSingleRun: false}),
    createPR: () => Promise.resolve(),
    reset: noop,
    triggerCodingAgentHandoff: () => Promise.resolve(),
    codingAgentErrors: [],
    dismissCodingAgentError: noop,
    warnings: [],
  };
}

export default Storybook.story('PullRequestsCard', story => {
  story('PR lifecycle', () => {
    return (
      <Stack gap="xl">
        <Text size="sm" variant="muted">
          The Pull Requests card as one PR moves through its life, each shown inside a
          mock Seer drawer so the rows sit at the real drawer width. Each row spans the
          card, with its actions pinned to the right edge.
        </Text>

        <DrawerExample label="1. Creating — the first push is in flight. No PR number yet, so the row reads “Creating”.">
          <PullRequestsCard
            autofix={makeAutofix()}
            section={makeSection([creatingPR()])}
          />
        </DrawerExample>

        <DrawerExample label="2. Created — the PR is open. The row shows the PR title, repo#number and branch, links to the PR, and has a copy-URL button.">
          <PullRequestsCard
            autofix={makeAutofix()}
            section={makeSection([completedPR(4821)])}
          />
        </DrawerExample>

        <DrawerExample label="3. Updating — an iteration is pushing to the PR that already exists. Same `creating` status as step 1, but `pr_number` is set, so the wording changes and the copy-URL button stays available.">
          <PullRequestsCard
            autofix={makeAutofix()}
            section={makeSection([updatingPR(4821)])}
          />
        </DrawerExample>

        <DrawerExample label="4. Updated — the iteration landed and the card returns to the PR row. Visually identical to step 2.">
          <PullRequestsCard
            autofix={makeAutofix()}
            section={makeSection([completedPR(4821)])}
          />
        </DrawerExample>

        <DrawerExample label="5. Update failed — the iteration's push was rejected. The row keeps the existing PR's link and copy-URL button next to Retry.">
          <PullRequestsCard
            autofix={makeAutofix()}
            section={makeSection([
              {
                ...updatingPR(4821),
                pr_creation_status: 'error',
                pr_creation_error: 'GitHub rejected the push: branch is protected.',
              },
            ])}
          />
        </DrawerExample>
      </Stack>
    );
  });

  story('Titles', () => {
    return (
      <Stack gap="xl">
        <DrawerExample label="A long title is cut off on one line; the copy button stays visible.">
          <PullRequestsCard
            autofix={makeAutofix()}
            section={makeSection([
              {
                ...completedPR(4821),
                title:
                  'Reject non-integer substatus values in the errors query builder instead of crashing with an assertion error',
                branch_name: 'seer/fix-substatus-filter-crash-in-errors-query-builder',
              },
            ])}
          />
        </DrawerExample>

        <DrawerExample label="No title or branch: the row falls back to repo#number.">
          <PullRequestsCard
            autofix={makeAutofix()}
            section={makeSection([
              {...completedPR(4821), title: null, branch_name: null},
            ])}
          />
        </DrawerExample>

        <DrawerExample label="Several repos: one row per PR, stacked.">
          <PullRequestsCard
            autofix={makeAutofix()}
            section={makeSection([
              completedPR(4821, 'org/frontend'),
              completedPR(1290, 'org/worker'),
            ])}
          />
        </DrawerExample>
      </Stack>
    );
  });

  story('Failed for credits', () => {
    return (
      <Stack gap="xl">
        <Text size="sm" variant="muted">
          Creating the PR failed because the organization ran out of Seer credits (
          <code>pr_creation_error_code: out_of_credits</code>). A line under the PRs says
          so, and the credit check for <code>autofix_open_pr</code> says the organization
          still can't afford it, so its “Retry PR” is disabled (hover it for why). The
          out-of-credits CTA is not here: the alert at the top of the Autofix tab and
          drawer covers it.
        </Text>

        <SeerCreditCheckStub hasEnoughCredits={false}>
          <Stack gap="xl">
            <DrawerExample label="One repo whose PR failed for credits.">
              <PullRequestsCard
                autofix={makeAutofix()}
                section={makeSection([outOfCreditsPR()])}
              />
            </DrawerExample>

            <DrawerExample label="Several repos: one PR opened before credits ran out, two failed for credits, and one failed for another reason and stays retryable. One line covers both credit failures.">
              <PullRequestsCard
                autofix={makeAutofix()}
                section={makeSection([
                  completedPR(1290, 'org/worker'),
                  outOfCreditsPR('org/api'),
                  outOfCreditsPR('org/frontend'),
                  failedPR('org/infra'),
                ])}
              />
            </DrawerExample>
          </Stack>
        </SeerCreditCheckStub>
      </Stack>
    );
  });

  story('Every state at once', () => {
    return (
      <Stack gap="xl">
        <Text size="sm" variant="muted">
          One card holding a repo in each state. Stacked this way the widths are directly
          comparable: all four rows should share a left edge and keep their actions on the
          right.
        </Text>

        <DrawerExample label="Four repos, four states — creating, updating, completed, and a failed create that offers a retry.">
          <PullRequestsCard
            autofix={makeAutofix()}
            section={makeSection([
              creatingPR('org/api'),
              updatingPR(4821, 'org/frontend'),
              completedPR(1290, 'org/worker'),
              failedPR('org/infra'),
            ])}
          />
        </DrawerExample>
      </Stack>
    );
  });
});

/**
 * A non-interactive stand-in for the Seer drawer: the real header and body, in a
 * panel the card can stretch against. Without a surrounding drawer the card
 * would size to the story page instead, which is where full-width buttons hide.
 */
function FakeSeerDrawer({children}: {children: ReactNode}) {
  return (
    <Stack
      borderColor="primary"
      radius="md"
      background="secondary"
      overflow="hidden"
      minWidth="0"
    >
      <SeerDrawerHeader />
      <SeerDrawerBody>{children}</SeerDrawerBody>
    </Stack>
  );
}

function DrawerExample({children, label}: {children: ReactNode; label: string}) {
  return (
    <Stack gap="sm">
      <Text size="sm" variant="muted">
        {label}
      </Text>
      <FakeSeerDrawer>{children}</FakeSeerDrawer>
    </Stack>
  );
}
