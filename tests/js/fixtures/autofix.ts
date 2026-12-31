import type {
  ExplorerAutofixResponse,
  ExplorerAutofixState,
  useExplorerAutofix,
} from 'sentry/components/events/autofix/useExplorerAutofix';
import type {Artifact, Block, RepoPRState} from 'sentry/views/seerExplorer/types';

export function ExplorerAutofixFixture(
  params: Partial<ReturnType<typeof useExplorerAutofix>> = {}
): ReturnType<typeof useExplorerAutofix> {
  return {
    runState: ExplorerAutofixStateFixture(),
    autofixFormatted: null,
    startStep: jest.fn(),
    createPR: jest.fn(),
    reset: jest.fn(),
    triggerCodingAgentHandoff: jest.fn(),
    codingAgentErrors: [],
    dismissCodingAgentError: jest.fn(),
    warnings: [],
    isLoading: false,
    isWaitingForRun: false,
    isPolling: false,
    isProcessing: false,
    ...params,
  };
}

export function AutofixRootCauseArtifactFixture(
  params: Partial<Artifact> = {}
): Artifact {
  return {
    data: {
      five_whys: ['The faulty code did not handle an unexpected value.'],
      one_line_description: 'The issue was caused by an unexpected value.',
      reproduction_steps: ['Trigger the unexpected value.'],
    },
    key: 'root_cause',
    reason: 'Found the root cause',
    ...params,
  };
}

export function AutofixSolutionArtifactFixture(params: Partial<Artifact> = {}): Artifact {
  return {
    data: {
      one_line_summary: 'Handle the unexpected value before using it.',
      steps: [
        {
          description: 'Validate the value before accessing its properties.',
          title: 'Add validation',
        },
      ],
    },
    key: 'solution',
    reason: 'Created a plan',
    ...params,
  };
}

export function ExplorerAutofixBlockFixture(params: Partial<Block> = {}): Block {
  return {
    id: 'root-cause',
    artifacts: [AutofixRootCauseArtifactFixture()],
    loading: false,
    message: {
      content: 'Root cause complete',
      metadata: {step: 'root_cause'},
      role: 'assistant',
    },
    timestamp: '2024-01-01T00:00:00Z',
    ...params,
  };
}

export function ExplorerAutofixStateFixture(
  params: Partial<ExplorerAutofixState> = {}
): ExplorerAutofixState {
  return {
    blocks: [ExplorerAutofixBlockFixture()],
    billing_feature: 1,
    run_id: 42,
    status: 'completed',
    updated_at: '2024-01-01T00:00:00Z',
    ...params,
  };
}

export function ExplorerAutofixResponseFixture(
  params: Partial<ExplorerAutofixResponse> = {}
): ExplorerAutofixResponse {
  return {autofix: ExplorerAutofixStateFixture(), ...params};
}

export function AutofixRepoPRStateFixture(
  params: Partial<RepoPRState> = {}
): RepoPRState {
  return {
    branch_name: 'seer/fix',
    commit_sha: 'abc123',
    pr_creation_error: null,
    pr_creation_status: 'completed',
    pr_id: 1,
    pr_number: 10,
    pr_url: 'https://github.com/org/repository/pull/10',
    repo_name: 'org/repository',
    title: 'Fix issue',
    ...params,
  };
}
