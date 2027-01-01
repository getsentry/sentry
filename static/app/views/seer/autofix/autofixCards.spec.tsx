import * as Sentry from '@sentry/react';
import {QueryClientProvider} from '@tanstack/react-query';
import {OrganizationFixture} from 'sentry-fixture/organization';

import {makeTestQueryClient} from 'sentry-test/queryClient';
import {
  render,
  screen,
  userEvent,
  waitFor,
  within,
} from 'sentry-test/reactTestingLibrary';

import {CodingAgentProvider, DiffLineType} from 'sentry/components/events/autofix/types';
import type {
  AutofixArtifact,
  AutofixSection,
  RootCauseArtifact,
  SolutionArtifact,
  useExplorerAutofix,
} from 'sentry/components/events/autofix/useExplorerAutofix';
import {seerCreditCheckApiOptions} from 'sentry/utils/seer/useSeerCreditCheck';
import type {
  ExplorerCodingAgentState,
  ExplorerFilePatch,
  RepoPRState,
} from 'sentry/views/seerExplorer/types';
import {useSeerExplorerContext} from 'sentry/views/seerExplorer/useSeerExplorerContext';

import {CodeChangesCard} from './codeChangesCard';
import {CodingAgentsCard} from './codingAgentsCard';
import {PullRequestsCard} from './pullRequestsCard';
import {RootCauseCard} from './rootCauseCard';
import {SolutionCard} from './solutionCard';

jest.mock('sentry/views/seerExplorer/useSeerExplorerContext', () => {
  const actual = jest.requireActual('sentry/views/seerExplorer/useSeerExplorerContext');
  return {...actual, useSeerExplorerContext: jest.fn(actual.useSeerExplorerContext)};
});

jest.mock('sentry/views/seerExplorer/components/fileDiffViewer', () => ({
  FileDiffViewer: ({
    defaultExpanded,
    fileUrl,
    patch,
  }: {
    patch: {path: string};
    defaultExpanded?: boolean;
    fileUrl?: string;
  }) => (
    <div
      data-expanded={defaultExpanded}
      data-file-url={fileUrl}
      data-test-id="file-diff-viewer"
      title={patch.path}
    />
  ),
}));

function makeSection(
  step: string,
  status: AutofixSection['status'],
  artifacts: AutofixArtifact[],
  blocks: AutofixSection['blocks'] = []
): AutofixSection {
  return {step, artifacts, blocks, status};
}

function makeAssistantBlock(content: string | null): AutofixSection['blocks'][number] {
  return {
    id: 'block-1',
    timestamp: '2026-01-01T00:00:00Z',
    message: {role: 'assistant', content},
  };
}

function makePrIterationBlock(
  iterationIndex: number,
  feedback: {text: string; timestamp?: string; user?: any}
): AutofixSection['blocks'][number] {
  return {
    id: `block-pr-${iterationIndex}`,
    timestamp: '2026-01-01T00:00:00Z',
    message: {
      role: 'user',
      content: null,
      metadata: {
        step: 'pr_iteration',
        iteration_index: String(iterationIndex),
        feedback: JSON.stringify({
          text: feedback.text,
          timestamp: feedback.timestamp,
          source: feedback.user
            ? {type: 'user-ui', user: feedback.user}
            : {type: 'user-ui'},
        }),
      },
    },
  };
}

function makeToolUseBlock(
  id: string,
  content: string,
  timestamp: string,
  metadata?: Record<string, string>
): AutofixSection['blocks'][number] {
  return {
    id,
    timestamp,
    message: {
      role: 'tool_use',
      content,
      tool_calls: [{id: `${id}-call`, function: 'telemetry_live_search', args: '{}'}],
      metadata,
    },
  };
}

function makeUserBlock(
  id: string,
  content: string,
  timestamp: string,
  metadata?: Record<string, string>
): AutofixSection['blocks'][number] {
  return {id, timestamp, message: {role: 'user', content, metadata}};
}

function makePatch(repoName: string, path: string): ExplorerFilePatch {
  return {
    repo_name: repoName,
    diff: '',
    patch: {
      path,
      added: 1,
      removed: 0,
      hunks: [],
      source_file: path,
      target_file: path,
      type: 'M',
    },
  } as ExplorerFilePatch;
}

function makePR(overrides: Partial<RepoPRState> = {}): RepoPRState {
  return {
    repo_name: 'org/repo',
    pr_number: 42,
    pr_url: 'https://github.com/org/repo/pull/42',
    branch_name: 'fix/issue',
    commit_sha: 'abc123',
    pr_creation_error: null,
    pr_creation_status: 'completed',
    pr_id: 1,
    title: 'Fix issue',
    ...overrides,
  };
}

function mockPullRequestFiles(
  files = [{path: 'pr.py', patch: '@@ -1 +1 @@\n-old\n+new'}]
) {
  return MockApiClient.addMockResponse({
    url: '/organizations/org-slug/repos/pull-request-files/',
    body: {files, headSha: 'abc123'},
  });
}

beforeEach(() => mockPullRequestFiles());

const mockAutofix: ReturnType<typeof useExplorerAutofix> = {
  runState: null,
  autofixFormatted: null,
  isLoading: false,
  isWaitingForRun: false,
  isPolling: false,
  isProcessing: false,
  startStep: jest.fn(),
  createPR: jest.fn(),
  reset: jest.fn(),
  triggerCodingAgentHandoff: jest.fn(),
  codingAgentErrors: [],
  dismissCodingAgentError: jest.fn(),
  warnings: [],
};

const mockAutofixWithRunState: ReturnType<typeof useExplorerAutofix> = {
  ...mockAutofix,
  runState: {
    run_id: 123,
    billing_feature: 1,
    blocks: [],
    status: 'completed' as const,
    updated_at: '2026-01-01T00:00:00Z',
  },
};

function makeRootCauseArtifact(data: RootCauseArtifact | null) {
  return {key: 'root-cause', reason: 'Found root cause', data};
}

function makeSolutionArtifact(data: SolutionArtifact | null) {
  return {key: 'solution', reason: 'Found solution', data};
}

describe('ArtifactCard', () => {
  beforeEach(() => {
    userEvent.setup();
    jest.spyOn(navigator.clipboard, 'writeText').mockResolvedValue();
  });

  afterEach(() => {
    jest.clearAllMocks();
  });

  describe('on the Autofix page', () => {
    const chatOrganization = OrganizationFixture({
      features: ['autofix-page', 'seer-explorer-chat-prompts', 'seer-explorer'],
      openMembership: true,
      hideAiFeatures: false,
    });
    const openChatPrompt = jest.fn();
    const {useSeerExplorerContext: actualUseSeerExplorerContext} = jest.requireActual(
      'sentry/views/seerExplorer/useSeerExplorerContext'
    );

    beforeEach(() => {
      jest
        .mocked(useSeerExplorerContext)
        .mockImplementation(() => ({...actualUseSeerExplorerContext(), openChatPrompt}));
    });

    afterEach(() => {
      jest
        .mocked(useSeerExplorerContext)
        .mockImplementation(actualUseSeerExplorerContext);
    });

    it.each([
      [
        'root cause',
        () => (
          <RootCauseCard
            autofix={mockAutofixWithRunState}
            groupId="1"
            section={makeSection('root_cause', 'completed', [
              makeRootCauseArtifact({one_line_description: 'Bug', five_whys: []}),
            ])}
          />
        ),
        'root_cause',
        'How can this root cause be improved?',
      ],
      [
        'plan',
        () => (
          <SolutionCard
            autofix={mockAutofixWithRunState}
            section={makeSection('solution', 'completed', [
              makeSolutionArtifact({one_line_summary: 'Fix it', steps: []}),
            ])}
          />
        ),
        'solution',
        'How can this plan be improved?',
      ],
      [
        'code changes',
        () => (
          <CodeChangesCard
            autofix={mockAutofixWithRunState}
            groupId="1"
            section={makeSection('code_changes', 'completed', [
              [makePatch('org/repo', 'src/app.py')],
            ])}
          />
        ),
        'code_changes',
        'How can this code change be improved?',
      ],
    ])(
      'opens Seer Agent from the %s re-run button',
      async (_name, card, step, question) => {
        render(card(), {organization: chatOrganization});

        expect(
          screen.queryByRole('button', {name: 'Re-run step'})
        ).not.toBeInTheDocument();
        const chatButton = screen.getByRole('button', {
          name: 'Chat with Seer about this step',
        });
        await userEvent.hover(chatButton);
        expect(
          await screen.findByText(
            'Chat with Seer about this step, or provide more context for it to re-run'
          )
        ).toBeInTheDocument();

        await userEvent.click(chatButton);

        expect(openChatPrompt).toHaveBeenCalledWith({
          prompt: question,
          context: {autofixStep: step},
        });
        expect(screen.queryByRole('textbox')).not.toBeInTheDocument();
      }
    );

    it('keeps the re-run prompt without chat prompts', async () => {
      render(
        <RootCauseCard
          autofix={mockAutofixWithRunState}
          groupId="1"
          section={makeSection('root_cause', 'completed', [
            makeRootCauseArtifact({one_line_description: 'Bug', five_whys: []}),
          ])}
        />,
        {
          organization: OrganizationFixture({
            features: ['autofix-page', 'seer-explorer'],
            openMembership: true,
            hideAiFeatures: false,
          }),
        }
      );

      await userEvent.click(screen.getByRole('button', {name: 'Re-run step'}));

      expect(openChatPrompt).not.toHaveBeenCalled();
      expect(screen.getByRole('textbox')).toBeInTheDocument();
    });
  });

  describe('RootCauseCard', () => {
    it('renders title and one_line_description summary', () => {
      const artifact = makeRootCauseArtifact({
        one_line_description: 'Null pointer in user handler',
        five_whys: ['why1', 'why2'],
        reproduction_steps: ['step1'],
      });

      render(
        <RootCauseCard
          autofix={mockAutofix}
          groupId="1"
          section={makeSection('root_cause', 'completed', [artifact])}
        />
      );

      expect(screen.getByText('Root Cause')).toBeInTheDocument();
      expect(screen.getByText('Null pointer in user handler')).toBeInTheDocument();
    });

    it('shows the agent trace in a thinking block while running', () => {
      render(
        <RootCauseCard
          autofix={mockAutofix}
          groupId="1"
          section={makeSection(
            'root_cause',
            'processing',
            [],
            [
              {
                ...makeAssistantBlock('Files are under python/. Let me read them.'),
                id: 'block-1',
              },
              {...makeAssistantBlock('Thinking...'), id: 'block-2', loading: true},
            ]
          )}
        />
      );

      expect(screen.getByRole('button', {name: /Thinking/})).toBeInTheDocument();
      expect(
        screen.getByText('Files are under python/. Let me read them.')
      ).toBeInTheDocument();
      expect(screen.queryByText('Thinking...')).not.toBeInTheDocument();
    });

    it("ends a response at the user's message while a single run's root cause is still running", () => {
      render(
        <RootCauseCard
          autofix={{
            ...mockAutofix,
            runState: {
              run_id: 123,
              billing_feature: 1,
              blocks: [],
              status: 'processing',
              updated_at: '2026-01-01T00:00:00Z',
              feature_id: 'autofix_single_run',
            },
          }}
          groupId="1"
          section={makeSection(
            'root_cause',
            'processing',
            [],
            [
              makeToolUseBlock(
                'block-1',
                'Reading the cache module.',
                '2026-01-01T00:00:00Z',
                {step: 'single_run'}
              ),
              makeUserBlock(
                'user-1',
                'Also check the retry path.',
                '2026-01-01T00:00:05Z',
                {step: 'single_run'}
              ),
              {
                ...makeToolUseBlock(
                  'block-2',
                  'Reading the retry module.',
                  '2026-01-01T00:00:10Z'
                ),
                loading: true,
              },
            ]
          )}
        />
      );

      expect(screen.getByText('5.0s')).toBeInTheDocument();
      // Only the replied-to response collapses to its summary.
      expect(
        screen.getAllByRole('button', {name: /See thinking and tool calls/})
      ).toHaveLength(1);
    });

    it('starts a new single run from Re-run', async () => {
      const startStepMock = jest.fn().mockResolvedValue({runId: 777, isSingleRun: true});
      render(
        <RootCauseCard
          autofix={{
            ...mockAutofix,
            startStep: startStepMock,
            runState: {
              run_id: 776,
              billing_feature: 1,
              feature_id: 'autofix_single_run',
              status: 'completed',
              updated_at: '2026-01-01T00:00:00Z',
              blocks: [],
            },
          }}
          groupId="1"
          section={makeSection('root_cause', 'completed', [])}
        />
      );

      await userEvent.click(screen.getByRole('button', {name: 'Re-run'}));

      expect(startStepMock).toHaveBeenCalledWith('root_cause', {userContext: undefined});
    });

    it('holds Re-run disabled when the org cannot afford a new single run', async () => {
      const creditsOrganization = OrganizationFixture({
        features: ['token-billed-seer-enabled'],
      });
      MockApiClient.addMockResponse({
        url: `/organizations/${creditsOrganization.slug}/seer/credit-check/`,
        match: [MockApiClient.matchQuery({operation: 'autofix_root_cause'})],
        body: {hasEnoughCredits: false},
      });
      const queryClient = makeTestQueryClient();

      render(
        <QueryClientProvider client={queryClient}>
          <RootCauseCard
            autofix={{
              ...mockAutofix,
              runState: {
                run_id: 776,
                billing_feature: 1,
                feature_id: 'autofix_single_run',
                status: 'completed',
                updated_at: '2026-01-01T00:00:00Z',
                blocks: [],
              },
            }}
            groupId="1"
            section={makeSection('root_cause', 'completed', [])}
          />
        </QueryClientProvider>,
        {organization: creditsOrganization}
      );

      await waitFor(() =>
        expect(
          queryClient.getQueryState(
            seerCreditCheckApiOptions(creditsOrganization, 'autofix_root_cause').queryKey
          )?.status
        ).toBe('success')
      );
      expect(screen.getByRole('button', {name: 'Re-run'})).toBeDisabled();
    });

    it('renders the cause under the headline', () => {
      const artifact = makeRootCauseArtifact({
        one_line_description: 'Divides by an empty weight',
        cause: 'total_weight is 0 for projects with no tasks.',
        five_whys: [],
      });

      render(
        <RootCauseCard
          autofix={mockAutofix}
          groupId="1"
          section={makeSection('root_cause', 'completed', [artifact])}
        />
      );

      expect(screen.getByText('Divides by an empty weight')).toBeInTheDocument();
      expect(
        screen.getByText('total_weight is 0 for projects with no tasks.')
      ).toBeInTheDocument();
    });

    it('renders unclosed embed syntax in the description as literal text', () => {
      const description =
        "Users clicking 'Ask Seer' trigger Seer chat that emits {% autofix %} embeds.";
      const artifact = makeRootCauseArtifact({
        one_line_description: description,
        five_whys: [],
      });

      render(
        <RootCauseCard
          autofix={mockAutofix}
          groupId="1"
          section={makeSection('root_cause', 'completed', [artifact])}
        />
      );

      expect(screen.getByText(description)).toBeInTheDocument();
    });

    it('renders five_whys list items and heading', () => {
      const artifact = makeRootCauseArtifact({
        one_line_description: 'Bug',
        five_whys: ['First why', 'Second why', 'Third why'],
      });

      render(
        <RootCauseCard
          autofix={mockAutofix}
          groupId="1"
          section={makeSection('root_cause', 'completed', [artifact])}
        />
      );

      expect(screen.getByText('Why did this happen?')).toBeInTheDocument();
      expect(screen.getByText('First why')).toBeInTheDocument();
      expect(screen.getByText('Second why')).toBeInTheDocument();
      expect(screen.getByText('Third why')).toBeInTheDocument();
    });

    it('renders reproduction_steps when present', () => {
      const artifact = makeRootCauseArtifact({
        one_line_description: 'Bug',
        five_whys: ['why1'],
        reproduction_steps: ['Open the page', 'Click button'],
      });

      render(
        <RootCauseCard
          autofix={mockAutofix}
          groupId="1"
          section={makeSection('root_cause', 'completed', [artifact])}
        />
      );

      expect(screen.getByText('Reproduction Steps')).toBeInTheDocument();
      expect(screen.getByText('Open the page')).toBeInTheDocument();
      expect(screen.getByText('Click button')).toBeInTheDocument();
    });

    it('renders card shell when artifact data is null', () => {
      const artifact = makeRootCauseArtifact(null);

      render(
        <RootCauseCard
          autofix={mockAutofix}
          groupId="1"
          section={makeSection('root_cause', 'completed', [artifact])}
        />
      );

      expect(screen.getByText('Root Cause')).toBeInTheDocument();
      expect(
        screen.getByText(
          'Seer failed to generate a root cause. This one is on us. Try running it again.'
        )
      ).toBeInTheDocument();
      expect(screen.getByRole('button', {name: 'Re-run'})).toBeInTheDocument();
    });

    it('handles empty five_whys with placeholder', () => {
      const artifact = makeRootCauseArtifact({
        one_line_description: 'Bug',
        five_whys: [],
      });

      render(
        <RootCauseCard
          autofix={mockAutofix}
          groupId="1"
          section={makeSection('root_cause', 'completed', [artifact])}
        />
      );

      expect(screen.getByText('Root Cause')).toBeInTheDocument();
      expect(screen.queryByText('Why did this happen?')).not.toBeInTheDocument();
    });

    it('copies markdown when copy button is clicked', async () => {
      const artifact = makeRootCauseArtifact({
        one_line_description: 'Null pointer in user handler',
        five_whys: ['Missing null check'],
        reproduction_steps: ['Open page'],
      });

      render(
        <RootCauseCard
          autofix={mockAutofix}
          groupId="1"
          section={makeSection('root_cause', 'completed', [artifact])}
        />
      );

      await userEvent.click(screen.getByRole('button', {name: 'Copy as Markdown'}));

      expect(navigator.clipboard.writeText).toHaveBeenCalledWith(
        expect.stringContaining('Null pointer in user handler')
      );
    });

    it('does not show copy button when artifact data is null', () => {
      const artifact = makeRootCauseArtifact(null);

      render(
        <RootCauseCard
          autofix={mockAutofix}
          groupId="1"
          section={makeSection('root_cause', 'completed', [artifact])}
        />
      );

      expect(screen.queryByRole('button', {name: 'Copy as Markdown'})).toHaveAttribute(
        'aria-disabled',
        'true'
      );
    });
  });

  describe('SolutionCard', () => {
    it('renders title and one_line_summary', () => {
      const artifact = makeSolutionArtifact({
        one_line_summary: 'Add null check before accessing user',
        steps: [{title: 'Step 1', description: 'Add guard'}],
      });

      render(
        <SolutionCard
          autofix={mockAutofix}
          section={makeSection('solution', 'completed', [artifact])}
        />
      );

      expect(screen.getByText('Plan')).toBeInTheDocument();
      expect(
        screen.getByText('Add null check before accessing user')
      ).toBeInTheDocument();
    });

    it('renders steps with title and description', () => {
      const artifact = makeSolutionArtifact({
        one_line_summary: 'Fix the bug',
        steps: [
          {title: 'Add validation', description: 'Check input is not null'},
          {title: 'Update handler', description: 'Handle edge case'},
        ],
      });

      render(
        <SolutionCard
          autofix={mockAutofix}
          section={makeSection('solution', 'completed', [artifact])}
        />
      );

      expect(screen.getByText('Steps to Resolve')).toBeInTheDocument();
      expect(screen.getByText('Add validation')).toBeInTheDocument();
      expect(screen.getByText('Check input is not null')).toBeInTheDocument();
      expect(screen.getByText('Update handler')).toBeInTheDocument();
      expect(screen.getByText('Handle edge case')).toBeInTheDocument();
    });

    it('renders card shell when artifact data is null', () => {
      const artifact = makeSolutionArtifact(null);

      render(
        <SolutionCard
          autofix={mockAutofix}
          section={makeSection('solution', 'completed', [artifact])}
        />
      );

      expect(screen.getByText('Plan')).toBeInTheDocument();
      expect(
        screen.getByText(
          'Seer failed to generate a plan. This one is on us. Try running it again.'
        )
      ).toBeInTheDocument();
      expect(screen.getByRole('button', {name: 'Re-run'})).toBeInTheDocument();
    });

    it('copies markdown when copy button is clicked', async () => {
      const artifact = makeSolutionArtifact({
        one_line_summary: 'Add null check before accessing user',
        steps: [{title: 'Add guard', description: 'Check input'}],
      });

      render(
        <SolutionCard
          autofix={mockAutofix}
          section={makeSection('solution', 'completed', [artifact])}
        />
      );

      await userEvent.click(screen.getByRole('button', {name: 'Copy as Markdown'}));

      expect(navigator.clipboard.writeText).toHaveBeenCalledWith(
        expect.stringContaining('Add null check before accessing user')
      );
    });

    it('does not show copy button when artifact data is null', () => {
      const artifact = makeSolutionArtifact(null);

      render(
        <SolutionCard
          autofix={mockAutofix}
          section={makeSection('solution', 'completed', [artifact])}
        />
      );

      expect(screen.queryByRole('button', {name: 'Copy as Markdown'})).toHaveAttribute(
        'aria-disabled',
        'true'
      );
    });
  });

  describe('CodeChangesCard', () => {
    it('starts a new single run from Re-run after a single run errored', async () => {
      const startStepMock = jest.fn().mockResolvedValue({runId: 777, isSingleRun: true});
      render(
        <CodeChangesCard
          autofix={{
            ...mockAutofix,
            startStep: startStepMock,
            runState: {
              run_id: 776,
              billing_feature: 1,
              feature_id: 'autofix_single_run',
              status: 'error',
              updated_at: '2026-01-01T00:00:00Z',
              blocks: [],
            },
          }}
          groupId="1"
          section={makeSection('code_changes', 'error', [])}
        />
      );

      await userEvent.click(screen.getByRole('button', {name: 'Re-run'}));

      expect(startStepMock).toHaveBeenCalledWith('root_cause', {userContext: undefined});
    });

    it('holds Re-run disabled when the org cannot afford a new single run', async () => {
      const creditsOrganization = OrganizationFixture({
        features: ['token-billed-seer-enabled'],
      });
      MockApiClient.addMockResponse({
        url: `/organizations/${creditsOrganization.slug}/seer/credit-check/`,
        match: [MockApiClient.matchQuery({operation: 'autofix_root_cause'})],
        body: {hasEnoughCredits: false},
      });
      const queryClient = makeTestQueryClient();

      render(
        <QueryClientProvider client={queryClient}>
          <CodeChangesCard
            autofix={{
              ...mockAutofix,
              runState: {
                run_id: 776,
                billing_feature: 1,
                feature_id: 'autofix_single_run',
                status: 'error',
                updated_at: '2026-01-01T00:00:00Z',
                blocks: [],
              },
            }}
            groupId="1"
            section={makeSection('code_changes', 'error', [])}
          />
        </QueryClientProvider>,
        {organization: creditsOrganization}
      );

      await waitFor(() =>
        expect(
          queryClient.getQueryState(
            seerCreditCheckApiOptions(creditsOrganization, 'autofix_root_cause').queryKey
          )?.status
        ).toBe('success')
      );
      expect(screen.getByRole('button', {name: 'Re-run'})).toBeDisabled();
    });

    it('renders single file in single repo', () => {
      render(
        <CodeChangesCard
          groupId="1"
          autofix={mockAutofix}
          section={makeSection('code_changes', 'completed', [
            [makePatch('org/repo', 'src/app.py')],
          ])}
        />
      );

      expect(screen.getByText('Code Changes')).toBeInTheDocument();
      expect(screen.getByText('1 file changed in 1 repo')).toBeInTheDocument();
    });

    it('renders multiple files in single repo', () => {
      render(
        <CodeChangesCard
          groupId="1"
          autofix={mockAutofix}
          section={makeSection('code_changes', 'completed', [
            [
              makePatch('org/repo', 'src/app.py'),
              makePatch('org/repo', 'src/utils.py'),
              makePatch('org/repo', 'src/models.py'),
            ],
          ])}
        />
      );

      expect(screen.getByText('3 files changed in 1 repo')).toBeInTheDocument();
    });

    it('renders multiple files in multiple repos', () => {
      render(
        <CodeChangesCard
          groupId="1"
          autofix={mockAutofix}
          section={makeSection('code_changes', 'completed', [
            [
              makePatch('org/repo-a', 'src/app.py'),
              makePatch('org/repo-a', 'src/utils.py'),
              makePatch('org/repo-b', 'src/index.ts'),
            ],
          ])}
        />
      );

      expect(screen.getByText('3 files changed in 2 repos')).toBeInTheDocument();
    });

    it('expands small multi-file changes by default', () => {
      render(
        <CodeChangesCard
          groupId="1"
          autofix={mockAutofix}
          section={makeSection('code_changes', 'completed', [
            [makePatch('org/repo', 'src/app.py'), makePatch('org/repo', 'src/utils.py')],
          ])}
        />
      );

      const diffViewers = screen.getAllByTestId('file-diff-viewer');
      expect(diffViewers[0]).toHaveAttribute('data-expanded', 'true');
      expect(diffViewers[1]).toHaveAttribute('data-expanded', 'true');
    });

    it('passes each patch code_url to its diff viewer', () => {
      const linkedPatch = makePatch('org/repo', 'src/app.py');
      linkedPatch.code_url = 'https://github.com/org/repo/blob/abc123/src/app.py';

      render(
        <CodeChangesCard
          groupId="1"
          autofix={mockAutofix}
          section={makeSection('code_changes', 'completed', [
            [linkedPatch, makePatch('org/repo', 'src/new_file.py')],
          ])}
        />
      );

      const diffViewers = screen.getAllByTestId('file-diff-viewer');
      expect(diffViewers[0]).toHaveAttribute(
        'data-file-url',
        'https://github.com/org/repo/blob/abc123/src/app.py'
      );
      expect(diffViewers[1]).not.toHaveAttribute('data-file-url');
    });

    it('collapses large changes by default', () => {
      const patch = makePatch('org/repo', 'src/app.py');
      patch.patch.hunks = [
        {
          lines: Array.from({length: 31}, (_, index) => ({
            diff_line_no: index,
            line_type: DiffLineType.CONTEXT,
            source_line_no: index,
            target_line_no: index,
            value: `line ${index}`,
          })),
          section_header: '',
          source_length: 31,
          source_start: 1,
          target_length: 31,
          target_start: 1,
        },
      ];

      render(
        <CodeChangesCard
          groupId="1"
          autofix={mockAutofix}
          section={makeSection('code_changes', 'completed', [[patch]])}
        />
      );

      expect(screen.getByTestId('file-diff-viewer')).toHaveAttribute(
        'data-expanded',
        'false'
      );
    });

    it('renders repository name labels', () => {
      render(
        <CodeChangesCard
          groupId="1"
          autofix={mockAutofix}
          section={makeSection('code_changes', 'completed', [
            [
              makePatch('org/repo-a', 'src/app.py'),
              makePatch('org/repo-b', 'src/index.ts'),
            ],
          ])}
        />
      );

      expect(screen.getByText('org/repo-a')).toBeInTheDocument();
      expect(screen.getByText('org/repo-b')).toBeInTheDocument();
    });

    it('renders card shell when no code changes artifact found', () => {
      render(
        <CodeChangesCard
          groupId="1"
          autofix={mockAutofix}
          section={makeSection('code_changes', 'completed', [])}
        />
      );

      expect(screen.getByText('Code Changes')).toBeInTheDocument();
      expect(
        screen.getByText(
          'Seer failed to generate a code change. This one is on us. Try running it again.'
        )
      ).toBeInTheDocument();
      expect(screen.getByRole('button', {name: 'Re-run'})).toBeInTheDocument();
    });

    it('copies markdown when copy button is clicked', async () => {
      render(
        <CodeChangesCard
          groupId="1"
          autofix={mockAutofix}
          section={makeSection('code_changes', 'completed', [
            [makePatch('org/repo', 'src/app.py')],
          ])}
        />
      );

      await userEvent.click(screen.getByRole('button', {name: 'Copy as Markdown'}));

      expect(navigator.clipboard.writeText).toHaveBeenCalledWith(
        expect.stringContaining('Code Changes')
      );
    });

    it('does not show copy button when no patches', () => {
      render(
        <CodeChangesCard
          groupId="1"
          autofix={mockAutofix}
          section={makeSection('code_changes', 'completed', [])}
        />
      );

      expect(screen.queryByRole('button', {name: 'Copy as Markdown'})).toHaveAttribute(
        'aria-disabled',
        'true'
      );
    });

    it('renders error state when all patches have no changes', () => {
      const emptyPatch = {
        repo_name: 'org/repo',
        diff: '',
        patch: {
          path: 'src/app.py',
          added: 0,
          removed: 0,
          hunks: [],
          source_file: 'src/app.py',
          target_file: 'src/app.py',
          type: 'M',
        },
      } as ExplorerFilePatch;

      render(
        <CodeChangesCard
          groupId="1"
          autofix={mockAutofix}
          section={makeSection('code_changes', 'completed', [[emptyPatch]])}
        />
      );

      expect(
        screen.getByText(
          'Seer failed to generate a code change. This one is on us. Try running it again.'
        )
      ).toBeInTheDocument();
      expect(screen.getByRole('button', {name: 'Re-run'})).toBeInTheDocument();
    });

    it('calls startStep when re-run button is clicked in error state', async () => {
      const startStepMock = jest.fn();
      const autofixWithRunState = {
        ...mockAutofix,
        startStep: startStepMock,
        runState: {
          run_id: 123,
          billing_feature: 1,
          blocks: [],
          status: 'completed' as const,
          updated_at: '2026-01-01T00:00:00Z',
        },
      };

      render(
        <CodeChangesCard
          groupId="1"
          autofix={autofixWithRunState}
          section={makeSection('code_changes', 'completed', [])}
        />
      );

      await userEvent.click(screen.getByRole('button', {name: 'Re-run'}));
      expect(startStepMock).toHaveBeenCalledWith(
        'code_changes',
        expect.objectContaining({runId: 123})
      );
    });

    it('renders loading state when processing, not error', () => {
      render(
        <CodeChangesCard
          groupId="1"
          autofix={mockAutofix}
          section={makeSection('code_changes', 'processing', [])}
        />
      );

      expect(screen.getByText('Implementing changes')).toBeInTheDocument();
      expect(
        screen.queryByText(
          'Seer failed to generate a code change. This one is on us. Try running it again.'
        )
      ).not.toBeInTheDocument();
    });

    it('does not render file diff viewers in error state', () => {
      render(
        <CodeChangesCard
          groupId="1"
          autofix={mockAutofix}
          section={makeSection('code_changes', 'completed', [])}
        />
      );

      expect(screen.queryByTestId('file-diff-viewer')).not.toBeInTheDocument();
    });

    it('surfaces the agent explanation when no patches but a final message exists', () => {
      render(
        <CodeChangesCard
          groupId="1"
          autofix={mockAutofixWithRunState}
          section={makeSection(
            'code_changes',
            'completed',
            [],
            [
              makeAssistantBlock(
                'This fix requires a database migration, not a code change.'
              ),
            ]
          )}
        />
      );

      expect(
        screen.getByText("Seer proposed a fix but couldn't apply it automatically")
      ).toBeInTheDocument();
      expect(
        screen.getByText('This fix requires a database migration, not a code change.')
      ).toBeInTheDocument();
      expect(
        screen.getByRole('button', {name: 'Add context & retry'})
      ).toBeInTheDocument();
      // The generic "this one is on us" copy should not appear here.
      expect(
        screen.queryByText(
          'Seer failed to generate a code change. This one is on us. Try running it again.'
        )
      ).not.toBeInTheDocument();
    });

    it('shows only the agent reply when a PR iteration makes no code change', () => {
      render(
        <CodeChangesCard
          groupId="1"
          autofix={mockAutofixWithRunState}
          section={makeSection(
            'code_changes',
            'completed',
            [],
            [
              makePrIterationBlock(0, {text: 'Fix the failing check'}),
              makeAssistantBlock('The failed check is unrelated to this PR.'),
            ]
          )}
        />
      );

      expect(
        screen.getByText('The failed check is unrelated to this PR.')
      ).toBeInTheDocument();
      expect(
        screen.queryByText("Seer proposed a fix but couldn't apply it automatically")
      ).not.toBeInTheDocument();
      expect(
        screen.queryByRole('button', {name: 'Add context & retry'})
      ).not.toBeInTheDocument();
    });

    describe('with a pull request', () => {
      const autofixWithPR: ReturnType<typeof useExplorerAutofix> = {
        ...mockAutofixWithRunState,
        runState: {
          ...mockAutofixWithRunState.runState!,
          repo_pr_states: {'org/repo': makePR({pr_creation_status: 'error'})},
        },
      };

      function makeCodeChangesSection(
        overrides: Partial<AutofixSection> = {}
      ): AutofixSection {
        const patches = ['org/repo', 'org/no-pr'].map(repo => makePatch(repo, repo));
        return {...makeSection('code_changes', 'completed', [patches]), ...overrides};
      }

      it.each<Partial<AutofixSection>>([
        {blocks: [makePrIterationBlock(0, {text: 'Hi'}), makeAssistantBlock('My reply')]},
        {status: 'error', failureReason: 'out_of_credits'},
      ])("shows and copies the PR's diff instead of saved edits", async section => {
        render(
          <CodeChangesCard
            groupId="1"
            autofix={autofixWithPR}
            section={makeCodeChangesSection(section)}
          />
        );
        expect(await screen.findByTitle('pr.py')).toHaveAttribute(
          'data-file-url',
          'https://github.com/org/repo/blob/abc123/pr.py'
        );
        expect(screen.getByText(/couldn't push the latest changes/)).toBeInTheDocument();
        expect(screen.getByTitle('org/no-pr')).toBeInTheDocument();
        expect(screen.queryByTitle('org/repo')).not.toBeInTheDocument();
        expect(screen.queryAllByText('My reply')).toHaveLength(section.blocks ? 1 : 0);

        await userEvent.click(screen.getByRole('button', {name: 'Copy as Markdown'}));
        expect(navigator.clipboard.writeText).toHaveBeenCalledWith(
          expect.stringContaining('+++ b/pr.py\n@@ -1 +1 @@\n-old\n+new')
        );
      });

      it("loads the PR's diff once Seer finishes, or links to the PR", async () => {
        const request = mockPullRequestFiles([]);
        const {rerender} = render(
          <CodeChangesCard
            groupId="1"
            autofix={autofixWithPR}
            section={makeCodeChangesSection({status: 'processing'})}
          />
        );
        expect(request).not.toHaveBeenCalled();
        rerender(
          <CodeChangesCard
            groupId="1"
            autofix={autofixWithPR}
            section={makeCodeChangesSection()}
          />
        );
        expect(
          await screen.findByRole('button', {name: 'View Pull Request'})
        ).toHaveAttribute('href', 'https://github.com/org/repo/pull/42');
      });

      it.each([
        {
          response: {body: {files: [{path: 'pr.py', patch: ''}], headSha: 'abc123'}},
          attributes: {outcome: 'success', status: undefined},
        },
        {
          response: {body: {files: [], headSha: null}},
          attributes: {outcome: 'empty', status: undefined},
        },
        {
          response: {statusCode: 404, body: {}},
          attributes: {outcome: 'error', status: 404},
        },
      ])(
        "records a load of the PR's diff as $attributes.outcome",
        async ({response, attributes}) => {
          jest.mocked(Sentry.metrics.count).mockClear();
          MockApiClient.addMockResponse({
            url: '/organizations/org-slug/repos/pull-request-files/',
            ...response,
          });
          render(
            <CodeChangesCard
              groupId="1"
              autofix={autofixWithPR}
              section={makeCodeChangesSection()}
            />
          );

          await waitFor(() =>
            expect(Sentry.metrics.count).toHaveBeenCalledWith(
              'autofix.pull_request_diff.load',
              1,
              {attributes}
            )
          );
          expect(Sentry.metrics.count).toHaveBeenCalledTimes(1);
        }
      );
    });

    it('renders embeds in the agent explanation instead of raw tags', () => {
      render(
        <CodeChangesCard
          groupId="1"
          autofix={mockAutofixWithRunState}
          section={makeSection(
            'code_changes',
            'completed',
            [],
            [
              makeAssistantBlock(
                'See {% docs %}{"href":"https://docs.sentry.io/product/issues/","title":"Issues"}{% /docs %} for details.'
              ),
            ]
          )}
        />
      );

      expect(screen.getByRole('link', {name: /Issues/})).toHaveAttribute(
        'href',
        'https://docs.sentry.io/product/issues/'
      );
      expect(screen.queryByText(/\{% docs %\}/)).not.toBeInTheDocument();
    });

    it('opens and consumes a requested context prompt without an explanation', async () => {
      const {router} = render(
        <CodeChangesCard
          groupId="1"
          autofix={mockAutofixWithRunState}
          section={makeSection(
            'code_changes',
            'completed',
            [],
            [makeAssistantBlock('   ')]
          )}
        />,
        {
          initialRouterConfig: {
            location: {
              pathname: '/',
              query: {
                project: '1',
                seerDrawer: 'true',
                seerDrawerAction: 'retry_code_changes',
              },
            },
          },
        }
      );

      expect(
        screen.getByText(
          'Seer failed to generate a code change. This one is on us. Try running it again.'
        )
      ).toBeInTheDocument();
      expect(
        screen.getByText('What additional context should Seer use?')
      ).toBeInTheDocument();
      expect(
        screen.queryByRole('button', {name: 'Add context & retry'})
      ).not.toBeInTheDocument();
      await waitFor(() => {
        expect(
          screen.getByPlaceholderText(
            'Add context that could unblock the change, e.g. the repo or files to edit.'
          )
        ).toHaveFocus();
        expect(router.location.query).toEqual({project: '1', seerDrawer: 'true'});
      });
    });

    it('opens the context prompt from the explanation state', async () => {
      render(
        <CodeChangesCard
          groupId="1"
          autofix={mockAutofixWithRunState}
          section={makeSection(
            'code_changes',
            'completed',
            [],
            [makeAssistantBlock('The relevant files are not in the connected repo.')]
          )}
        />
      );

      await userEvent.click(screen.getByRole('button', {name: 'Add context & retry'}));

      expect(
        screen.getByText('What additional context should Seer use?')
      ).toBeInTheDocument();
      expect(
        screen.queryByRole('button', {name: 'Add context & retry'})
      ).not.toBeInTheDocument();
    });

    it('opens PR iteration feedback when a PR exists', async () => {
      const startStepMock = jest.fn();
      const autofixWithPR: ReturnType<typeof useExplorerAutofix> = {
        ...mockAutofixWithRunState,
        startStep: startStepMock,
        runState: {
          run_id: 123,
          billing_feature: 1,
          blocks: [],
          status: 'completed',
          updated_at: '2026-01-01T00:00:00Z',
          repo_pr_states: {'org/repo': makePR()},
        },
      };

      render(
        <CodeChangesCard
          groupId="1"
          autofix={autofixWithPR}
          section={makeSection(
            'code_changes',
            'completed',
            [],
            [makeAssistantBlock('The relevant files are not in the connected repo.')]
          )}
        />
      );

      await userEvent.click(screen.getByRole('button', {name: 'Re-run step'}));

      expect(
        screen.getByText('Anything else you want to see on your PR?')
      ).toBeInTheDocument();
      expect(
        screen.queryByText('What additional context should Seer use?')
      ).not.toBeInTheDocument();

      await userEvent.type(screen.getByRole('textbox'), 'Try the other repo');
      await userEvent.click(screen.getByRole('button', {name: 'Submit'}));

      expect(startStepMock).toHaveBeenCalledWith('pr_iteration', {
        runId: 123,
        userContext: 'Try the other repo',
      });
    });

    it('holds the PR feedback form disabled when the org cannot afford another iteration', async () => {
      const creditsOrganization = OrganizationFixture({
        features: ['token-billed-seer-enabled'],
      });
      const creditCheck = MockApiClient.addMockResponse({
        url: `/organizations/${creditsOrganization.slug}/seer/credit-check/`,
        match: [MockApiClient.matchQuery({operation: 'autofix_pr_iteration'})],
        body: {hasEnoughCredits: false},
      });
      const queryClient = makeTestQueryClient();

      render(
        <QueryClientProvider client={queryClient}>
          <CodeChangesCard
            groupId="1"
            autofix={{
              ...mockAutofixWithRunState,
              runState: {
                run_id: 123,
                billing_feature: 1,
                blocks: [],
                status: 'completed',
                updated_at: '2026-01-01T00:00:00Z',
                repo_pr_states: {'org/repo': makePR()},
              },
            }}
            section={makeSection(
              'code_changes',
              'completed',
              [],
              [makeAssistantBlock('The relevant files are not in the connected repo.')]
            )}
          />
        </QueryClientProvider>,
        {organization: creditsOrganization}
      );

      // Nothing is checked until the form opens.
      expect(creditCheck).not.toHaveBeenCalled();
      await userEvent.click(screen.getByRole('button', {name: 'Re-run step'}));

      // The form is disabled while the check is in flight too, so wait for the answer.
      await waitFor(() =>
        expect(
          queryClient.getQueryState(
            seerCreditCheckApiOptions(creditsOrganization, 'autofix_pr_iteration', 1)
              .queryKey
          )?.status
        ).toBe('success')
      );
      expect(screen.getByRole('textbox')).toBeDisabled();
    });

    it('does not offer a code-changes reset when PR creation failed', () => {
      const startStepMock = jest.fn();
      const autofixWithFailedPR: ReturnType<typeof useExplorerAutofix> = {
        ...mockAutofixWithRunState,
        startStep: startStepMock,
        runState: {
          run_id: 123,
          billing_feature: 1,
          blocks: [],
          status: 'completed',
          updated_at: '2026-01-01T00:00:00Z',
          repo_pr_states: {
            'org/repo': makePR({
              pr_creation_status: 'error',
              pr_number: null,
              pr_url: null,
            }),
          },
        },
      };

      render(
        <CodeChangesCard
          groupId="1"
          autofix={autofixWithFailedPR}
          section={makeSection(
            'code_changes',
            'completed',
            [],
            [makeAssistantBlock('The relevant files are not in the connected repo.')]
          )}
        />
      );

      expect(screen.getByRole('button', {name: 'Add context & retry'})).toBeDisabled();
      expect(
        screen.queryByText('Anything else you want to see on your PR?')
      ).not.toBeInTheDocument();
    });

    it('ignores a requested context prompt when reset is ineligible', () => {
      const pausedAutofixWithPR: ReturnType<typeof useExplorerAutofix> = {
        ...mockAutofixWithRunState,
        runState: {
          run_id: 123,
          billing_feature: 1,
          blocks: [],
          status: 'completed',
          updated_at: '2026-01-01T00:00:00Z',
          repo_pr_states: {'org/repo': makePR()},
          pr_iteration_paused: true,
        },
      };

      render(
        <CodeChangesCard
          groupId="1"
          autofix={pausedAutofixWithPR}
          section={makeSection(
            'code_changes',
            'completed',
            [],
            [makeAssistantBlock('The relevant files are not in the connected repo.')]
          )}
        />,
        {
          initialRouterConfig: {
            location: {pathname: '/', query: {seerDrawerAction: 'retry_code_changes'}},
          },
        }
      );

      // Reset is ineligible while iteration is paused, so neither the PR
      // iteration form nor the free-text reset prompt opens.
      expect(
        screen.queryByText('Anything else you want to see on your PR?')
      ).not.toBeInTheDocument();
      expect(
        screen.queryByText('What additional context should Seer use?')
      ).not.toBeInTheDocument();
    });

    it('falls back to the generic failure copy when there is no explanation', () => {
      render(
        <CodeChangesCard
          groupId="1"
          autofix={mockAutofix}
          section={makeSection(
            'code_changes',
            'completed',
            [],
            [makeAssistantBlock('   ')]
          )}
        />
      );

      expect(
        screen.getByText(
          'Seer failed to generate a code change. This one is on us. Try running it again.'
        )
      ).toBeInTheDocument();
      expect(
        screen.queryByText("Seer proposed a fix but couldn't apply it automatically")
      ).not.toBeInTheDocument();
    });

    it('renders feedback with an unrecognized source type as generic feedback', () => {
      const block: AutofixSection['blocks'][number] = {
        id: 'block-unknown',
        timestamp: '2026-01-01T00:00:00Z',
        message: {
          role: 'user',
          content: null,
          metadata: {
            step: 'pr_iteration',
            iteration_index: '0',
            feedback: JSON.stringify({text: 'ignored', source: {type: 'mystery'}}),
          },
        },
      };
      render(
        <CodeChangesCard
          groupId="1"
          autofix={mockAutofix}
          section={makeSection(
            'code_changes',
            'completed',
            [[makePatch('org/repo', 'src/app.py')]],
            [block]
          )}
        />
      );

      expect(screen.getByText('Feedback')).toBeInTheDocument();
      expect(screen.getByText('ignored')).toBeInTheDocument();
    });

    it('renders feedback from pr_iteration blocks', () => {
      render(
        <CodeChangesCard
          groupId="1"
          autofix={mockAutofix}
          section={makeSection(
            'code_changes',
            'completed',
            [[makePatch('org/repo', 'src/app.py')]],
            [makePrIterationBlock(1, {text: 'Add a test for this'})]
          )}
        />
      );

      expect(screen.getByText('Feedback')).toBeInTheDocument();
      expect(screen.getByText('Add a test for this')).toBeInTheDocument();
    });

    it('renders the latest feedback at the top of the list', () => {
      const autofixWithQueued: ReturnType<typeof useExplorerAutofix> = {
        ...mockAutofix,
        runState: {
          run_id: 123,
          billing_feature: 1,
          blocks: [],
          status: 'completed',
          updated_at: '2026-01-01T00:00:00Z',
          queued_feedback: [{text: 'newest queued', source: {type: 'user-ui'}}],
        },
      };

      render(
        <CodeChangesCard
          groupId="1"
          autofix={autofixWithQueued}
          section={makeSection(
            'code_changes',
            'completed',
            [[makePatch('org/repo', 'src/app.py')]],
            [
              makePrIterationBlock(0, {text: 'first pass'}),
              makePrIterationBlock(1, {text: 'second pass'}),
            ]
          )}
        />
      );

      const items = screen.getAllByText(/first pass|second pass|newest queued/);
      expect(items.map(item => item.textContent)).toEqual([
        'newest queued',
        'second pass',
        'first pass',
      ]);
    });

    it('shows the code changes, not the loader, when feedback is only queued', () => {
      const autofixWithQueued: ReturnType<typeof useExplorerAutofix> = {
        ...mockAutofix,
        runState: {
          run_id: 123,
          billing_feature: 1,
          blocks: [],
          status: 'completed',
          updated_at: '2026-01-01T00:00:00Z',
          queued_feedback: [{text: 'Make the button blue', source: {type: 'user-ui'}}],
        },
      };

      render(
        <CodeChangesCard
          groupId="1"
          autofix={autofixWithQueued}
          section={makeSection(
            'code_changes',
            'completed',
            [[makePatch('org/repo', 'src/app.py')]],
            [makePrIterationBlock(0, {text: 'first pass'})]
          )}
        />
      );

      expect(screen.getByText('1 file changed in 1 repo')).toBeInTheDocument();
      expect(screen.queryByText('Iterating on PR')).not.toBeInTheDocument();
      expect(screen.queryByText('Implementing changes')).not.toBeInTheDocument();
    });

    it('renders queued feedback as a feedback item', () => {
      const autofixWithQueued: ReturnType<typeof useExplorerAutofix> = {
        ...mockAutofix,
        runState: {
          run_id: 123,
          billing_feature: 1,
          blocks: [],
          status: 'completed',
          updated_at: '2026-01-01T00:00:00Z',
          queued_feedback: [{text: 'Make the button blue', source: {type: 'user-ui'}}],
        },
      };

      render(
        <CodeChangesCard
          groupId="1"
          autofix={autofixWithQueued}
          section={makeSection('code_changes', 'completed', [
            [makePatch('org/repo', 'src/app.py')],
          ])}
        />
      );

      expect(screen.getByText('Feedback')).toBeInTheDocument();
      expect(screen.getByText('Make the button blue')).toBeInTheDocument();
    });

    it('renders queued feedback with missing source attribution', () => {
      const autofixWithQueued: ReturnType<typeof useExplorerAutofix> = {
        ...mockAutofix,
        runState: {
          run_id: 123,
          billing_feature: 1,
          blocks: [],
          status: 'completed',
          updated_at: '2026-01-01T00:00:00Z',
          queued_feedback: [{text: 'Make the button blue'}],
        },
      };

      render(
        <CodeChangesCard
          groupId="1"
          autofix={autofixWithQueued}
          section={makeSection('code_changes', 'completed', [
            [makePatch('org/repo', 'src/app.py')],
          ])}
        />
      );

      // The source is shown in the avatar tooltip, not prefixed on the comment.
      expect(screen.getByText('Make the button blue')).toBeInTheDocument();
    });

    it('renders GitHub PR review comment feedback with attribution and a link', () => {
      const commentUrl = 'https://github.com/org/repo/pull/42#discussion_r123';
      const autofixWithQueued: ReturnType<typeof useExplorerAutofix> = {
        ...mockAutofix,
        runState: {
          run_id: 123,
          billing_feature: 1,
          blocks: [],
          status: 'completed',
          updated_at: '2026-01-01T00:00:00Z',
          queued_feedback: [
            {
              text: 'Please handle the null value.',
              source: {
                type: 'github-pr-review-comment',
                comment: {html_url: commentUrl, user: {login: 'octocat'}},
              },
            },
          ],
        },
      };

      render(
        <CodeChangesCard
          groupId="1"
          autofix={autofixWithQueued}
          section={makeSection('code_changes', 'completed', [
            [makePatch('org/repo', 'src/app.py')],
          ])}
        />
      );

      // The comment text is plain; a trailing "Open in GitHub" arrow links out.
      expect(screen.getByText('Please handle the null value.')).toBeInTheDocument();
      const feedbackLink = screen.getByRole('link', {name: 'Open in GitHub'});
      expect(feedbackLink).toHaveAttribute('href', commentUrl);
    });

    it('strips markup and markdown syntax from bot comments', () => {
      const autofixWithQueued: ReturnType<typeof useExplorerAutofix> = {
        ...mockAutofix,
        runState: {
          run_id: 123,
          billing_feature: 1,
          blocks: [],
          status: 'completed',
          updated_at: '2026-01-01T00:00:00Z',
          queued_feedback: [
            {
              // Shaped like a real Bugbot comment.
              text: '<!-- BUGBOT_REVIEW -->\n### Bugbot found <a href="https://cursor.com/open?link=eyJ2ZXJzaW9u">1 issue</a>. **Medium Severity**',
              source: {
                type: 'github-pr-comment',
                comment: {
                  html_url: 'https://github.com/org/repo/pull/42#issuecomment-1',
                  user: {login: 'cursor'},
                },
              },
            },
          ],
        },
      };

      render(
        <CodeChangesCard
          groupId="1"
          autofix={autofixWithQueued}
          section={makeSection('code_changes', 'completed', [
            [makePatch('org/repo', 'src/app.py')],
          ])}
        />
      );

      expect(
        screen.getByText('Bugbot found 1 issue. Medium Severity')
      ).toBeInTheDocument();
      expect(screen.queryByText(/BUGBOT_REVIEW/)).not.toBeInTheDocument();
      expect(screen.queryByText(/eyJ2ZXJzaW9u/)).not.toBeInTheDocument();
    });

    it('collapses a long comment into a disclosure', async () => {
      const longText = `Timeouts abort the upload batch. ${'x'.repeat(400)} End of comment.`;
      const autofixWithQueued: ReturnType<typeof useExplorerAutofix> = {
        ...mockAutofix,
        runState: {
          run_id: 123,
          billing_feature: 1,
          blocks: [],
          status: 'completed',
          updated_at: '2026-01-01T00:00:00Z',
          queued_feedback: [{text: longText, source: {type: 'user-ui'}}],
        },
      };

      render(
        <CodeChangesCard
          groupId="1"
          autofix={autofixWithQueued}
          section={makeSection('code_changes', 'completed', [
            [makePatch('org/repo', 'src/app.py')],
          ])}
        />
      );

      // Twice over: the summary's clipped preview, plus the still-mounted body.
      const collapsed = screen.getAllByText(/End of comment\./);
      expect(collapsed).toHaveLength(2);
      const preview = collapsed.find(el => el.closest('summary'))!;
      const body = collapsed.find(el => !el.closest('summary'))!;
      const details = body.closest('details');
      expect(details).not.toHaveAttribute('open');
      expect(body).not.toBeVisible();

      await userEvent.click(preview);

      expect(details).toHaveAttribute('open');
      expect(body).toBeVisible();
      expect(screen.getAllByText(/End of comment\./)).toHaveLength(1);
    });

    it('does not collapse a short comment', () => {
      const autofixWithQueued: ReturnType<typeof useExplorerAutofix> = {
        ...mockAutofix,
        runState: {
          run_id: 123,
          billing_feature: 1,
          blocks: [],
          status: 'completed',
          updated_at: '2026-01-01T00:00:00Z',
          queued_feedback: [{text: 'Make the button blue', source: {type: 'user-ui'}}],
        },
      };

      render(
        <CodeChangesCard
          groupId="1"
          autofix={autofixWithQueued}
          section={makeSection('code_changes', 'completed', [
            [makePatch('org/repo', 'src/app.py')],
          ])}
        />
      );

      const comment = screen.getByText('Make the button blue');
      expect(comment).toBeVisible();
      expect(comment.closest('details')).toBeNull();
    });

    it('groups a review body with its inline comments under a state header', () => {
      const reviewUrl = 'https://github.com/org/repo/pull/42#pullrequestreview-999';
      const autofixWithQueued: ReturnType<typeof useExplorerAutofix> = {
        ...mockAutofix,
        runState: {
          run_id: 123,
          billing_feature: 1,
          blocks: [],
          status: 'completed',
          updated_at: '2026-01-01T00:00:00Z',
          queued_feedback: [
            {
              text: 'Overall this needs work.',
              source: {
                type: 'github-pr-review-body',
                html_url: reviewUrl,
                review_id: 7,
                review_state: 'changes_requested',
                user: {login: 'octocat'},
              },
            },
            {
              text: 'Handle the null value here.',
              source: {
                type: 'github-pr-review-comment',
                review_id: 7,
                comment: {
                  html_url: 'https://github.com/org/repo/pull/42#r1',
                  user: {login: 'octocat'},
                },
              },
            },
            {
              text: 'And rename this variable.',
              source: {
                type: 'github-pr-review-comment',
                review_id: 7,
                comment: {
                  html_url: 'https://github.com/org/repo/pull/42#r2',
                  user: {login: 'octocat'},
                },
              },
            },
          ],
        },
      };

      render(
        <CodeChangesCard
          groupId="1"
          autofix={autofixWithQueued}
          section={makeSection('code_changes', 'completed', [
            [makePatch('org/repo', 'src/app.py')],
          ])}
        />
      );

      // The review state renders as a single header badge…
      expect(screen.getByText('Changes requested')).toBeInTheDocument();
      // …with the body text and both inline comments beneath it.
      expect(screen.getByText('Overall this needs work.')).toBeInTheDocument();
      expect(screen.getByText('Handle the null value here.')).toBeInTheDocument();
      expect(screen.getByText('And rename this variable.')).toBeInTheDocument();
      // The header and both comments render the reviewer's GitHub avatar (one per
      // row), so every row is attributed — no un-authored header glyph. The avatar
      // URL carries a `?s=` size suffix, so match on the login prefix.
      const octocatAvatars = screen
        .getAllByRole('img')
        .filter(img =>
          img.getAttribute('src')?.startsWith('https://github.com/octocat.png')
        );
      expect(octocatAvatars).toHaveLength(3);
    });

    it('shows a state badge for a body-only review', () => {
      const autofixWithQueued: ReturnType<typeof useExplorerAutofix> = {
        ...mockAutofix,
        runState: {
          run_id: 123,
          billing_feature: 1,
          blocks: [],
          status: 'completed',
          updated_at: '2026-01-01T00:00:00Z',
          queued_feedback: [
            {
              text: 'Looks good to me.',
              source: {
                type: 'github-pr-review-body',
                review_id: 8,
                review_state: 'approved',
                user: {login: 'octocat'},
              },
            },
          ],
        },
      };

      render(
        <CodeChangesCard
          groupId="1"
          autofix={autofixWithQueued}
          section={makeSection('code_changes', 'completed', [
            [makePatch('org/repo', 'src/app.py')],
          ])}
        />
      );

      expect(screen.getByText('Approved')).toBeInTheDocument();
      expect(screen.getByText('Looks good to me.')).toBeInTheDocument();
      // A body-only approval still shows the reviewer's avatar on the header —
      // the case a comment-borrowed login would miss.
      const octocatAvatars = screen
        .getAllByRole('img')
        .filter(img =>
          img.getAttribute('src')?.startsWith('https://github.com/octocat.png')
        );
      expect(octocatAvatars).toHaveLength(1);
    });

    it('falls back to the GitHub glyph when the review body has no author login', () => {
      // Feedback serialized before the backend emitted `author_login` has no
      // login, so the header shows the source glyph rather than an avatar image.
      const autofixWithQueued: ReturnType<typeof useExplorerAutofix> = {
        ...mockAutofix,
        runState: {
          run_id: 123,
          billing_feature: 1,
          blocks: [],
          status: 'completed',
          updated_at: '2026-01-01T00:00:00Z',
          queued_feedback: [
            {
              text: 'Looks good to me.',
              source: {
                type: 'github-pr-review-body',
                review_id: 10,
                review_state: 'approved',
              },
            },
          ],
        },
      };

      render(
        <CodeChangesCard
          groupId="1"
          autofix={autofixWithQueued}
          section={makeSection('code_changes', 'completed', [
            [makePatch('org/repo', 'src/app.py')],
          ])}
        />
      );

      expect(screen.getByText('Looks good to me.')).toBeInTheDocument();
      // No GitHub avatar image — the header renders the source glyph instead.
      const githubAvatars = screen
        .queryAllByRole('img')
        .filter(img => img.getAttribute('src')?.startsWith('https://github.com/'));
      expect(githubAvatars).toHaveLength(0);
    });

    it('leaves a comment-only review (no body) ungrouped', () => {
      // GitHub's "Add single comment" fires a review with no summary body, so no
      // header is synthesized — the inline comment renders flat, with no badge.
      const autofixWithQueued: ReturnType<typeof useExplorerAutofix> = {
        ...mockAutofix,
        runState: {
          run_id: 123,
          billing_feature: 1,
          blocks: [],
          status: 'completed',
          updated_at: '2026-01-01T00:00:00Z',
          queued_feedback: [
            {
              text: 'One quick nit.',
              source: {
                type: 'github-pr-review-comment',
                review_id: 9,
                comment: {
                  html_url: 'https://github.com/org/repo/pull/42#r3',
                  user: {login: 'octocat'},
                },
              },
            },
          ],
        },
      };

      render(
        <CodeChangesCard
          groupId="1"
          autofix={autofixWithQueued}
          section={makeSection('code_changes', 'completed', [
            [makePatch('org/repo', 'src/app.py')],
          ])}
        />
      );

      expect(screen.getByText('One quick nit.')).toBeInTheDocument();
      // No review-state badge without a body source to carry the state.
      expect(screen.queryByText('Changes requested')).not.toBeInTheDocument();
      expect(screen.queryByText('Approved')).not.toBeInTheDocument();
      expect(screen.queryByText('Reviewed')).not.toBeInTheDocument();
    });

    it('shows a formatted check-suite label instead of the raw feedback text', () => {
      const autofixWithQueued: ReturnType<typeof useExplorerAutofix> = {
        ...mockAutofix,
        runState: {
          run_id: 123,
          billing_feature: 1,
          blocks: [],
          status: 'completed',
          updated_at: '2026-01-01T00:00:00Z',
          queued_feedback: [
            {
              text: 'raw text',
              ui_text: 'check suite for app CI failed',
              source: {
                type: 'check-suite',
                app_name: 'CI',
                event: {
                  check_suite: {id: 999, head_sha: 'abc123'},
                  repository: {html_url: 'https://github.com/org/repo'},
                },
              },
            },
          ],
        },
      };

      render(
        <CodeChangesCard
          groupId="1"
          autofix={autofixWithQueued}
          section={makeSection('code_changes', 'completed', [
            [makePatch('org/repo', 'src/app.py')],
          ])}
        />
      );

      expect(screen.getByText('CI failure detected')).toBeInTheDocument();
      expect(screen.queryByText(/raw text/)).not.toBeInTheDocument();
    });

    it('links check-suite feedback to the failing check suite', () => {
      const autofixWithQueued: ReturnType<typeof useExplorerAutofix> = {
        ...mockAutofix,
        runState: {
          run_id: 123,
          billing_feature: 1,
          blocks: [],
          status: 'completed',
          updated_at: '2026-01-01T00:00:00Z',
          queued_feedback: [
            {
              text: 'raw text',
              source: {
                type: 'check-suite',
                app_name: 'CI',
                event: {
                  check_suite: {id: 999, head_sha: 'abc123'},
                  repository: {html_url: 'https://github.com/org/repo'},
                },
              },
            },
          ],
        },
      };

      render(
        <CodeChangesCard
          groupId="1"
          autofix={autofixWithQueued}
          section={makeSection('code_changes', 'completed', [
            [makePatch('org/repo', 'src/app.py')],
          ])}
        />
      );

      // The label is plain text; a trailing "Open in GitHub" arrow links to the run.
      expect(screen.getByText('CI failure detected')).toBeInTheDocument();
      const link = screen.getByRole('link', {name: 'Open in GitHub'});
      expect(link).toHaveAttribute(
        'href',
        'https://github.com/org/repo/commit/abc123/checks?check_suite_id=999'
      );
    });

    it('shows the code changes for queued feedback without the feature flag', () => {
      const autofixWithQueued: ReturnType<typeof useExplorerAutofix> = {
        ...mockAutofix,
        runState: {
          run_id: 123,
          billing_feature: 1,
          blocks: [],
          status: 'completed',
          updated_at: '2026-01-01T00:00:00Z',
          queued_feedback: [{text: 'Make the button blue', source: {type: 'user-ui'}}],
        },
      };

      render(
        <CodeChangesCard
          groupId="1"
          autofix={autofixWithQueued}
          section={makeSection('code_changes', 'completed', [
            [makePatch('org/repo', 'src/app.py')],
          ])}
        />
      );

      expect(screen.getByText('1 file changed in 1 repo')).toBeInTheDocument();
      expect(screen.queryByText('Implementing changes')).not.toBeInTheDocument();
      expect(screen.queryByText('Iterating on PR')).not.toBeInTheDocument();
    });

    it('renders a one-based version tag for the latest iteration', () => {
      render(
        <CodeChangesCard
          groupId="1"
          autofix={mockAutofix}
          section={makeSection(
            'code_changes',
            'completed',
            [[makePatch('org/repo', 'src/app.py')]],
            [
              makePrIterationBlock(0, {text: 'first pass'}),
              makePrIterationBlock(1, {text: 'second pass'}),
            ]
          )}
        />
      );

      // iteration_index is zero-based; the latest (1) renders as v2.
      expect(screen.getByText('v2 - Latest')).toBeInTheDocument();
    });

    it('does not render a version tag without iterations', () => {
      render(
        <CodeChangesCard
          groupId="1"
          autofix={mockAutofix}
          section={makeSection('code_changes', 'completed', [
            [makePatch('org/repo', 'src/app.py')],
          ])}
        />
      );

      expect(screen.queryByText(/- Latest/)).not.toBeInTheDocument();
    });

    it('shows the iterating loading message when processing a pr_iteration', () => {
      render(
        <CodeChangesCard
          groupId="1"
          autofix={mockAutofix}
          section={makeSection(
            'code_changes',
            'processing',
            [],
            [makePrIterationBlock(0, {text: 'fix the CI failure'})]
          )}
        />
      );

      expect(screen.getByText('Iterating on PR')).toBeInTheDocument();
      expect(screen.queryByText('Implementing changes')).not.toBeInTheDocument();
    });

    it('marks block feedback as processed when the section is not processing', () => {
      render(
        <CodeChangesCard
          groupId="1"
          autofix={mockAutofix}
          section={makeSection(
            'code_changes',
            'completed',
            [[makePatch('org/repo', 'src/app.py')]],
            [makePrIterationBlock(0, {text: 'first pass'})]
          )}
        />
      );

      expect(screen.getByText('first pass')).toBeInTheDocument();
      expect(screen.getByTestId('feedback-processed')).toBeInTheDocument();
    });

    it('marks the current iteration feedback as in progress while processing', () => {
      render(
        <CodeChangesCard
          groupId="1"
          autofix={mockAutofix}
          section={makeSection(
            'code_changes',
            'processing',
            [],
            [makePrIterationBlock(0, {text: 'fix the CI failure'})]
          )}
        />
      );

      expect(screen.getByText('fix the CI failure')).toBeInTheDocument();
      expect(screen.getAllByTestId('loading-indicator').length).toBeGreaterThan(0);
      expect(screen.queryByTestId('feedback-processed')).not.toBeInTheDocument();
    });

    it('keeps the latest iteration feedback in progress while its changes are pushed', () => {
      const autofix: ReturnType<typeof useExplorerAutofix> = {
        ...mockAutofix,
        runState: {
          run_id: 123,
          billing_feature: 1,
          blocks: [],
          status: 'completed',
          updated_at: '2026-01-01T00:00:00Z',
          repo_pr_states: {'org/repo': makePR({pr_creation_status: 'creating'})},
        },
      };

      render(
        <CodeChangesCard
          groupId="1"
          autofix={autofix}
          section={makeSection(
            'code_changes',
            'completed',
            [[makePatch('org/repo', 'src/app.py')]],
            [makePrIterationBlock(0, {text: 'first pass'})]
          )}
        />
      );

      expect(screen.getByText('first pass')).toBeInTheDocument();
      expect(screen.queryByTestId('feedback-processed')).not.toBeInTheDocument();
    });

    it('shows a retried iteration feedback once, in progress during the retry', () => {
      render(
        <CodeChangesCard
          groupId="1"
          autofix={mockAutofix}
          section={makeSection(
            'code_changes',
            'processing',
            [],
            [
              makePrIterationBlock(0, {text: 'fix the CI failure'}),
              makeAssistantBlock('Edited the handler.'),
              {
                ...makePrIterationBlock(0, {text: 'fix the CI failure'}),
                id: 'block-pr-0-retry',
              },
            ]
          )}
        />
      );

      expect(screen.getAllByText('fix the CI failure')).toHaveLength(1);
      expect(screen.queryByTestId('feedback-processed')).not.toBeInTheDocument();
    });

    it('marks queued feedback with a queued label and no timestamp', () => {
      const autofixWithQueued: ReturnType<typeof useExplorerAutofix> = {
        ...mockAutofix,
        runState: {
          run_id: 123,
          billing_feature: 1,
          blocks: [],
          status: 'completed',
          updated_at: '2026-01-01T00:00:00Z',
          queued_feedback: [{text: 'Make the button blue', source: {type: 'user-ui'}}],
        },
      };

      render(
        <CodeChangesCard
          groupId="1"
          autofix={autofixWithQueued}
          section={makeSection('code_changes', 'completed', [
            [makePatch('org/repo', 'src/app.py')],
          ])}
        />
      );

      expect(screen.getByText('Make the button blue')).toBeInTheDocument();
      expect(screen.getByText('Queued')).toBeInTheDocument();
      expect(screen.queryByTestId('feedback-processed')).not.toBeInTheDocument();
    });

    it('disables reset when PR iteration is paused', async () => {
      const autofix: ReturnType<typeof useExplorerAutofix> = {
        ...mockAutofix,
        runState: {
          run_id: 123,
          billing_feature: 1,
          blocks: [],
          status: 'completed',
          updated_at: '2026-01-01T00:00:00Z',
          repo_pr_states: {'org/repo': makePR()},
          pr_iteration_paused: true,
        },
      };

      render(
        <CodeChangesCard
          groupId="1"
          autofix={autofix}
          section={makeSection('code_changes', 'completed', [
            [makePatch('org/repo', 'src/app.py')],
          ])}
        />
      );

      const resetButton = screen.getByRole('button', {name: 'Re-run step'});
      expect(resetButton).toBeDisabled();

      await userEvent.hover(resetButton);
      expect(
        await screen.findByText('PR iteration has been stopped for this Autofix run')
      ).toBeInTheDocument();
    });

    it('keeps reset enabled when PRs exist', () => {
      const autofix: ReturnType<typeof useExplorerAutofix> = {
        ...mockAutofix,
        runState: {
          run_id: 123,
          billing_feature: 1,
          blocks: [],
          status: 'completed',
          updated_at: '2026-01-01T00:00:00Z',
          repo_pr_states: {'org/repo': makePR()},
        },
      };

      render(
        <CodeChangesCard
          groupId="1"
          autofix={autofix}
          section={makeSection('code_changes', 'completed', [
            [makePatch('org/repo', 'src/app.py')],
          ])}
        />
      );

      expect(screen.getByRole('button', {name: 'Re-run step'})).toBeEnabled();
    });

    it('disables reset while processing before any PR exists', () => {
      const autofix: ReturnType<typeof useExplorerAutofix> = {
        ...mockAutofix,
        runState: {
          run_id: 123,
          billing_feature: 1,
          blocks: [],
          status: 'processing',
          updated_at: '2026-01-01T00:00:00Z',
          repo_pr_states: {},
        },
      };

      render(
        <CodeChangesCard
          groupId="1"
          autofix={autofix}
          section={makeSection('code_changes', 'completed', [
            [makePatch('org/repo', 'src/app.py')],
          ])}
        />
      );

      expect(screen.getByRole('button', {name: 'Re-run step'})).toBeDisabled();
    });

    it('keeps reset enabled while processing once a PR exists', () => {
      const autofix: ReturnType<typeof useExplorerAutofix> = {
        ...mockAutofix,
        runState: {
          run_id: 123,
          billing_feature: 1,
          blocks: [],
          status: 'processing',
          updated_at: '2026-01-01T00:00:00Z',
          repo_pr_states: {'org/repo': makePR()},
        },
      };

      render(
        <CodeChangesCard
          groupId="1"
          autofix={autofix}
          section={makeSection('code_changes', 'completed', [
            [makePatch('org/repo', 'src/app.py')],
          ])}
        />
      );

      expect(screen.getByRole('button', {name: 'Re-run step'})).toBeEnabled();
    });

    it('disables reset while a coding agent is active', () => {
      const autofix: ReturnType<typeof useExplorerAutofix> = {
        ...mockAutofix,
        runState: {
          run_id: 123,
          billing_feature: 1,
          blocks: [],
          status: 'completed',
          updated_at: '2026-01-01T00:00:00Z',
          coding_agents: {a: {} as any},
        },
      };

      render(
        <CodeChangesCard
          groupId="1"
          autofix={autofix}
          section={makeSection('code_changes', 'completed', [
            [makePatch('org/repo', 'src/app.py')],
          ])}
        />
      );

      expect(screen.getByRole('button', {name: 'Re-run step'})).toBeDisabled();
    });

    it('shows the PR iteration form mid-run when reset is requested', async () => {
      const autofix: ReturnType<typeof useExplorerAutofix> = {
        ...mockAutofix,
        runState: {
          run_id: 123,
          billing_feature: 1,
          blocks: [],
          status: 'processing',
          updated_at: '2026-01-01T00:00:00Z',
          repo_pr_states: {'org/repo': makePR()},
        },
      };

      render(
        <CodeChangesCard
          groupId="1"
          autofix={autofix}
          section={makeSection(
            'code_changes',
            'processing',
            [],
            [makePrIterationBlock(0, {text: 'fix the CI failure'})]
          )}
        />
      );

      await userEvent.click(screen.getByRole('button', {name: 'Re-run step'}));
      expect(
        screen.getByText('Anything else you want to see on your PR?')
      ).toBeInTheDocument();
    });
  });

  describe('PullRequestsCard', () => {
    it('renders each PR as a link with its title, repo#number and branch', () => {
      render(
        <PullRequestsCard
          autofix={mockAutofixWithRunState}
          section={makeSection('pull_request', 'completed', [[makePR()]])}
        />
      );

      expect(screen.getByText('Pull Requests')).toBeInTheDocument();
      const link = screen.getByRole('link', {name: /Fix issue/});
      expect(link).toHaveAttribute('href', 'https://github.com/org/repo/pull/42');
      expect(within(link).getByText('org/repo#42 · fix/issue')).toBeInTheDocument();
    });

    it('falls back to repo#number when the PR has no title', () => {
      render(
        <PullRequestsCard
          autofix={mockAutofixWithRunState}
          section={makeSection('pull_request', 'completed', [
            [makePR({title: null, branch_name: null})],
          ])}
        />
      );

      expect(screen.getByRole('link', {name: 'org/repo#42'})).toHaveAttribute(
        'href',
        'https://github.com/org/repo/pull/42'
      );
      expect(screen.getAllByText('org/repo#42')).toHaveLength(1);
    });

    it('renders one row per PR', () => {
      render(
        <PullRequestsCard
          autofix={mockAutofixWithRunState}
          section={makeSection('pull_request', 'completed', [
            [
              makePR({repo_name: 'org/repo-a', pr_number: 10, pr_url: 'https://pr/10'}),
              makePR({repo_name: 'org/repo-b', pr_number: 20, pr_url: 'https://pr/20'}),
            ],
          ])}
        />
      );

      expect(screen.getByRole('link', {name: /org\/repo-a#10/})).toHaveAttribute(
        'href',
        'https://pr/10'
      );
      expect(screen.getByRole('link', {name: /org\/repo-b#20/})).toHaveAttribute(
        'href',
        'https://pr/20'
      );
    });

    it('skips PRs with missing pr_url or pr_number', () => {
      render(
        <PullRequestsCard
          autofix={mockAutofixWithRunState}
          section={makeSection('pull_request', 'completed', [
            [
              makePR({repo_name: 'org/repo-a', pr_url: null}),
              makePR({repo_name: 'org/repo-b', pr_number: null}),
              makePR({repo_name: 'org/valid', pr_number: 55, pr_url: 'https://pr/55'}),
            ],
          ])}
        />
      );

      const links = screen.getAllByRole('link');
      expect(links).toHaveLength(1);
      expect(links[0]).toHaveAttribute('href', 'https://pr/55');
    });

    it('copies the PR URL from a button outside the link', async () => {
      render(
        <PullRequestsCard
          autofix={mockAutofixWithRunState}
          section={makeSection('pull_request', 'completed', [[makePR()]])}
        />
      );

      const link = screen.getByRole('link', {name: /Fix issue/});
      expect(within(link).queryByRole('button')).not.toBeInTheDocument();

      await userEvent.click(screen.getByRole('button', {name: 'Copy PR URL'}));

      expect(navigator.clipboard.writeText).toHaveBeenCalledWith(
        'https://github.com/org/repo/pull/42'
      );
    });

    it('shows a creating row and an updating row with its copy button', () => {
      render(
        <PullRequestsCard
          autofix={mockAutofixWithRunState}
          section={makeSection('pull_request', 'processing', [
            [
              makePR({
                repo_name: 'org/api',
                pr_creation_status: 'creating',
                pr_number: null,
                pr_url: null,
                title: null,
              }),
              makePR({repo_name: 'org/web', pr_creation_status: 'creating'}),
            ],
          ])}
        />
      );

      expect(screen.getByText('Creating PR in org/api')).toBeInTheDocument();
      expect(screen.getByText('Updating PR in org/web')).toBeInTheDocument();
      expect(screen.getAllByRole('button', {name: 'Copy PR URL'})).toHaveLength(1);
      expect(screen.queryByRole('link')).not.toBeInTheDocument();
    });

    it('shows the error and a retry button for a failed PR', async () => {
      const createPR = jest.fn();
      render(
        <PullRequestsCard
          autofix={{...mockAutofixWithRunState, createPR}}
          section={makeSection('pull_request', 'completed', [
            [
              makePR({
                repo_name: 'org/web',
                pr_creation_status: 'error',
                pr_creation_error: 'Push rejected',
                pr_number: null,
                pr_url: null,
              }),
            ],
          ])}
        />
      );

      expect(screen.getByText('Push rejected')).toBeInTheDocument();
      await userEvent.click(screen.getByRole('button', {name: 'Retry PR in org/web'}));
      expect(createPR).toHaveBeenCalledWith(123, 'org/web');
    });

    it('keeps the link to an existing PR when a push to it fails', () => {
      render(
        <PullRequestsCard
          autofix={mockAutofixWithRunState}
          section={makeSection('pull_request', 'completed', [
            [makePR({pr_creation_status: 'error', pr_creation_error: 'Push rejected'})],
          ])}
        />
      );

      expect(screen.getByRole('link', {name: /Fix issue/})).toHaveAttribute(
        'href',
        'https://github.com/org/repo/pull/42'
      );
      expect(screen.getByText('Push rejected')).toBeInTheDocument();
      expect(screen.getByRole('button', {name: 'Copy PR URL'})).toBeInTheDocument();
      expect(
        screen.getByRole('button', {name: 'Retry PR in org/repo'})
      ).toBeInTheDocument();
    });

    it('copies markdown when copy button is clicked', async () => {
      render(
        <PullRequestsCard
          autofix={mockAutofixWithRunState}
          section={makeSection('pull_request', 'completed', [[makePR()]])}
        />
      );

      await userEvent.click(screen.getByRole('button', {name: 'Copy as Markdown'}));

      expect(navigator.clipboard.writeText).toHaveBeenCalledWith(
        expect.stringContaining('Pull Requests')
      );
    });
  });

  describe('ArtifactCard expand/collapse', () => {
    it('children are visible by default', () => {
      const artifact = makeRootCauseArtifact({
        one_line_description: 'Bug',
        five_whys: ['Visible why'],
      });

      render(
        <RootCauseCard
          autofix={mockAutofix}
          groupId="1"
          section={makeSection('root_cause', 'completed', [artifact])}
        />
      );

      expect(screen.getByText('Visible why')).toBeInTheDocument();
    });

    it('clicking collapse button hides children', async () => {
      const artifact = makeRootCauseArtifact({
        one_line_description: 'Bug',
        five_whys: ['Hidden why'],
      });

      render(
        <RootCauseCard
          autofix={mockAutofix}
          groupId="1"
          section={makeSection('root_cause', 'completed', [artifact])}
        />
      );

      await userEvent.click(screen.getByRole('button', {name: 'Root Cause'}));

      expect(screen.queryByText('Bug')).not.toBeVisible();
      expect(screen.queryByText('Hidden why')).not.toBeVisible();
    });

    it('clicking again re-shows children', async () => {
      const artifact = makeRootCauseArtifact({
        one_line_description: 'Bug',
        five_whys: ['Toggle why'],
      });

      render(
        <RootCauseCard
          autofix={mockAutofix}
          groupId="1"
          section={makeSection('root_cause', 'completed', [artifact])}
        />
      );

      expect(screen.getByText('Bug')).toBeVisible();
      expect(screen.getByText('Toggle why')).toBeVisible();

      await userEvent.click(screen.getByRole('button', {name: 'Root Cause'}));
      expect(screen.queryByText('Bug')).not.toBeVisible();
      expect(screen.queryByText('Toggle why')).not.toBeVisible();

      await userEvent.click(screen.getByRole('button', {name: 'Root Cause'}));
      expect(screen.getByText('Bug')).toBeVisible();
      expect(screen.getByText('Toggle why')).toBeVisible();
    });
  });

  function makeCodingAgent(
    overrides: Partial<ExplorerCodingAgentState> = {}
  ): ExplorerCodingAgentState {
    return {
      id: 'agent-1',
      name: 'My Agent Task',
      provider: CodingAgentProvider.CURSOR_BACKGROUND_AGENT,
      started_at: '2026-01-01T00:00:00Z',
      status: 'running',
      ...overrides,
    };
  }

  describe('CodingAgentsCard', () => {
    it('renders agent name based on Cursor provider', () => {
      render(
        <CodingAgentsCard
          autofix={mockAutofix}
          section={makeSection('coding_agents', 'completed', [
            [makeCodingAgent({provider: CodingAgentProvider.CURSOR_BACKGROUND_AGENT})],
          ])}
        />
      );

      expect(screen.getByText('Cursor Cloud Agent')).toBeInTheDocument();
    });

    it('renders agent name based on Claude provider', () => {
      render(
        <CodingAgentsCard
          autofix={mockAutofix}
          section={makeSection('coding_agents', 'completed', [
            [makeCodingAgent({provider: CodingAgentProvider.CLAUDE_CODE_AGENT})],
          ])}
        />
      );

      expect(screen.getByText('Claude Agent')).toBeInTheDocument();
    });

    it('renders agent name based on GitHub Copilot provider', () => {
      render(
        <CodingAgentsCard
          autofix={mockAutofix}
          section={makeSection('coding_agents', 'completed', [
            [makeCodingAgent({provider: CodingAgentProvider.GITHUB_COPILOT_AGENT})],
          ])}
        />
      );

      expect(screen.getByText('GitHub Copilot')).toBeInTheDocument();
    });

    it('renders default agent name for unknown provider', () => {
      render(
        <CodingAgentsCard
          autofix={mockAutofix}
          section={makeSection('coding_agents', 'completed', [
            [makeCodingAgent({provider: 'unknown_provider'})],
          ])}
        />
      );

      expect(screen.getByText('Coding Agent')).toBeInTheDocument();
    });

    it('renders agent status tags', () => {
      render(
        <CodingAgentsCard
          autofix={mockAutofix}
          section={makeSection('coding_agents', 'completed', [
            [makeCodingAgent({status: 'running'})],
          ])}
        />
      );

      expect(screen.getByText('running')).toBeInTheDocument();
    });

    it('renders "Open in" link when agent_url is present', () => {
      render(
        <CodingAgentsCard
          autofix={mockAutofix}
          section={makeSection('coding_agents', 'completed', [
            [makeCodingAgent({agent_url: 'https://cursor.com/agent/1'})],
          ])}
        />
      );

      const link = screen.getByRole('button', {name: /Open in/});
      expect(link).toHaveAttribute('href', 'https://cursor.com/agent/1');
    });

    it('renders result PR links when results have pr_url', () => {
      render(
        <CodingAgentsCard
          autofix={mockAutofix}
          section={makeSection('coding_agents', 'completed', [
            [
              makeCodingAgent({
                results: [
                  {
                    description: 'Fixed',
                    repo_full_name: 'org/repo',
                    repo_provider: 'github',
                    pr_number: 99,
                    pr_url: 'https://github.com/org/repo/pull/99',
                  },
                ],
              }),
            ],
          ])}
        />
      );

      const link = screen.getByRole('button', {name: 'View org/repo#99'});
      expect(link).toHaveAttribute('href', 'https://github.com/org/repo/pull/99');
    });

    it('handles multiple coding agents', () => {
      render(
        <CodingAgentsCard
          autofix={mockAutofix}
          section={makeSection('coding_agents', 'completed', [
            [
              makeCodingAgent({id: 'agent-1', name: 'Agent One', status: 'completed'}),
              makeCodingAgent({id: 'agent-2', name: 'Agent Two', status: 'running'}),
            ],
          ])}
        />
      );

      expect(screen.getByText('Agent One')).toBeInTheDocument();
      expect(screen.getByText('Agent Two')).toBeInTheDocument();
      expect(screen.getByText('completed')).toBeInTheDocument();
      expect(screen.getByText('running')).toBeInTheDocument();
    });

    it('copies markdown when copy button is clicked', async () => {
      render(
        <CodingAgentsCard
          autofix={mockAutofix}
          section={makeSection('coding_agents', 'completed', [
            [makeCodingAgent({agent_url: 'https://cursor.com/agent/1'})],
          ])}
        />
      );

      await userEvent.click(screen.getByRole('button', {name: 'Copy as Markdown'}));

      expect(navigator.clipboard.writeText).toHaveBeenCalledWith(
        expect.stringContaining('Coding Agents')
      );
    });

    it('does not show copy button when no artifacts', () => {
      render(
        <CodingAgentsCard
          autofix={mockAutofix}
          section={makeSection('coding_agents', 'completed', [])}
        />
      );

      expect(screen.queryByRole('button', {name: 'Copy as Markdown'})).toHaveAttribute(
        'aria-disabled',
        'true'
      );
    });
  });
});

describe('out of credits', () => {
  const organization = OrganizationFixture({features: ['token-billed-seer-enabled']});
  const retryTooltip = 'Your organization does not have enough Seer credit for this.';

  function mockCreditCheck(operation: string, hasEnoughCredits: boolean) {
    return MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/seer/credit-check/`,
      match: [MockApiClient.matchQuery({operation})],
      body: {hasEnoughCredits},
    });
  }

  afterEach(() => {
    MockApiClient.clearMockResponses();
  });

  // While the check is in flight the button is natively disabled. Once it
  // settles it is only aria-disabled, so it stays focusable and its tooltip can
  // say why.
  async function expectDisabledForCredits(button: HTMLElement) {
    await waitFor(() => expect(button).toBeEnabled());
    expect(button).toHaveAttribute('aria-disabled', 'true');
    await userEvent.hover(button);
    expect(await screen.findByText(retryTooltip)).toBeInTheDocument();
  }

  function makeOutOfCreditsSection(
    step: string,
    blocks: AutofixSection['blocks'],
    artifacts: AutofixArtifact[] = []
  ): AutofixSection {
    return {
      ...makeSection(step, 'error', artifacts, blocks),
      failureReason: 'out_of_credits',
    };
  }

  function makeBlock(
    id: string,
    content: string,
    metadata?: Record<string, string>
  ): AutofixSection['blocks'][number] {
    return {
      id,
      timestamp: '2026-01-01T00:00:00Z',
      message: {role: 'assistant', content, metadata},
    };
  }

  // Seer appends this when it stops a run for credits.
  const seerErrorBlock = makeBlock(
    'error-1',
    "Your organization doesn't have enough Seer credits for this, so I stopped here."
  );

  const stoppedRunState = {
    run_id: 123,
    billing_feature: 1,
    blocks: [],
    status: 'error' as const,
    failure_reason: 'out_of_credits' as const,
    updated_at: '2026-01-01T00:00:00Z',
  };

  // Only single runs take replies inside a step.
  const singleRunStoppedState = {...stoppedRunState, feature_id: 'autofix_single_run'};

  const rootCauseSection = makeOutOfCreditsSection('root_cause', [
    makeBlock('block-1', 'The cache key omits the org slug.', {step: 'root_cause'}),
    seerErrorBlock,
  ]);

  const codeChangesSection = makeOutOfCreditsSection(
    'code_changes',
    [
      makeBlock('block-1', 'Editing the cart service.', {step: 'code_changes'}),
      seerErrorBlock,
    ],
    [[makePatch('org/repo', 'src/cart.py')]]
  );

  it('keeps what the root cause step wrote and disables Re-run while out of credits', async () => {
    mockCreditCheck('autofix_root_cause', false);
    render(
      <RootCauseCard
        autofix={{...mockAutofix, runState: stoppedRunState}}
        groupId="1"
        section={rootCauseSection}
      />,
      {organization}
    );

    expect(screen.getByText('The cache key omits the org slug.')).toBeInTheDocument();
    expect(
      screen.getByText(
        'Seer stopped before finishing the root cause because your organization does not have enough credit.'
      )
    ).toBeInTheDocument();
    expect(screen.queryByText(/This one is on us/)).not.toBeInTheDocument();
    expect(screen.queryByText(/so I stopped here/)).not.toBeInTheDocument();

    await expectDisabledForCredits(screen.getByRole('button', {name: 'Re-run'}));
    expect(screen.getByRole('button', {name: 'Re-run step'})).toBeDisabled();
  });

  it('re-runs a root cause that stopped for credits once the organization can afford it', async () => {
    mockCreditCheck('autofix_root_cause', true);
    const startStep = jest.fn();
    render(
      <RootCauseCard
        autofix={{...mockAutofix, startStep, runState: stoppedRunState}}
        groupId="1"
        section={rootCauseSection}
      />,
      {organization}
    );

    await waitFor(() =>
      expect(screen.getByRole('button', {name: 'Re-run'})).toHaveAttribute(
        'aria-disabled',
        'false'
      )
    );
    expect(screen.getByRole('button', {name: 'Re-run step'})).toBeEnabled();

    await userEvent.click(screen.getByRole('button', {name: 'Re-run'}));
    expect(startStep).toHaveBeenCalledWith('root_cause', {
      runId: 123,
      userContext: undefined,
      insertIndex: undefined,
    });
  });

  it('does not open the rethink prompt when a re-run is rejected for credits', async () => {
    mockCreditCheck('autofix_root_cause', true);
    const startStep = jest.fn().mockRejectedValue(new Error('402'));
    render(
      <RootCauseCard
        autofix={{...mockAutofix, startStep, runState: stoppedRunState}}
        groupId="1"
        section={rootCauseSection}
      />,
      {organization}
    );

    await waitFor(() =>
      expect(screen.getByRole('button', {name: 'Re-run'})).toHaveAttribute(
        'aria-disabled',
        'false'
      )
    );
    await userEvent.click(screen.getByRole('button', {name: 'Re-run'}));

    expect(startStep).toHaveBeenCalled();
    expect(await screen.findByRole('button', {name: 'Re-run'})).toBeInTheDocument();
    expect(
      screen.queryByText('How can this root cause be improved?')
    ).not.toBeInTheDocument();
  });

  describe("a stopped step's transcript", () => {
    it("ends the timer at Seer's error block when a PR iteration stopped", () => {
      mockCreditCheck('autofix_pr_iteration', false);
      render(
        <CodeChangesCard
          autofix={{
            ...mockAutofix,
            runState: {...stoppedRunState, repo_pr_states: {'org/repo': makePR()}},
          }}
          groupId="1"
          section={makeOutOfCreditsSection(
            'code_changes',
            [
              makeBlock('block-1', 'Applied the fix.', {step: 'code_changes'}),
              {
                ...makePrIterationBlock(0, {text: 'Please add a test'}),
                timestamp: '2026-01-01T00:00:05Z',
              },
              makeToolUseBlock('block-2', 'Adding the test.', '2026-01-01T00:00:10Z'),
              {...seerErrorBlock, timestamp: '2026-01-01T00:00:15Z'},
            ],
            [[makePatch('org/repo', 'src/cart.py')]]
          )}
        />,
        {organization}
      );

      expect(screen.getByText('5.0s')).toBeInTheDocument();
      expect(
        screen.getByRole('button', {name: /See thinking and tool calls/})
      ).toHaveAttribute('aria-expanded', 'false');
    });

    it("ends the timer at Seer's error block when the plan stopped", () => {
      mockCreditCheck('autofix_solution', false);
      render(
        <SolutionCard
          autofix={{...mockAutofix, runState: stoppedRunState}}
          section={makeOutOfCreditsSection('solution', [
            makeToolUseBlock(
              'block-1',
              'Reading the cache module.',
              '2026-01-01T00:00:00Z',
              {step: 'solution'}
            ),
            {...seerErrorBlock, timestamp: '2026-01-01T00:00:05Z'},
          ])}
        />,
        {organization}
      );

      expect(screen.getByText('5.0s')).toBeInTheDocument();
    });

    it("ends the timer at the user's message when a single run's root cause stopped right after it", () => {
      mockCreditCheck('autofix_root_cause', false);
      render(
        <RootCauseCard
          autofix={{...mockAutofix, runState: singleRunStoppedState}}
          groupId="1"
          section={makeOutOfCreditsSection('root_cause', [
            makeToolUseBlock(
              'block-1',
              'Reading the cache module.',
              '2026-01-01T00:00:00Z',
              {step: 'single_run'}
            ),
            makeUserBlock(
              'user-1',
              'Also check the retry path.',
              '2026-01-01T00:00:05Z',
              {step: 'single_run'}
            ),
            {...seerErrorBlock, timestamp: '2026-01-01T00:00:10Z'},
          ])}
        />,
        {organization}
      );

      expect(screen.getByText('5.0s')).toBeInTheDocument();
    });

    it("ends each response at the block after it when a single run's root cause stopped", () => {
      mockCreditCheck('autofix_root_cause', false);
      render(
        <RootCauseCard
          autofix={{...mockAutofix, runState: singleRunStoppedState}}
          groupId="1"
          section={makeOutOfCreditsSection('root_cause', [
            makeToolUseBlock(
              'block-1',
              'Reading the cache module.',
              '2026-01-01T00:00:00Z',
              {step: 'single_run'}
            ),
            makeUserBlock(
              'user-1',
              'Also check the retry path.',
              '2026-01-01T00:00:05Z',
              {step: 'single_run'}
            ),
            makeToolUseBlock(
              'block-2',
              'Searching for the cache key.',
              '2026-01-01T00:00:10Z'
            ),
            makeToolUseBlock(
              'block-3',
              'Reading the retry module.',
              '2026-01-01T00:00:15Z'
            ),
            {...seerErrorBlock, timestamp: '2026-01-01T00:00:20Z'},
          ])}
        />,
        {organization}
      );

      // The earlier response ends at the user's message, the last one at Seer's error block.
      expect(screen.getByText('5.0s')).toBeInTheDocument();
      expect(screen.getByText('10.0s')).toBeInTheDocument();
      for (const button of screen.getAllByRole('button', {
        name: /See thinking and tool calls/,
      })) {
        expect(button).toHaveAttribute('aria-expanded', 'false');
      }
    });

    it("ends a response at a hidden earlier error block when a single run's root cause stopped", () => {
      mockCreditCheck('autofix_root_cause', false);
      render(
        <RootCauseCard
          autofix={{...mockAutofix, runState: singleRunStoppedState}}
          groupId="1"
          section={makeOutOfCreditsSection('root_cause', [
            makeToolUseBlock(
              'block-1',
              'Reading the cache module.',
              '2026-01-01T00:00:00Z',
              {step: 'single_run'}
            ),
            {
              ...makeBlock('error-0', 'Sorry, I encountered an unexpected error.'),
              timestamp: '2026-01-01T00:00:05Z',
            },
            makeUserBlock('user-1', 'Try again.', '2026-01-01T00:00:10Z', {
              step: 'single_run',
            }),
            makeToolUseBlock(
              'block-2',
              'Searching for the cache key.',
              '2026-01-01T00:00:15Z'
            ),
            makeToolUseBlock(
              'block-3',
              'Reading the retry module.',
              '2026-01-01T00:00:20Z'
            ),
            {...seerErrorBlock, timestamp: '2026-01-01T00:00:25Z'},
          ])}
        />,
        {organization}
      );

      expect(
        screen.queryByText('Sorry, I encountered an unexpected error.')
      ).not.toBeInTheDocument();
      // The earlier response ends at its error, not at the user's message after it.
      expect(screen.getByText('5.0s')).toBeInTheDocument();
    });
  });

  it('keeps what the plan step wrote and disables Re-run while out of credits', async () => {
    mockCreditCheck('autofix_solution', false);
    render(
      <SolutionCard
        autofix={{...mockAutofix, runState: stoppedRunState}}
        section={makeOutOfCreditsSection('solution', [
          makeBlock('block-1', 'Seed the reduction with zero.', {step: 'solution'}),
          seerErrorBlock,
        ])}
      />,
      {organization}
    );

    expect(screen.getByText('Seed the reduction with zero.')).toBeInTheDocument();
    expect(
      screen.getByText(
        'Seer stopped before finishing the plan because your organization does not have enough credit.'
      )
    ).toBeInTheDocument();

    await expectDisabledForCredits(screen.getByRole('button', {name: 'Re-run'}));
  });

  it('keeps the partial diff of code changes that stopped for credits and disables Re-run', async () => {
    mockCreditCheck('autofix_code_changes', false);
    render(
      <CodeChangesCard
        autofix={{...mockAutofix, runState: stoppedRunState}}
        groupId="1"
        section={codeChangesSection}
      />,
      {organization}
    );

    expect(screen.getByText('Editing the cart service.')).toBeInTheDocument();
    expect(screen.getByTestId('file-diff-viewer')).toBeInTheDocument();
    expect(
      screen.getByText(
        'Seer stopped before finishing the code changes because your organization does not have enough credit.'
      )
    ).toBeInTheDocument();
    expect(
      screen.queryByText("Seer proposed a fix but couldn't apply it automatically")
    ).not.toBeInTheDocument();
    // Partial changes are not the finished artifact.
    expect(screen.getByRole('button', {name: 'Copy as Markdown'})).toHaveAttribute(
      'aria-disabled',
      'true'
    );

    await expectDisabledForCredits(screen.getByRole('button', {name: 'Re-run'}));
    expect(screen.getByRole('button', {name: 'Re-run step'})).toBeDisabled();
  });

  it('re-runs code changes that stopped for credits once the organization can afford it', async () => {
    mockCreditCheck('autofix_code_changes', true);
    const startStep = jest.fn();
    render(
      <CodeChangesCard
        autofix={{...mockAutofix, startStep, runState: stoppedRunState}}
        groupId="1"
        section={codeChangesSection}
      />,
      {organization}
    );

    await waitFor(() =>
      expect(screen.getByRole('button', {name: 'Re-run'})).toHaveAttribute(
        'aria-disabled',
        'false'
      )
    );

    await userEvent.click(screen.getByRole('button', {name: 'Re-run'}));
    expect(startStep).toHaveBeenCalledWith('code_changes', {
      runId: 123,
      userContext: undefined,
      insertIndex: undefined,
    });
  });

  // Seer adds a user block for every message it takes, starting with the
  // request that began the run.
  const singleRunRequest = makeUserBlock('request', 'Fix issue', '2026-01-01T00:00:00Z', {
    step: 'single_run',
  });

  it.each([
    ['RootCauseCard', RootCauseCard, rootCauseSection],
    ['CodeChangesCard', CodeChangesCard, codeChangesSection],
  ])(
    '%s starts a new single run once the organization can afford it',
    async (_name, Card, section) => {
      mockCreditCheck('autofix_root_cause', true);
      const startStep = jest.fn().mockResolvedValue({runId: 124, isSingleRun: true});
      render(
        <Card
          autofix={{
            ...mockAutofix,
            startStep,
            runState: {
              ...stoppedRunState,
              feature_id: 'autofix_single_run',
              blocks: [singleRunRequest],
            },
          }}
          groupId="1"
          section={section}
        />,
        {organization}
      );

      await waitFor(() =>
        expect(screen.getByRole('button', {name: 'Re-run'})).toHaveAttribute(
          'aria-disabled',
          'false'
        )
      );
      await userEvent.click(screen.getByRole('button', {name: 'Re-run'}));
      expect(startStep).toHaveBeenCalledWith('root_cause', {userContext: undefined});
    }
  );

  describe('a single run whose reply stopped', () => {
    // The reply is the run's second user block.
    const blocks = [
      singleRunRequest,
      makeBlock('block-1', 'Guarded the handler.', {step: 'single_run'}),
      makeUserBlock('reply', 'Also cover an empty cart', '2026-01-01T00:00:00Z', {
        step: 'single_run',
      }),
      seerErrorBlock,
    ];

    it.each([
      [
        'RootCauseCard',
        RootCauseCard,
        makeOutOfCreditsSection('root_cause', blocks),
        'Seer stopped before finishing the root cause because your organization does not have enough credit.',
      ],
      [
        'CodeChangesCard',
        CodeChangesCard,
        makeOutOfCreditsSection('code_changes', blocks, [
          [makePatch('org/repo', 'src/cart.py')],
        ]),
        'Seer stopped before finishing the code changes because your organization does not have enough credit.',
      ],
    ])(
      '%s offers no Re-run, since the chat resends the reply',
      (_name, Card, section, message) => {
        const creditCheck = mockCreditCheck('autofix_root_cause', true);
        render(
          <Card
            autofix={{
              ...mockAutofix,
              runState: {...stoppedRunState, feature_id: 'autofix_single_run', blocks},
            }}
            groupId="1"
            section={section}
          />,
          {organization}
        );

        expect(screen.getByText(message)).toBeInTheDocument();
        expect(screen.queryByRole('button', {name: 'Re-run'})).not.toBeInTheDocument();
        expect(creditCheck).not.toHaveBeenCalled();
      }
    );
  });

  it('leaves the retry to the backend without token-billed Seer', () => {
    const creditCheck = mockCreditCheck('autofix_code_changes', false);
    render(
      <CodeChangesCard
        autofix={{...mockAutofix, runState: stoppedRunState}}
        groupId="1"
        section={codeChangesSection}
      />,
      {organization: OrganizationFixture({features: []})}
    );

    expect(screen.getByRole('button', {name: 'Re-run'})).toHaveAttribute(
      'aria-disabled',
      'false'
    );
    expect(creditCheck).not.toHaveBeenCalled();
  });

  it('says a PR iteration stopped for credits and disables Continue without credits', async () => {
    const creditCheck = mockCreditCheck('autofix_pr_iteration', false);
    render(
      <CodeChangesCard
        autofix={{
          ...mockAutofix,
          runState: {...stoppedRunState, repo_pr_states: {'org/repo': makePR()}},
        }}
        groupId="1"
        section={makeOutOfCreditsSection(
          'code_changes',
          [
            makeBlock('block-1', 'Applied the fix.', {step: 'code_changes'}),
            makePrIterationBlock(0, {text: 'Please add a test'}),
            seerErrorBlock,
          ],
          [[makePatch('org/repo', 'src/cart.py')]]
        )}
      />,
      {organization}
    );

    expect(
      screen.getByText(
        'Seer stopped before updating the pull request because your organization does not have enough credit.'
      )
    ).toBeInTheDocument();
    // Only the iteration that stopped is replayed, not the original step.
    expect(screen.queryByText('Applied the fix.')).not.toBeInTheDocument();

    await waitFor(() => expect(creditCheck).toHaveBeenCalled());
    await waitFor(() =>
      expect(screen.getByRole('button', {name: 'Continue'})).toHaveAttribute(
        'aria-disabled',
        'true'
      )
    );
  });

  it('continues a PR iteration that stopped for credits once the organization can afford it', async () => {
    mockCreditCheck('autofix_pr_iteration', true);
    const startStep = jest.fn();
    render(
      <CodeChangesCard
        autofix={{
          ...mockAutofix,
          startStep,
          runState: {...stoppedRunState, repo_pr_states: {'org/repo': makePR()}},
        }}
        groupId="1"
        section={makeOutOfCreditsSection('code_changes', [
          makePrIterationBlock(0, {text: 'Please add a test'}),
          seerErrorBlock,
        ])}
      />,
      {organization}
    );

    await waitFor(() =>
      expect(screen.getByRole('button', {name: 'Continue'})).toHaveAttribute(
        'aria-disabled',
        'false'
      )
    );
    await userEvent.click(screen.getByRole('button', {name: 'Continue'}));

    expect(
      screen.getByText(
        'Seer can pick up where it stopped. Anything else you want to see on your PR?'
      )
    ).toBeInTheDocument();
    await userEvent.type(screen.getByRole('textbox'), 'Keep going');
    await userEvent.click(screen.getByRole('button', {name: 'Submit'}));

    expect(startStep).toHaveBeenCalledWith('pr_iteration', {
      runId: 123,
      userContext: 'Keep going',
    });
  });

  it('shows only the stop line when a stopped PR iteration has queued feedback too', () => {
    mockCreditCheck('autofix_pr_iteration', false);
    render(
      <CodeChangesCard
        autofix={{
          ...mockAutofix,
          runState: {
            ...stoppedRunState,
            repo_pr_states: {'org/repo': makePR()},
            pr_iteration_out_of_credits: {
              unfinished_action: 'agent_turn',
              denial_reason: null,
            },
            queued_feedback: [{text: 'Also log it', source: {type: 'user-ui'}}],
          },
        }}
        groupId="1"
        section={makeOutOfCreditsSection('code_changes', [
          makePrIterationBlock(0, {text: 'Please add a test'}),
          seerErrorBlock,
        ])}
      />,
      {organization}
    );

    expect(
      screen.getByText(
        'Seer stopped before updating the pull request because your organization does not have enough credit.'
      )
    ).toBeInTheDocument();
    expect(screen.queryByText(/Seer couldn't start on/)).not.toBeInTheDocument();
  });

  it.each([
    [
      null,
      "Seer couldn't start on 2 feedback items because your organization does not have enough credit. Seer continues the next time it iterates on the pull request.",
    ],
    [
      'daily_cap_exceeded' as const,
      "Seer couldn't start on 2 feedback items because your organization hit its daily usage limit. Seer continues the next time it iterates on the pull request.",
    ],
  ])('says queued feedback is waiting when denied for %s', (denialReason, message) => {
    render(
      <CodeChangesCard
        autofix={{
          ...mockAutofix,
          runState: {
            run_id: 123,
            billing_feature: 1,
            blocks: [],
            status: 'completed',
            updated_at: '2026-01-01T00:00:00Z',
            repo_pr_states: {'org/repo': makePR()},
            pr_iteration_out_of_credits: {
              unfinished_action: null,
              denial_reason: denialReason,
            },
            queued_feedback: [
              {text: 'Also log it', source: {type: 'user-ui'}},
              {text: 'And rename it', source: {type: 'user-ui'}},
            ],
          },
        }}
        groupId="1"
        section={makeSection(
          'code_changes',
          'completed',
          [[makePatch('org/repo', 'src/cart.py')]],
          [makePrIterationBlock(0, {text: 'Please add a test'})]
        )}
      />,
      {organization}
    );

    expect(screen.getByText(message)).toBeInTheDocument();
  });

  describe('at the daily usage limit', () => {
    const dailyCapRunState = {
      ...stoppedRunState,
      credit_denial_reason: 'daily_cap_exceeded' as const,
    };

    function atDailyCap(section: AutofixSection): AutofixSection {
      return {...section, creditDenialReason: 'daily_cap_exceeded'};
    }

    it('says the root cause stopped at the daily usage limit', () => {
      mockCreditCheck('autofix_root_cause', false);
      render(
        <RootCauseCard
          autofix={{...mockAutofix, runState: dailyCapRunState}}
          groupId="1"
          section={atDailyCap(rootCauseSection)}
        />,
        {organization}
      );

      expect(
        screen.getByText(
          'Seer stopped before finishing the root cause because your organization hit its daily usage limit.'
        )
      ).toBeInTheDocument();
    });

    it('says the plan stopped at the daily usage limit', () => {
      mockCreditCheck('autofix_solution', false);
      render(
        <SolutionCard
          autofix={{...mockAutofix, runState: dailyCapRunState}}
          section={atDailyCap(
            makeOutOfCreditsSection('solution', [
              makeBlock('block-1', 'Seed the reduction with zero.', {step: 'solution'}),
              seerErrorBlock,
            ])
          )}
        />,
        {organization}
      );

      expect(
        screen.getByText(
          'Seer stopped before finishing the plan because your organization hit its daily usage limit.'
        )
      ).toBeInTheDocument();
    });

    it('says the code changes stopped at the daily usage limit', () => {
      mockCreditCheck('autofix_code_changes', false);
      render(
        <CodeChangesCard
          autofix={{...mockAutofix, runState: dailyCapRunState}}
          groupId="1"
          section={atDailyCap(codeChangesSection)}
        />,
        {organization}
      );

      expect(
        screen.getByText(
          'Seer stopped before finishing the code changes because your organization hit its daily usage limit.'
        )
      ).toBeInTheDocument();
    });

    it('says a PR iteration stopped at the daily usage limit', () => {
      mockCreditCheck('autofix_pr_iteration', false);
      render(
        <CodeChangesCard
          autofix={{
            ...mockAutofix,
            runState: {...dailyCapRunState, repo_pr_states: {'org/repo': makePR()}},
          }}
          groupId="1"
          section={atDailyCap(
            makeOutOfCreditsSection('code_changes', [
              makePrIterationBlock(0, {text: 'Please add a test'}),
              seerErrorBlock,
            ])
          )}
        />,
        {organization}
      );

      expect(
        screen.getByText(
          'Seer stopped before updating the pull request because your organization hit its daily usage limit.'
        )
      ).toBeInTheDocument();
    });

    it('says a PR failed at the daily usage limit', () => {
      mockCreditCheck('autofix_open_pr', true);
      render(
        <PullRequestsCard
          autofix={mockAutofixWithRunState}
          section={makeSection('pull_request', 'completed', [
            [
              makePR({
                repo_name: 'org/api',
                pr_creation_status: 'error',
                pr_creation_error_code: 'out_of_credits',
                credit_denial_reason: 'daily_cap_exceeded',
                pr_number: null,
                pr_url: null,
              }),
            ],
          ])}
        />,
        {organization}
      );

      expect(
        screen.getByText(
          "Seer couldn't open a pull request in org/api because your organization hit its daily usage limit."
        )
      ).toBeInTheDocument();
    });

    it.each([
      [
        'daily_cap_exceeded' as const,
        "Seer couldn't finish 2 pull requests because your organization hit its daily usage limit.",
      ],
      [
        null,
        "Seer couldn't finish 2 pull requests because your organization does not have enough credit.",
      ],
    ])('says why 2 PRs failed when one was denied for %s', (denialReason, message) => {
      mockCreditCheck('autofix_open_pr', true);
      render(
        <PullRequestsCard
          autofix={mockAutofixWithRunState}
          section={makeSection('pull_request', 'completed', [
            [
              makePR({
                repo_name: 'org/api',
                pr_creation_status: 'error',
                pr_creation_error_code: 'out_of_credits',
                pr_number: null,
                pr_url: null,
              }),
              makePR({
                repo_name: 'org/web',
                pr_creation_status: 'error',
                pr_creation_error_code: 'out_of_credits',
                credit_denial_reason: denialReason,
                pr_number: null,
                pr_url: null,
              }),
            ],
          ])}
        />,
        {organization}
      );

      expect(screen.getByText(message)).toBeInTheDocument();
    });
  });

  describe('a PR that failed for credits', () => {
    const section = makeSection('pull_request', 'completed', [
      [
        makePR({
          repo_name: 'org/api',
          pr_creation_status: 'error',
          pr_creation_error: "Your organization doesn't have enough Seer credits.",
          pr_creation_error_code: 'out_of_credits',
          pr_number: null,
          pr_url: null,
        }),
        makePR({
          repo_name: 'org/web',
          pr_creation_status: 'error',
          pr_creation_error: 'Push rejected',
          pr_number: null,
          pr_url: null,
        }),
      ],
    ]);

    it('says why and disables its retry while out of credits', async () => {
      mockCreditCheck('autofix_open_pr', false);
      render(<PullRequestsCard autofix={mockAutofixWithRunState} section={section} />, {
        organization,
      });

      expect(
        screen.getByText(
          "Seer couldn't open a pull request in org/api because your organization does not have enough credit."
        )
      ).toBeInTheDocument();

      await expectDisabledForCredits(
        screen.getByRole('button', {name: 'Retry PR in org/api'})
      );
      // Other failures stay retryable.
      expect(screen.getByRole('button', {name: 'Retry PR in org/web'})).toHaveAttribute(
        'aria-disabled',
        'false'
      );
    });

    it('retries it once the organization can afford it', async () => {
      mockCreditCheck('autofix_open_pr', true);
      const createPR = jest.fn();
      render(
        <PullRequestsCard
          autofix={{...mockAutofixWithRunState, createPR}}
          section={section}
        />,
        {organization}
      );

      await waitFor(() =>
        expect(screen.getByRole('button', {name: 'Retry PR in org/api'})).toHaveAttribute(
          'aria-disabled',
          'false'
        )
      );

      await userEvent.click(screen.getByRole('button', {name: 'Retry PR in org/api'}));
      expect(createPR).toHaveBeenCalledWith(123, 'org/api');
    });
  });
});
