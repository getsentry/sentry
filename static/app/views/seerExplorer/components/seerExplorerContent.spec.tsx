import {Fragment, useEffect, useState} from 'react';
import {Outlet} from 'react-router';
import {QueryClientProvider, type QueryClient} from '@tanstack/react-query';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {OrganizationIntegrationsFixture} from 'sentry-fixture/organizationIntegrations';
import {PageFiltersFixture} from 'sentry-fixture/pageFilters';
import {ProjectFixture} from 'sentry-fixture/project';
import {SeerModelsFixture} from 'sentry-fixture/seerModels';
import {UserFixture} from 'sentry-fixture/user';

import {makeTestQueryClient} from 'sentry-test/queryClient';
import {
  act,
  cleanup,
  isInaccessible,
  render,
  screen,
  userEvent,
  waitFor,
  within,
} from 'sentry-test/reactTestingLibrary';

import {PictureInPictureProvider} from '@sentry/scraps/pictureInPicture';

import {PageFiltersStore} from 'sentry/components/pageFilters/store';
import type {SeerOutOfCreditsCtaProps} from 'sentry/components/seer/outOfCredits/seerOutOfCreditsCta';
import {registerOverride} from 'sentry/overrideRegistry';
import {ConfigStore} from 'sentry/stores/configStore';
import {ProjectsStore} from 'sentry/stores/projectsStore';
import type {Organization} from 'sentry/types/organization';
import type {SeerExplorerChatReferrer} from 'sentry/types/seerExplorer';
import * as analytics from 'sentry/utils/analytics';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {
  seerCreditCheckApiOptions,
  type SeerCreditDenialReason,
} from 'sentry/utils/seer/useSeerCreditCheck';
import InvestigationDetailView from 'sentry/views/investigations/detail';
import {
  InvestigationBlockFixture,
  InvestigationDetailFixture,
} from 'sentry/views/investigations/fixtures';
import {useLLMContext} from 'sentry/views/seerExplorer/contexts/llmContext';
import {registerLLMContext} from 'sentry/views/seerExplorer/contexts/registerLLMContext';
import * as useSeerExplorerModule from 'sentry/views/seerExplorer/hooks/useSeerExplorer';
import {
  SeerExplorerChatStateProvider,
  useSeerExplorerChatDispatch,
} from 'sentry/views/seerExplorer/seerExplorerChatStateContext';
import {SeerExplorerSessionsProvider} from 'sentry/views/seerExplorer/seerExplorerSessionContext';
import * as seerExplorerUtils from 'sentry/views/seerExplorer/utils';

import {INPUT_STORAGE_KEY_PREFIX, SeerExplorerContent} from './seerExplorerContent';

const mockGetPageReferrer = jest.fn().mockReturnValue('/issues/');

/**
 * Mocks the organization's Slack integrations and loads them into a fresh query client, so the
 * panel's first render already knows whether Slack is installed.
 */
async function prefetchSlackIntegrations(
  organization: Organization,
  integrations: Array<ReturnType<typeof OrganizationIntegrationsFixture>>
) {
  MockApiClient.addMockResponse({
    url: `/organizations/${organization.slug}/integrations/`,
    method: 'GET',
    body: integrations,
  });
  const queryClient = makeTestQueryClient();
  await queryClient.fetchQuery(
    apiOptions.as<typeof integrations>()(
      '/organizations/$organizationIdOrSlug/integrations/',
      {
        path: {organizationIdOrSlug: organization.slug},
        query: {providerKey: 'slack', includeConfig: 0},
        staleTime: 0,
      }
    )
  );
  return queryClient;
}

async function getSeerExplorerInput() {
  const editor = await screen.findByRole('combobox', {name: 'Ask Seer a question'});
  // user-event does not yet recognize contenteditable="plaintext-only".
  editor.setAttribute('contenteditable', 'true');
  return editor;
}

const defaultHookReturn: ReturnType<typeof useSeerExplorerModule.useSeerExplorer> = {
  sessionData: null,
  hasLoadedSession: true,
  featureId: null,
  billingFeature: 1,
  ownerOnly: true,
  isBusy: false,
  isError: false,
  hasSessionLoadError: false,
  errorStatusCode: undefined,
  isTimedOut: false,
  runId: null,
  hasSentInterrupt: false,
  sendMessage: jest.fn(),
  requestError: null,
  switchToRun: jest.fn(),
  startNewSession: jest.fn(),
  interruptRun: jest.fn(),
  respondToUserInput: jest.fn(),
  chatModelSelection: null,
};

describe('SeerExplorerContent', () => {
  const organization = OrganizationFixture({
    openMembership: true,
    features: ['seer-explorer'],
    hideAiFeatures: false,
  });

  beforeEach(() => {
    MockApiClient.clearMockResponses();
    sessionStorage.clear();
    jest.clearAllMocks();
    ConfigStore.set('user', UserFixture());

    // The header collapses its actions into an overflow menu on narrow
    // containers (resolved via `useContainerBreakpoint`, which measures
    // `clientWidth` — an accessor on Element.prototype). Fake a wide container
    // so the expanded header — with its inline pop-out/dock buttons — renders
    // for these tests. The spy is undone by `jest.restoreAllMocks()` below.
    jest.spyOn(Element.prototype, 'clientWidth', 'get').mockReturnValue(800);

    jest
      .spyOn(useSeerExplorerModule, 'useSeerExplorer')
      .mockReturnValue(defaultHookReturn);

    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/seer/runs/`,
      method: 'GET',
      body: [],
    });

    // Slack integration lookup that drives the reinstall nudge.
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/integrations/`,
      method: 'GET',
      body: [],
    });
  });

  afterEach(() => {
    jest.restoreAllMocks();
  });

  describe('Show thinking', () => {
    it('renders thinking traces', async () => {
      const codeModeOrganization = OrganizationFixture({
        openMembership: true,
        features: ['seer-explorer'],
        hideAiFeatures: false,
      });

      jest.spyOn(useSeerExplorerModule, 'useSeerExplorer').mockReturnValue({
        ...defaultHookReturn,
        sessionData: {
          blocks: [
            {
              id: 'msg-1',
              message: {role: 'user', content: 'What is this error?'},
              timestamp: '2024-01-01T00:00:00Z',
              loading: false,
            },
            {
              id: 'tool-1',
              message: {
                role: 'tool_use',
                content: null,
                thinking_content: 'Let me search for issues...',
                tool_calls: [
                  {
                    id: 'call-1',
                    function: 'telemetry_live_search',
                    args: '{"question":"errors"}',
                  },
                ],
              },
              timestamp: '2024-01-01T00:01:00Z',
              loading: false,
              tool_results: [
                {
                  tool_call_id: 'call-1',
                  tool_call_function: 'telemetry_live_search',
                  content: '{}',
                },
              ],
              tool_links: [{kind: 'telemetry_live_search', params: {}}],
            },
            {
              id: 'msg-2',
              message: {role: 'assistant', content: 'This is a null pointer exception.'},
              timestamp: '2024-01-01T00:02:00Z',
              loading: false,
            },
          ],
          status: 'completed',
          updated_at: '2024-01-01T00:02:00Z',
        },
      });

      render(
        <PictureInPictureProvider>
          <SeerExplorerSessionsProvider>
            <SeerExplorerContent
              getPageReferrer={mockGetPageReferrer}
              onClose={() => {}}
            />
          </SeerExplorerSessionsProvider>
        </PictureInPictureProvider>,
        {organization: codeModeOrganization}
      );

      await userEvent.click(
        await screen.findByRole('button', {name: /See thinking and tool calls/})
      );

      expect(screen.getByText('Let me search for issues...')).toBeVisible();
      expect(
        screen.queryByRole('button', {name: 'Seer settings'})
      ).not.toBeInTheDocument();
    });
  });

  describe('Response durations', () => {
    function mockRun(runId: number, start: string, end: string) {
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/seer/explorer-chat/${runId}/`,
        method: 'GET',
        body: {
          session: {
            run_id: runId,
            status: 'completed',
            updated_at: end,
            blocks: [
              {
                id: `user-${runId}`,
                message: {role: 'user', content: `Question ${runId}`},
                timestamp: start,
                loading: false,
              },
              {
                id: `tool-${runId}`,
                message: {
                  role: 'tool_use',
                  content: null,
                  thinking_content: 'Let me look.',
                },
                timestamp: start,
                loading: false,
              },
              {
                id: `answer-${runId}`,
                message: {role: 'assistant', content: `Answer ${runId}`},
                timestamp: end,
                loading: false,
              },
            ],
          },
        },
      });
    }

    function RunSwitcher() {
      const dispatch = useSeerExplorerChatDispatch();
      return [1, 2].map(runId => (
        <button
          key={runId}
          onClick={() => dispatch({type: 'set run id', payload: runId})}
        >{`Open run ${runId}`}</button>
      ));
    }

    function renderContent() {
      return render(
        <PictureInPictureProvider>
          <SeerExplorerSessionsProvider>
            <RunSwitcher />
            <SeerExplorerContent
              getPageReferrer={mockGetPageReferrer}
              onClose={() => {}}
            />
          </SeerExplorerSessionsProvider>
        </PictureInPictureProvider>,
        {organization, additionalWrapper: SeerExplorerChatStateProvider}
      );
    }

    beforeEach(() => {
      jest.mocked(useSeerExplorerModule.useSeerExplorer).mockRestore();
    });

    it("shows each chat's own duration when switching between loaded chats", async () => {
      mockRun(1, '2024-01-01T00:00:00Z', '2024-01-01T00:00:05Z');
      mockRun(2, '2024-01-01T10:00:00Z', '2024-01-01T10:00:07Z');
      renderContent();

      await userEvent.click(screen.getByRole('button', {name: 'Open run 1'}));
      expect(await screen.findByText('Answer 1')).toBeInTheDocument();
      expect(screen.getByText('5.0s')).toBeInTheDocument();

      await userEvent.click(screen.getByRole('button', {name: 'Open run 2'}));
      expect(await screen.findByText('Answer 2')).toBeInTheDocument();
      expect(screen.getByText('7.0s')).toBeInTheDocument();

      // Both chats are cached now, so this swaps the blocks without an empty state between.
      await userEvent.click(screen.getByRole('button', {name: 'Open run 1'}));
      expect(await screen.findByText('Answer 1')).toBeInTheDocument();
      expect(screen.getByText('5.0s')).toBeInTheDocument();

      await userEvent.click(screen.getByRole('button', {name: 'Open run 2'}));
      expect(await screen.findByText('Answer 2')).toBeInTheDocument();
      expect(screen.getByText('7.0s')).toBeInTheDocument();
    });

    it('keeps the response mounted when a new chat gets its run id', async () => {
      const postMock = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/seer/explorer-chat/`,
        method: 'POST',
        body: {run_id: 1},
        asyncDelay: 50,
      });
      mockRun(1, '2024-01-01T00:00:00Z', '2024-01-01T00:00:05Z');
      renderContent();

      await userEvent.type(await getSeerExplorerInput(), 'Question 1');
      await userEvent.keyboard('{Enter}');
      await waitFor(() => expect(postMock).toHaveBeenCalled());
      const pendingResponse = screen.getByRole('button', {name: /^Thinking/});

      expect(await screen.findByText('Answer 1')).toBeInTheDocument();
      expect(pendingResponse).toBeInTheDocument();
    });
  });

  describe('Empty State', () => {
    it('renders the drawer root element', async () => {
      render(
        <PictureInPictureProvider>
          <SeerExplorerSessionsProvider>
            <SeerExplorerContent
              getPageReferrer={mockGetPageReferrer}
              onClose={() => {}}
            />
          </SeerExplorerSessionsProvider>
        </PictureInPictureProvider>,
        {organization}
      );
      await screen.findByTestId('seer-explorer-input');
      expect(document.querySelector('[data-seer-explorer-root]')).toBeInTheDocument();
    });

    it('shows empty state when no messages exist', async () => {
      render(
        <PictureInPictureProvider>
          <SeerExplorerSessionsProvider>
            <SeerExplorerContent
              getPageReferrer={mockGetPageReferrer}
              onClose={() => {}}
            />
          </SeerExplorerSessionsProvider>
        </PictureInPictureProvider>,
        {organization}
      );
      expect(
        await screen.findByText('Ask Seer anything about your application.')
      ).toBeInTheDocument();
    });

    it('shows input', async () => {
      render(
        <PictureInPictureProvider>
          <SeerExplorerSessionsProvider>
            <SeerExplorerContent
              getPageReferrer={mockGetPageReferrer}
              onClose={() => {}}
            />
          </SeerExplorerSessionsProvider>
        </PictureInPictureProvider>,
        {organization}
      );
      expect(await screen.findByTestId('seer-explorer-input')).toHaveAttribute(
        'data-placeholder',
        'Ask Seer a question, or press / for commands.'
      );
    });

    it('sends the suggested question when a suggestion button is clicked', async () => {
      const sendMessage = jest.fn();
      jest
        .spyOn(useSeerExplorerModule, 'useSeerExplorer')
        .mockReturnValue({...defaultHookReturn, sendMessage});

      render(
        <PictureInPictureProvider>
          <SeerExplorerSessionsProvider>
            <SeerExplorerContent
              getPageReferrer={mockGetPageReferrer}
              onClose={() => {}}
            />
          </SeerExplorerSessionsProvider>
        </PictureInPictureProvider>,
        {organization}
      );

      const suggestion = await screen.findByRole('button', {
        name: 'Which of my open issues are getting worse, not better?',
      });
      await userEvent.click(suggestion);

      expect(sendMessage).toHaveBeenCalledWith(
        'Which of my open issues are getting worse, not better?'
      );
    });

    it('shows error state when isError is true', async () => {
      jest
        .spyOn(useSeerExplorerModule, 'useSeerExplorer')
        .mockReturnValue({
          ...defaultHookReturn,
          runId: 123,
          isError: true,
          errorStatusCode: undefined,
        });

      render(
        <PictureInPictureProvider>
          <SeerExplorerSessionsProvider>
            <SeerExplorerContent
              getPageReferrer={mockGetPageReferrer}
              onClose={() => {}}
            />
          </SeerExplorerSessionsProvider>
        </PictureInPictureProvider>,
        {organization}
      );

      expect(
        await screen.findByText('There was a problem loading the conversation.')
      ).toBeInTheDocument();
    });

    it('shows 404-specific error message', async () => {
      jest
        .spyOn(useSeerExplorerModule, 'useSeerExplorer')
        .mockReturnValue({
          ...defaultHookReturn,
          runId: 123,
          isError: true,
          errorStatusCode: 404,
        });

      render(
        <PictureInPictureProvider>
          <SeerExplorerSessionsProvider>
            <SeerExplorerContent
              getPageReferrer={mockGetPageReferrer}
              onClose={() => {}}
            />
          </SeerExplorerSessionsProvider>
        </PictureInPictureProvider>,
        {organization}
      );

      expect(
        await screen.findByText(/Session not found \(run_id=123\)./)
      ).toBeInTheDocument();
      expect(screen.queryByText(/404/)).not.toBeInTheDocument();
    });

    it('shows generic error message when for non-404 errors', async () => {
      jest
        .spyOn(useSeerExplorerModule, 'useSeerExplorer')
        .mockReturnValue({
          ...defaultHookReturn,
          runId: 123,
          isError: true,
          errorStatusCode: 444,
          hasLoadedSession: false,
        });

      render(
        <PictureInPictureProvider>
          <SeerExplorerSessionsProvider>
            <SeerExplorerContent
              getPageReferrer={mockGetPageReferrer}
              onClose={() => {}}
            />
          </SeerExplorerSessionsProvider>
        </PictureInPictureProvider>,
        {organization}
      );

      expect(
        await screen.findByText('There was a problem loading the conversation.')
      ).toBeInTheDocument();
      expect(screen.queryByText(/444/)).not.toBeInTheDocument();
      expect(screen.getByTestId('seer-explorer-input')).toHaveAttribute(
        'placeholder',
        'Start a new chat to keep talking to Seer'
      );
    });

    it('shows a load failure when the session itself came back errored', async () => {
      jest
        .spyOn(useSeerExplorerModule, 'useSeerExplorer')
        .mockReturnValue({
          ...defaultHookReturn,
          runId: 123,
          sessionData: {
            status: 'error',
            updated_at: new Date().toISOString(),
            blocks: [],
          },
          hasSessionLoadError: true,
        });

      render(
        <PictureInPictureProvider>
          <SeerExplorerSessionsProvider>
            <SeerExplorerContent
              getPageReferrer={mockGetPageReferrer}
              onClose={() => {}}
            />
          </SeerExplorerSessionsProvider>
        </PictureInPictureProvider>,
        {organization}
      );

      expect(
        await screen.findByText('There was a problem loading the conversation.')
      ).toBeInTheDocument();
      // The idle suggestions must not stand in for a failed load.
      expect(
        screen.queryByText('What are my slowest DB queries?')
      ).not.toBeInTheDocument();
      // Sending here would post into the failed run, so the composer is closed off.
      expect(screen.getByTestId('seer-explorer-input')).toBeDisabled();
    });

    it('shows the failure, not a spinner, when a failed load is still polling', async () => {
      // A 5xx load backs off and keeps polling for up to a minute. The composer is
      // already disabled by then, so a spinner would leave no way out of the panel.
      jest
        .spyOn(useSeerExplorerModule, 'useSeerExplorer')
        .mockReturnValue({
          ...defaultHookReturn,
          runId: 123,
          isError: true,
          errorStatusCode: 500,
          isBusy: true,
        });

      render(
        <PictureInPictureProvider>
          <SeerExplorerSessionsProvider>
            <SeerExplorerContent
              getPageReferrer={mockGetPageReferrer}
              onClose={() => {}}
            />
          </SeerExplorerSessionsProvider>
        </PictureInPictureProvider>,
        {organization}
      );

      expect(
        await screen.findByText('There was a problem loading the conversation.')
      ).toBeInTheDocument();
      expect(screen.queryByTestId('loading-indicator')).not.toBeInTheDocument();
      expect(screen.getByRole('button', {name: 'Start a new chat'})).toBeInTheDocument();
      expect(screen.getByTestId('seer-explorer-input')).toBeDisabled();
    });

    it('starts a new chat from the error state', async () => {
      const startNewSession = jest.fn();
      jest
        .spyOn(useSeerExplorerModule, 'useSeerExplorer')
        .mockReturnValue({
          ...defaultHookReturn,
          runId: 123,
          isError: true,
          hasSessionLoadError: true,
          startNewSession,
        });

      render(
        <PictureInPictureProvider>
          <SeerExplorerSessionsProvider>
            <SeerExplorerContent
              getPageReferrer={mockGetPageReferrer}
              onClose={() => {}}
            />
          </SeerExplorerSessionsProvider>
        </PictureInPictureProvider>,
        {organization}
      );

      await userEvent.click(
        await screen.findByRole('button', {name: 'Start a new chat'})
      );

      expect(startNewSession).toHaveBeenCalled();
    });

    it('sends a forwarded query to a new run when the open run failed to load', async () => {
      const sendMessage = jest.fn();
      jest
        .spyOn(useSeerExplorerModule, 'useSeerExplorer')
        .mockReturnValue({
          ...defaultHookReturn,
          runId: 123,
          isError: true,
          hasSessionLoadError: true,
          sendMessage,
        });

      render(
        <PictureInPictureProvider>
          <SeerExplorerSessionsProvider>
            <SeerExplorerContent
              getPageReferrer={mockGetPageReferrer}
              onClose={() => {}}
              initialQuery="why is this slow?"
            />
          </SeerExplorerSessionsProvider>
        </PictureInPictureProvider>,
        {organization}
      );

      // The explicit null run id is what forces a fresh run rather than a post
      // into the run that just failed.
      await waitFor(() => {
        expect(sendMessage).toHaveBeenCalledWith(
          'why is this slow?',
          undefined,
          null,
          undefined,
          undefined
        );
      });
    });
  });

  describe('Messages Display', () => {
    it('renders user and assistant messages', async () => {
      jest.spyOn(useSeerExplorerModule, 'useSeerExplorer').mockReturnValue({
        ...defaultHookReturn,
        sessionData: {
          blocks: [
            {
              id: 'msg-1',
              message: {role: 'user', content: 'What is this error?'},
              timestamp: '2024-01-01T00:00:00Z',
              loading: false,
            },
            {
              id: 'msg-2',
              message: {role: 'assistant', content: 'This is a null pointer exception.'},
              timestamp: '2024-01-01T00:01:00Z',
              loading: false,
            },
          ],
          status: 'completed',
          updated_at: '2024-01-01T00:01:00Z',
        },
      });

      render(
        <PictureInPictureProvider>
          <SeerExplorerSessionsProvider>
            <SeerExplorerContent
              getPageReferrer={mockGetPageReferrer}
              onClose={() => {}}
            />
          </SeerExplorerSessionsProvider>
        </PictureInPictureProvider>,
        {organization}
      );

      expect(await screen.findByText('What is this error?')).toBeInTheDocument();
      expect(screen.getByText('This is a null pointer exception.')).toBeInTheDocument();
      expect(
        screen.queryByText('Ask Seer anything about your application.')
      ).not.toBeInTheDocument();
    });

    it('shows a pending question instead of the request error', async () => {
      jest
        .spyOn(useSeerExplorerModule, 'useSeerExplorer')
        .mockReturnValue({
          ...defaultHookReturn,
          requestError: {},
          sessionData: {
            blocks: [
              {
                id: 'msg-1',
                message: {role: 'user', content: 'Which project?'},
                timestamp: '2024-01-01T00:00:00Z',
                loading: false,
              },
            ],
            status: 'awaiting_user_input',
            pending_user_input: {
              id: 'input-1',
              input_type: 'ask_user_question',
              data: {
                questions: [
                  {
                    question: 'Which project should we focus on?',
                    options: [{label: 'sentry-unreal', description: 'Unreal SDK'}],
                  },
                ],
              },
            },
            updated_at: '2024-01-01T00:01:00Z',
          },
        });

      render(
        <PictureInPictureProvider>
          <SeerExplorerSessionsProvider>
            <SeerExplorerContent
              getPageReferrer={mockGetPageReferrer}
              onClose={() => {}}
            />
          </SeerExplorerSessionsProvider>
        </PictureInPictureProvider>,
        {organization}
      );

      const question = await screen.findByText('Which project should we focus on?');
      // Pinned above the composer, outside the scrolling transcript.
      expect(screen.getByTestId('seer-explorer-pending-input')).toContainElement(
        question
      );
      // One alert at a time, and the question bar needs its prompt on screen.
      expect(
        screen.queryByText('There was an error sending your message, wait and try again.')
      ).not.toBeInTheDocument();
    });

    it('pins a pending write approval above the composer', async () => {
      jest.spyOn(useSeerExplorerModule, 'useSeerExplorer').mockReturnValue({
        ...defaultHookReturn,
        sessionData: {
          blocks: [
            {
              id: 'msg-1',
              message: {role: 'user', content: 'Mute this monitor'},
              timestamp: '2024-01-01T00:00:00Z',
              loading: false,
            },
            {
              id: 'tool-1',
              message: {
                role: 'tool_use',
                content: null,
                tool_calls: [{id: 'call-1', function: 'sentry_api_execute', args: '{}'}],
              },
              timestamp: '2024-01-01T00:00:01Z',
              loading: false,
              tool_results: [
                {
                  tool_call_id: 'call-1',
                  tool_call_function: 'sentry_api_execute',
                  content: '{% agentWriteApproval /%}',
                  structuredContent: {
                    agentWriteApproval: {
                      inputId: '11111111-1111-4111-8111-111111111111',
                      requiredScopes: ['alerts:write'],
                      sessionId: 'session-1',
                      status: 'pending',
                    },
                  },
                },
              ],
            },
          ],
          status: 'awaiting_user_input',
          pending_user_input: {
            id: '11111111-1111-4111-8111-111111111111',
            input_type: 'agent_write_approval',
            data: {required_scopes: ['alerts:write'], session_id: 'session-1'},
          },
          updated_at: '2024-01-01T00:01:00Z',
        },
      });

      render(
        <PictureInPictureProvider>
          <SeerExplorerSessionsProvider>
            <SeerExplorerContent
              getPageReferrer={mockGetPageReferrer}
              onClose={() => {}}
            />
          </SeerExplorerSessionsProvider>
        </PictureInPictureProvider>,
        {organization}
      );

      const block = await screen.findByTestId('agent-write-approval-block');
      expect(screen.getByTestId('seer-explorer-pending-input')).toContainElement(block);
      expect(within(block).getByRole('button', {name: 'Approve'})).toBeInTheDocument();
      // Exactly one prompt: the transcript shows no actions of its own.
      expect(screen.getAllByRole('button', {name: 'Approve'})).toHaveLength(1);
      expect(
        screen.getByText('Mute this monitor').compareDocumentPosition(block) &
          Node.DOCUMENT_POSITION_FOLLOWING
      ).toBeTruthy();
    });
  });

  describe('Input Handling', () => {
    it('can type in the textarea', async () => {
      render(
        <PictureInPictureProvider>
          <SeerExplorerSessionsProvider>
            <SeerExplorerContent
              getPageReferrer={mockGetPageReferrer}
              onClose={() => {}}
            />
          </SeerExplorerSessionsProvider>
        </PictureInPictureProvider>,
        {organization}
      );
      const textarea = await getSeerExplorerInput();
      await userEvent.type(textarea, 'Test message');
      expect(textarea).toHaveTextContent('Test message');
    });

    it('reports typing in the composer', async () => {
      const onUse = jest.fn();
      render(
        <PictureInPictureProvider>
          <SeerExplorerSessionsProvider>
            <SeerExplorerContent
              getPageReferrer={mockGetPageReferrer}
              onClose={() => {}}
              onUse={onUse}
            />
          </SeerExplorerSessionsProvider>
        </PictureInPictureProvider>,
        {organization}
      );

      const textarea = await getSeerExplorerInput();
      await userEvent.click(textarea);
      expect(onUse).not.toHaveBeenCalled();

      await userEvent.type(textarea, 'Test message');
      expect(onUse).toHaveBeenCalled();
    });

    it('reports a sent message before Seer responds', async () => {
      const onUse = jest.fn();
      jest
        .spyOn(useSeerExplorerModule, 'useSeerExplorer')
        .mockReturnValue({...defaultHookReturn, sendMessage: jest.fn()});

      render(
        <PictureInPictureProvider>
          <SeerExplorerSessionsProvider>
            <SeerExplorerContent
              getPageReferrer={mockGetPageReferrer}
              onClose={() => {}}
              onUse={onUse}
            />
          </SeerExplorerSessionsProvider>
        </PictureInPictureProvider>,
        {organization}
      );

      await userEvent.type(await getSeerExplorerInput(), 'Test message');
      onUse.mockClear();
      await userEvent.click(screen.getByRole('button', {name: 'Send message'}));

      expect(onUse).toHaveBeenCalledTimes(1);
    });

    it('reports opening a chat from the history', async () => {
      const onUse = jest.fn();
      const switchToRun = jest.fn();
      jest
        .spyOn(useSeerExplorerModule, 'useSeerExplorer')
        .mockReturnValue({...defaultHookReturn, switchToRun});
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/seer/runs/`,
        method: 'GET',
        body: [{id: 1, title: 'Flaky deploy', lastTriggeredAt: '2026-11-11T00:00:00Z'}],
      });

      render(
        <PictureInPictureProvider>
          <SeerExplorerSessionsProvider>
            <SeerExplorerContent
              getPageReferrer={mockGetPageReferrer}
              onClose={() => {}}
              onUse={onUse}
            />
          </SeerExplorerSessionsProvider>
        </PictureInPictureProvider>,
        {organization}
      );

      // Both the inline and overflow header variants mount a chat history trigger.
      const [chatHistory] = await screen.findAllByRole('button', {name: 'Chat history'});
      await userEvent.click(chatHistory!);
      await userEvent.click(await screen.findByRole('option', {name: /Flaky deploy/}));

      expect(switchToRun).toHaveBeenCalledWith(1);
      expect(onUse).toHaveBeenCalledTimes(1);
    });

    it('reports starting a new chat', async () => {
      const onUse = jest.fn();
      const startNewSession = jest.fn();
      jest
        .spyOn(useSeerExplorerModule, 'useSeerExplorer')
        .mockReturnValue({
          ...defaultHookReturn,
          runId: 123,
          startNewSession,
          sessionData: {
            blocks: [
              {
                id: 'user-1',
                message: {role: 'user', content: 'First question'},
                timestamp: '2024-01-01T00:00:00Z',
              },
            ],
            status: 'completed',
            updated_at: '2024-01-01T00:01:00Z',
          },
        });

      render(
        <PictureInPictureProvider>
          <SeerExplorerSessionsProvider>
            <SeerExplorerContent
              getPageReferrer={mockGetPageReferrer}
              onClose={() => {}}
              onUse={onUse}
            />
          </SeerExplorerSessionsProvider>
        </PictureInPictureProvider>,
        {organization}
      );

      await userEvent.click(await screen.findByRole('button', {name: 'New chat'}));

      expect(startNewSession).toHaveBeenCalledTimes(1);
      expect(onUse).toHaveBeenCalledTimes(1);
    });

    it('calls sendMessage and clears input when send button is clicked', async () => {
      const sendMessage = jest.fn();
      jest
        .spyOn(useSeerExplorerModule, 'useSeerExplorer')
        .mockReturnValue({...defaultHookReturn, sendMessage});

      render(
        <PictureInPictureProvider>
          <SeerExplorerSessionsProvider>
            <SeerExplorerContent
              getPageReferrer={mockGetPageReferrer}
              onClose={() => {}}
            />
          </SeerExplorerSessionsProvider>
        </PictureInPictureProvider>,
        {organization}
      );

      const textarea = await getSeerExplorerInput();
      await userEvent.type(textarea, 'Test message');
      await userEvent.click(screen.getByRole('button', {name: 'Send message'}));

      expect(sendMessage).toHaveBeenCalledWith('Test message');
      expect(textarea).toBeEmptyDOMElement();
    });

    it('starts the pending restart with the message instead of replying', async () => {
      const sendMessage = jest.fn();
      const onSubmit = jest.fn(() => new Promise<void>(() => {}));
      jest
        .spyOn(useSeerExplorerModule, 'useSeerExplorer')
        .mockReturnValue({...defaultHookReturn, sendMessage});

      function PendingRestart() {
        const dispatch = useSeerExplorerChatDispatch();
        useEffect(() => {
          dispatch({type: 'set pending restart', payload: {onSubmit}});
        }, [dispatch]);
        return null;
      }

      render(
        <PictureInPictureProvider>
          <SeerExplorerSessionsProvider>
            <PendingRestart />
            <SeerExplorerContent
              getPageReferrer={mockGetPageReferrer}
              onClose={() => {}}
            />
          </SeerExplorerSessionsProvider>
        </PictureInPictureProvider>,
        {organization, additionalWrapper: SeerExplorerChatStateProvider}
      );

      expect(
        await screen.findByTestId('seer-explorer-restart-notice')
      ).toBeInTheDocument();
      await userEvent.type(await getSeerExplorerInput(), 'Check the retry logic');
      await userEvent.click(screen.getByRole('button', {name: 'Send message'}));
      await userEvent.click(screen.getByRole('button', {name: 'Send message'}));

      expect(onSubmit).toHaveBeenCalledTimes(1);
      expect(onSubmit).toHaveBeenCalledWith('Check the retry logic');
      expect(sendMessage).not.toHaveBeenCalled();
    });

    it('shows an error alert and restores the draft when sending fails', async () => {
      jest
        .spyOn(useSeerExplorerModule, 'useSeerExplorer')
        .mockReturnValue({...defaultHookReturn, requestError: {query: 'Failed message'}});

      render(
        <PictureInPictureProvider>
          <SeerExplorerSessionsProvider>
            <SeerExplorerContent
              getPageReferrer={mockGetPageReferrer}
              onClose={() => {}}
            />
          </SeerExplorerSessionsProvider>
        </PictureInPictureProvider>,
        {organization}
      );

      expect(
        await screen.findByText(
          'There was an error sending your message, wait and try again.'
        )
      ).toBeInTheDocument();
      expect(screen.getByTestId('seer-explorer-input')).toHaveTextContent(
        'Failed message'
      );
      expect(screen.queryByRole('button', {name: 'Dismiss'})).not.toBeInTheDocument();
    });

    it('shows an error alert without touching the draft when a response fails', async () => {
      jest
        .spyOn(useSeerExplorerModule, 'useSeerExplorer')
        .mockReturnValue({...defaultHookReturn, requestError: {}});

      render(
        <PictureInPictureProvider>
          <SeerExplorerSessionsProvider>
            <SeerExplorerContent
              getPageReferrer={mockGetPageReferrer}
              onClose={() => {}}
            />
          </SeerExplorerSessionsProvider>
        </PictureInPictureProvider>,
        {organization}
      );

      expect(
        await screen.findByText(
          'There was an error sending your message, wait and try again.'
        )
      ).toBeInTheDocument();
      expect(screen.getByTestId('seer-explorer-input')).toBeEmptyDOMElement();
    });

    it('calls sendMessage and clears input when Enter is pressed', async () => {
      const sendMessage = jest.fn();
      jest
        .spyOn(useSeerExplorerModule, 'useSeerExplorer')
        .mockReturnValue({...defaultHookReturn, sendMessage});

      render(
        <PictureInPictureProvider>
          <SeerExplorerSessionsProvider>
            <SeerExplorerContent
              getPageReferrer={mockGetPageReferrer}
              onClose={() => {}}
            />
          </SeerExplorerSessionsProvider>
        </PictureInPictureProvider>,
        {organization}
      );

      const textarea = await getSeerExplorerInput();
      await userEvent.type(textarea, 'Test message');
      await userEvent.keyboard('{Enter}');

      expect(sendMessage).toHaveBeenCalledWith('Test message');
      expect(textarea).toBeEmptyDOMElement();
    });

    describe('a prompt from a link', () => {
      function LinkPrompt() {
        const dispatch = useSeerExplorerChatDispatch();
        useEffect(() => {
          dispatch({type: 'set draft query', payload: 'Link prompt'});
        }, [dispatch]);
        return (
          <button
            onClick={() => dispatch({type: 'set draft query', payload: 'Second prompt'})}
          >
            Open another link
          </button>
        );
      }

      function renderWithLinkPrompt(hookReturn: Partial<typeof defaultHookReturn> = {}) {
        const sendMessage = jest.fn();
        jest
          .spyOn(useSeerExplorerModule, 'useSeerExplorer')
          .mockReturnValue({...defaultHookReturn, sendMessage, ...hookReturn});
        render(
          <SeerExplorerChatStateProvider>
            <LinkPrompt />
            <PictureInPictureProvider>
              <SeerExplorerSessionsProvider>
                <SeerExplorerContent
                  getPageReferrer={mockGetPageReferrer}
                  onClose={() => {}}
                />
              </SeerExplorerSessionsProvider>
            </PictureInPictureProvider>
          </SeerExplorerChatStateProvider>,
          {organization}
        );
        return sendMessage;
      }

      it('ignores Enter until the user clicks in the composer', async () => {
        const sendMessage = renderWithLinkPrompt();
        const editor = await getSeerExplorerInput();
        await waitFor(() => expect(editor).toHaveTextContent('Link prompt'));
        act(() => editor.focus());

        await userEvent.keyboard('{Enter}{Enter}{Enter}');
        expect(sendMessage).not.toHaveBeenCalled();

        await userEvent.click(editor);
        await userEvent.keyboard('{Enter}');
        expect(sendMessage).toHaveBeenCalledWith('Link prompt');
      });

      it('asks for engagement again when another link fills the same chat', async () => {
        const sendMessage = renderWithLinkPrompt();
        const editor = await getSeerExplorerInput();
        await waitFor(() => expect(editor).toHaveTextContent('Link prompt'));
        await userEvent.click(editor);

        await userEvent.click(screen.getByRole('button', {name: 'Open another link'}));
        await waitFor(() => expect(editor).toHaveTextContent('Second prompt'));
        act(() => editor.focus());
        await userEvent.keyboard('{Enter}');

        expect(sendMessage).not.toHaveBeenCalled();
      });

      it('ignores Enter until the user presses another key', async () => {
        const sendMessage = renderWithLinkPrompt();
        const editor = await getSeerExplorerInput();
        await waitFor(() => expect(editor).toHaveTextContent('Link prompt'));
        act(() => editor.focus());

        await userEvent.keyboard('{Shift>}{Enter}{/Shift}{Enter}');
        expect(sendMessage).not.toHaveBeenCalled();

        await userEvent.keyboard('{ArrowRight}{Enter}');
        expect(sendMessage).toHaveBeenCalledWith(expect.stringContaining('Link prompt'));
      });

      it('hides the notice while a send is underway', async () => {
        renderWithLinkPrompt({isBusy: true});
        await waitFor(() =>
          expect(screen.getByTestId('seer-explorer-input')).toHaveTextContent(
            'Link prompt'
          )
        );
        expect(
          screen.queryByTestId('seer-explorer-link-prompt-notice')
        ).not.toBeInTheDocument();
      });
    });

    it('sends literal user and team references without fetching suggestions', async () => {
      const sendMessage = jest.fn();
      jest
        .spyOn(useSeerExplorerModule, 'useSeerExplorer')
        .mockReturnValue({...defaultHookReturn, sendMessage});
      const membersRequest = MockApiClient.addMockResponse({
        url: '/organizations/org-slug/members/',
        body: [],
      });
      const teamsRequest = MockApiClient.addMockResponse({
        url: '/organizations/org-slug/teams/',
        body: [],
      });
      render(
        <PictureInPictureProvider>
          <SeerExplorerSessionsProvider>
            <SeerExplorerContent
              getPageReferrer={mockGetPageReferrer}
              onClose={() => {}}
            />
          </SeerExplorerSessionsProvider>
        </PictureInPictureProvider>,
        {organization}
      );

      const input = await getSeerExplorerInput();
      await userEvent.type(input, 'Ask @Alice #team');
      expect(screen.queryByRole('listbox')).not.toBeInTheDocument();
      expect(membersRequest).not.toHaveBeenCalled();
      expect(teamsRequest).not.toHaveBeenCalled();
      await userEvent.keyboard('{Enter}');
      expect(sendMessage).toHaveBeenCalledWith('Ask @Alice #team');
      expect(input).toBeEmptyDOMElement();
    });

    it('preserves Shift+Enter newlines', async () => {
      const sendMessage = jest.fn();
      jest
        .spyOn(useSeerExplorerModule, 'useSeerExplorer')
        .mockReturnValue({...defaultHookReturn, sendMessage});
      render(
        <PictureInPictureProvider>
          <SeerExplorerSessionsProvider>
            <SeerExplorerContent
              getPageReferrer={mockGetPageReferrer}
              onClose={() => {}}
            />
          </SeerExplorerSessionsProvider>
        </PictureInPictureProvider>,
        {organization}
      );

      await userEvent.type(
        await getSeerExplorerInput(),
        'First{Shift>}{Enter}{/Shift}Second'
      );
      expect(sendMessage).not.toHaveBeenCalled();
      await userEvent.keyboard('{Enter}');
      expect(sendMessage).toHaveBeenCalledWith('First\nSecond');
    });

    it('does not send while composing with an IME', async () => {
      const sendMessage = jest.fn();
      jest
        .spyOn(useSeerExplorerModule, 'useSeerExplorer')
        .mockReturnValue({...defaultHookReturn, sendMessage});
      render(
        <PictureInPictureProvider>
          <SeerExplorerSessionsProvider>
            <SeerExplorerContent
              getPageReferrer={mockGetPageReferrer}
              onClose={() => {}}
            />
          </SeerExplorerSessionsProvider>
        </PictureInPictureProvider>,
        {organization}
      );

      const editor = await getSeerExplorerInput();
      await userEvent.type(editor, 'Draft');
      act(() => {
        editor.dispatchEvent(new CompositionEvent('compositionstart', {bubbles: true}));
        editor.dispatchEvent(
          new KeyboardEvent('keydown', {key: 'Enter', bubbles: true, cancelable: true})
        );
      });
      expect(sendMessage).not.toHaveBeenCalled();
      act(() => {
        editor.dispatchEvent(new CompositionEvent('compositionend', {bubbles: true}));
      });
      await userEvent.keyboard('{Enter}');
      expect(sendMessage).toHaveBeenCalledWith('Draft');
    });

    it('selects a slash command without sending a message', async () => {
      HTMLElement.prototype.scrollIntoView = jest.fn();
      const sendMessage = jest.fn();
      jest
        .spyOn(useSeerExplorerModule, 'useSeerExplorer')
        .mockReturnValue({...defaultHookReturn, sendMessage});
      render(
        <PictureInPictureProvider>
          <SeerExplorerSessionsProvider>
            <SeerExplorerContent
              getPageReferrer={mockGetPageReferrer}
              onClose={() => {}}
            />
          </SeerExplorerSessionsProvider>
        </PictureInPictureProvider>,
        {organization}
      );

      await userEvent.type(await getSeerExplorerInput(), '/new');
      await screen.findByText('Start a new session');
      await userEvent.keyboard('{Enter}');
      expect(defaultHookReturn.startNewSession).toHaveBeenCalled();
      expect(sendMessage).not.toHaveBeenCalled();
      expect(await getSeerExplorerInput()).toBeEmptyDOMElement();
    });

    it('[Integration] sends message to the API when Enter is pressed', async () => {
      // e2e flow of sending a message to the API and receiving an updated response
      // Restore the spy so the real useSeerExplorer hook runs against mock API responses
      jest.restoreAllMocks();

      const query = 'What is this error? @Alice #team';

      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/seer/explorer-chat/`,
        method: 'GET',
        body: {session: null},
      });

      const postMock = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/seer/explorer-chat/`,
        method: 'POST',
        body: {
          run_id: 999,
          message: {
            id: 'response-1',
            message: {role: 'assistant', content: 'Response content'},
            timestamp: '2024-01-01T00:01:00Z',
            loading: false,
          },
        },
      });

      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/seer/explorer-chat/999/`,
        method: 'GET',
        body: {
          billing_feature: 1,
          session: {
            blocks: [
              {
                id: 'msg-1',
                message: {role: 'user', content: query},
                timestamp: '2024-01-01T00:00:00Z',
                loading: false,
              },
              {
                id: 'msg-2',
                message: {
                  role: 'assistant',
                  content: 'This error indicates a null pointer exception.',
                },
                timestamp: '2024-01-01T00:01:00Z',
                loading: false,
              },
            ],
            run_id: 999,
            status: 'completed',
            updated_at: '2024-01-01T00:01:00Z',
          },
        },
      });

      render(
        <PictureInPictureProvider>
          <SeerExplorerSessionsProvider>
            <SeerExplorerContent
              getPageReferrer={mockGetPageReferrer}
              onClose={() => {}}
            />
          </SeerExplorerSessionsProvider>
        </PictureInPictureProvider>,
        {organization, additionalWrapper: SeerExplorerChatStateProvider}
      );

      const textarea = await getSeerExplorerInput();
      await userEvent.type(textarea, query);
      await userEvent.keyboard('{Enter}');

      expect(postMock).toHaveBeenCalledWith(
        `/organizations/${organization.slug}/seer/explorer-chat/`,
        expect.objectContaining({method: 'POST', data: expect.objectContaining({query})})
      );
      expect(await screen.findByText(query)).toBeInTheDocument();
    });

    it('restores plain text after a failed send and sends it again on retry', async () => {
      jest.restoreAllMocks();
      const postMock = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/seer/explorer-chat/`,
        method: 'POST',
        statusCode: 500,
        body: {},
      });

      render(
        <PictureInPictureProvider>
          <SeerExplorerSessionsProvider>
            <SeerExplorerContent
              getPageReferrer={mockGetPageReferrer}
              onClose={() => {}}
            />
          </SeerExplorerSessionsProvider>
        </PictureInPictureProvider>,
        {organization}
      );

      const input = await getSeerExplorerInput();
      await userEvent.type(input, 'Ask @Alice #team');
      await userEvent.keyboard('{Enter}');

      expect(
        await screen.findByText(
          'There was an error sending your message, wait and try again.'
        )
      ).toBeInTheDocument();
      expect(input).toHaveTextContent('Ask @Alice #team');

      await userEvent.click(screen.getByRole('button', {name: 'Send message'}));
      await waitFor(() => expect(postMock).toHaveBeenCalledTimes(2));
      for (const call of postMock.mock.calls) {
        expect(call[1].data.query).toBe('Ask @Alice #team');
      }
    });

    it('keeps the referrer of a forwarded query through a failed send', async () => {
      jest.restoreAllMocks();
      const trackAnalytics = jest.spyOn(analytics, 'trackAnalytics');
      const url = `/organizations/${organization.slug}/seer/explorer-chat/`;
      const failedPost = MockApiClient.addMockResponse({
        url,
        method: 'POST',
        statusCode: 500,
        body: {},
      });

      render(
        <PictureInPictureProvider>
          <SeerExplorerSessionsProvider>
            <SeerExplorerContent
              getPageReferrer={mockGetPageReferrer}
              initialQuery="dsn"
              initialQueryReferrer="command_palette.tab"
              onClose={() => {}}
            />
          </SeerExplorerSessionsProvider>
        </PictureInPictureProvider>,
        {organization}
      );

      expect(
        await screen.findByText(
          'There was an error sending your message, wait and try again.'
        )
      ).toBeInTheDocument();
      expect(failedPost).toHaveBeenCalledTimes(1);

      const post = MockApiClient.addMockResponse({
        url,
        method: 'POST',
        body: {run_id: 123},
      });
      MockApiClient.addMockResponse({
        url: `${url}123/`,
        method: 'GET',
        body: {session: {blocks: [], run_id: 123, status: 'completed'}},
      });
      // An edit doesn't change where the query came from.
      await userEvent.type(await getSeerExplorerInput(), ' please');
      await userEvent.click(screen.getByRole('button', {name: 'Send message'}));

      await waitFor(() => expect(post).toHaveBeenCalledTimes(1));
      expect(post.mock.calls[0][1].data).toEqual(
        expect.objectContaining({referrer: 'command_palette.tab'})
      );
      const created = () =>
        trackAnalytics.mock.calls.filter(
          ([event]) => event === 'seer.explorer.session_created'
        );
      await waitFor(() => expect(created()).toHaveLength(1));
      expect(created()[0]![1]).toEqual(
        expect.objectContaining({entry_point: 'command_palette.tab'})
      );
    });

    it('drops the referrer once the forwarded query is cleared', async () => {
      const sendMessage = jest.fn();
      jest
        .spyOn(useSeerExplorerModule, 'useSeerExplorer')
        .mockReturnValue({
          ...defaultHookReturn,
          requestError: {query: 'dsn', referrer: 'command_palette.tab'},
          sendMessage,
        });

      render(
        <PictureInPictureProvider>
          <SeerExplorerSessionsProvider>
            <SeerExplorerContent
              getPageReferrer={mockGetPageReferrer}
              onClose={() => {}}
            />
          </SeerExplorerSessionsProvider>
        </PictureInPictureProvider>,
        {organization}
      );

      const input = await getSeerExplorerInput();
      await waitFor(() => expect(input).toHaveTextContent('dsn'));
      await userEvent.clear(input);
      await userEvent.type(input, 'my own question');
      await userEvent.keyboard('{Enter}');

      expect(sendMessage).toHaveBeenCalledWith('my own question');
    });

    it('does not send empty messages', async () => {
      const sendMessage = jest.fn();
      jest
        .spyOn(useSeerExplorerModule, 'useSeerExplorer')
        .mockReturnValue({...defaultHookReturn, sendMessage});

      render(
        <PictureInPictureProvider>
          <SeerExplorerSessionsProvider>
            <SeerExplorerContent
              getPageReferrer={mockGetPageReferrer}
              onClose={() => {}}
            />
          </SeerExplorerSessionsProvider>
        </PictureInPictureProvider>,
        {organization}
      );

      await screen.findByTestId('seer-explorer-input');
      await userEvent.keyboard('{Enter}');

      expect(sendMessage).not.toHaveBeenCalled();
    });

    it('does not send while polling', async () => {
      const sendMessage = jest.fn();
      jest
        .spyOn(useSeerExplorerModule, 'useSeerExplorer')
        .mockReturnValue({...defaultHookReturn, sendMessage, isBusy: true});

      render(
        <PictureInPictureProvider>
          <SeerExplorerSessionsProvider>
            <SeerExplorerContent
              getPageReferrer={mockGetPageReferrer}
              onClose={() => {}}
            />
          </SeerExplorerSessionsProvider>
        </PictureInPictureProvider>,
        {organization}
      );

      const textarea = await getSeerExplorerInput();
      await userEvent.type(textarea, 'Test message');
      await userEvent.keyboard('{Enter}');

      expect(sendMessage).not.toHaveBeenCalled();
    });
  });

  describe('Model picker', () => {
    const chatModelSelection = {
      selection: {model: 'sonnet-5.5', reasoning_effort: 'medium'} as const,
      defaultSelection: {model: 'sonnet-5.5', reasoning_effort: 'medium'} as const,
      followsDefault: true,
      models: SeerModelsFixture().models,
      readOnly: false,
      sentSelection: {model: 'sonnet-5.5', reasoning_effort: 'medium'} as const,
      setSelection: jest.fn(),
    };

    it('shows the picked model when the organization can pick one', async () => {
      jest
        .spyOn(useSeerExplorerModule, 'useSeerExplorer')
        .mockReturnValue({...defaultHookReturn, chatModelSelection});

      render(
        <PictureInPictureProvider>
          <SeerExplorerSessionsProvider>
            <SeerExplorerContent
              getPageReferrer={mockGetPageReferrer}
              onClose={() => {}}
            />
          </SeerExplorerSessionsProvider>
        </PictureInPictureProvider>,
        {organization}
      );

      expect(
        await screen.findByRole('button', {name: 'Model: Sonnet 5.5, effort: Medium'})
      ).toBeInTheDocument();
    });

    it('hides the picker for organizations that cannot pick a model', async () => {
      render(
        <PictureInPictureProvider>
          <SeerExplorerSessionsProvider>
            <SeerExplorerContent
              getPageReferrer={mockGetPageReferrer}
              onClose={() => {}}
            />
          </SeerExplorerSessionsProvider>
        </PictureInPictureProvider>,
        {organization}
      );

      await getSeerExplorerInput();
      expect(screen.queryByRole('button', {name: /^Model:/})).not.toBeInTheDocument();
    });
  });

  describe('Timeout Recovery', () => {
    it('shows the warning and retries the latest user turn', async () => {
      const sendMessage = jest.fn();
      const startNewSession = jest.fn();
      jest.spyOn(useSeerExplorerModule, 'useSeerExplorer').mockReturnValue({
        ...defaultHookReturn,
        isTimedOut: true,
        runId: 123,
        sendMessage,
        startNewSession,
        sessionData: {
          blocks: [
            {
              id: 'user-1',
              message: {role: 'user', content: 'First question'},
              timestamp: '2024-01-01T00:00:00Z',
            },
            {
              id: 'assistant-1',
              message: {role: 'assistant', content: 'First answer'},
              timestamp: '2024-01-01T00:01:00Z',
            },
            {
              id: 'user-2',
              message: {role: 'user', content: 'Timed out question'},
              timestamp: '2024-01-01T00:02:00Z',
            },
          ],
          input_revision: 1,
          status: 'error',
          updated_at: '2024-01-01T00:03:00Z',
          failure_reason: 'timeout',
        },
      });

      render(
        <PictureInPictureProvider>
          <SeerExplorerSessionsProvider>
            <SeerExplorerContent
              getPageReferrer={mockGetPageReferrer}
              onClose={() => {}}
            />
          </SeerExplorerSessionsProvider>
        </PictureInPictureProvider>,
        {organization}
      );

      expect(await screen.findByText('Response timed out.')).toBeInTheDocument();
      expect(screen.getByTestId('seer-explorer-input')).toHaveAttribute(
        'data-placeholder',
        'Ask Seer a question, or press / for commands.'
      );

      await userEvent.click(screen.getByRole('button', {name: 'Retry'}));
      expect(sendMessage).toHaveBeenCalledWith(
        'Timed out question',
        {blockId: 'user-2', inputRevision: 1, insertIndex: 2},
        undefined,
        null
      );

      await userEvent.click(screen.getByRole('button', {name: 'New chat'}));
      expect(startNewSession).toHaveBeenCalledTimes(1);
    });

    it.each(['completed', 'awaiting_user_input'] as const)(
      'hides Retry when a timed out run is %s',
      async status => {
        jest
          .spyOn(useSeerExplorerModule, 'useSeerExplorer')
          .mockReturnValue({
            ...defaultHookReturn,
            isTimedOut: true,
            runId: 123,
            sessionData: {
              blocks: [
                {
                  id: 'user-1',
                  message: {role: 'user', content: 'Fix it'},
                  timestamp: '2024-01-01T00:00:00Z',
                },
              ],
              status,
              updated_at: '2024-01-01T00:01:00Z',
            },
          });

        render(
          <PictureInPictureProvider>
            <SeerExplorerSessionsProvider>
              <SeerExplorerContent
                getPageReferrer={mockGetPageReferrer}
                onClose={() => {}}
              />
            </SeerExplorerSessionsProvider>
          </PictureInPictureProvider>,
          {organization}
        );

        expect(await screen.findByText('Response timed out.')).toBeInTheDocument();
        expect(screen.queryByRole('button', {name: 'Retry'})).not.toBeInTheDocument();
      }
    );

    it('shows the question a message answered and resends it on retry', async () => {
      const sendMessage = jest.fn();
      jest
        .spyOn(useSeerExplorerModule, 'useSeerExplorer')
        .mockReturnValue({
          ...defaultHookReturn,
          isTimedOut: true,
          runId: 123,
          sendMessage,
          sessionData: {
            blocks: [
              {
                id: 'user-1',
                message: {
                  role: 'user',
                  content: 'the second one',
                  metadata: {
                    chat_prompt: 'What would you like to know about this widget?',
                    chat_prompt_context: '{"title":"p95 latency"}',
                  },
                },
                timestamp: '2024-01-01T00:00:00Z',
              },
            ],
            status: 'processing',
            updated_at: '2024-01-01T00:01:00Z',
          },
        });

      render(
        <PictureInPictureProvider>
          <SeerExplorerSessionsProvider>
            <SeerExplorerContent
              getPageReferrer={mockGetPageReferrer}
              onClose={() => {}}
            />
          </SeerExplorerSessionsProvider>
        </PictureInPictureProvider>,
        {organization}
      );

      expect(
        await screen.findByText('What would you like to know about this widget?')
      ).toBeInTheDocument();
      expect(screen.getByText('the second one')).toBeInTheDocument();

      await userEvent.click(screen.getByRole('button', {name: 'Retry'}));
      expect(sendMessage).toHaveBeenCalledWith(
        'the second one',
        {blockId: 'user-1', insertIndex: 0},
        undefined,
        {
          text: 'What would you like to know about this widget?',
          context: '{"title":"p95 latency"}',
        }
      );
    });
  });

  describe('Run stopped for credits', () => {
    const stoppedBlocks = [
      {
        id: 'user-1',
        message: {role: 'user' as const, content: 'Why is checkout slow?'},
        timestamp: '2024-01-01T00:00:00Z',
      },
      {
        id: 'tool-1',
        message: {
          role: 'tool_use' as const,
          content: 'Looking at the slowest checkout spans.',
        },
        timestamp: '2024-01-01T00:00:10Z',
      },
      {
        id: 'error-1',
        message: {
          role: 'assistant' as const,
          content:
            "Your organization doesn't have enough Seer credits for this, so I stopped here.",
        },
        timestamp: '2024-01-01T00:00:20Z',
      },
    ];

    function renderContent() {
      render(
        <PictureInPictureProvider>
          <SeerExplorerSessionsProvider>
            <SeerExplorerContent
              getPageReferrer={mockGetPageReferrer}
              onClose={() => {}}
            />
          </SeerExplorerSessionsProvider>
        </PictureInPictureProvider>,
        {organization}
      );
    }

    it("replaces Seer's error block with why it stopped and keeps the partial response", async () => {
      jest
        .spyOn(useSeerExplorerModule, 'useSeerExplorer')
        .mockReturnValue({
          ...defaultHookReturn,
          runId: 123,
          sessionData: {
            blocks: stoppedBlocks,
            status: 'error',
            updated_at: '2024-01-01T00:00:20Z',
            failure_reason: 'out_of_credits',
          },
        });

      renderContent();

      expect(
        await screen.findByText(
          'Seer stopped because your organization does not have enough credit.'
        )
      ).toBeInTheDocument();
      expect(screen.queryByText(/so I stopped here/)).not.toBeInTheDocument();
      expect(screen.queryByText('Response timed out.')).not.toBeInTheDocument();
      // The reasoning before it stopped stays in the thinking block.
      await userEvent.click(
        screen.getByRole('button', {name: /See thinking and tool calls/})
      );
      expect(screen.getByText('Looking at the slowest checkout spans.')).toBeVisible();
    });

    it('says the run stopped at the daily usage limit', async () => {
      jest
        .spyOn(useSeerExplorerModule, 'useSeerExplorer')
        .mockReturnValue({
          ...defaultHookReturn,
          runId: 123,
          sessionData: {
            blocks: stoppedBlocks,
            status: 'error',
            updated_at: '2024-01-01T00:00:20Z',
            failure_reason: 'out_of_credits',
            credit_denial_reason: 'daily_cap_exceeded',
          },
        });

      renderContent();

      expect(
        await screen.findByText(
          'Seer stopped because your organization hit its daily usage limit.'
        )
      ).toBeInTheDocument();
    });

    it("leaves Seer's error block alone for other failures", async () => {
      jest
        .spyOn(useSeerExplorerModule, 'useSeerExplorer')
        .mockReturnValue({
          ...defaultHookReturn,
          runId: 123,
          sessionData: {
            blocks: stoppedBlocks,
            status: 'error',
            updated_at: '2024-01-01T00:00:20Z',
            failure_reason: null,
          },
        });

      renderContent();

      expect(await screen.findByText(/so I stopped here/)).toBeInTheDocument();
      expect(
        screen.queryByText(
          'Seer stopped because your organization does not have enough credit.'
        )
      ).not.toBeInTheDocument();
    });
  });

  describe('Input Persistence', () => {
    it.each([
      ['legacy string', 'Ask @Alice #team'],
      [
        'structured',
        {
          text: 'Ask @Alice #team',
          mentions: [
            {id: 'user:1', sourceId: 'members', start: 4, end: 10, text: '@Alice'},
            {id: 'team:2', sourceId: 'teams', start: 11, end: 16, text: '#team'},
          ],
        },
      ],
    ])('restores and sends a %s draft as plain text', async (_, draft) => {
      sessionStorage.setItem('seer-explorer-draft:7', JSON.stringify(draft));
      const sendMessage = jest.fn();
      jest
        .spyOn(useSeerExplorerModule, 'useSeerExplorer')
        .mockReturnValue({...defaultHookReturn, runId: 7, sendMessage});
      render(
        <PictureInPictureProvider>
          <SeerExplorerSessionsProvider>
            <SeerExplorerContent
              getPageReferrer={mockGetPageReferrer}
              onClose={() => {}}
            />
          </SeerExplorerSessionsProvider>
        </PictureInPictureProvider>,
        {organization}
      );

      const editor = await getSeerExplorerInput();
      expect(editor).toHaveTextContent('Ask @Alice #team');
      expect(editor.querySelector('[data-mention]')).not.toBeInTheDocument();
      await userEvent.click(editor);
      await userEvent.keyboard('{End} updated{Enter}');

      expect(sendMessage).toHaveBeenCalledWith('Ask @Alice #team updated');
      expect(sessionStorage.getItem('seer-explorer-draft:7')).toBeNull();
    });

    it('restores the persisted draft when the drawer remounts', async () => {
      jest
        .spyOn(useSeerExplorerModule, 'useSeerExplorer')
        .mockReturnValue({...defaultHookReturn, runId: 7});

      const {unmount} = render(
        <PictureInPictureProvider>
          <SeerExplorerSessionsProvider>
            <SeerExplorerContent
              getPageReferrer={mockGetPageReferrer}
              onClose={() => {}}
            />
          </SeerExplorerSessionsProvider>
        </PictureInPictureProvider>,
        {organization}
      );

      await userEvent.type(await getSeerExplorerInput(), 'draft message');
      unmount();

      render(
        <PictureInPictureProvider>
          <SeerExplorerSessionsProvider>
            <SeerExplorerContent
              getPageReferrer={mockGetPageReferrer}
              onClose={() => {}}
            />
          </SeerExplorerSessionsProvider>
        </PictureInPictureProvider>,
        {organization}
      );

      expect(await screen.findByTestId('seer-explorer-input')).toHaveTextContent(
        'draft message'
      );
    });

    it('persists the draft per runId across run switches', async () => {
      const useSeerExplorerSpy = jest.spyOn(useSeerExplorerModule, 'useSeerExplorer');
      useSeerExplorerSpy.mockReturnValue({...defaultHookReturn, runId: 1});

      const {rerender} = render(
        <PictureInPictureProvider>
          <SeerExplorerSessionsProvider>
            <SeerExplorerContent
              getPageReferrer={mockGetPageReferrer}
              onClose={() => {}}
            />
          </SeerExplorerSessionsProvider>
        </PictureInPictureProvider>,
        {organization}
      );

      await userEvent.type(await getSeerExplorerInput(), 'draft for run 1');

      useSeerExplorerSpy.mockReturnValue({...defaultHookReturn, runId: 2});
      rerender(
        <PictureInPictureProvider>
          <SeerExplorerSessionsProvider>
            <SeerExplorerContent
              getPageReferrer={mockGetPageReferrer}
              onClose={() => {}}
            />
          </SeerExplorerSessionsProvider>
        </PictureInPictureProvider>
      );

      await waitFor(() =>
        expect(screen.getByTestId('seer-explorer-input')).toBeEmptyDOMElement()
      );
      expect(
        JSON.parse(sessionStorage.getItem(`${INPUT_STORAGE_KEY_PREFIX}:1`) ?? '')
      ).toEqual({text: 'draft for run 1', mentions: []});

      useSeerExplorerSpy.mockReturnValue({...defaultHookReturn, runId: 1});
      rerender(
        <PictureInPictureProvider>
          <SeerExplorerSessionsProvider>
            <SeerExplorerContent
              getPageReferrer={mockGetPageReferrer}
              onClose={() => {}}
            />
          </SeerExplorerSessionsProvider>
        </PictureInPictureProvider>
      );

      await waitFor(() =>
        expect(screen.getByTestId('seer-explorer-input')).toHaveTextContent(
          'draft for run 1'
        )
      );
    });

    it('never writes to sessionStorage when runId is null (no session)', async () => {
      const setItemSpy = jest.spyOn(Storage.prototype, 'setItem');

      const {unmount} = render(
        <PictureInPictureProvider>
          <SeerExplorerSessionsProvider>
            <SeerExplorerContent
              getPageReferrer={mockGetPageReferrer}
              onClose={() => {}}
            />
          </SeerExplorerSessionsProvider>
        </PictureInPictureProvider>,
        {organization}
      );

      await userEvent.type(await getSeerExplorerInput(), 'unsaved draft');
      unmount();

      const draftWrites = setItemSpy.mock.calls.filter(([k]) =>
        String(k).startsWith(`${INPUT_STORAGE_KEY_PREFIX}:`)
      );
      expect(draftWrites).toHaveLength(0);
    });

    it('clears the persisted draft when a message is sent', async () => {
      const sendMessage = jest.fn();
      jest
        .spyOn(useSeerExplorerModule, 'useSeerExplorer')
        .mockReturnValue({...defaultHookReturn, sendMessage, runId: 42});

      render(
        <PictureInPictureProvider>
          <SeerExplorerSessionsProvider>
            <SeerExplorerContent
              getPageReferrer={mockGetPageReferrer}
              onClose={() => {}}
            />
          </SeerExplorerSessionsProvider>
        </PictureInPictureProvider>,
        {organization}
      );

      const textarea = await getSeerExplorerInput();
      await userEvent.type(textarea, 'hello');
      await userEvent.keyboard('{Enter}');

      expect(sendMessage).toHaveBeenCalledWith('hello');
      expect(textarea).toBeEmptyDOMElement();
      expect(sessionStorage.getItem(`${INPUT_STORAGE_KEY_PREFIX}:42`)).toBeNull();
    });
  });

  describe('Read-only State', () => {
    it('prevents continuing a loaded run without billing attribution', async () => {
      const sendMessage = jest.fn();
      jest
        .spyOn(useSeerExplorerModule, 'useSeerExplorer')
        .mockReturnValue({
          ...defaultHookReturn,
          runId: 123,
          billingFeature: null,
          sendMessage,
          sessionData: {
            blocks: [],
            status: 'completed',
            updated_at: '2024-01-01T00:00:00Z',
          },
        });

      render(
        <PictureInPictureProvider>
          <SeerExplorerSessionsProvider>
            <SeerExplorerContent
              getPageReferrer={mockGetPageReferrer}
              onClose={() => {}}
            />
          </SeerExplorerSessionsProvider>
        </PictureInPictureProvider>,
        {organization}
      );

      const textarea = await screen.findByTestId('seer-explorer-input');
      expect(textarea).toBeDisabled();
      expect(textarea).toHaveAttribute(
        'placeholder',
        'Start a new chat to keep talking to Seer'
      );
      expect(sendMessage).not.toHaveBeenCalled();
    });

    it('starts a forwarded query in a new run when the open run is unattributed', async () => {
      const sendMessage = jest.fn();
      jest
        .spyOn(useSeerExplorerModule, 'useSeerExplorer')
        .mockReturnValue({
          ...defaultHookReturn,
          runId: 123,
          billingFeature: null,
          sendMessage,
          sessionData: {
            blocks: [],
            status: 'completed',
            updated_at: '2024-01-01T00:00:00Z',
          },
        });

      render(
        <PictureInPictureProvider>
          <SeerExplorerSessionsProvider>
            <SeerExplorerContent
              appendInitialQuery
              getPageReferrer={mockGetPageReferrer}
              initialQuery="why is this slow?"
              initialQueryReferrer="autofix"
              onClose={() => {}}
            />
          </SeerExplorerSessionsProvider>
        </PictureInPictureProvider>,
        {organization}
      );

      await waitFor(() => {
        expect(sendMessage).toHaveBeenCalledWith(
          'why is this slow?',
          undefined,
          null,
          undefined,
          'autofix'
        );
      });
      expect(sendMessage).not.toHaveBeenCalledWith('why is this slow?');
    });

    it('prevents continuation until the run billing state has loaded', async () => {
      jest
        .spyOn(useSeerExplorerModule, 'useSeerExplorer')
        .mockReturnValue({
          ...defaultHookReturn,
          runId: 123,
          hasLoadedSession: false,
          billingFeature: null,
        });

      render(
        <PictureInPictureProvider>
          <SeerExplorerSessionsProvider>
            <SeerExplorerContent
              getPageReferrer={mockGetPageReferrer}
              onClose={() => {}}
            />
          </SeerExplorerSessionsProvider>
        </PictureInPictureProvider>,
        {organization}
      );

      const textarea = await screen.findByTestId('seer-explorer-input');
      expect(textarea).toBeDisabled();
      expect(textarea).toHaveAttribute('placeholder', 'Loading conversation…');
    });

    it('keeps a newly created optimistic session writable when its first GET fails', async () => {
      jest
        .spyOn(useSeerExplorerModule, 'useSeerExplorer')
        .mockReturnValue({
          ...defaultHookReturn,
          runId: 123,
          hasLoadedSession: false,
          billingFeature: null,
          isError: true,
          sessionData: {
            blocks: [
              {
                id: 'optimistic-user',
                loading: false,
                message: {role: 'user', content: 'Why is this slow?'},
                timestamp: '2024-01-01T00:00:00Z',
              },
            ],
            status: 'processing',
            updated_at: '2024-01-01T00:00:00Z',
          },
        });

      render(
        <PictureInPictureProvider>
          <SeerExplorerSessionsProvider>
            <SeerExplorerContent
              getPageReferrer={mockGetPageReferrer}
              onClose={() => {}}
            />
          </SeerExplorerSessionsProvider>
        </PictureInPictureProvider>,
        {organization}
      );

      const editor = await getSeerExplorerInput();
      await userEvent.type(editor, 'follow up');
      expect(editor).toHaveTextContent('follow up');
    });

    it('disables input when session owner differs from current user', async () => {
      ConfigStore.set('user', UserFixture({id: '1'}));
      jest
        .spyOn(useSeerExplorerModule, 'useSeerExplorer')
        .mockReturnValue({
          ...defaultHookReturn,
          sessionData: {
            blocks: [],
            status: 'completed',
            updated_at: '2024-01-01T00:00:00Z',
            owner_user_id: 2,
          },
        });

      render(
        <PictureInPictureProvider>
          <SeerExplorerSessionsProvider>
            <SeerExplorerContent
              getPageReferrer={mockGetPageReferrer}
              onClose={() => {}}
            />
          </SeerExplorerSessionsProvider>
        </PictureInPictureProvider>,
        {organization}
      );

      const textarea = await screen.findByTestId('seer-explorer-input');
      await waitFor(() => expect(textarea).toBeDisabled());
      expect(textarea).toHaveAttribute(
        'placeholder',
        'This conversation is owned by another user and is read-only'
      );
    });

    it('keeps write approval with the owner on a shared run', async () => {
      ConfigStore.set('user', UserFixture({id: '1'}));
      jest
        .spyOn(useSeerExplorerModule, 'useSeerExplorer')
        .mockReturnValue({
          ...defaultHookReturn,
          runId: 123,
          ownerOnly: false,
          sessionData: {
            blocks: [
              {
                id: 'message-1',
                message: {role: 'user', content: 'Mute this monitor'},
                timestamp: '2024-01-01T00:00:00Z',
              },
            ],
            status: 'awaiting_user_input',
            pending_user_input: {
              id: 'input-1',
              input_type: 'agent_write_approval',
              data: {required_scopes: ['alerts:write'], session_id: 'session-1'},
            },
            updated_at: '2024-01-01T00:01:00Z',
            owner_user_id: 2,
          },
        });

      render(
        <PictureInPictureProvider>
          <SeerExplorerSessionsProvider>
            <SeerExplorerContent
              getPageReferrer={mockGetPageReferrer}
              onClose={() => {}}
            />
          </SeerExplorerSessionsProvider>
        </PictureInPictureProvider>,
        {organization}
      );

      const textarea = await screen.findByTestId('seer-explorer-input');
      await waitFor(() => expect(textarea).toBeEnabled());
      expect(
        screen.getByText('Waiting for the conversation owner to respond.')
      ).toBeInTheDocument();
      expect(screen.queryByRole('button', {name: 'Approve'})).not.toBeInTheDocument();
    });

    it('does not check repo access or resume the run for a teammate', async () => {
      ConfigStore.set('user', UserFixture({id: '1'}));
      const respondToUserInput = jest.fn();
      const repoAccess = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/seer/repo-access/`,
        body: {status: 'found'},
      });
      jest
        .spyOn(useSeerExplorerModule, 'useSeerExplorer')
        .mockReturnValue({
          ...defaultHookReturn,
          runId: 123,
          ownerOnly: false,
          respondToUserInput,
          sessionData: {
            blocks: [
              {
                id: 'message-1',
                message: {role: 'user', content: 'Fix this'},
                timestamp: '2024-01-01T00:00:00Z',
              },
            ],
            status: 'awaiting_user_input',
            pending_user_input: {
              id: 'input-1',
              input_type: 'connect_scm',
              data: {repo_name: 'acme/app', failure_reason: 'no_scm_integration'},
            },
            updated_at: '2024-01-01T00:01:00Z',
            owner_user_id: 2,
          },
        });

      render(
        <PictureInPictureProvider>
          <SeerExplorerSessionsProvider>
            <SeerExplorerContent
              getPageReferrer={mockGetPageReferrer}
              onClose={() => {}}
            />
          </SeerExplorerSessionsProvider>
        </PictureInPictureProvider>,
        {organization}
      );

      const textarea = await screen.findByTestId('seer-explorer-input');
      await waitFor(() => expect(textarea).toBeEnabled());
      expect(screen.queryByTestId('seer-explorer-pending-input')).not.toBeInTheDocument();
      expect(repoAccess).not.toHaveBeenCalled();
      expect(respondToUserInput).not.toHaveBeenCalled();
    });

    it('enables input when owner id matches current user', async () => {
      ConfigStore.set('user', UserFixture({id: '1'}));
      jest
        .spyOn(useSeerExplorerModule, 'useSeerExplorer')
        .mockReturnValue({
          ...defaultHookReturn,
          sessionData: {
            blocks: [],
            status: 'completed',
            updated_at: '2024-01-01T00:00:00Z',
            owner_user_id: 1,
          },
        });

      render(
        <PictureInPictureProvider>
          <SeerExplorerSessionsProvider>
            <SeerExplorerContent
              getPageReferrer={mockGetPageReferrer}
              onClose={() => {}}
            />
          </SeerExplorerSessionsProvider>
        </PictureInPictureProvider>,
        {organization}
      );

      const textarea = await screen.findByTestId('seer-explorer-input');
      await waitFor(() => expect(textarea).toBeEnabled());
      expect(textarea).toHaveAttribute(
        'data-placeholder',
        'Ask Seer a question, or press / for commands.'
      );
    });

    it('enables input when owner_user_id is undefined', async () => {
      ConfigStore.set('user', UserFixture({id: '1'}));
      jest
        .spyOn(useSeerExplorerModule, 'useSeerExplorer')
        .mockReturnValue({
          ...defaultHookReturn,
          sessionData: {
            blocks: [],
            status: 'completed',
            updated_at: '2024-01-01T00:00:00Z',
            owner_user_id: undefined,
          },
        });

      render(
        <PictureInPictureProvider>
          <SeerExplorerSessionsProvider>
            <SeerExplorerContent
              getPageReferrer={mockGetPageReferrer}
              onClose={() => {}}
            />
          </SeerExplorerSessionsProvider>
        </PictureInPictureProvider>,
        {organization}
      );

      const textarea = await screen.findByTestId('seer-explorer-input');
      await waitFor(() => expect(textarea).toBeEnabled());
    });
  });

  describe('Composer toolbar', () => {
    function renderContent() {
      render(
        <PictureInPictureProvider>
          <SeerExplorerSessionsProvider>
            <SeerExplorerContent
              getPageReferrer={mockGetPageReferrer}
              onClose={() => {}}
            />
          </SeerExplorerSessionsProvider>
        </PictureInPictureProvider>,
        {organization}
      );
    }

    it('shows the commands menu in the composer toolbar', async () => {
      renderContent();
      const commands = await screen.findByRole('button', {name: 'Commands'});
      expect(screen.getByTestId('seer-composer-toolbar')).toContainElement(commands);
    });

    it('shows settings in the composer toolbar when Seer can be docked', async () => {
      render(
        <PictureInPictureProvider>
          <SeerExplorerSessionsProvider>
            <SeerExplorerContent
              getPageReferrer={mockGetPageReferrer}
              onClose={() => {}}
              onSidebarPositionChange={() => {}}
            />
          </SeerExplorerSessionsProvider>
        </PictureInPictureProvider>,
        {organization}
      );
      const settings = await screen.findByRole('button', {name: 'Seer settings'});
      expect(screen.getByTestId('seer-composer-toolbar')).toContainElement(settings);
    });

    it('hides settings from non-employees when Seer cannot be docked', async () => {
      renderContent();
      await screen.findByRole('button', {name: 'Commands'});
      expect(
        screen.queryByRole('button', {name: 'Seer settings'})
      ).not.toBeInTheDocument();
    });
  });

  describe('Picture-in-Picture', () => {
    afterEach(() => {
      delete (window as {documentPictureInPicture?: unknown}).documentPictureInPicture;
    });

    it('does not show the pop-out button when PiP is unsupported', async () => {
      render(
        <PictureInPictureProvider>
          <SeerExplorerSessionsProvider>
            <SeerExplorerContent
              getPageReferrer={mockGetPageReferrer}
              onClose={() => {}}
            />
          </SeerExplorerSessionsProvider>
        </PictureInPictureProvider>,
        {organization}
      );
      await screen.findByTestId('seer-explorer-input');
      expect(
        screen.queryByRole('button', {name: 'Open in a separate window'})
      ).not.toBeInTheDocument();
    });

    it('shows the pop-out button and requests a window on click', async () => {
      const requestWindow = jest
        .fn()
        .mockResolvedValue({
          document: document.implementation.createHTMLDocument('pip'),
          close: jest.fn(),
          focus: jest.fn(),
          addEventListener: jest.fn(),
          removeEventListener: jest.fn(),
          closed: false,
        });
      Object.defineProperty(window, 'documentPictureInPicture', {
        configurable: true,
        writable: true,
        value: {requestWindow, window: null},
      });

      render(
        <PictureInPictureProvider>
          <SeerExplorerSessionsProvider>
            <SeerExplorerContent
              getPageReferrer={mockGetPageReferrer}
              onClose={() => {}}
            />
          </SeerExplorerSessionsProvider>
        </PictureInPictureProvider>,
        {organization}
      );

      const button = await screen.findByRole('button', {
        name: 'Open in a separate window',
      });
      await userEvent.click(button);
      await waitFor(() => expect(requestWindow).toHaveBeenCalled());
    });

    it('requests a window when selecting Windowed from Seer settings', async () => {
      const requestWindow = jest
        .fn()
        .mockResolvedValue({
          document: document.implementation.createHTMLDocument('pip'),
          close: jest.fn(),
          focus: jest.fn(),
          addEventListener: jest.fn(),
          removeEventListener: jest.fn(),
          closed: false,
        });
      Object.defineProperty(window, 'documentPictureInPicture', {
        configurable: true,
        writable: true,
        value: {requestWindow, window: null},
      });

      render(
        <PictureInPictureProvider>
          <SeerExplorerSessionsProvider>
            <SeerExplorerContent
              getPageReferrer={mockGetPageReferrer}
              onClose={() => {}}
              sidebarPosition="auto"
              onSidebarPositionChange={() => {}}
            />
          </SeerExplorerSessionsProvider>
        </PictureInPictureProvider>,
        {organization}
      );

      const input = await screen.findByTestId('seer-explorer-input');

      // The content auto-focuses the textarea ~100ms after opening. Wait for that
      // to settle first — otherwise it steals focus from (and closes) the dock
      // menu mid-interaction, dropping the `Windowed` item.
      await waitFor(() => expect(input).toHaveFocus());

      await userEvent.click(screen.getByRole('button', {name: 'Seer settings'}));
      await userEvent.click(await screen.findByRole('option', {name: 'Windowed'}));
      await waitFor(() => expect(requestWindow).toHaveBeenCalled());
    });
  });

  describe('Slack agent reminder', () => {
    it('hides the reminder while drafting and restores it when cleared', async () => {
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/integrations/`,
        method: 'GET',
        body: [OrganizationIntegrationsFixture()],
      });

      render(
        <PictureInPictureProvider>
          <SeerExplorerSessionsProvider>
            <SeerExplorerContent
              getPageReferrer={mockGetPageReferrer}
              onClose={() => {}}
            />
          </SeerExplorerSessionsProvider>
        </PictureInPictureProvider>,
        {organization}
      );

      const reminder = await screen.findByText(/Want to chat in Slack/);
      expect(isInaccessible(reminder)).toBe(false);
      const editor = await getSeerExplorerInput();
      await userEvent.type(editor, 'Investigate this');
      expect(isInaccessible(reminder)).toBe(true);
      await userEvent.clear(editor);
      expect(isInaccessible(reminder)).toBe(false);
    });

    it.each([
      {state: 'not installed', integrations: [], hook: {}},
      {
        state: 'outdated',
        integrations: [OrganizationIntegrationsFixture({outOfDate: true})],
        hook: {},
      },
      {
        state: 'loading',
        integrations: [OrganizationIntegrationsFixture()],
        hook: {isBusy: true},
      },
      {
        state: 'failed to load',
        integrations: [OrganizationIntegrationsFixture()],
        hook: {isError: true},
      },
    ])('omits the reminder when $state', async ({integrations, hook}) => {
      jest
        .spyOn(useSeerExplorerModule, 'useSeerExplorer')
        .mockReturnValue({...defaultHookReturn, ...hook});
      const queryClient = await prefetchSlackIntegrations(organization, integrations);

      render(
        <QueryClientProvider client={queryClient}>
          <PictureInPictureProvider>
            <SeerExplorerSessionsProvider>
              <SeerExplorerContent
                getPageReferrer={mockGetPageReferrer}
                onClose={() => {}}
              />
            </SeerExplorerSessionsProvider>
          </PictureInPictureProvider>
        </QueryClientProvider>,
        {organization}
      );

      await screen.findByTestId('seer-explorer-input');
      expect(screen.queryByText(/Want to chat in Slack/)).not.toBeInTheDocument();
    });

    it('shows a send error in place of the reminder', async () => {
      const integrations = [OrganizationIntegrationsFixture()];
      jest
        .spyOn(useSeerExplorerModule, 'useSeerExplorer')
        .mockReturnValue({...defaultHookReturn, requestError: {query: 'Failed message'}});
      // Loaded up front, so the reminder would already be on screen without the error.
      const queryClient = await prefetchSlackIntegrations(organization, integrations);

      render(
        <QueryClientProvider client={queryClient}>
          <PictureInPictureProvider>
            <SeerExplorerSessionsProvider>
              <SeerExplorerContent
                getPageReferrer={mockGetPageReferrer}
                onClose={() => {}}
              />
            </SeerExplorerSessionsProvider>
          </PictureInPictureProvider>
        </QueryClientProvider>,
        {organization}
      );

      expect(
        await screen.findByText(
          'There was an error sending your message, wait and try again.'
        )
      ).toBeInTheDocument();
      expect(screen.queryByText(/Want to chat in Slack/)).not.toBeInTheDocument();
    });

    it('keeps the reminder for an empty read-only conversation', async () => {
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/integrations/`,
        method: 'GET',
        body: [OrganizationIntegrationsFixture()],
      });
      ConfigStore.set('user', UserFixture({id: '1'}));
      jest
        .spyOn(useSeerExplorerModule, 'useSeerExplorer')
        .mockReturnValue({
          ...defaultHookReturn,
          sessionData: {
            blocks: [],
            status: 'completed',
            updated_at: '2024-01-01T00:00:00Z',
            owner_user_id: 2,
          },
        });

      render(
        <PictureInPictureProvider>
          <SeerExplorerSessionsProvider>
            <SeerExplorerContent
              getPageReferrer={mockGetPageReferrer}
              onClose={() => {}}
            />
          </SeerExplorerSessionsProvider>
        </PictureInPictureProvider>,
        {organization}
      );

      expect(await screen.findByText(/Want to chat in Slack/)).toBeVisible();
      expect(screen.getByTestId('seer-explorer-input')).toBeDisabled();
    });
  });

  describe('Slack upgrade alert', () => {
    const outdatedSlackIntegration = OrganizationIntegrationsFixture({outOfDate: true});

    const upgradeNudgeText =
      'Chat, ask questions, and debug with Sentry in the new Slack app. Please reinstall the Slack app to get started.';

    it('shows the reinstall nudge when Slack is outdated and the user can manage integrations', async () => {
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/integrations/`,
        method: 'GET',
        body: [outdatedSlackIntegration],
      });

      render(
        <PictureInPictureProvider>
          <SeerExplorerSessionsProvider>
            <SeerExplorerContent
              getPageReferrer={mockGetPageReferrer}
              onClose={() => {}}
            />
          </SeerExplorerSessionsProvider>
        </PictureInPictureProvider>,
        {organization}
      );

      const nudge = await screen.findByText(upgradeNudgeText);
      expect(screen.getByRole('button', {name: 'Update Now'})).toBeInTheDocument();
      // Shares the alert slot above the composer.
      expect(
        nudge.compareDocumentPosition(screen.getByTestId('seer-explorer-input')) &
          Node.DOCUMENT_POSITION_FOLLOWING
      ).toBeTruthy();
    });

    it('hides the reinstall nudge when the user cannot manage integrations', async () => {
      const memberOrg = OrganizationFixture({
        openMembership: true,
        features: ['seer-explorer'],
        hideAiFeatures: false,
        access: ['org:read', 'project:read', 'team:read', 'alerts:read'],
      });

      MockApiClient.addMockResponse({
        url: `/organizations/${memberOrg.slug}/integrations/`,
        method: 'GET',
        body: [outdatedSlackIntegration],
      });

      render(
        <PictureInPictureProvider>
          <SeerExplorerSessionsProvider>
            <SeerExplorerContent
              getPageReferrer={mockGetPageReferrer}
              onClose={() => {}}
            />
          </SeerExplorerSessionsProvider>
        </PictureInPictureProvider>,
        {organization: memberOrg}
      );

      await screen.findByTestId('seer-explorer-input');
      expect(screen.queryByText(upgradeNudgeText)).not.toBeInTheDocument();
      expect(screen.queryByRole('button', {name: 'Update Now'})).not.toBeInTheDocument();
    });
  });

  describe('/investigate command', () => {
    const investigationsOrganization = OrganizationFixture({
      openMembership: true,
      features: ['seer-explorer', 'investigations'],
      hideAiFeatures: false,
    });

    const IssueDetailContext = registerLLMContext('issue-detail', () => {
      useLLMContext({title: 'TypeError in checkout'});
      return null;
    });

    function renderContent(org = investigationsOrganization) {
      return render(
        <PictureInPictureProvider>
          <SeerExplorerSessionsProvider>
            <IssueDetailContext />
            <SeerExplorerContent
              getPageReferrer={mockGetPageReferrer}
              onClose={() => {}}
            />
          </SeerExplorerSessionsProvider>
        </PictureInPictureProvider>,
        {organization: org}
      );
    }

    beforeEach(() => {
      HTMLElement.prototype.scrollIntoView = jest.fn();
      ProjectsStore.loadInitialData([
        ProjectFixture({id: '1', slug: 'member', isMember: true}),
        ProjectFixture({id: '2', slug: 'other', isMember: false}),
      ]);
      // An empty selection is My Projects.
      PageFiltersStore.onInitializeUrlState(PageFiltersFixture({projects: []}));
    });

    it('starts an investigation from the page context and opens it', async () => {
      const sendMessage = jest.fn();
      jest
        .spyOn(useSeerExplorerModule, 'useSeerExplorer')
        .mockReturnValue({...defaultHookReturn, sendMessage});
      const createMock = MockApiClient.addMockResponse({
        url: `/organizations/${investigationsOrganization.slug}/investigations/`,
        method: 'POST',
        body: {id: '4567'},
      });

      const {router} = renderContent();

      await userEvent.type(await getSeerExplorerInput(), '/inv');
      await screen.findByText(/Start an investigation of this page/);
      await userEvent.keyboard('{Enter}');

      // Selecting the command only completes it, leaving room for a question.
      expect(await getSeerExplorerInput()).toHaveTextContent('/investigate');
      expect(createMock).not.toHaveBeenCalled();
      await userEvent.keyboard('{Enter}');

      await waitFor(() =>
        expect(router.location.pathname).toBe(
          `/organizations/${investigationsOrganization.slug}/seer/investigations/4567/`
        )
      );
      expect(createMock).toHaveBeenCalledWith(
        expect.anything(),
        expect.objectContaining({
          data: {
            source: {
              type: 'manual',
              prompt: 'Investigate what I am looking at on this page.',
              timeRange: {
                start: expect.stringMatching(/Z$/),
                end: expect.stringMatching(/Z$/),
              },
              seed: {
                pageContext: expect.objectContaining({
                  nodes: [
                    expect.objectContaining({
                      nodeType: 'issue-detail',
                      data: {title: 'TypeError in checkout'},
                    }),
                  ],
                }),
                // This route has no structured context, so what's on screen goes too.
                screenshot: expect.any(String),
              },
            },
            projectIds: [1],
          },
          query: {version: 2},
        })
      );
      expect(sendMessage).not.toHaveBeenCalled();
    });

    describe('opening the new notebook', () => {
      afterEach(async () => {
        try {
          cleanup();
          await act(() => jest.runOnlyPendingTimersAsync());
        } finally {
          jest.useRealTimers();
        }
      });

      it('shows live progress and new blocks without a reload', async () => {
        jest.useFakeTimers();
        const user = userEvent.setup({advanceTimers: jest.advanceTimersByTime});
        const {slug} = investigationsOrganization;
        const notebook = InvestigationDetailFixture({id: '4567', blocks: []});
        const detailUrl = `/organizations/${slug}/notebooks/${notebook.id}/`;
        const running = InvestigationDetailFixture({
          ...notebook,
          workflowReport: {
            runId: 'workflow-1',
            status: 'running',
            phase: 'broad_scan',
            active: true,
            activity: [],
            hypotheses: [],
            hypothesisBlockKeys: [],
            summary: null,
          },
        });

        // Once Seer accepts the run, only the notebook GET includes its workflow report.
        MockApiClient.addMockResponse({
          url: `/organizations/${slug}/investigations/`,
          method: 'POST',
          body: notebook,
        });
        MockApiClient.addMockResponse({url: detailUrl, body: running});
        MockApiClient.addMockResponse({url: `${detailUrl}comment-counts/`, body: {}});
        MockApiClient.addMockResponse({url: `${detailUrl}comments/`, body: []});
        MockApiClient.addMockResponse({
          url: `${detailUrl}presence/`,
          method: 'PUT',
          body: {viewers: [], total: 0, heartbeatIntervalMs: 5000},
        });

        render(
          <PictureInPictureProvider>
            <SeerExplorerSessionsProvider>
              <SeerExplorerContent
                getPageReferrer={mockGetPageReferrer}
                onClose={() => {}}
              />
              <Outlet />
            </SeerExplorerSessionsProvider>
          </PictureInPictureProvider>,
          {
            organization: investigationsOrganization,
            initialRouterConfig: {
              location: {pathname: '/'},
              route: '/',
              children: [
                {
                  path: 'organizations/:orgId/seer/investigations/:investigationId/',
                  Component: InvestigationDetailView,
                },
              ],
            },
          }
        );

        await user.type(await getSeerExplorerInput(), '/investigate why?{Enter}');
        expect(await screen.findByText('Seer is gathering context')).toBeInTheDocument();

        MockApiClient.addMockResponse({
          url: detailUrl,
          body: {
            ...running,
            blockCount: 1,
            blocks: [
              InvestigationBlockFixture({content: 'Checkout queries slowed down.'}),
            ],
          },
        });
        await act(() => jest.advanceTimersByTimeAsync(2000));
        expect(
          await screen.findByText('Checkout queries slowed down.')
        ).toBeInTheDocument();
      });
    });

    it('uses a question typed after the command as the prompt', async () => {
      const sendMessage = jest.fn();
      jest
        .spyOn(useSeerExplorerModule, 'useSeerExplorer')
        .mockReturnValue({...defaultHookReturn, sendMessage});
      PageFiltersStore.onInitializeUrlState(PageFiltersFixture({projects: [2]}));
      const createMock = MockApiClient.addMockResponse({
        url: `/organizations/${investigationsOrganization.slug}/investigations/`,
        method: 'POST',
        body: {id: '4567'},
      });

      renderContent();

      await userEvent.type(
        await getSeerExplorerInput(),
        '/investigate why did checkout slow down?{Enter}'
      );

      await waitFor(() =>
        expect(createMock).toHaveBeenCalledWith(
          expect.anything(),
          expect.objectContaining({
            data: expect.objectContaining({
              source: expect.objectContaining({
                type: 'manual',
                prompt: 'why did checkout slow down?',
              }),
              projectIds: [2],
            }),
            query: {version: 2},
          })
        )
      );
      expect(sendMessage).not.toHaveBeenCalled();
      expect(await getSeerExplorerInput()).toBeEmptyDOMElement();
    });

    it('takes a question typed after picking the command from the menu', async () => {
      const sendMessage = jest.fn();
      jest
        .spyOn(useSeerExplorerModule, 'useSeerExplorer')
        .mockReturnValue({...defaultHookReturn, sendMessage});
      const createMock = MockApiClient.addMockResponse({
        url: `/organizations/${investigationsOrganization.slug}/investigations/`,
        method: 'POST',
        body: {id: '4567'},
      });

      renderContent();

      await userEvent.type(await getSeerExplorerInput(), '/inv');
      await userEvent.click(
        await screen.findByText(/Start an investigation of this page/)
      );
      expect(await getSeerExplorerInput()).toHaveFocus();
      await userEvent.keyboard('why did checkout slow down?{Enter}');

      await waitFor(() =>
        expect(createMock).toHaveBeenCalledWith(
          expect.anything(),
          expect.objectContaining({
            data: expect.objectContaining({
              source: expect.objectContaining({prompt: 'why did checkout slow down?'}),
            }),
          })
        )
      );
      expect(sendMessage).not.toHaveBeenCalled();
    });

    it('falls back to every accessible project when My Projects is empty', async () => {
      ProjectsStore.loadInitialData([
        ProjectFixture({id: '1', slug: 'first', isMember: false}),
        ProjectFixture({id: '2', slug: 'second', isMember: false}),
      ]);
      const createMock = MockApiClient.addMockResponse({
        url: `/organizations/${investigationsOrganization.slug}/investigations/`,
        method: 'POST',
        body: {id: '4567'},
      });

      renderContent();

      await userEvent.type(await getSeerExplorerInput(), '/investigate why?{Enter}');

      await waitFor(() =>
        expect(createMock).toHaveBeenCalledWith(
          expect.anything(),
          expect.objectContaining({data: expect.objectContaining({projectIds: [1, 2]})})
        )
      );
    });

    it('leaves out the screen capture where the page has structured context', async () => {
      const createMock = MockApiClient.addMockResponse({
        url: `/organizations/${investigationsOrganization.slug}/investigations/`,
        method: 'POST',
        body: {id: '4567'},
      });

      jest
        .spyOn(seerExplorerUtils, 'usePageReferrer')
        .mockReturnValue({getPageReferrer: () => '/issues/'});

      renderContent();

      await userEvent.type(await getSeerExplorerInput(), '/investigate why?{Enter}');

      await waitFor(() => expect(createMock).toHaveBeenCalled());
      const {seed} = createMock.mock.calls[0][1].data.source;
      expect(seed.pageContext.nodes).toEqual([
        expect.objectContaining({nodeType: 'issue-detail'}),
      ]);
      expect(seed).not.toHaveProperty('screenshot');
    });

    it("doesn't widen a selection that matches no project", async () => {
      // A pinned project that isn't loaded, e.g. one from a stale URL.
      PageFiltersStore.onInitializeUrlState(PageFiltersFixture({projects: [99]}));
      const createMock = MockApiClient.addMockResponse({
        url: `/organizations/${investigationsOrganization.slug}/investigations/`,
        method: 'POST',
        body: {id: '4567'},
      });

      renderContent();

      await userEvent.type(await getSeerExplorerInput(), '/investigate why?{Enter}');

      expect(
        await screen.findByText('There are no projects to investigate.')
      ).toBeInTheDocument();
      expect(createMock).not.toHaveBeenCalled();
      expect(await getSeerExplorerInput()).toHaveTextContent('/investigate why?');
    });

    it("sends the page's date range and environments", async () => {
      PageFiltersStore.onInitializeUrlState(
        PageFiltersFixture({
          projects: [1],
          environments: ['production'],
          datetime: {
            start: '2026-10-01T00:00:00',
            end: '2026-10-02T12:00:00',
            period: null,
            utc: true,
          },
        })
      );
      const createMock = MockApiClient.addMockResponse({
        url: `/organizations/${investigationsOrganization.slug}/investigations/`,
        method: 'POST',
        body: {id: '4567'},
      });

      renderContent();

      await userEvent.type(await getSeerExplorerInput(), '/investigate why?{Enter}');

      await waitFor(() =>
        expect(createMock).toHaveBeenCalledWith(
          expect.anything(),
          expect.objectContaining({
            data: expect.objectContaining({
              source: expect.objectContaining({
                timeRange: {start: '2026-10-01T00:00:00Z', end: '2026-10-02T12:00:00Z'},
                seed: expect.objectContaining({environments: ['production']}),
              }),
            }),
          })
        )
      );
    });

    it('keeps the question when the investigation fails to start', async () => {
      const sendMessage = jest.fn();
      jest
        .spyOn(useSeerExplorerModule, 'useSeerExplorer')
        .mockReturnValue({...defaultHookReturn, sendMessage});
      const createMock = MockApiClient.addMockResponse({
        url: `/organizations/${investigationsOrganization.slug}/investigations/`,
        method: 'POST',
        statusCode: 400,
        body: {source: 'Investigation context is too large.'},
      });

      const {router} = renderContent();

      await userEvent.type(await getSeerExplorerInput(), '/investigate why?{Enter}');

      await waitFor(() => expect(createMock).toHaveBeenCalled());
      expect(
        await screen.findByText('Unable to start investigation.')
      ).toBeInTheDocument();
      expect(await getSeerExplorerInput()).toHaveTextContent('/investigate why?');
      expect(router.location.pathname).not.toContain('/investigations/');
      expect(sendMessage).not.toHaveBeenCalled();
    });

    it('starts an investigation while Seer is responding', async () => {
      const sendMessage = jest.fn();
      jest
        .spyOn(useSeerExplorerModule, 'useSeerExplorer')
        .mockReturnValue({...defaultHookReturn, isBusy: true, sendMessage});
      const createMock = MockApiClient.addMockResponse({
        url: `/organizations/${investigationsOrganization.slug}/investigations/`,
        method: 'POST',
        body: {id: '4567'},
      });

      renderContent();

      await userEvent.type(
        await getSeerExplorerInput(),
        '/investigate why did checkout slow down?{Enter}'
      );

      await waitFor(() =>
        expect(createMock).toHaveBeenCalledWith(
          expect.anything(),
          expect.objectContaining({
            data: expect.objectContaining({
              source: expect.objectContaining({prompt: 'why did checkout slow down?'}),
            }),
          })
        )
      );
      expect(sendMessage).not.toHaveBeenCalled();
    });

    it.each([
      [
        'the investigations feature',
        OrganizationFixture({
          openMembership: true,
          features: ['seer-explorer'],
          hideAiFeatures: false,
        }),
      ],
      [
        'open membership',
        OrganizationFixture({
          openMembership: false,
          features: ['seer-explorer', 'investigations'],
          hideAiFeatures: false,
        }),
      ],
    ])('is not offered without %s', async (_, org) => {
      const sendMessage = jest.fn();
      jest
        .spyOn(useSeerExplorerModule, 'useSeerExplorer')
        .mockReturnValue({...defaultHookReturn, sendMessage});

      renderContent(org);

      await userEvent.type(await getSeerExplorerInput(), '/');
      await screen.findByText('Start a new session');
      expect(
        screen.queryByText(/Start an investigation of this page/)
      ).not.toBeInTheDocument();

      await userEvent.keyboard('investigate why?{Enter}');
      expect(sendMessage).toHaveBeenCalledWith('/investigate why?');
    });
  });

  describe('Out of credits', () => {
    const creditsOrganization = OrganizationFixture({
      openMembership: true,
      features: ['seer-explorer', 'token-billed-seer-enabled', 'investigations'],
      hideAiFeatures: false,
    });

    beforeEach(() => {
      MockApiClient.addMockResponse({
        url: `/organizations/${creditsOrganization.slug}/seer/chat-models/`,
        body: SeerModelsFixture(),
      });
      MockApiClient.addMockResponse({
        url: `/organizations/${creditsOrganization.slug}/seer/chat-model-selection/`,
        body: {last_model_selection: null, default_model_selection: null},
      });
    });

    function mockCreditCheck(
      hasEnoughCredits: boolean,
      denialReason: SeerCreditDenialReason | null = null
    ) {
      return MockApiClient.addMockResponse({
        url: `/organizations/${creditsOrganization.slug}/seer/credit-check/`,
        match: [MockApiClient.matchQuery({operation: 'agent_chat_message'})],
        body: {hasEnoughCredits, denialReason},
      });
    }

    function mockSingleRunReplyCreditCheck(
      hasEnoughCredits: boolean,
      denialReason: SeerCreditDenialReason | null = null
    ) {
      return MockApiClient.addMockResponse({
        url: `/organizations/${creditsOrganization.slug}/seer/credit-check/`,
        match: [
          MockApiClient.matchQuery({
            operation: 'autofix_single_run_reply',
            billing_feature: 4,
          }),
        ],
        body: {hasEnoughCredits, denialReason},
      });
    }

    function contentTree(
      initialQuery?: string,
      initialQueryReferrer?: SeerExplorerChatReferrer
    ) {
      return (
        <PictureInPictureProvider>
          <SeerExplorerSessionsProvider>
            <SeerExplorerContent
              getPageReferrer={mockGetPageReferrer}
              onClose={() => {}}
              initialQuery={initialQuery}
              initialQueryReferrer={initialQueryReferrer}
            />
          </SeerExplorerSessionsProvider>
        </PictureInPictureProvider>
      );
    }

    function renderContent({
      org = creditsOrganization,
      initialQuery,
      initialQueryReferrer,
    }: {
      initialQuery?: string;
      initialQueryReferrer?: SeerExplorerChatReferrer;
      org?: typeof creditsOrganization;
    } = {}) {
      return render(contentTree(initialQuery, initialQueryReferrer), {organization: org});
    }

    it('checks a pending restart for a new run instead of a chat message', async () => {
      const singleRunOrganization = OrganizationFixture({
        ...creditsOrganization,
        features: [...creditsOrganization.features, 'autofix-single-run'],
      });
      mockCreditCheck(true);
      MockApiClient.addMockResponse({
        url: `/organizations/${creditsOrganization.slug}/seer/credit-check/`,
        match: [MockApiClient.matchQuery({operation: 'autofix_single_run'})],
        body: {hasEnoughCredits: false},
      });
      jest
        .spyOn(useSeerExplorerModule, 'useSeerExplorer')
        .mockReturnValue(defaultHookReturn);

      function PendingRestart() {
        const dispatch = useSeerExplorerChatDispatch();
        useEffect(() => {
          dispatch({type: 'set pending restart', payload: {onSubmit: jest.fn()}});
        }, [dispatch]);
        return null;
      }

      render(
        <Fragment>
          <PendingRestart />
          {contentTree()}
        </Fragment>,
        {
          organization: singleRunOrganization,
          additionalWrapper: SeerExplorerChatStateProvider,
        }
      );

      expect(
        await screen.findByTestId('seer-explorer-out-of-credits')
      ).toBeInTheDocument();
    });

    it('shows the CTA above the composer and keeps the draft instead of sending', async () => {
      mockCreditCheck(false);
      const sendMessage = jest.fn();
      jest
        .spyOn(useSeerExplorerModule, 'useSeerExplorer')
        .mockReturnValue({...defaultHookReturn, sendMessage});

      renderContent();

      const cta = await screen.findByTestId('seer-explorer-out-of-credits');
      const textarea = await getSeerExplorerInput();
      expect(
        cta.compareDocumentPosition(textarea) & Node.DOCUMENT_POSITION_FOLLOWING
      ).toBeTruthy();

      await userEvent.type(textarea, 'Test message');
      expect(screen.getByRole('button', {name: 'Send message'})).toBeDisabled();
      await userEvent.keyboard('{Enter}');

      expect(sendMessage).not.toHaveBeenCalled();
      expect(textarea).toHaveTextContent('Test message');
    });

    it('tells the CTA why the chat was denied credit', async () => {
      // getsentry fills in the CTA; this stand-in shows what it was asked for.
      registerOverride(
        'component:seer-out-of-credits-cta',
        () =>
          function StubOutOfCreditsCta({reason, denialReason}: SeerOutOfCreditsCtaProps) {
            return (
              <div data-test-id="seer-out-of-credits-cta">{`${reason} ${denialReason}`}</div>
            );
          }
      );
      mockCreditCheck(false, 'daily_cap_exceeded');

      renderContent();

      expect(await screen.findByTestId('seer-out-of-credits-cta')).toHaveTextContent(
        'agent-chat daily_cap_exceeded'
      );
    });

    it('hides the suggested questions', async () => {
      mockCreditCheck(false);

      renderContent();

      await screen.findByTestId('seer-explorer-out-of-credits');
      expect(
        screen.queryByRole('button', {
          name: 'Which of my open issues are getting worse, not better?',
        })
      ).not.toBeInTheDocument();
    });

    it('puts a forwarded question in the composer instead of sending it', async () => {
      mockCreditCheck(false);
      const sendMessage = jest.fn();
      jest
        .spyOn(useSeerExplorerModule, 'useSeerExplorer')
        .mockReturnValue({...defaultHookReturn, sendMessage});

      renderContent({initialQuery: 'why is this slow?'});

      await screen.findByTestId('seer-explorer-out-of-credits');
      expect(await getSeerExplorerInput()).toHaveTextContent('why is this slow?');
      expect(sendMessage).not.toHaveBeenCalled();
    });

    it('keeps the referrer of a forwarded question sent after credits return', async () => {
      mockCreditCheck(false);
      const sendMessage = jest.fn();
      jest
        .spyOn(useSeerExplorerModule, 'useSeerExplorer')
        .mockReturnValue({...defaultHookReturn, sendMessage});

      renderContent({
        initialQuery: 'why is this slow?',
        initialQueryReferrer: 'command_palette.tab',
      });
      await screen.findByTestId('seer-explorer-out-of-credits');
      expect(await getSeerExplorerInput()).toHaveTextContent('why is this slow?');

      mockCreditCheck(true);
      act(() => {
        window.dispatchEvent(new Event('visibilitychange'));
      });
      await waitFor(() =>
        expect(
          screen.queryByTestId('seer-explorer-out-of-credits')
        ).not.toBeInTheDocument()
      );
      await userEvent.click(screen.getByRole('button', {name: 'Send message'}));

      expect(sendMessage).toHaveBeenCalledWith(
        'why is this slow?',
        undefined,
        undefined,
        undefined,
        'command_palette.tab'
      );
    });

    it('sends a forwarded question once the check says there are credits', async () => {
      const creditCheck = mockCreditCheck(true);
      const sendMessage = jest.fn();
      jest
        .spyOn(useSeerExplorerModule, 'useSeerExplorer')
        .mockReturnValue({...defaultHookReturn, sendMessage});

      renderContent({initialQuery: 'why is this slow?'});

      await waitFor(() => {
        expect(sendMessage).toHaveBeenCalledWith(
          'why is this slow?',
          undefined,
          undefined,
          undefined,
          undefined
        );
      });
      expect(creditCheck).toHaveBeenCalledTimes(1);
      expect(
        screen.queryByTestId('seer-explorer-out-of-credits')
      ).not.toBeInTheDocument();
    });

    it('holds the user’s own sends until a forwarded question goes out', async () => {
      let answerCreditCheck!: () => void;
      MockApiClient.addMockResponse({
        url: `/organizations/${creditsOrganization.slug}/seer/credit-check/`,
        match: [MockApiClient.matchQuery({operation: 'agent_chat_message'})],
        body: {hasEnoughCredits: true},
        asyncDelay: new Promise<void>(resolve => {
          answerCreditCheck = resolve;
        }),
      });
      const sendMessage = jest.fn();
      jest
        .spyOn(useSeerExplorerModule, 'useSeerExplorer')
        .mockReturnValue({...defaultHookReturn, sendMessage});

      renderContent({initialQuery: 'why is this slow?'});

      // The check hasn't answered, so the forwarded question is still waiting.
      const textarea = await getSeerExplorerInput();
      await userEvent.type(textarea, 'my own question');
      expect(screen.getByRole('button', {name: 'Send message'})).toBeDisabled();
      await userEvent.keyboard('{Enter}');
      expect(sendMessage).not.toHaveBeenCalled();

      answerCreditCheck();

      await waitFor(() => {
        expect(sendMessage).toHaveBeenCalledWith(
          'why is this slow?',
          undefined,
          undefined,
          undefined,
          undefined
        );
      });
      expect(sendMessage).toHaveBeenCalledTimes(1);
      expect(textarea).toHaveTextContent('my own question');
      expect(screen.getByRole('button', {name: 'Send message'})).toBeEnabled();
    });

    it('waits for its own credit check instead of an earlier panel’s answer', async () => {
      mockCreditCheck(false);
      const sendMessage = jest.fn();
      jest
        .spyOn(useSeerExplorerModule, 'useSeerExplorer')
        .mockReturnValue({...defaultHookReturn, sendMessage});

      // Each forward remounts the panel, which keeps the query cache.
      function ForwardAgain() {
        const [forwarded, setForwarded] = useState<string>();
        return (
          <PictureInPictureProvider>
            <SeerExplorerSessionsProvider>
              <button onClick={() => setForwarded('why is this slow?')}>
                Forward a question
              </button>
              <SeerExplorerContent
                key={forwarded ?? 'first'}
                getPageReferrer={mockGetPageReferrer}
                onClose={() => {}}
                initialQuery={forwarded}
              />
            </SeerExplorerSessionsProvider>
          </PictureInPictureProvider>
        );
      }

      render(<ForwardAgain />, {organization: creditsOrganization});
      await screen.findByTestId('seer-explorer-out-of-credits');

      // A billing member tops up before the next question is forwarded.
      let answerCreditCheck!: () => void;
      MockApiClient.addMockResponse({
        url: `/organizations/${creditsOrganization.slug}/seer/credit-check/`,
        match: [MockApiClient.matchQuery({operation: 'agent_chat_message'})],
        body: {hasEnoughCredits: true},
        asyncDelay: new Promise<void>(resolve => {
          answerCreditCheck = resolve;
        }),
      });
      await userEvent.click(screen.getByRole('button', {name: 'Forward a question'}));

      // The cached "out of credits" doesn't park the question in the composer.
      expect(await getSeerExplorerInput()).not.toHaveTextContent('why is this slow?');
      expect(sendMessage).not.toHaveBeenCalled();

      answerCreditCheck();

      await waitFor(() => {
        expect(sendMessage).toHaveBeenCalledWith(
          'why is this slow?',
          undefined,
          undefined,
          undefined,
          undefined
        );
      });
    });

    it('shows the credits notice instead of retrying a timed out message', async () => {
      mockCreditCheck(false);
      const sendMessage = jest.fn();
      jest
        .spyOn(useSeerExplorerModule, 'useSeerExplorer')
        .mockReturnValue({
          ...defaultHookReturn,
          isTimedOut: true,
          runId: 123,
          sendMessage,
          sessionData: {
            blocks: [
              {
                id: 'user-1',
                message: {role: 'user', content: 'Timed out question'},
                timestamp: '2024-01-01T00:00:00Z',
              },
            ],
            status: 'error',
            updated_at: '2024-01-01T00:01:00Z',
            failure_reason: 'timeout',
          },
        });

      renderContent();

      await screen.findByTestId('seer-explorer-out-of-credits');
      // One alert at a time, and a retry can't be afforded anyway.
      expect(screen.queryByText('Response timed out.')).not.toBeInTheDocument();
      expect(screen.queryByRole('button', {name: 'Retry'})).not.toBeInTheDocument();
    });

    it('does not start an investigation', async () => {
      mockCreditCheck(false);
      HTMLElement.prototype.scrollIntoView = jest.fn();
      ProjectsStore.loadInitialData([
        ProjectFixture({id: '1', slug: 'member', isMember: true}),
      ]);
      PageFiltersStore.onInitializeUrlState(PageFiltersFixture({projects: []}));
      const createMock = MockApiClient.addMockResponse({
        url: `/organizations/${creditsOrganization.slug}/notebooks/`,
        method: 'POST',
        body: {id: '4567'},
      });

      renderContent();

      await screen.findByTestId('seer-explorer-out-of-credits');
      await userEvent.type(await getSeerExplorerInput(), '/investigate why?{Enter}');

      expect(createMock).not.toHaveBeenCalled();
      expect(await getSeerExplorerInput()).toHaveTextContent('/investigate why?');
    });

    it('sends as before when the organization has credits', async () => {
      const creditCheck = mockCreditCheck(true);
      const sendMessage = jest.fn();
      jest
        .spyOn(useSeerExplorerModule, 'useSeerExplorer')
        .mockReturnValue({...defaultHookReturn, sendMessage});

      renderContent();

      await waitFor(() => expect(creditCheck).toHaveBeenCalled());
      await userEvent.type(await getSeerExplorerInput(), 'Test message{Enter}');

      expect(sendMessage).toHaveBeenCalledWith('Test message');
      expect(
        screen.queryByTestId('seer-explorer-out-of-credits')
      ).not.toBeInTheDocument();
    });

    it('sends a reply to an Autofix single run even when a new chat is unaffordable', async () => {
      jest.spyOn(useSeerExplorerModule, 'useSeerExplorer').mockRestore();
      mockCreditCheck(false);
      const runId = 42;
      const url = `/organizations/${creditsOrganization.slug}/seer/explorer-chat/${runId}/`;
      const replyCreditCheck = mockSingleRunReplyCreditCheck(true);
      MockApiClient.addMockResponse({
        url,
        body: {
          feature_id: 'autofix_single_run',
          billing_feature: 4,
          session: {
            blocks: [
              {
                id: 'analysis',
                message: {role: 'assistant', content: 'Autofix found the root cause.'},
                timestamp: '2024-01-01T00:01:00Z',
              },
            ],
            run_id: runId,
            status: 'completed',
            updated_at: '2024-01-01T00:01:00Z',
          },
        },
      });
      const reply = MockApiClient.addMockResponse({
        url,
        method: 'POST',
        body: {run_id: runId},
      });

      function OpenRun() {
        const dispatch = useSeerExplorerChatDispatch();
        useEffect(() => {
          dispatch({type: 'set run id', payload: runId});
        }, [dispatch]);
        return null;
      }

      render(
        <SeerExplorerChatStateProvider>
          <OpenRun />
          {contentTree()}
        </SeerExplorerChatStateProvider>,
        {organization: creditsOrganization}
      );

      await screen.findByText('Autofix found the root cause.');
      await waitFor(() => expect(replyCreditCheck).toHaveBeenCalled());
      await userEvent.type(await getSeerExplorerInput(), 'Continue with the fix{Enter}');

      expect(reply).toHaveBeenCalledWith(
        url,
        expect.objectContaining({
          data: expect.objectContaining({query: 'Continue with the fix'}),
        })
      );
      expect(
        screen.queryByTestId('seer-explorer-out-of-credits')
      ).not.toBeInTheDocument();
    });

    describe('an autofix card that cannot afford its next step', () => {
      const groupId = '1';
      const chatBlocks = [
        {
          id: 'msg-1',
          message: {role: 'user' as const, content: 'Why is JAVASCRIPT-1 happening?'},
          timestamp: '2024-01-01T00:00:00Z',
          loading: false,
        },
        {
          id: 'msg-2',
          message: {
            role: 'assistant' as const,
            content: `{% autofixRef %}${JSON.stringify({id: groupId, shortId: 'JAVASCRIPT-1', runId: 42, step: 'root_cause'})}{% /autofixRef %}`,
          },
          timestamp: '2024-01-01T00:01:00Z',
          loading: false,
        },
      ];

      // getsentry fills in the CTA; this stand-in shows what it was asked for.
      function StubOutOfCreditsCta({
        reason,
        variant = 'warning',
      }: SeerOutOfCreditsCtaProps) {
        return <div data-test-id="seer-out-of-credits-cta">{`${variant} ${reason}`}</div>;
      }

      beforeEach(() => {
        jest
          .spyOn(useSeerExplorerModule, 'useSeerExplorer')
          .mockReturnValue({
            ...defaultHookReturn,
            runId: 123,
            sessionData: {
              blocks: chatBlocks,
              status: 'completed',
              updated_at: '2024-01-01T00:01:00Z',
            },
          });
        MockApiClient.addMockResponse({
          url: `/organizations/${creditsOrganization.slug}/issues/${groupId}/autofix/`,
          body: {
            autofix: {
              run_id: 42,
              status: 'completed',
              updated_at: '2024-01-01T00:01:00Z',
              blocks: [
                {
                  id: 'block-0',
                  timestamp: '2024-01-01T00:01:00Z',
                  message: {
                    role: 'assistant',
                    content: 'Finished root_cause',
                    metadata: {step: 'root_cause'},
                  },
                  artifacts: [
                    {
                      key: 'root_cause',
                      reason: 'Done',
                      data: {
                        one_line_description: 'The cache key collides across orgs',
                        five_whys: [],
                      },
                    },
                  ],
                },
              ],
            },
          },
        });
        MockApiClient.addMockResponse({
          url: `/organizations/${creditsOrganization.slug}/seer/credit-check/`,
          match: [MockApiClient.matchQuery({operation: 'autofix_solution'})],
          body: {hasEnoughCredits: false},
        });
      });

      it('shows the autofix CTA above the composer', async () => {
        mockCreditCheck(true);

        renderContent();

        const cta = await screen.findByTestId('seer-explorer-autofix-out-of-credits');
        const textarea = await getSeerExplorerInput();
        expect(
          cta.compareDocumentPosition(textarea) & Node.DOCUMENT_POSITION_FOLLOWING
        ).toBeTruthy();
        expect(
          screen.queryByTestId('seer-explorer-out-of-credits')
        ).not.toBeInTheDocument();
      });

      it('tells the autofix CTA why the card was denied credit', async () => {
        registerOverride(
          'component:seer-out-of-credits-cta',
          () =>
            function DenialReasonCta({reason, denialReason}: SeerOutOfCreditsCtaProps) {
              return (
                <div data-test-id="seer-out-of-credits-cta">{`${reason} ${denialReason}`}</div>
              );
            }
        );
        mockCreditCheck(true);
        MockApiClient.addMockResponse({
          url: `/organizations/${creditsOrganization.slug}/seer/credit-check/`,
          match: [MockApiClient.matchQuery({operation: 'autofix_solution'})],
          body: {hasEnoughCredits: false, denialReason: 'daily_cap_exceeded'},
        });

        renderContent();

        const cta = await screen.findByTestId('seer-explorer-autofix-out-of-credits');
        expect(cta).toHaveTextContent('autofix-continue daily_cap_exceeded');
      });

      it('shows only the chat CTA when the chat is out of credits too', async () => {
        mockCreditCheck(false);

        renderContent();

        await screen.findByTestId('seer-explorer-out-of-credits');
        await waitFor(() =>
          expect(
            screen.queryByTestId('seer-explorer-autofix-out-of-credits')
          ).not.toBeInTheDocument()
        );
      });

      it('waits for the chat’s own check before showing the autofix CTA', async () => {
        let answerChatCheck!: () => void;
        MockApiClient.addMockResponse({
          url: `/organizations/${creditsOrganization.slug}/seer/credit-check/`,
          match: [MockApiClient.matchQuery({operation: 'agent_chat_message'})],
          body: {hasEnoughCredits: true},
          asyncDelay: new Promise<void>(resolve => {
            answerChatCheck = resolve;
          }),
        });
        const queryClient = makeTestQueryClient();

        render(
          <QueryClientProvider client={queryClient}>{contentTree()}</QueryClientProvider>,
          {organization: creditsOrganization}
        );

        // The card's answer lands while the chat's is still out. Showing the
        // card's CTA now could swap it for the chat's a moment later.
        await waitFor(() =>
          expect(
            queryClient.getQueryState(
              seerCreditCheckApiOptions(creditsOrganization, 'autofix_solution').queryKey
            )?.status
          ).toBe('success')
        );
        // React Query hands the answer to the card a macrotask later; let it land.
        await act(() => new Promise(resolve => setTimeout(resolve, 0)));
        expect(
          screen.queryByTestId('seer-explorer-autofix-out-of-credits')
        ).not.toBeInTheDocument();

        act(() => answerChatCheck());
        expect(
          await screen.findByTestId('seer-explorer-autofix-out-of-credits')
        ).toBeInTheDocument();
      });

      it('leaves the CTA to the card while a question stands in for the composer', async () => {
        registerOverride('component:seer-out-of-credits-cta', () => StubOutOfCreditsCta);
        jest
          .spyOn(useSeerExplorerModule, 'useSeerExplorer')
          .mockReturnValue({
            ...defaultHookReturn,
            runId: 123,
            sessionData: {
              blocks: chatBlocks,
              status: 'awaiting_user_input',
              pending_user_input: {
                id: 'input-1',
                input_type: 'ask_user_question',
                data: {
                  questions: [
                    {
                      question: 'Which project should we focus on?',
                      options: [{label: 'sentry-unreal', description: 'Unreal SDK'}],
                    },
                  ],
                },
              },
              updated_at: '2024-01-01T00:01:00Z',
            },
          });

        renderContent();

        expect(
          await screen.findByText('Which project should we focus on?')
        ).toBeInTheDocument();
        expect(await screen.findByTestId('seer-out-of-credits-cta')).toHaveTextContent(
          'muted autofix-continue'
        );
        expect(
          screen.queryByTestId('seer-explorer-autofix-out-of-credits')
        ).not.toBeInTheDocument();
      });
    });

    describe('after running out', () => {
      // The test `rerender` mounts a new QueryClient, which would drop the credit
      // check these tests watch, so they keep their own.
      let queryClient: QueryClient;
      beforeEach(() => {
        queryClient = makeTestQueryClient();
      });
      function tree() {
        return (
          <QueryClientProvider client={queryClient}>{contentTree()}</QueryClientProvider>
        );
      }

      it('rechecks credits when Seer stops a reply for credits', async () => {
        const useSeerExplorerSpy = jest
          .spyOn(useSeerExplorerModule, 'useSeerExplorer')
          .mockReturnValue({...defaultHookReturn, runId: 123});
        const creditCheck = mockCreditCheck(true);
        const {rerender} = render(tree(), {organization: creditsOrganization});
        await waitFor(() => expect(creditCheck).toHaveBeenCalled());

        mockCreditCheck(false);
        useSeerExplorerSpy.mockReturnValue({
          ...defaultHookReturn,
          runId: 123,
          sessionData: {
            blocks: [],
            status: 'error',
            updated_at: '2024-01-01T00:01:00Z',
            failure_reason: 'out_of_credits',
          },
        });
        rerender(tree());

        expect(
          await screen.findByTestId('seer-explorer-out-of-credits')
        ).toBeInTheDocument();
      });

      it('rechecks credits when a send is refused for credits', async () => {
        const useSeerExplorerSpy = jest
          .spyOn(useSeerExplorerModule, 'useSeerExplorer')
          .mockReturnValue(defaultHookReturn);
        const creditCheck = mockCreditCheck(true);
        const {rerender} = render(tree(), {organization: creditsOrganization});
        await waitFor(() => expect(creditCheck).toHaveBeenCalled());

        mockCreditCheck(false);
        useSeerExplorerSpy.mockReturnValue({
          ...defaultHookReturn,
          requestError: {query: 'Why is this slow?', isOutOfCredits: true},
        });
        rerender(tree());

        expect(
          await screen.findByTestId('seer-explorer-out-of-credits')
        ).toBeInTheDocument();
        expect(
          screen.queryByText(
            'There was an error sending your message, wait and try again.'
          )
        ).not.toBeInTheDocument();
      });

      it('rechecks credits for each send refused for credits', async () => {
        const useSeerExplorerSpy = jest
          .spyOn(useSeerExplorerModule, 'useSeerExplorer')
          .mockReturnValue(defaultHookReturn);
        // The check keeps saying there are credits, so sending stays possible.
        const creditCheck = mockCreditCheck(true);
        const {rerender} = render(tree(), {organization: creditsOrganization});
        await waitFor(() => expect(creditCheck).toHaveBeenCalledTimes(1));

        useSeerExplorerSpy.mockReturnValue({
          ...defaultHookReturn,
          requestError: {query: 'Why is this slow?', isOutOfCredits: true},
        });
        rerender(tree());
        await waitFor(() => expect(creditCheck).toHaveBeenCalledTimes(2));

        useSeerExplorerSpy.mockReturnValue({
          ...defaultHookReturn,
          requestError: {query: 'Why is this slow?', isOutOfCredits: true},
        });
        rerender(tree());
        await waitFor(() => expect(creditCheck).toHaveBeenCalledTimes(3));
      });

      it("rechecks a single run's reply credits when a reply is refused for credits", async () => {
        const singleRun = {
          ...defaultHookReturn,
          runId: 42,
          featureId: 'autofix_single_run',
          billingFeature: 4,
        };
        const useSeerExplorerSpy = jest
          .spyOn(useSeerExplorerModule, 'useSeerExplorer')
          .mockReturnValue(singleRun);
        const replyCreditCheck = mockSingleRunReplyCreditCheck(true);
        const {rerender} = render(tree(), {organization: creditsOrganization});
        await waitFor(() => expect(replyCreditCheck).toHaveBeenCalled());

        mockSingleRunReplyCreditCheck(false);
        useSeerExplorerSpy.mockReturnValue({
          ...singleRun,
          requestError: {query: 'Continue with the fix', isOutOfCredits: true},
        });
        rerender(tree());

        expect(
          await screen.findByTestId('seer-explorer-out-of-credits')
        ).toBeInTheDocument();
      });
    });

    it('does not check credits without token-billed Seer', async () => {
      const creditCheck = mockCreditCheck(false);
      const sendMessage = jest.fn();
      jest
        .spyOn(useSeerExplorerModule, 'useSeerExplorer')
        .mockReturnValue({...defaultHookReturn, sendMessage});

      renderContent({org: organization});

      await userEvent.type(await getSeerExplorerInput(), 'Test message{Enter}');

      expect(sendMessage).toHaveBeenCalledWith('Test message');
      expect(creditCheck).not.toHaveBeenCalled();
    });

    it('does not check credits on a read-only conversation', async () => {
      const creditCheck = mockCreditCheck(false);
      ConfigStore.set('user', UserFixture({id: '1'}));
      jest
        .spyOn(useSeerExplorerModule, 'useSeerExplorer')
        .mockReturnValue({
          ...defaultHookReturn,
          sessionData: {
            blocks: [],
            status: 'completed',
            updated_at: '2024-01-01T00:00:00Z',
            owner_user_id: 2,
          },
        });

      renderContent();

      await waitFor(() =>
        expect(screen.getByTestId('seer-explorer-input')).toBeDisabled()
      );
      expect(creditCheck).not.toHaveBeenCalled();
    });

    it('does not check credits while Seer waits on an answer', async () => {
      const creditCheck = mockCreditCheck(false);
      jest
        .spyOn(useSeerExplorerModule, 'useSeerExplorer')
        .mockReturnValue({
          ...defaultHookReturn,
          runId: 123,
          sessionData: {
            blocks: [
              {
                id: 'msg-1',
                message: {role: 'user', content: 'Which project?'},
                timestamp: '2024-01-01T00:00:00Z',
                loading: false,
              },
            ],
            status: 'awaiting_user_input',
            pending_user_input: {
              id: 'input-1',
              input_type: 'ask_user_question',
              data: {
                questions: [
                  {
                    question: 'Which project should we focus on?',
                    options: [{label: 'sentry-unreal', description: 'Unreal SDK'}],
                  },
                ],
              },
            },
            updated_at: '2024-01-01T00:01:00Z',
          },
        });

      renderContent();

      await screen.findByText('Which project should we focus on?');
      expect(creditCheck).not.toHaveBeenCalled();
      expect(
        screen.queryByTestId('seer-explorer-out-of-credits')
      ).not.toBeInTheDocument();
    });
  });
});
