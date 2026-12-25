import {
  AutofixRepoPRStateFixture,
  AutofixSolutionArtifactFixture,
  ExplorerAutofixBlockFixture,
  ExplorerAutofixStateFixture,
} from 'sentry-fixture/autofix';
import {GroupFixture} from 'sentry-fixture/group';
import {OrganizationFixture} from 'sentry-fixture/organization';

import {act, render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';

import {DiffFileType} from 'sentry/components/events/autofix/types';
import {
  useExplorerAutofix,
  type ExplorerAutofixState,
} from 'sentry/components/events/autofix/useExplorerAutofix';
import type {SeerOutOfCreditsCtaProps} from 'sentry/components/seer/outOfCredits/seerOutOfCreditsCta';
import {registerOverride} from 'sentry/overrideRegistry';
import type {Group} from 'sentry/types/group';
import type {useAiConfig} from 'sentry/views/issueDetails/hooks/useAiConfig';

import {SeerDrawerContent} from './content';

const mockOpenSeerExplorer = jest.fn();
const mockCloseSeerExplorer = jest.fn();
const mockChatDispatch = jest.fn();
let mockIsOpen = false;
let mockChatRunId: number | null = null;
jest.mock('sentry/views/seerExplorer/useSeerExplorerContext', () => ({
  ...jest.requireActual('sentry/views/seerExplorer/useSeerExplorerContext'),
  useSeerExplorerContext: () => ({
    openSeerExplorer: mockOpenSeerExplorer,
    closeSeerExplorer: mockCloseSeerExplorer,
    isOpen: mockIsOpen,
  }),
}));
jest.mock('sentry/views/seerExplorer/seerExplorerChatStateContext', () => ({
  ...jest.requireActual('sentry/views/seerExplorer/seerExplorerChatStateContext'),
  useSeerExplorerChatState: () => ({runId: mockChatRunId, chatStates: {}}),
  useSeerExplorerChatDispatch: () => mockChatDispatch,
}));

function makeAutofix(
  overrides: Partial<ReturnType<typeof useExplorerAutofix>> = {}
): ReturnType<typeof useExplorerAutofix> {
  const runState = overrides.runState;
  const normalizedRunState =
    runState && runState.billing_feature === undefined
      ? {...runState, billing_feature: 1}
      : runState;
  return {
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
    ...overrides,
    runState: normalizedRunState ?? null,
  };
}

function makeAiConfig(
  overrides: Partial<ReturnType<typeof useAiConfig>> = {}
): ReturnType<typeof useAiConfig> {
  return {
    areAiFeaturesAllowed: true,
    hasAutofix: true,
    hasAutofixQuota: true,
    hasGithubIntegration: true,
    hasResources: false,
    hasSummary: true,
    isAutofixSetupLoading: false,
    orgNeedsGenAiAcknowledgement: false,
    refetchAutofixSetup: jest.fn(),
    seerReposLinked: true,
    ...overrides,
  };
}

function AutofixDrawer({group}: {group: Group}) {
  const autofix = useExplorerAutofix(group);
  return <SeerDrawerContent aiConfig={makeAiConfig()} autofix={autofix} group={group} />;
}

describe('SeerDrawerContent', () => {
  it('allows starting Autofix when no run exists', async () => {
    const startStep = jest.fn().mockResolvedValue({runId: 1, isSingleRun: false});

    render(
      <SeerDrawerContent
        aiConfig={makeAiConfig()}
        autofix={makeAutofix({startStep})}
        group={GroupFixture()}
      />
    );

    await userEvent.click(screen.getByRole('button', {name: 'Start Analysis'}));

    expect(startStep).toHaveBeenCalledWith('root_cause', {userContext: ''});
  });

  it('starts a new root cause run from a legacy run', async () => {
    const startStep = jest.fn().mockResolvedValue({runId: 43, isSingleRun: false});
    render(
      <SeerDrawerContent
        aiConfig={makeAiConfig()}
        autofix={makeAutofix({
          runState: ExplorerAutofixStateFixture({billing_feature: null}),
          startStep,
        })}
        group={GroupFixture()}
      />
    );

    expect(
      screen.getByText(
        'This Autofix run can no longer be continued. Start a new run to keep working with Seer.'
      )
    ).toBeInTheDocument();
    expect(
      screen.queryByText('Are you happy with this root cause?')
    ).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', {name: 'Start new run'}));
    expect(startStep).toHaveBeenCalledWith('root_cause');
  });

  it('prevents starting multiple replacement runs while one is in flight', async () => {
    let resolveStart!: (run: {isSingleRun: false; runId: number}) => void;
    const startStep = jest.fn(
      () =>
        new Promise<{isSingleRun: false; runId: number}>(resolve => {
          resolveStart = resolve;
        })
    );
    render(
      <SeerDrawerContent
        aiConfig={makeAiConfig()}
        autofix={makeAutofix({
          runState: ExplorerAutofixStateFixture({billing_feature: null}),
          startStep,
        })}
        group={GroupFixture()}
      />
    );

    const button = screen.getByRole('button', {name: 'Start new run'});
    await userEvent.click(button);

    expect(button).toHaveAttribute('aria-busy', 'true');
    expect(button).toBeDisabled();
    await userEvent.click(button);
    expect(startStep).toHaveBeenCalledTimes(1);

    act(() => resolveStart({runId: 43, isSingleRun: false}));
    await waitFor(() => expect(button).not.toHaveAttribute('aria-busy', 'true'));
    expect(button).toBeEnabled();
  });

  it('starts a new root cause run when the legacy run reached a solution', async () => {
    const startStep = jest.fn().mockResolvedValue({runId: 43, isSingleRun: false});
    const solution = ExplorerAutofixBlockFixture({
      id: 'solution',
      artifacts: [AutofixSolutionArtifactFixture()],
      message: {
        content: 'Solution complete',
        metadata: {step: 'solution'},
        role: 'assistant',
      },
    });

    render(
      <SeerDrawerContent
        aiConfig={makeAiConfig()}
        autofix={makeAutofix({
          runState: ExplorerAutofixStateFixture({
            billing_feature: 0,
            blocks: [ExplorerAutofixBlockFixture(), solution],
          }),
          startStep,
        })}
        group={GroupFixture()}
      />
    );

    await userEvent.click(screen.getByRole('button', {name: 'Start new run'}));
    expect(startStep).toHaveBeenCalledWith('root_cause');
  });

  it('restarts a legacy single run with patches as a new single run', async () => {
    const newRunId = 'f00dcafe-0000-0000-0000-000000000001';
    const startStep = jest.fn().mockResolvedValue({runId: newRunId, isSingleRun: true});
    const singleRunBlock = ExplorerAutofixBlockFixture({
      artifacts: [],
      message: {content: 'Fixed', metadata: {step: 'single_run'}, role: 'assistant'},
      merged_file_patches: [
        {
          repo_name: 'org/repo',
          diff: 'diff',
          patch: {
            added: 1,
            removed: 0,
            path: 'src/fix.py',
            source_file: 'src/fix.py',
            target_file: 'src/fix.py',
            type: DiffFileType.MODIFIED,
            hunks: [],
          },
        },
      ],
    });

    render(
      <SeerDrawerContent
        aiConfig={makeAiConfig()}
        autofix={makeAutofix({
          runState: ExplorerAutofixStateFixture({
            billing_feature: null,
            blocks: [singleRunBlock],
            feature_id: 'autofix_single_run',
          }),
          startStep,
        })}
        group={GroupFixture()}
      />
    );

    await userEvent.click(screen.getByRole('button', {name: 'Start new run'}));

    expect(startStep).toHaveBeenCalledWith('root_cause');
    expect(mockChatDispatch).toHaveBeenCalledWith({
      type: 'set run id',
      payload: newRunId,
    });
    expect(mockOpenSeerExplorer).toHaveBeenCalledWith({runId: newRunId});
  });

  describe('single runs', () => {
    const singleRun: ExplorerAutofixState = {
      run_id: 776,
      feature_id: 'autofix_single_run',
      status: 'completed',
      updated_at: '2026-01-01T00:00:00Z',
      blocks: [
        {
          id: 'b1',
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
    };

    beforeEach(() => {
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/integrations/coding-agents/',
        body: {
          integrations: [
            {id: '1', name: 'Copilot', provider: 'github', requires_identity: false},
          ],
        },
      });
      MockApiClient.addMockResponse({
        url: '/projects/org-slug/project-slug/seer/repos/',
        body: [{provider: 'github'}],
      });
    });

    it('shows no next step', () => {
      render(
        <SeerDrawerContent
          aiConfig={makeAiConfig()}
          autofix={makeAutofix({runState: singleRun})}
          group={GroupFixture()}
        />
      );

      expect(screen.getByText('Divides by zero')).toBeInTheDocument();
      expect(
        screen.queryByText('Are you happy with this root cause?')
      ).not.toBeInTheDocument();
    });

    it('opens the run in the Explorer chat from the bottom button', async () => {
      render(
        <SeerDrawerContent
          aiConfig={makeAiConfig()}
          autofix={makeAutofix({runState: singleRun})}
          group={GroupFixture()}
        />
      );

      await userEvent.click(screen.getByRole('button', {name: 'Open Autofix'}));

      expect(mockOpenSeerExplorer).toHaveBeenCalledWith({runId: 776});
    });

    it('shows only the hand-off while the chat is open on this run', async () => {
      mockIsOpen = true;
      mockChatRunId = 776;
      render(
        <SeerDrawerContent
          aiConfig={makeAiConfig()}
          autofix={makeAutofix({runState: singleRun})}
          group={GroupFixture()}
        />
      );

      await waitFor(() =>
        expect(screen.getByRole('button', {name: 'Hand off'})).toBeEnabled()
      );
      expect(
        screen.queryByRole('button', {name: 'Open Autofix'})
      ).not.toBeInTheDocument();
      mockIsOpen = false;
      mockChatRunId = null;
    });

    it('keeps a disabled hand-off while the chat is open and coding agents fail to load', async () => {
      const agentsRequest = MockApiClient.addMockResponse({
        url: '/organizations/org-slug/integrations/coding-agents/',
        statusCode: 500,
      });
      mockIsOpen = true;
      mockChatRunId = 776;
      render(
        <SeerDrawerContent
          aiConfig={makeAiConfig()}
          autofix={makeAutofix({runState: singleRun})}
          group={GroupFixture()}
        />
      );

      await waitFor(() => expect(agentsRequest).toHaveBeenCalled());
      expect(screen.getByRole('button', {name: 'Hand off'})).toBeDisabled();
      mockIsOpen = false;
      mockChatRunId = null;
    });

    it('disables Open Autofix while the chat is open and there is no root cause yet', () => {
      mockIsOpen = true;
      mockChatRunId = 776;
      render(
        <SeerDrawerContent
          aiConfig={makeAiConfig()}
          autofix={makeAutofix({
            runState: {
              ...singleRun,
              status: 'processing',
              blocks: singleRun.blocks.map(block => ({...block, artifacts: []})),
            },
          })}
          group={GroupFixture()}
        />
      );

      expect(screen.getByRole('button', {name: 'Open Autofix'})).toHaveAttribute(
        'aria-disabled',
        'true'
      );
      mockIsOpen = false;
      mockChatRunId = null;
    });

    it('switches a chat open on another run to this run', async () => {
      mockIsOpen = true;
      mockChatRunId = 999;
      render(
        <SeerDrawerContent
          aiConfig={makeAiConfig()}
          autofix={makeAutofix({runState: singleRun})}
          group={GroupFixture()}
        />
      );

      await userEvent.click(screen.getByRole('button', {name: 'Open Autofix'}));

      expect(mockChatDispatch).toHaveBeenCalledWith({type: 'set run id', payload: 776});
      mockIsOpen = false;
      mockChatRunId = null;
    });

    it('hands the root cause off to a coding agent', async () => {
      const triggerCodingAgentHandoff = jest.fn();
      render(
        <SeerDrawerContent
          aiConfig={makeAiConfig()}
          autofix={makeAutofix({runState: singleRun, triggerCodingAgentHandoff})}
          group={GroupFixture()}
        />
      );

      await userEvent.click(
        await screen.findByRole('button', {name: 'More code fix options'})
      );
      await userEvent.click(
        await screen.findByRole('menuitemradio', {name: 'Send to Copilot'})
      );

      expect(triggerCodingAgentHandoff).toHaveBeenCalledWith(
        776,
        expect.objectContaining({id: '1'})
      );
    });

    it('offers no hand-off before the root cause is written', () => {
      render(
        <SeerDrawerContent
          aiConfig={makeAiConfig()}
          autofix={makeAutofix({
            runState: {
              ...singleRun,
              status: 'processing',
              blocks: singleRun.blocks.map(block => ({...block, artifacts: []})),
            },
          })}
          group={GroupFixture()}
        />
      );

      expect(screen.getByRole('button', {name: 'Open Autofix'})).toBeInTheDocument();
      expect(
        screen.queryByRole('button', {name: 'More code fix options'})
      ).not.toBeInTheDocument();
    });

    it('hides the root cause reset', () => {
      render(
        <SeerDrawerContent
          aiConfig={makeAiConfig()}
          autofix={makeAutofix({runState: singleRun})}
          group={GroupFixture()}
        />
      );

      expect(screen.queryByRole('button', {name: 'Re-run step'})).not.toBeInTheDocument();
      expect(
        screen.queryByRole('button', {name: 'Chat with Seer about this step'})
      ).not.toBeInTheDocument();
    });

    const stopArtifact = {
      key: 'stop',
      reason: 'stop',
      data: {
        reason: 'The error comes from a flaky upstream. It recovers on retry.',
        suggestion: 'Ignore the issue until it escalates.',
      },
    };

    it('shows why the run stopped beside the root cause, not inside it', () => {
      render(
        <SeerDrawerContent
          aiConfig={makeAiConfig()}
          autofix={makeAutofix({
            runState: {
              ...singleRun,
              blocks: singleRun.blocks.map(block => ({
                ...block,
                artifacts: [...(block.artifacts ?? []), stopArtifact],
              })),
            },
          })}
          group={GroupFixture()}
        />
      );

      const notice = screen.getByTestId('autofix-single-run-stop');
      expect(screen.getByText('Divides by zero')).toBeInTheDocument();
      expect(notice).toHaveTextContent('The error comes from a flaky upstream.');
      expect(notice).toHaveTextContent('Ignore the issue until it escalates.');
    });

    it('shows only the stop when the run stopped before a root cause', () => {
      render(
        <SeerDrawerContent
          aiConfig={makeAiConfig()}
          autofix={makeAutofix({
            runState: {
              ...singleRun,
              blocks: singleRun.blocks.map(block => ({
                ...block,
                artifacts: [stopArtifact],
              })),
            },
          })}
          group={GroupFixture()}
        />
      );

      expect(screen.getByTestId('autofix-single-run-stop')).toBeInTheDocument();
      expect(screen.queryByText('Root Cause')).not.toBeInTheDocument();
      expect(
        screen.queryByText(/Seer failed to generate a root cause/)
      ).not.toBeInTheDocument();
    });

    it.each([
      ['processing', undefined, /^done$/, 0],
      ['error', undefined, /Seer failed to generate a root cause/, 1],
      ['error', 'out_of_credits', /Seer stopped before finishing the root cause/, 1],
    ] as const)(
      'replaces an old stop when the run is %s (%s)',
      (status, failure_reason, message, retryCount) => {
        render(
          <SeerDrawerContent
            aiConfig={makeAiConfig()}
            autofix={makeAutofix({
              runState: {
                ...singleRun,
                status,
                failure_reason,
                blocks: singleRun.blocks.map(block => ({
                  ...block,
                  artifacts: [stopArtifact],
                })),
              },
            })}
            group={GroupFixture()}
          />
        );

        expect(screen.getByText(message)).toBeInTheDocument();
        expect(screen.queryAllByRole('button', {name: 'Re-run'})).toHaveLength(
          retryCount
        );
        expect(screen.queryByTestId('autofix-single-run-stop')).not.toBeInTheDocument();
      }
    );
  });

  it('hides Add Context without autofix-single-run', () => {
    render(
      <SeerDrawerContent
        aiConfig={makeAiConfig()}
        autofix={makeAutofix()}
        group={GroupFixture()}
      />
    );

    expect(screen.getByText('Have Seer...')).toBeInTheDocument();
    expect(screen.queryByRole('button', {name: 'Add Context'})).not.toBeInTheDocument();
  });

  it('starts with the context added through Add context', async () => {
    const startStep = jest.fn().mockResolvedValue({runId: 1, isSingleRun: false});
    render(
      <SeerDrawerContent
        aiConfig={makeAiConfig()}
        autofix={makeAutofix({startStep})}
        group={GroupFixture()}
      />,
      {organization: OrganizationFixture({features: ['autofix-single-run']})}
    );

    await userEvent.click(screen.getByRole('button', {name: 'Add Context'}));
    await userEvent.type(
      screen.getByRole('textbox', {name: 'Context for Seer'}),
      'Started after the Celery upgrade'
    );
    await userEvent.click(screen.getByRole('button', {name: 'Start Analysis'}));

    expect(startStep).toHaveBeenCalledWith('root_cause', {
      userContext: 'Started after the Celery upgrade',
    });
  });

  describe('out of Seer credits', () => {
    const organization = OrganizationFixture({features: ['token-billed-seer-enabled']});
    const creditCheckUrl = `/organizations/${organization.slug}/seer/credit-check/`;

    // getsentry fills in the CTA; this stand-in shows what it was asked for.
    function StubOutOfCreditsCta({
      reason,
      variant = 'warning',
    }: SeerOutOfCreditsCtaProps) {
      return <div data-test-id="seer-out-of-credits-cta">{`${variant} ${reason}`}</div>;
    }

    function mockCreditCheck(
      operation: string,
      hasEnoughCredits = false,
      billingFeature?: number
    ) {
      return MockApiClient.addMockResponse({
        url: creditCheckUrl,
        match: [
          MockApiClient.matchQuery(
            billingFeature === undefined
              ? {operation}
              : {operation, billing_feature: billingFeature}
          ),
        ],
        body: {hasEnoughCredits},
      });
    }

    function expectAbove(first: HTMLElement, second: HTMLElement) {
      expect(
        first.compareDocumentPosition(second) & Node.DOCUMENT_POSITION_FOLLOWING
      ).toBeTruthy();
    }

    beforeEach(() => {
      registerOverride('component:seer-out-of-credits-cta', () => StubOutOfCreditsCta);
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/integrations/coding-agents/`,
        body: {integrations: []},
      });
      MockApiClient.addMockResponse({
        url: `/projects/${organization.slug}/project-slug/seer/repos/`,
        body: [{provider: 'github'}],
      });
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/issues/1/autofix/repos/`,
        body: {repos: [{has_write_access: true}]},
      });
    });

    it('shows the start alert above a disabled Start Analysis', async () => {
      const creditCheck = mockCreditCheck('autofix_root_cause');

      render(
        <SeerDrawerContent
          aiConfig={makeAiConfig()}
          autofix={makeAutofix()}
          group={GroupFixture()}
        />,
        {organization}
      );

      // Held disabled while the check is in flight.
      expect(screen.getByRole('button', {name: 'Start Analysis'})).toBeDisabled();

      const cta = await screen.findByTestId('seer-out-of-credits-cta');
      expect(cta).toHaveTextContent('warning autofix-start');
      expect(screen.getAllByTestId('seer-out-of-credits-cta')).toHaveLength(1);
      expect(
        screen.getByText('Determine the root cause of your issue')
      ).toBeInTheDocument();
      const startButton = screen.getByRole('button', {name: 'Start Analysis'});
      expect(startButton).toBeDisabled();
      expectAbove(cta, startButton);
      // The alert and the start card share one check.
      expect(creditCheck).toHaveBeenCalledTimes(1);
    });

    it('shows the continue alert above the root cause and disables the next step', async () => {
      const autofixWeb = 1; // SeerBillingFeature.AUTOFIX_WEB
      const creditCheck = mockCreditCheck('autofix_solution', false, autofixWeb);

      render(
        <SeerDrawerContent
          aiConfig={makeAiConfig()}
          autofix={makeAutofix({
            runState: ExplorerAutofixStateFixture({billing_feature: autofixWeb}),
          })}
          group={GroupFixture()}
        />,
        {organization}
      );

      const cta = await screen.findByTestId('seer-out-of-credits-cta');
      expect(cta).toHaveTextContent('warning autofix-continue');
      expect(screen.getAllByTestId('seer-out-of-credits-cta')).toHaveLength(1);
      expectAbove(cta, screen.getByText('The issue was caused by an unexpected value.'));
      expect(screen.getByRole('button', {name: 'Yes, make a plan'})).toBeDisabled();
      expect(screen.getByRole('button', {name: 'No'})).toBeDisabled();
      expect(creditCheck).toHaveBeenCalledTimes(1);
    });

    it('can continue a free agentic-triage run with an empty wallet', async () => {
      const billingFeature = 4;
      const group = GroupFixture();
      const url = `/organizations/${organization.slug}/issues/${group.id}/autofix/`;
      MockApiClient.addMockResponse({
        url,
        body: {autofix: ExplorerAutofixStateFixture({billing_feature: billingFeature})},
      });
      const continueRun = MockApiClient.addMockResponse({
        url,
        method: 'POST',
        body: {run_id: 42},
        match: [
          MockApiClient.matchData({step: 'solution', run_id: 42, referrer: 'api.web'}),
        ],
      });
      const paidCheck = mockCreditCheck('autofix_solution');
      // SeerBillingFeature.AUTOFIX_AGENTIC_TRIAGE
      const triageCheck = mockCreditCheck('autofix_solution', true, 4);

      render(<AutofixDrawer group={group} />, {organization});

      const continueButton = await screen.findByRole('button', {
        name: 'Yes, make a plan',
      });
      await waitFor(() => expect(continueButton).toBeEnabled());
      expect(screen.queryByTestId('seer-out-of-credits-cta')).not.toBeInTheDocument();
      expect(paidCheck).not.toHaveBeenCalled();
      expect(triageCheck).toHaveBeenCalledTimes(1);

      await userEvent.click(continueButton);
      expect(continueRun).toHaveBeenCalledTimes(1);
    });

    it('shows the continue alert for a step that stopped, without touching its retry', async () => {
      const creditCheck = mockCreditCheck('autofix_root_cause');

      render(
        <SeerDrawerContent
          aiConfig={makeAiConfig()}
          autofix={makeAutofix({
            runState: ExplorerAutofixStateFixture({status: 'error'}),
          })}
          group={GroupFixture()}
        />,
        {organization}
      );

      expect(await screen.findByTestId('seer-out-of-credits-cta')).toHaveTextContent(
        'warning autofix-continue'
      );
      expect(creditCheck).toHaveBeenCalledTimes(1);
    });

    it('shows the continue alert for a failed PR, leaving Retry PR to its card', async () => {
      mockCreditCheck('autofix_open_pr');

      render(
        <SeerDrawerContent
          aiConfig={makeAiConfig()}
          autofix={makeAutofix({
            runState: ExplorerAutofixStateFixture({
              repo_pr_states: {
                'org/repository': AutofixRepoPRStateFixture({
                  pr_creation_status: 'error',
                  pr_creation_error: 'Something went wrong',
                  pr_number: null,
                  pr_url: null,
                }),
              },
            }),
          })}
          group={GroupFixture()}
        />,
        {organization}
      );

      expect(await screen.findByTestId('seer-out-of-credits-cta')).toHaveTextContent(
        'warning autofix-continue'
      );
      expect(
        screen.getByRole('button', {name: 'Retry PR in org/repository'})
      ).toBeEnabled();
    });

    describe('single runs that stopped', () => {
      // Seer adds a user block for every message it takes, starting with the
      // request that began the run.
      const requestBlock: ExplorerAutofixState['blocks'][number] = {
        id: 'b0',
        timestamp: '2026-01-01T00:00:00Z',
        message: {role: 'user', content: 'Fix issue', metadata: {step: 'single_run'}},
      };

      const stoppedSingleRun: ExplorerAutofixState = {
        run_id: 776,
        feature_id: 'autofix_single_run',
        status: 'error',
        failure_reason: 'out_of_credits',
        updated_at: '2026-01-01T00:00:00Z',
        blocks: [
          requestBlock,
          {
            id: 'b1',
            timestamp: '2026-01-01T00:00:00Z',
            message: {
              role: 'assistant',
              content: 'Reading the handler.',
              metadata: {step: 'single_run'},
            },
          },
        ],
      };

      const rootCauseBlock: ExplorerAutofixState['blocks'][number] = {
        id: 'b1',
        timestamp: '2026-01-01T00:00:00Z',
        message: {
          role: 'assistant',
          content: 'Found the cause.',
          metadata: {step: 'single_run'},
        },
        artifacts: [
          {
            key: 'single_run_root_cause',
            reason: 'found',
            data: {headline: 'Divides by zero', cause: 'Empty weights.'},
          },
        ],
      };

      it('shows the continue alert, checking credits for a new run', async () => {
        mockCreditCheck('autofix_root_cause');
        // SeerBillingFeature.AUTOFIX_AGENTIC_TRIAGE, which a new run isn't.
        const stoppedRunCheck = mockCreditCheck('autofix_root_cause', true, 4);

        render(
          <SeerDrawerContent
            aiConfig={makeAiConfig()}
            autofix={makeAutofix({runState: {...stoppedSingleRun, billing_feature: 4}})}
            group={GroupFixture()}
          />,
          {organization}
        );

        expect(await screen.findByTestId('seer-out-of-credits-cta')).toHaveTextContent(
          'warning autofix-continue'
        );
        expect(stoppedRunCheck).not.toHaveBeenCalled();
      });

      it('shows the continue alert for a new run after a PR opened from it', async () => {
        // Only a new run is mocked, so checking PR feedback shows no alert.
        mockCreditCheck('autofix_root_cause');
        MockApiClient.addMockResponse({
          url: '/organizations/org-slug/repos/pull-request-files/',
          body: {files: []},
        });

        render(
          <SeerDrawerContent
            aiConfig={makeAiConfig()}
            autofix={makeAutofix({
              runState: {
                ...stoppedSingleRun,
                blocks: [requestBlock, rootCauseBlock],
                repo_pr_states: {'org/repository': AutofixRepoPRStateFixture()},
              },
            })}
            group={GroupFixture()}
          />,
          {organization}
        );

        expect(await screen.findByTestId('seer-out-of-credits-cta')).toHaveTextContent(
          'warning autofix-continue'
        );
      });

      it('checks nothing for a reply that stopped, since the chat resends it', async () => {
        const creditCheck = MockApiClient.addMockResponse({
          url: creditCheckUrl,
          body: {hasEnoughCredits: false},
        });

        render(
          <SeerDrawerContent
            aiConfig={makeAiConfig()}
            autofix={makeAutofix({
              runState: {
                ...stoppedSingleRun,
                // The reply is the run's second user block.
                blocks: [
                  requestBlock,
                  rootCauseBlock,
                  {
                    id: 'b2',
                    timestamp: '2026-01-01T00:01:00Z',
                    message: {role: 'user', content: 'Also cover empty weights'},
                  },
                ],
              },
            })}
            group={GroupFixture()}
          />,
          {organization}
        );

        expect(
          await screen.findByText(
            'Seer stopped before finishing the code changes because your organization does not have enough credit.'
          )
        ).toBeInTheDocument();
        expect(screen.queryByTestId('seer-out-of-credits-cta')).not.toBeInTheDocument();
        expect(creditCheck).not.toHaveBeenCalled();
      });
    });

    it("checks a single run's PR feedback against the run's billing feature", async () => {
      // SeerBillingFeature.AUTOFIX_AGENTIC_TRIAGE, which PR feedback is billed to.
      mockCreditCheck('autofix_pr_iteration', false, 4);

      render(
        <SeerDrawerContent
          aiConfig={makeAiConfig()}
          autofix={makeAutofix({
            runState: {
              run_id: 777,
              feature_id: 'autofix_single_run',
              status: 'completed',
              billing_feature: 4,
              updated_at: '2026-01-01T00:00:00Z',
              blocks: [
                {
                  id: 'b1',
                  timestamp: '2026-01-01T00:00:00Z',
                  message: {
                    role: 'assistant',
                    content: 'Opened a PR.',
                    metadata: {step: 'single_run'},
                  },
                  artifacts: [
                    {
                      key: 'single_run_root_cause',
                      reason: 'found',
                      data: {headline: 'Divides by zero', cause: 'Empty weights.'},
                    },
                  ],
                },
              ],
              repo_pr_states: {'org/repository': AutofixRepoPRStateFixture()},
            },
          })}
          group={GroupFixture()}
        />,
        {organization}
      );

      expect(await screen.findByTestId('seer-out-of-credits-cta')).toHaveTextContent(
        'warning autofix-continue'
      );
    });

    it('does not check credits while a step is running', () => {
      const creditCheck = MockApiClient.addMockResponse({
        url: creditCheckUrl,
        body: {hasEnoughCredits: false},
      });

      render(
        <SeerDrawerContent
          aiConfig={makeAiConfig()}
          autofix={makeAutofix({
            runState: ExplorerAutofixStateFixture({status: 'processing'}),
            isPolling: true,
          })}
          group={GroupFixture()}
        />,
        {organization}
      );

      expect(
        screen.getByText('The issue was caused by an unexpected value.')
      ).toBeInTheDocument();
      expect(screen.queryByTestId('seer-out-of-credits-cta')).not.toBeInTheDocument();
      expect(creditCheck).not.toHaveBeenCalled();
    });

    it('shows no alert when the org can afford the next step', async () => {
      mockCreditCheck('autofix_solution', true);

      render(
        <SeerDrawerContent
          aiConfig={makeAiConfig()}
          autofix={makeAutofix({runState: ExplorerAutofixStateFixture()})}
          group={GroupFixture()}
        />,
        {organization}
      );

      await waitFor(() =>
        expect(screen.getByRole('button', {name: 'Yes, make a plan'})).toBeEnabled()
      );
      expect(screen.queryByTestId('seer-out-of-credits-cta')).not.toBeInTheDocument();
    });

    it('starts as before without token-billed Seer', () => {
      const creditCheck = MockApiClient.addMockResponse({
        url: creditCheckUrl,
        body: {hasEnoughCredits: false},
      });

      render(
        <SeerDrawerContent
          aiConfig={makeAiConfig()}
          autofix={makeAutofix()}
          group={GroupFixture()}
        />
      );

      expect(screen.getByRole('button', {name: 'Start Analysis'})).toBeEnabled();
      expect(creditCheck).not.toHaveBeenCalled();
    });
  });
});
