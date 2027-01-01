import {focusManager, QueryClientProvider} from '@tanstack/react-query';
import {GroupFixture} from 'sentry-fixture/group';
import {OrganizationFixture} from 'sentry-fixture/organization';

import {makeTestQueryClient} from 'sentry-test/queryClient';
import {act, render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';

import {DiffFileType, DiffLineType} from 'sentry/components/events/autofix/types';
import type {
  AutofixSection,
  useExplorerAutofix,
} from 'sentry/components/events/autofix/useExplorerAutofix';
import {AutofixChatProvider} from 'sentry/components/seer/autofixChatContext';
import type {Organization} from 'sentry/types/organization';
import {trackAnalytics} from 'sentry/utils/analytics';
import {
  seerCreditCheckApiOptions,
  type SeerCreditOperation,
} from 'sentry/utils/seer/useSeerCreditCheck';
import type {ExplorerFilePatch} from 'sentry/views/seerExplorer/types';
import {useSeerExplorerContext} from 'sentry/views/seerExplorer/useSeerExplorerContext';

import {SeerDrawerNextStep} from './nextStep';

jest.mock('sentry/utils/analytics');
jest.mock('sentry/views/seerExplorer/useSeerExplorerContext', () => ({
  ...jest.requireActual('sentry/views/seerExplorer/useSeerExplorerContext'),
  useSeerExplorerContext: jest.fn(),
}));

// The agent is only reachable when the Explorer is, so code mode needs the
// Explorer's own prerequisites.
const codeModeOrganization = OrganizationFixture({
  features: ['seer-explorer'],
  openMembership: true,
  hideAiFeatures: false,
});

function makeAutofix(
  overrides: Partial<ReturnType<typeof useExplorerAutofix>> = {}
): ReturnType<typeof useExplorerAutofix> {
  const base: ReturnType<typeof useExplorerAutofix> = {
    runState: {run_id: 1} as any,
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
  };
  return {...base, ...overrides};
}

function defaultArtifacts(step: string): AutofixSection['artifacts'] {
  switch (step) {
    case 'root_cause':
      return [
        {
          key: 'root_cause',
          reason: 'test',
          data: {one_line_description: 'desc', five_whys: ['why']},
        },
      ];
    case 'solution':
      return [
        {
          key: 'solution',
          reason: 'test',
          data: {one_line_summary: 'summary', steps: [{title: 't', description: 'd'}]},
        },
      ];
    case 'code_changes': {
      const codeChange: ExplorerFilePatch = {
        repo_name: 'repo',
        diff: 'diff content',
        patch: {
          added: 1,
          removed: 0,
          path: 'file.py',
          source_file: 'file.py',
          target_file: 'file.py',
          type: DiffFileType.MODIFIED,
          hunks: [
            {
              section_header: '@@ -1,1 +1,2 @@',
              source_start: 1,
              source_length: 1,
              target_start: 1,
              target_length: 2,
              lines: [
                {
                  diff_line_no: 1,
                  line_type: DiffLineType.ADDED,
                  source_line_no: null,
                  target_line_no: 1,
                  value: 'new line',
                },
              ],
            },
          ],
        },
      };
      return [[codeChange]];
    }
    default:
      return [];
  }
}

function makeSection(
  step: string,
  artifacts?: AutofixSection['artifacts'],
  status: AutofixSection['status'] = 'completed'
): AutofixSection {
  return {step, artifacts: artifacts ?? defaultArtifacts(step), blocks: [], status};
}

describe('SeerDrawerNextStep', () => {
  const openChatPrompt = jest.fn();

  beforeEach(() => {
    openChatPrompt.mockClear();
    jest
      .mocked(useSeerExplorerContext)
      .mockReturnValue({
        closeSeerExplorer: jest.fn(),
        hideSidebar: jest.fn(),
        isOpen: false,
        markSidebarUsed: jest.fn(),
        openChatPrompt,
        openSeerExplorer: jest.fn(),
        sessionState: 'inactive',
        sidebarContainerRef: {current: null},
        setSidebarPosition: jest.fn(),
        sidebarAppendInitialQuery: false,
        sidebarAutoFocus: true,
        sidebarInitialQuery: undefined,
        sidebarInitialQueryReferrer: undefined,
        sidebarKey: 0,
        sidebarPosition: 'auto',
        toggleSeerExplorer: jest.fn(),
        unreadCount: 0,
      });
  });

  describe('on the Autofix page', () => {
    const autofixPageOrganization = OrganizationFixture({
      features: ['autofix-page', 'seer-explorer-chat-prompts', 'seer-explorer'],
      openMembership: true,
      hideAiFeatures: false,
    });

    beforeEach(() => {
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/integrations/coding-agents/',
        body: {integrations: []},
      });
      MockApiClient.addMockResponse({
        url: '/projects/org-slug/project-slug/seer/repos/',
        body: [{provider: 'github'}],
      });
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/issues/1/autofix/repos/',
        body: {repos: [{has_write_access: true}]},
      });
    });

    it.each([
      ['root_cause', 'How can this root cause be improved?'],
      ['solution', 'How can this plan be improved?'],
      ['code_changes', 'How can this code change be improved?'],
    ])(
      'asks for changes to %s in Seer Agent instead of the textarea',
      async (step, question) => {
        const autofix = makeAutofix();
        render(
          <SeerDrawerNextStep
            group={GroupFixture()}
            sections={[makeSection(step)]}
            autofix={autofix}
          />,
          {organization: autofixPageOrganization}
        );

        await userEvent.click(await screen.findByRole('button', {name: 'No'}));

        expect(openChatPrompt).toHaveBeenCalledWith({
          prompt: question,
          context: {autofixStep: step},
          referrer: 'ask_seer.autofix_step',
        });
        expect(screen.queryByRole('textbox')).not.toBeInTheDocument();
        expect(autofix.startStep).not.toHaveBeenCalled();
      }
    );

    it('asks through the rethink chat from Ask Seer in code mode', async () => {
      const autofix = makeAutofix();
      const sendMessage = jest.fn();
      render(
        <AutofixChatProvider sendMessage={sendMessage}>
          <SeerDrawerNextStep
            group={GroupFixture()}
            sections={[makeSection('root_cause')]}
            autofix={autofix}
          />
        </AutofixChatProvider>,
        {
          organization: OrganizationFixture({
            features: ['autofix-page', 'seer-explorer-chat-prompts', 'seer-explorer'],
            openMembership: true,
            hideAiFeatures: false,
          }),
        }
      );

      await userEvent.click(await screen.findByRole('button', {name: 'Ask Seer'}));

      expect(openChatPrompt).toHaveBeenCalledWith({
        prompt: 'How can this root cause be improved?',
        context: {autofixStep: 'root_cause'},
        referrer: 'ask_seer.autofix_step',
      });
      expect(sendMessage).not.toHaveBeenCalled();
      expect(autofix.startStep).not.toHaveBeenCalled();
    });

    it('keeps the textarea without chat prompts', async () => {
      render(
        <SeerDrawerNextStep
          group={GroupFixture()}
          sections={[makeSection('root_cause')]}
          autofix={makeAutofix()}
        />,
        {
          organization: OrganizationFixture({
            features: ['autofix-page', 'seer-explorer'],
            openMembership: true,
            hideAiFeatures: false,
          }),
        }
      );

      await userEvent.click(screen.getByRole('button', {name: 'No'}));

      expect(openChatPrompt).not.toHaveBeenCalled();
      expect(screen.getByRole('textbox')).toBeInTheDocument();
    });
  });

  it('returns null when no runId', () => {
    const autofix = makeAutofix({runState: null});
    const {container} = render(
      <SeerDrawerNextStep group={GroupFixture()} sections={[]} autofix={autofix} />
    );
    expect(container).toBeEmptyDOMElement();
  });

  it('returns null when sections are empty', () => {
    const autofix = makeAutofix();
    const {container} = render(
      <SeerDrawerNextStep group={GroupFixture()} sections={[]} autofix={autofix} />
    );
    expect(container).toBeEmptyDOMElement();
  });

  it('returns null while polling', () => {
    const autofix = makeAutofix({isPolling: true});
    const {container} = render(
      <SeerDrawerNextStep
        group={GroupFixture()}
        sections={[makeSection('root_cause')]}
        autofix={autofix}
      />
    );
    expect(container).toBeEmptyDOMElement();
  });

  it('does not render a next-step button while a section is processing', () => {
    const {container} = render(
      <SeerDrawerNextStep
        group={GroupFixture()}
        sections={[makeSection('root_cause', undefined, 'processing')]}
        autofix={makeAutofix({isPolling: true})}
      />
    );

    expect(container).toBeEmptyDOMElement();
  });

  describe('RootCauseNextStep', () => {
    beforeEach(() => {
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/integrations/coding-agents/',
        body: {integrations: []},
      });
      MockApiClient.addMockResponse({
        url: '/projects/org-slug/project-slug/seer/repos/',
        body: [{provider: 'github'}],
      });
    });

    it('returns null when section has no artifacts', () => {
      const autofix = makeAutofix();
      const {container} = render(
        <SeerDrawerNextStep
          group={GroupFixture()}
          sections={[makeSection('root_cause', [])]}
          autofix={autofix}
        />
      );
      expect(container).toBeEmptyDOMElement();
    });

    it('renders prompt and yes button', () => {
      const autofix = makeAutofix();
      render(
        <SeerDrawerNextStep
          group={GroupFixture()}
          sections={[makeSection('root_cause')]}
          autofix={autofix}
        />
      );
      expect(screen.getByText('Are you happy with this root cause?')).toBeInTheDocument();
      expect(screen.getByRole('button', {name: 'No'})).toBeInTheDocument();
      expect(screen.getByRole('button', {name: 'Yes, make a plan'})).toBeInTheDocument();
    });

    describe('code mode', () => {
      function renderCodeMode(
        autofix: ReturnType<typeof makeAutofix>,
        sendMessage: undefined | ((query: string) => void)
      ) {
        return render(
          <AutofixChatProvider sendMessage={sendMessage}>
            <SeerDrawerNextStep
              group={GroupFixture()}
              sections={[makeSection('root_cause')]}
              autofix={autofix}
            />
          </AutofixChatProvider>,
          {organization: codeModeOrganization}
        );
      }

      it('relabels no as Ask Seer and hands the rethink to the agent', async () => {
        const autofix = makeAutofix();
        const sendMessage = jest.fn();
        renderCodeMode(autofix, sendMessage);

        expect(screen.queryByRole('button', {name: 'No'})).not.toBeInTheDocument();
        await userEvent.click(screen.getByRole('button', {name: 'Ask Seer'}));

        expect(sendMessage).toHaveBeenCalledWith('Rethink root cause');

        // The agent takes the question, so no further Autofix step is started
        // and the context textarea never appears.
        expect(autofix.startStep).not.toHaveBeenCalled();
        expect(
          screen.queryByPlaceholderText(
            'Give seer additional context to improve this root cause.'
          )
        ).not.toBeInTheDocument();
      });

      it('still starts the next step on yes', async () => {
        const autofix = makeAutofix();
        const sendMessage = jest.fn();
        renderCodeMode(autofix, sendMessage);

        await userEvent.click(screen.getByRole('button', {name: 'Yes, make a plan'}));

        expect(autofix.startStep).toHaveBeenCalledWith('solution', {runId: 1});
        expect(sendMessage).not.toHaveBeenCalled();
      });

      it('keeps the ordinary buttons when no chat is reachable', async () => {
        const autofix = makeAutofix();
        renderCodeMode(autofix, undefined);

        // Offering "Ask Seer" with nowhere to ask would strand the reader on a
        // step they can neither advance nor redo.
        expect(screen.queryByRole('button', {name: 'Ask Seer'})).not.toBeInTheDocument();
        expect(screen.getByRole('button', {name: 'No'})).toBeInTheDocument();

        await userEvent.click(screen.getByRole('button', {name: 'Yes, make a plan'}));
        expect(autofix.startStep).toHaveBeenCalledWith('solution', {runId: 1});
      });
    });

    it('calls startStep with solution on yes click', async () => {
      const autofix = makeAutofix();
      render(
        <SeerDrawerNextStep
          group={GroupFixture()}
          sections={[makeSection('root_cause')]}
          autofix={autofix}
        />
      );
      await userEvent.click(screen.getByRole('button', {name: 'Yes, make a plan'}));
      expect(autofix.startStep).toHaveBeenCalledWith('solution', {runId: 1});
    });

    it('shows feedback UI on no click', async () => {
      const autofix = makeAutofix();
      render(
        <SeerDrawerNextStep
          group={GroupFixture()}
          sections={[makeSection('root_cause')]}
          autofix={autofix}
        />
      );
      await userEvent.click(screen.getByRole('button', {name: 'No'}));
      expect(screen.getByRole('textbox')).toBeInTheDocument();
      expect(
        screen.getByRole('button', {name: 'Rethink root cause'})
      ).toBeInTheDocument();
      expect(
        screen.getByRole('button', {name: 'Nevermind, make a plan'})
      ).toBeInTheDocument();
    });

    it('calls startStep with root_cause and feedback on rethink click', async () => {
      const autofix = makeAutofix();
      render(
        <SeerDrawerNextStep
          group={GroupFixture()}
          sections={[makeSection('root_cause')]}
          autofix={autofix}
        />
      );
      await userEvent.click(screen.getByRole('button', {name: 'No'}));
      await userEvent.type(screen.getByRole('textbox'), 'Try a different approach');
      await userEvent.click(screen.getByRole('button', {name: 'Rethink root cause'}));
      expect(autofix.startStep).toHaveBeenCalledWith('root_cause', {
        runId: 1,
        userContext: 'Try a different approach',
      });
    });

    it('proceeds like yes on nevermind click', async () => {
      const autofix = makeAutofix();
      render(
        <SeerDrawerNextStep
          group={GroupFixture()}
          sections={[makeSection('root_cause')]}
          autofix={autofix}
        />
      );
      await userEvent.click(screen.getByRole('button', {name: 'No'}));
      await userEvent.click(screen.getByRole('button', {name: 'Nevermind, make a plan'}));
      expect(autofix.startStep).toHaveBeenCalledWith('solution', {runId: 1});
    });

    it('shows coding agent dropdown with Add Integration CTA when no integrations exist', async () => {
      const autofix = makeAutofix();
      render(
        <SeerDrawerNextStep
          group={GroupFixture()}
          sections={[makeSection('root_cause')]}
          autofix={autofix}
        />
      );
      await userEvent.click(
        await screen.findByRole('button', {name: 'More code fix options'})
      );
      const addIntegrationLink = screen.getByRole('button', {name: 'Add Integration'});
      expect(addIntegrationLink).toHaveAttribute(
        'href',
        '/settings/org-slug/integrations/?category=coding%20agent'
      );
    });

    it('shows coding agent dropdown when integrations exist', async () => {
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/integrations/coding-agents/',
        body: {
          integrations: [
            {id: '1', name: 'Copilot', provider: 'github', requires_identity: false},
          ],
        },
      });
      const autofix = makeAutofix();
      render(
        <SeerDrawerNextStep
          group={GroupFixture()}
          sections={[makeSection('root_cause')]}
          autofix={autofix}
        />
      );
      expect(
        await screen.findByRole('button', {name: 'More code fix options'})
      ).toBeInTheDocument();
    });

    it('shows Add Integration link in dropdown footer', async () => {
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/integrations/coding-agents/',
        body: {
          integrations: [
            {id: '1', name: 'Copilot', provider: 'github', requires_identity: false},
          ],
        },
      });
      const autofix = makeAutofix();
      render(
        <SeerDrawerNextStep
          group={GroupFixture()}
          sections={[makeSection('root_cause')]}
          autofix={autofix}
        />
      );
      await userEvent.click(
        await screen.findByRole('button', {name: 'More code fix options'})
      );
      const addIntegrationLink = screen.getByRole('button', {name: 'Add Integration'});
      expect(addIntegrationLink).toHaveAttribute(
        'href',
        '/settings/org-slug/integrations/?category=coding%20agent'
      );
    });

    it('disables the coding agent dropdown when the project only has GitLab repos', async () => {
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/integrations/coding-agents/',
        body: {
          integrations: [
            {id: '1', name: 'Claude', provider: 'claude_code', requires_identity: false},
          ],
        },
      });
      MockApiClient.addMockResponse({
        url: '/projects/org-slug/project-slug/seer/repos/',
        body: [{provider: 'gitlab'}],
      });
      const autofix = makeAutofix();
      render(
        <SeerDrawerNextStep
          group={GroupFixture()}
          sections={[makeSection('root_cause')]}
          autofix={autofix}
        />
      );
      // The dropdown is still rendered, but disabled with an explanatory tooltip.
      const dropdownButton = await screen.findByRole('button', {
        name: 'More code fix options',
      });
      expect(dropdownButton).toHaveAttribute('aria-disabled', 'true');
      await userEvent.hover(dropdownButton);
      expect(
        await screen.findByText(/requires a connected GitHub repository/)
      ).toBeInTheDocument();
    });

    it('disables the coding agent dropdown with repo-connect copy when the project has no repos', async () => {
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/integrations/coding-agents/',
        body: {
          integrations: [
            {id: '1', name: 'Claude', provider: 'claude_code', requires_identity: false},
          ],
        },
      });
      // No repos connected: the backend can't launch a handoff, so disable the dropdown
      // with copy pointing at the actual gap — a connected GitHub repository.
      MockApiClient.addMockResponse({
        url: '/projects/org-slug/project-slug/seer/repos/',
        body: [],
      });
      const autofix = makeAutofix();
      render(
        <SeerDrawerNextStep
          group={GroupFixture()}
          sections={[makeSection('root_cause')]}
          autofix={autofix}
        />
      );
      const dropdownButton = await screen.findByRole('button', {
        name: 'More code fix options',
      });
      expect(dropdownButton).toHaveAttribute('aria-disabled', 'true');
      await userEvent.hover(dropdownButton);
      expect(
        await screen.findByText(
          'Connect a GitHub repository to hand off to a coding agent.'
        )
      ).toBeInTheDocument();
    });

    it('does not expose the coding agent dropdown until every repo page has loaded', async () => {
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/integrations/coding-agents/',
        body: {
          integrations: [
            {id: '1', name: 'Claude', provider: 'claude_code', requires_identity: false},
          ],
        },
      });
      // Page 1 is GitHub-only and advertises another page via the Link header. Gating on
      // the first page alone would briefly expose the dropdown enabled, before the GitLab
      // repo on page 2 (which makes the project non-GitHub-only) has loaded.
      MockApiClient.addMockResponse({
        url: '/projects/org-slug/project-slug/seer/repos/',
        body: [{provider: 'github'}],
        headers: {
          Link:
            '<https://sentry.io>; rel="previous"; results="false"; cursor="0:0:1", ' +
            '<https://sentry.io>; rel="next"; results="true"; cursor="0:20:0"',
        },
      });
      // Page 2 stays in flight (large delay) so we can observe the mid-pagination state:
      // page 1 has resolved, but the full repo list is not yet known.
      const page2Request = MockApiClient.addMockResponse({
        url: '/projects/org-slug/project-slug/seer/repos/',
        body: [{provider: 'gitlab'}],
        match: [MockApiClient.matchQuery({cursor: '0:20:0'})],
        asyncDelay: 100_000,
      });
      const autofix = makeAutofix();
      render(
        <SeerDrawerNextStep
          group={GroupFixture()}
          sections={[makeSection('root_cause')]}
          autofix={autofix}
        />
      );

      // Page 2 is only requested once page 1 resolves and `useFetchAllPages` advances,
      // so this confirms page 1 (GitHub-only) has loaded.
      await waitFor(() => expect(page2Request).toHaveBeenCalled());

      // While page 2 is still loading the dropdown must remain hidden, so it can never
      // render briefly enabled from the partial (GitHub-only) page-1 repo list.
      expect(
        screen.queryByRole('button', {name: 'More code fix options'})
      ).not.toBeInTheDocument();
    });
  });

  describe('SolutionNextStep', () => {
    beforeEach(() => {
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/integrations/coding-agents/',
        body: {integrations: []},
      });
      MockApiClient.addMockResponse({
        url: '/projects/org-slug/project-slug/seer/repos/',
        body: [{provider: 'github'}],
      });
    });
    it('returns null when section has no artifacts', () => {
      const autofix = makeAutofix();
      const {container} = render(
        <SeerDrawerNextStep
          group={GroupFixture()}
          sections={[makeSection('solution', [])]}
          autofix={autofix}
        />
      );
      expect(container).toBeEmptyDOMElement();
    });

    it('renders prompt and yes button', () => {
      const autofix = makeAutofix();
      render(
        <SeerDrawerNextStep
          group={GroupFixture()}
          sections={[makeSection('solution')]}
          autofix={autofix}
        />
      );
      expect(screen.getByText('Are you happy with this plan?')).toBeInTheDocument();
      expect(screen.getByRole('button', {name: 'No'})).toBeInTheDocument();
      expect(
        screen.getByRole('button', {name: 'Yes, write a code fix'})
      ).toBeInTheDocument();
    });

    it('calls startStep with code_changes on yes click', async () => {
      const autofix = makeAutofix();
      render(
        <SeerDrawerNextStep
          group={GroupFixture()}
          sections={[makeSection('solution')]}
          autofix={autofix}
        />
      );
      await userEvent.click(screen.getByRole('button', {name: 'Yes, write a code fix'}));
      expect(autofix.startStep).toHaveBeenCalledWith('code_changes', {runId: 1});
    });

    it('shows feedback UI on no click', async () => {
      const autofix = makeAutofix();
      render(
        <SeerDrawerNextStep
          group={GroupFixture()}
          sections={[makeSection('solution')]}
          autofix={autofix}
        />
      );
      await userEvent.click(screen.getByRole('button', {name: 'No'}));
      expect(screen.getByRole('textbox')).toBeInTheDocument();
      expect(screen.getByRole('button', {name: 'Rethink plan'})).toBeInTheDocument();
      expect(
        screen.getByRole('button', {name: 'Nevermind, write a code fix'})
      ).toBeInTheDocument();
    });

    it('calls startStep with solution and feedback on rethink click', async () => {
      const autofix = makeAutofix();
      render(
        <SeerDrawerNextStep
          group={GroupFixture()}
          sections={[makeSection('solution')]}
          autofix={autofix}
        />
      );
      await userEvent.click(screen.getByRole('button', {name: 'No'}));
      await userEvent.type(screen.getByRole('textbox'), 'Consider edge cases');
      await userEvent.click(screen.getByRole('button', {name: 'Rethink plan'}));
      expect(autofix.startStep).toHaveBeenCalledWith('solution', {
        runId: 1,
        userContext: 'Consider edge cases',
      });
    });

    it('proceeds like yes on nevermind click', async () => {
      const autofix = makeAutofix();
      render(
        <SeerDrawerNextStep
          group={GroupFixture()}
          sections={[makeSection('solution')]}
          autofix={autofix}
        />
      );
      await userEvent.click(screen.getByRole('button', {name: 'No'}));
      await userEvent.click(
        screen.getByRole('button', {name: 'Nevermind, write a code fix'})
      );
      expect(autofix.startStep).toHaveBeenCalledWith('code_changes', {runId: 1});
    });
  });

  describe('CodeChangesNextStep', () => {
    const reposUrl = '/organizations/org-slug/issues/1/autofix/repos/';

    function addRepoPermissionsResponse(
      writeAccess: boolean | boolean[],
      asyncDelay?: Promise<unknown>
    ) {
      const writeAccessByRepo = Array.isArray(writeAccess) ? writeAccess : [writeAccess];

      return MockApiClient.addMockResponse({
        url: reposUrl,
        body: {
          repos: writeAccessByRepo.map(hasWriteAccess => ({
            has_write_access: hasWriteAccess,
            has_read_access: true,
            integration_id: 123,
          })),
        },
        asyncDelay,
      });
    }

    function addGithubIntegrationResponse({
      providerKey = 'github',
      providerName = 'GitHub',
    } = {}) {
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/integrations/123/',
        body: {
          id: '123',
          externalId: '456',
          accountType: 'Organization',
          domainName: 'github.com/test-org',
          provider: {key: providerKey, name: providerName},
        },
      });
    }

    beforeEach(() => {
      MockApiClient.addMockResponse({
        url: reposUrl,
        body: {repos: [{has_write_access: true}]},
      });
    });

    afterEach(() => {
      focusManager.setFocused(undefined);
    });

    it('returns null when section has no artifacts', () => {
      const autofix = makeAutofix();
      const {container} = render(
        <SeerDrawerNextStep
          group={GroupFixture()}
          sections={[makeSection('code_changes', [])]}
          autofix={autofix}
        />
      );
      expect(container).toBeEmptyDOMElement();
    });

    it('renders prompt and yes button', async () => {
      const autofix = makeAutofix();
      render(
        <SeerDrawerNextStep
          group={GroupFixture()}
          sections={[makeSection('code_changes')]}
          autofix={autofix}
        />
      );
      expect(
        await screen.findByText('Are you happy with these code changes?')
      ).toBeInTheDocument();
      expect(screen.getByRole('button', {name: 'No'})).toBeInTheDocument();
      expect(screen.getByRole('button', {name: 'Yes, draft a PR'})).toBeInTheDocument();
    });

    it('calls createPR on yes click', async () => {
      const autofix = makeAutofix();
      render(
        <SeerDrawerNextStep
          group={GroupFixture()}
          sections={[makeSection('code_changes')]}
          autofix={autofix}
        />
      );
      await userEvent.click(await screen.findByRole('button', {name: 'Yes, draft a PR'}));
      expect(autofix.createPR).toHaveBeenCalledWith(1);
    });

    it('disables drafting a PR when Sentry can only read the repo', async () => {
      addRepoPermissionsResponse(false);
      addGithubIntegrationResponse({providerKey: 'bitbucket', providerName: 'Bitbucket'});
      const autofix = makeAutofix();
      render(
        <SeerDrawerNextStep
          group={GroupFixture()}
          sections={[makeSection('code_changes')]}
          autofix={autofix}
        />
      );

      const button = await screen.findByRole('button', {name: 'Yes, draft a PR'});
      expect(button).toHaveAttribute('aria-disabled', 'true');
      await userEvent.hover(button);
      expect(
        await screen.findByText(
          "Seer can't open a PR because Sentry can only read this repository."
        )
      ).toBeInTheDocument();
      await userEvent.click(button);
      expect(autofix.createPR).not.toHaveBeenCalled();
    });

    it('keeps the write-access gate in code mode', async () => {
      addRepoPermissionsResponse(false);
      addGithubIntegrationResponse();
      const autofix = makeAutofix();
      const sendMessage = jest.fn();

      // "Yes" opens a pull request in code mode too, so missing write access
      // still needs the permissions check in front of it.
      render(
        <AutofixChatProvider sendMessage={sendMessage}>
          <SeerDrawerNextStep
            group={GroupFixture()}
            sections={[makeSection('code_changes')]}
            autofix={autofix}
          />
        </AutofixChatProvider>,
        {organization: codeModeOrganization}
      );

      expect(
        await screen.findByRole('button', {name: 'Yes, view GitHub permissions'})
      ).toBeInTheDocument();
      expect(
        screen.queryByRole('button', {name: 'Yes, draft a PR'})
      ).not.toBeInTheDocument();
      expect(autofix.createPR).not.toHaveBeenCalled();
      expect(sendMessage).not.toHaveBeenCalled();
    });

    it('checks provider permissions on refocus and proceeds when access is granted', async () => {
      addRepoPermissionsResponse(false);
      addGithubIntegrationResponse({
        providerKey: 'github_enterprise',
        providerName: 'GitHub Enterprise',
      });
      const autofix = makeAutofix();
      render(
        <SeerDrawerNextStep
          group={GroupFixture()}
          sections={[makeSection('code_changes')]}
          autofix={autofix}
        />
      );

      await userEvent.click(
        await screen.findByRole('button', {
          name: 'Yes, view GitHub Enterprise permissions',
        })
      );
      act(() => focusManager.setFocused(false));

      let resolvePermissionsRequest!: () => void;
      const permissionsRequestDelay = new Promise<void>(resolve => {
        resolvePermissionsRequest = resolve;
      });
      const permissionsRequest = addRepoPermissionsResponse(
        true,
        permissionsRequestDelay
      );

      act(() => focusManager.setFocused(true));

      const checkingButton = screen.getByRole('button', {
        name: 'Checking GitHub Enterprise permissions',
      });
      expect(checkingButton).toHaveAttribute('aria-busy', 'true');
      expect(permissionsRequest).toHaveBeenCalledTimes(1);

      resolvePermissionsRequest();

      expect(
        await screen.findByRole('button', {name: 'Yes, draft a PR'})
      ).toBeInTheDocument();
    });

    it('offers a retry when the permission check fails', async () => {
      addRepoPermissionsResponse(false);
      addGithubIntegrationResponse();
      render(
        <SeerDrawerNextStep
          group={GroupFixture()}
          sections={[makeSection('code_changes')]}
          autofix={makeAutofix()}
        />
      );

      await userEvent.click(
        await screen.findByRole('button', {name: 'Yes, view GitHub permissions'})
      );
      act(() => focusManager.setFocused(false));
      const permissionsRequest = MockApiClient.addMockResponse({
        url: reposUrl,
        statusCode: 500,
        body: {detail: 'Internal Error'},
      });

      act(() => focusManager.setFocused(true));

      await waitFor(() => expect(permissionsRequest).toHaveBeenCalledTimes(1));
      expect(
        await screen.findByRole('button', {name: 'Check access again'})
      ).toBeInTheDocument();
    });

    it('requires write access to every repository in the integration', async () => {
      addRepoPermissionsResponse([false, false]);
      addGithubIntegrationResponse();
      render(
        <SeerDrawerNextStep
          group={GroupFixture()}
          sections={[makeSection('code_changes')]}
          autofix={makeAutofix()}
        />
      );

      await userEvent.click(
        await screen.findByRole('button', {name: 'Yes, view GitHub permissions'})
      );
      act(() => focusManager.setFocused(false));
      const permissionsRequest = addRepoPermissionsResponse([true, false]);

      act(() => focusManager.setFocused(true));

      await waitFor(() => expect(permissionsRequest).toHaveBeenCalledTimes(1));
      expect(
        await screen.findByRole('button', {name: 'Check access again'})
      ).toBeInTheDocument();
    });

    it('cancels the pending permission check when switching to feedback', async () => {
      addRepoPermissionsResponse(false);
      addGithubIntegrationResponse();
      render(
        <SeerDrawerNextStep
          group={GroupFixture()}
          sections={[makeSection('code_changes')]}
          autofix={makeAutofix()}
        />
      );

      await userEvent.click(
        await screen.findByRole('button', {name: 'Yes, view GitHub permissions'})
      );
      const permissionsRequest = addRepoPermissionsResponse(true);
      act(() => focusManager.setFocused(true));
      expect(permissionsRequest).not.toHaveBeenCalled();

      await userEvent.click(screen.getByRole('button', {name: 'No'}));
      await userEvent.type(screen.getByRole('textbox'), 'Keep this feedback');

      act(() => focusManager.setFocused(false));
      act(() => focusManager.setFocused(true));

      expect(permissionsRequest).not.toHaveBeenCalled();
      expect(screen.getByRole('textbox')).toHaveValue('Keep this feedback');
    });

    it('preserves feedback when write access is granted', async () => {
      addRepoPermissionsResponse(false);
      addGithubIntegrationResponse();
      render(
        <SeerDrawerNextStep
          group={GroupFixture()}
          sections={[makeSection('code_changes')]}
          autofix={makeAutofix()}
        />
      );

      await userEvent.click(await screen.findByRole('button', {name: 'No'}));
      await userEvent.type(screen.getByRole('textbox'), 'Keep this feedback');
      await userEvent.click(
        screen.getByRole('button', {name: 'View GitHub permissions'})
      );
      act(() => focusManager.setFocused(false));
      const permissionsRequest = addRepoPermissionsResponse(true);

      act(() => focusManager.setFocused(true));

      await waitFor(() => expect(permissionsRequest).toHaveBeenCalledTimes(1));
      expect(
        await screen.findByRole('button', {name: 'Nevermind, draft a PR'})
      ).toBeInTheDocument();
      expect(screen.getByRole('textbox')).toHaveValue('Keep this feedback');
    });

    it('rechecks after revisiting permissions and supports a manual retry', async () => {
      addRepoPermissionsResponse(false);
      addGithubIntegrationResponse();
      const autofix = makeAutofix();
      render(
        <SeerDrawerNextStep
          group={GroupFixture()}
          sections={[makeSection('code_changes')]}
          autofix={autofix}
        />
      );

      await userEvent.click(
        await screen.findByRole('button', {name: 'Yes, view GitHub permissions'})
      );
      act(() => focusManager.setFocused(false));
      const refocusRequest = addRepoPermissionsResponse(false);

      act(() => focusManager.setFocused(true));
      await waitFor(() => expect(refocusRequest).toHaveBeenCalledTimes(1));
      expect(
        await screen.findByRole('button', {name: 'Check access again'})
      ).toBeInTheDocument();
      expect(
        screen.getByRole('link', {name: 'View GitHub permissions'})
      ).toBeInTheDocument();
      expect(
        screen.queryByRole('button', {name: 'Yes, view GitHub permissions'})
      ).not.toBeInTheDocument();

      act(() => {
        focusManager.setFocused(false);
        focusManager.setFocused(true);
      });
      expect(refocusRequest).toHaveBeenCalledTimes(1);

      const retryLinkRequest = addRepoPermissionsResponse(false);
      await userEvent.click(screen.getByRole('link', {name: 'View GitHub permissions'}));
      act(() => focusManager.setFocused(false));
      act(() => focusManager.setFocused(true));
      await waitFor(() => expect(retryLinkRequest).toHaveBeenCalledTimes(1));

      const retryRequest = addRepoPermissionsResponse(true);
      await userEvent.click(
        await screen.findByRole('button', {name: 'Check access again'})
      );

      expect(retryRequest).toHaveBeenCalledTimes(1);
      expect(
        await screen.findByRole('button', {name: 'Yes, draft a PR'})
      ).toBeInTheDocument();
    });

    it('shows feedback UI on no click', async () => {
      const autofix = makeAutofix();
      render(
        <SeerDrawerNextStep
          group={GroupFixture()}
          sections={[makeSection('code_changes')]}
          autofix={autofix}
        />
      );
      await userEvent.click(await screen.findByRole('button', {name: 'No'}));
      expect(screen.getByRole('textbox')).toBeInTheDocument();
      expect(
        screen.getByRole('button', {name: 'Rethink code changes'})
      ).toBeInTheDocument();
      expect(
        screen.getByRole('button', {name: 'Nevermind, draft a PR'})
      ).toBeInTheDocument();
    });

    it('calls startStep with code_changes and feedback on rethink click', async () => {
      const autofix = makeAutofix();
      render(
        <SeerDrawerNextStep
          group={GroupFixture()}
          sections={[makeSection('code_changes')]}
          autofix={autofix}
        />
      );
      await userEvent.click(await screen.findByRole('button', {name: 'No'}));
      await userEvent.type(screen.getByRole('textbox'), 'Fix the error handling');
      await userEvent.click(screen.getByRole('button', {name: 'Rethink code changes'}));
      expect(autofix.startStep).toHaveBeenCalledWith('code_changes', {
        runId: 1,
        userContext: 'Fix the error handling',
      });
    });

    it('proceeds like yes on nevermind click', async () => {
      const autofix = makeAutofix();
      render(
        <SeerDrawerNextStep
          group={GroupFixture()}
          sections={[makeSection('code_changes')]}
          autofix={autofix}
        />
      );
      await userEvent.click(await screen.findByRole('button', {name: 'No'}));
      await userEvent.click(screen.getByRole('button', {name: 'Nevermind, draft a PR'}));
      expect(autofix.createPR).toHaveBeenCalledWith(1);
    });

    it('does not show coding agent dropdown', async () => {
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/integrations/coding-agents/',
        body: {
          integrations: [
            {id: '1', name: 'Copilot', provider: 'github', requires_identity: false},
          ],
        },
      });
      const autofix = makeAutofix();
      render(
        <SeerDrawerNextStep
          group={GroupFixture()}
          sections={[makeSection('code_changes')]}
          autofix={autofix}
        />
      );
      await screen.findByText('Are you happy with these code changes?');
      expect(
        screen.queryByRole('button', {name: 'More code fix options'})
      ).not.toBeInTheDocument();
    });
  });

  describe('PullRequestNextStep', () => {
    function makePrIterationAutofix(
      overrides: Partial<ReturnType<typeof useExplorerAutofix>> = {}
    ) {
      return makeAutofix({runState: {run_id: 1, blocks: []} as any, ...overrides});
    }

    beforeEach(() => {
      jest.mocked(trackAnalytics).mockClear();
    });

    it('does not show a next step when PR creation failed', () => {
      const autofix = makePrIterationAutofix({
        runState: {
          run_id: 1,
          blocks: [],
          status: 'completed',
          updated_at: '2026-01-01T00:00:00Z',
          repo_pr_states: {
            'org/repo': {
              repo_name: 'org/repo',
              branch_name: null,
              commit_sha: null,
              pr_creation_error: 'Failed to create pull request',
              pr_creation_status: 'error',
              pr_id: null,
              pr_number: null,
              pr_url: null,
              title: null,
            },
          },
        } as any,
      });
      const {container} = render(
        <SeerDrawerNextStep
          group={GroupFixture()}
          sections={[makeSection('code_changes'), makeSection('pull_request')]}
          autofix={autofix}
        />
      );
      expect(container).toBeEmptyDOMElement();
    });

    it('keeps the feedback form visible while a run is polling', () => {
      render(
        <SeerDrawerNextStep
          group={GroupFixture()}
          sections={[makeSection('pull_request')]}
          autofix={makePrIterationAutofix({isPolling: true})}
        />
      );
      expect(
        screen.getByText('Anything else you want to see on your PR?')
      ).toBeInTheDocument();
      expect(screen.getByRole('textbox')).toBeInTheDocument();
    });

    it('renders the feedback prompt, textarea, and submit button', () => {
      render(
        <SeerDrawerNextStep
          group={GroupFixture()}
          sections={[makeSection('pull_request')]}
          autofix={makePrIterationAutofix()}
        />
      );
      expect(
        screen.getByText('Anything else you want to see on your PR?')
      ).toBeInTheDocument();
      expect(screen.getByRole('textbox')).toBeInTheDocument();
      expect(screen.getByRole('button', {name: 'Submit'})).toBeDisabled();
    });

    it('submits feedback via startStep and tracks analytics', async () => {
      const autofix = makePrIterationAutofix();
      render(
        <SeerDrawerNextStep
          group={GroupFixture({id: '123'})}
          sections={[makeSection('pull_request')]}
          autofix={autofix}
        />
      );

      await userEvent.type(screen.getByRole('textbox'), 'Add a test for this');
      await userEvent.click(screen.getByRole('button', {name: 'Submit'}));

      expect(autofix.startStep).toHaveBeenCalledWith('pr_iteration', {
        runId: 1,
        userContext: 'Add a test for this',
      });
      expect(trackAnalytics).toHaveBeenCalledWith(
        'autofix.pr_iteration.feedback',
        expect.objectContaining({group_id: '123', mode: 'explorer'})
      );
    });

    it('submits on Enter but not on Shift+Enter', async () => {
      const autofix = makePrIterationAutofix();
      render(
        <SeerDrawerNextStep
          group={GroupFixture()}
          sections={[makeSection('pull_request')]}
          autofix={autofix}
        />
      );

      const textbox = screen.getByRole('textbox');
      await userEvent.type(textbox, 'first line{Shift>}{Enter}{/Shift}');
      expect(autofix.startStep).not.toHaveBeenCalled();

      await userEvent.type(textbox, '{Enter}');
      expect(autofix.startStep).toHaveBeenCalledWith(
        'pr_iteration',
        expect.objectContaining({userContext: expect.stringContaining('first line')})
      );
    });

    it('does not submit when feedback is empty', async () => {
      const autofix = makePrIterationAutofix();
      render(
        <SeerDrawerNextStep
          group={GroupFixture()}
          sections={[makeSection('pull_request')]}
          autofix={autofix}
        />
      );

      await userEvent.type(screen.getByRole('textbox'), '{Enter}');
      expect(autofix.startStep).not.toHaveBeenCalled();
    });
  });

  describe('out of Seer credits', () => {
    const creditCheckUrl = '/organizations/org-slug/seer/credit-check/';
    const creditCheckOrganization = OrganizationFixture({
      features: ['token-billed-seer-enabled'],
    });

    function mockCreditCheck(operation: string, hasEnoughCredits = false) {
      return MockApiClient.addMockResponse({
        url: creditCheckUrl,
        match: [MockApiClient.matchQuery({operation})],
        body: {hasEnoughCredits},
      });
    }

    /**
     * Renders, then waits for the check to answer. What a check disables is also
     * disabled while it's in flight, so asserting before the answer proves
     * nothing about the answer.
     */
    async function renderAndWaitForCheck(
      ui: React.ReactElement,
      {
        operation,
        organization = creditCheckOrganization,
      }: {operation: SeerCreditOperation; organization?: Organization}
    ) {
      const queryClient = makeTestQueryClient();
      render(<QueryClientProvider client={queryClient}>{ui}</QueryClientProvider>, {
        organization,
      });
      await waitFor(() =>
        expect(
          queryClient.getQueryState(
            seerCreditCheckApiOptions(organization, operation).queryKey
          )?.status
        ).toBe('success')
      );
    }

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
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/issues/1/autofix/repos/',
        body: {repos: [{has_write_access: true}]},
      });
    });

    it.each([
      ['root_cause', 'autofix_solution', 'Yes, make a plan'],
      ['solution', 'autofix_code_changes', 'Yes, write a code fix'],
      ['code_changes', 'autofix_open_pr', 'Yes, draft a PR'],
    ])(
      'keeps the next step after %s on screen but disabled when %s is unaffordable',
      async (step, operation, yesLabel) => {
        const creditCheck = mockCreditCheck(operation);

        render(
          <SeerDrawerNextStep
            group={GroupFixture()}
            sections={[makeSection(step)]}
            autofix={makeAutofix()}
          />,
          {organization: creditCheckOrganization}
        );

        await waitFor(() => expect(creditCheck).toHaveBeenCalledTimes(1));
        expect(await screen.findByRole('button', {name: yesLabel})).toBeDisabled();
        expect(screen.getByRole('button', {name: 'No'})).toBeDisabled();
        // The surrounding drawer or tab shows the alert, never the prompt.
        expect(screen.queryByTestId('seer-out-of-credits-cta')).not.toBeInTheDocument();
      }
    );

    it('holds the next step disabled while the check is in flight', async () => {
      MockApiClient.addMockResponse({
        url: creditCheckUrl,
        body: {hasEnoughCredits: true},
        asyncDelay: new Promise(() => {}),
      });

      render(
        <SeerDrawerNextStep
          group={GroupFixture()}
          sections={[makeSection('root_cause')]}
          autofix={makeAutofix()}
        />,
        {organization: creditCheckOrganization}
      );

      expect(screen.getByRole('button', {name: 'Yes, make a plan'})).toBeDisabled();
      expect(screen.getByRole('button', {name: 'No'})).toBeDisabled();
      expect(
        await screen.findByRole('button', {name: 'More code fix options'})
      ).toBeDisabled();
    });

    it('disables the coding agent hand-off when the step is unaffordable', async () => {
      mockCreditCheck('autofix_solution');

      await renderAndWaitForCheck(
        <SeerDrawerNextStep
          group={GroupFixture()}
          sections={[makeSection('root_cause')]}
          autofix={makeAutofix()}
        />,
        {operation: 'autofix_solution'}
      );

      expect(screen.getByRole('button', {name: 'Yes, make a plan'})).toBeDisabled();
      expect(
        await screen.findByRole('button', {name: 'More code fix options'})
      ).toBeDisabled();
    });

    it('disables Ask Seer in code mode', async () => {
      mockCreditCheck('autofix_solution');

      await renderAndWaitForCheck(
        <AutofixChatProvider sendMessage={jest.fn()}>
          <SeerDrawerNextStep
            group={GroupFixture()}
            sections={[makeSection('root_cause')]}
            autofix={makeAutofix()}
          />
        </AutofixChatProvider>,
        {
          operation: 'autofix_solution',
          organization: OrganizationFixture({
            ...codeModeOrganization,
            features: [...codeModeOrganization.features, 'token-billed-seer-enabled'],
          }),
        }
      );

      expect(screen.getByRole('button', {name: 'Yes, make a plan'})).toBeDisabled();
      expect(screen.getByRole('button', {name: 'Ask Seer'})).toBeDisabled();
    });

    it('enables the next step when the org can afford it', async () => {
      mockCreditCheck('autofix_solution', true);

      render(
        <SeerDrawerNextStep
          group={GroupFixture()}
          sections={[makeSection('root_cause')]}
          autofix={makeAutofix()}
        />,
        {organization: creditCheckOrganization}
      );

      await waitFor(() =>
        expect(screen.getByRole('button', {name: 'Yes, make a plan'})).toBeEnabled()
      );
      expect(screen.getByRole('button', {name: 'No'})).toBeEnabled();
    });

    it('disables the PR feedback form', async () => {
      mockCreditCheck('autofix_pr_iteration');

      await renderAndWaitForCheck(
        <SeerDrawerNextStep
          group={GroupFixture()}
          sections={[makeSection('pull_request')]}
          autofix={makeAutofix({runState: {run_id: 1, blocks: []} as any})}
        />,
        {operation: 'autofix_pr_iteration'}
      );

      // Submit is disabled anyway while the form is empty; the text box isn't.
      expect(screen.getByRole('textbox')).toBeDisabled();
    });

    it('does not check credits for a step that is not offered', () => {
      const creditCheck = MockApiClient.addMockResponse({
        url: creditCheckUrl,
        body: {hasEnoughCredits: false},
      });

      render(
        <SeerDrawerNextStep
          group={GroupFixture()}
          sections={[makeSection('root_cause', [])]}
          autofix={makeAutofix()}
        />,
        {organization: creditCheckOrganization}
      );

      expect(creditCheck).not.toHaveBeenCalled();
    });
  });
});
