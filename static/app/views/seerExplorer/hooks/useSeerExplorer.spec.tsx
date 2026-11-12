import {useQueryClient, type QueryClient} from '@tanstack/react-query';
import moment from 'moment-timezone';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {SeerModelsFixture} from 'sentry-fixture/seerModels';

import {
  act,
  cleanup,
  renderHookWithProviders,
  waitFor,
} from 'sentry-test/reactTestingLibrary';

import {toast} from '@sentry/scraps/toast';

import {RequestError} from 'sentry/utils/requestError/requestError';
import * as llmContextModule from 'sentry/views/seerExplorer/contexts/llmContext';
import {
  useSeerSelection,
  useSeerSelectionContext,
} from 'sentry/views/seerExplorer/contexts/seerSelection';
import {
  SeerExplorerChatStateProvider,
  useSeerExplorerChatDispatch,
  useSeerExplorerChatState,
} from 'sentry/views/seerExplorer/seerExplorerChatStateContext';
import type {Block, SeerExplorerResponse} from 'sentry/views/seerExplorer/types';
import * as seerExplorerUtils from 'sentry/views/seerExplorer/utils';

import {useSeerExplorer} from './useSeerExplorer';

describe('useSeerExplorer', () => {
  beforeEach(() => {
    MockApiClient.clearMockResponses();
    sessionStorage.clear();
    jest
      .spyOn(seerExplorerUtils, 'usePageReferrer')
      .mockReturnValue({getPageReferrer: () => '/issues/'});
    jest
      .spyOn(llmContextModule, 'useLLMContext')
      .mockReturnValue({
        getLLMContext: () => ({
          version: 0,
          nodes: [],
          location: {url: window.location.href, name: '/issues/', params: {}, query: {}},
        }),
      });
  });

  const organization = OrganizationFixture({
    features: ['seer-explorer'],
    hideAiFeatures: false,
    openMembership: true,
  });

  describe('Initial State', () => {
    it('returns initial state with no session data', () => {
      const {result} = renderHookWithProviders(() => useSeerExplorer(), {
        organization,
        additionalWrapper: SeerExplorerChatStateProvider,
      });

      expect(result.current.sessionData).toBeNull();
      expect(result.current.isBusy).toBe(false);
      expect(result.current.runId).toBeNull();
    });
  });

  describe('sendMessage', () => {
    it('sends message with correct payload for new session', async () => {
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/seer/explorer-chat/`,
        method: 'GET',
        body: {session: null},
      });

      const postMock = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/seer/explorer-chat/`,
        method: 'POST',
        body: {
          run_id: 123,
          message: {
            id: 'msg-1',
            message: {role: 'assistant', content: 'Response content'},
            timestamp: '2024-01-01T00:00:00Z',
            loading: false,
          },
        },
      });

      // Mock the GET request that happens after POST to fetch session state
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/seer/explorer-chat/123/`,
        method: 'GET',
        body: {
          session: {
            blocks: [
              {
                id: 'msg-1',
                message: {role: 'assistant', content: 'Response content'},
                timestamp: '2024-01-01T00:00:00Z',
                loading: false,
              },
            ],
            run_id: 123,
            status: 'completed',
            updated_at: '2024-01-01T00:00:00Z',
          },
        },
      });

      const {result} = renderHookWithProviders(() => useSeerExplorer(), {
        organization,
        additionalWrapper: SeerExplorerChatStateProvider,
      });

      act(() => {
        result.current.sendMessage('Test query');
      });

      await waitFor(() => {
        expect(postMock).toHaveBeenCalledWith(
          `/organizations/${organization.slug}/seer/explorer-chat/`,
          expect.objectContaining({
            method: 'POST',
            data: expect.objectContaining({query: 'Test query'}),
          })
        );

        // Run ID is set to response.run_id
        expect(result.current.runId).toBe(123);
      });
    });

    it('records the referrer only on the message that starts a run', async () => {
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/seer/explorer-chat/`,
        method: 'GET',
        body: {session: null},
      });
      const newRunMock = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/seer/explorer-chat/`,
        method: 'POST',
        body: {run_id: 123},
      });
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/seer/explorer-chat/123/`,
        method: 'GET',
        body: {session: {blocks: [], run_id: 123, status: 'completed'}},
      });
      const continueMock = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/seer/explorer-chat/123/`,
        method: 'POST',
        body: {run_id: 123},
      });

      const {result} = renderHookWithProviders(() => useSeerExplorer(), {
        organization,
        additionalWrapper: SeerExplorerChatStateProvider,
      });

      act(() => {
        result.current.sendMessage(
          'dsn',
          undefined,
          null,
          undefined,
          'command_palette.tab'
        );
      });
      await waitFor(() => expect(result.current.runId).toBe(123));
      expect(newRunMock).toHaveBeenCalledWith(
        `/organizations/${organization.slug}/seer/explorer-chat/`,
        expect.objectContaining({
          data: expect.objectContaining({referrer: 'command_palette.tab'}),
        })
      );

      act(() => {
        result.current.sendMessage(
          'more',
          undefined,
          undefined,
          undefined,
          'command_palette.tab'
        );
      });
      await waitFor(() => expect(continueMock).toHaveBeenCalled());
      expect(continueMock.mock.calls[0][1].data.referrer).toBeUndefined();
    });

    it('sends structured JSON on dashboard page with feature flag', async () => {
      jest
        .spyOn(seerExplorerUtils, 'usePageReferrer')
        .mockReturnValue({getPageReferrer: () => '/dashboard/:dashboardId/'});
      const org = OrganizationFixture({features: ['seer-explorer']});
      MockApiClient.addMockResponse({
        url: `/organizations/${org.slug}/seer/explorer-chat/`,
        method: 'GET',
        body: {session: null},
      });
      const postMock = MockApiClient.addMockResponse({
        url: `/organizations/${org.slug}/seer/explorer-chat/`,
        method: 'POST',
        body: {run_id: 1},
      });
      MockApiClient.addMockResponse({
        url: `/organizations/${org.slug}/seer/explorer-chat/1/`,
        method: 'GET',
        body: {session: {blocks: [], run_id: 1, status: 'completed', updated_at: ''}},
      });

      const {result} = renderHookWithProviders(() => useSeerExplorer(), {
        organization: org,
      });
      act(() => {
        result.current.sendMessage('q');
      });

      await waitFor(() => {
        const ctx = postMock.mock.calls[0][1].data.on_page_context;
        expect(JSON.parse(ctx)).toHaveProperty('nodes');
      });
    });

    it.each([
      '/issues/:groupId/replays/',
      '/issues/:groupId/attachments/',
      '/explore/logs/trace/:traceSlug/',
      '/explore/replays/',
      '/explore/replays/:replaySlug/',
      '/monitors/',
      '/monitors/:detectorId/',
      '/monitors/:detectorId/edit/',
      '/monitors/alerts/',
      '/monitors/alerts/:automationId/',
      '/monitors/alerts/:automationId/edit/',
      '/monitors/crons/',
      '/monitors/errors/',
      '/monitors/metrics/',
      '/monitors/mobile-builds/',
      '/monitors/my-monitors/',
      '/monitors/uptime/',
      '/seer/investigations/:investigationId/',
    ])('sends structured JSON on structured-context route %s', async (route: string) => {
      jest
        .spyOn(seerExplorerUtils, 'usePageReferrer')
        .mockReturnValue({getPageReferrer: () => route});
      const org = OrganizationFixture({features: ['seer-explorer']});
      MockApiClient.addMockResponse({
        url: `/organizations/${org.slug}/seer/explorer-chat/`,
        method: 'GET',
        body: {session: null},
      });
      const postMock = MockApiClient.addMockResponse({
        url: `/organizations/${org.slug}/seer/explorer-chat/`,
        method: 'POST',
        body: {run_id: 1},
      });
      MockApiClient.addMockResponse({
        url: `/organizations/${org.slug}/seer/explorer-chat/1/`,
        method: 'GET',
        body: {session: {blocks: [], run_id: 1, status: 'completed', updated_at: ''}},
      });

      const {result} = renderHookWithProviders(() => useSeerExplorer(), {
        organization: org,
      });
      act(() => {
        result.current.sendMessage('q');
      });

      await waitFor(() => {
        const ctx = postMock.mock.calls[0][1].data.on_page_context;
        expect(JSON.parse(ctx)).toHaveProperty('nodes');
      });
    });

    it('falls back to ASCII screenshot on non-structured-context page', async () => {
      jest
        .spyOn(seerExplorerUtils, 'usePageReferrer')
        .mockReturnValue({getPageReferrer: () => '/settings/account/details/'});
      const org = OrganizationFixture({features: ['seer-explorer']});
      MockApiClient.addMockResponse({
        url: `/organizations/${org.slug}/seer/explorer-chat/`,
        method: 'GET',
        body: {session: null},
      });
      const postMock = MockApiClient.addMockResponse({
        url: `/organizations/${org.slug}/seer/explorer-chat/`,
        method: 'POST',
        body: {run_id: 1},
      });
      MockApiClient.addMockResponse({
        url: `/organizations/${org.slug}/seer/explorer-chat/1/`,
        method: 'GET',
        body: {session: {blocks: [], run_id: 1, status: 'completed', updated_at: ''}},
      });

      const {result} = renderHookWithProviders(() => useSeerExplorer(), {
        organization: org,
      });
      act(() => {
        result.current.sendMessage('q');
      });

      await waitFor(() => {
        // /settings/account/details/ is not in STRUCTURED_CONTEXT_ROUTES — falls back to ASCII snapshot
        const ctx = postMock.mock.calls[0][1].data.on_page_context;
        expect(() => JSON.parse(ctx)).toThrow();
      });
    });

    it('sends page_location even on a non-structured-context page', async () => {
      jest
        .spyOn(seerExplorerUtils, 'usePageReferrer')
        .mockReturnValue({getPageReferrer: () => '/settings/account/details/'});
      const org = OrganizationFixture({features: ['seer-explorer']});
      MockApiClient.addMockResponse({
        url: `/organizations/${org.slug}/seer/explorer-chat/`,
        method: 'GET',
        body: {session: null},
      });
      const postMock = MockApiClient.addMockResponse({
        url: `/organizations/${org.slug}/seer/explorer-chat/`,
        method: 'POST',
        body: {run_id: 1},
      });
      MockApiClient.addMockResponse({
        url: `/organizations/${org.slug}/seer/explorer-chat/1/`,
        method: 'GET',
        body: {session: {blocks: [], run_id: 1, status: 'completed', updated_at: ''}},
      });

      const {result} = renderHookWithProviders(() => useSeerExplorer(), {
        organization: org,
      });
      act(() => {
        result.current.sendMessage('q');
      });

      // Location is independent of the structured-context allowlist — the ASCII
      // branch reports it too.
      await waitFor(() => {
        expect(postMock.mock.calls[0][1].data.page_location).toEqual(
          expect.objectContaining({url: window.location.href})
        );
        // Local (zone name in brackets) then UTC, as display strings.
        const sentAt = postMock.mock.calls[0][1].data.sent_at;
        expect(sentAt).toHaveLength(2);
        expect(sentAt[1]).toMatch(/(Z|\+00:00)$/);

        // The offset and the bracketed zone name must describe the same zone.
        // ConfigStore points moment's default at the account timezone preference,
        // so deriving them from different sources yields a contradictory string.
        const [, offset, zone] = sentAt[0].match(/([+-]\d{2}:\d{2}|Z)\[(.+)\]$/) ?? [];
        expect(zone).toBeTruthy();
        expect(moment.tz(zone).format('Z')).toBe(offset === 'Z' ? '+00:00' : offset);
      });
    });

    it('handles API errors gracefully', async () => {
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/seer/explorer-chat/`,
        method: 'GET',
        body: {session: {blocks: [], status: 'completed'}},
      });

      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/seer/explorer-chat/`,
        method: 'POST',
        statusCode: 500,
        body: {detail: 'Server error'},
      });

      const {result} = renderHookWithProviders(() => useSeerExplorer(), {
        organization,
        additionalWrapper: SeerExplorerChatStateProvider,
      });

      // Should handle error without throwing
      act(() => {
        result.current.sendMessage('Test query');
      });
      await waitFor(() => {
        expect(result.current.isBusy).toBe(false);
      });
    });

    it('flags a send refused for credits', async () => {
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/seer/explorer-chat/`,
        method: 'POST',
        statusCode: 402,
        body: {detail: 'Not enough credits'},
      });

      const {result} = renderHookWithProviders(() => useSeerExplorer(), {
        organization,
        additionalWrapper: SeerExplorerChatStateProvider,
      });

      act(() => {
        result.current.sendMessage('Test query');
      });
      await waitFor(() => {
        expect(result.current.requestError).toEqual({
          query: 'Test query',
          isOutOfCredits: true,
        });
      });
    });

    it('keeps the existing chat and exposes the failed query when sending fails', async () => {
      const runId = 'run-with-history';
      const existingBlocks = [
        {
          id: 'user-1',
          message: {role: 'user', content: 'First question'},
          timestamp: '2024-01-01T00:00:00Z',
          loading: false,
        },
        {
          id: 'assistant-1',
          message: {role: 'assistant', content: 'First answer'},
          timestamp: '2024-01-01T00:00:01Z',
          loading: false,
        },
      ];
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/seer/explorer-chat/${runId}/`,
        method: 'GET',
        body: {session: {blocks: existingBlocks, status: 'completed'}},
      });
      const postMock = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/seer/explorer-chat/${runId}/`,
        method: 'POST',
        statusCode: 500,
        body: {detail: 'Server error'},
      });

      const {result} = renderHookWithProviders(() => useSeerExplorer(), {
        organization,
        additionalWrapper: SeerExplorerChatStateProvider,
      });
      act(() => {
        result.current.switchToRun(runId);
      });
      await waitFor(() => {
        expect(result.current.sessionData?.blocks).toHaveLength(2);
      });

      act(() => {
        result.current.sendMessage('Second question');
      });

      await waitFor(() => {
        expect(result.current.requestError).toEqual({
          query: 'Second question',
          isOutOfCredits: false,
        });
      });
      expect(postMock).toHaveBeenCalled();
      expect(result.current.sessionData?.status).toBe('completed');
      expect(result.current.sessionData?.blocks.map(b => b.message.content)).toEqual([
        'First question',
        'First answer',
      ]);

      // The error stays up until a later request succeeds.
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/seer/explorer-chat/${runId}/`,
        method: 'POST',
        body: {run_id: 1},
      });
      act(() => {
        result.current.sendMessage('Second question');
      });
      expect(result.current.requestError).toEqual({
        query: 'Second question',
        isOutOfCredits: false,
      });
      await waitFor(() => {
        expect(result.current.requestError).toBeNull();
      });
    });

    it('keeps the chat and pending question when answering fails', async () => {
      const runId = 'run-with-question';
      const pendingInput = {
        id: 'input-1',
        input_type: 'ask_user_question' as const,
        data: {questions: [{question: 'Which one?', options: [{label: 'A'}]}]},
      };
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/seer/explorer-chat/${runId}/`,
        method: 'GET',
        body: {
          session: {
            blocks: [
              {
                id: 'user-1',
                message: {role: 'user', content: 'First question'},
                timestamp: '2024-01-01T00:00:00Z',
                loading: false,
              },
            ],
            status: 'awaiting_user_input',
            pending_user_input: pendingInput,
          },
        },
      });
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/seer/explorer-update/${runId}/`,
        method: 'POST',
        statusCode: 500,
        body: {detail: 'Server error'},
      });
      const onError = jest.fn();

      const {result} = renderHookWithProviders(() => useSeerExplorer(), {
        organization,
        additionalWrapper: SeerExplorerChatStateProvider,
      });
      act(() => {
        result.current.switchToRun(runId);
      });
      await waitFor(() => {
        expect(result.current.sessionData?.status).toBe('awaiting_user_input');
      });

      act(() => {
        result.current.respondToUserInput('input-1', {answers: ['A']}, {onError});
      });

      await waitFor(() => {
        expect(result.current.requestError).toEqual({});
      });
      expect(onError).toHaveBeenCalled();
      expect(result.current.sessionData?.status).toBe('awaiting_user_input');
      expect(result.current.sessionData?.pending_user_input).toEqual(pendingInput);
      expect(result.current.sessionData?.blocks.map(b => b.message.content)).toEqual([
        'First question',
      ]);
    });

    it('shows where the run is when another answer got there first', async () => {
      const runId = 'run-answered-elsewhere';
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/seer/explorer-chat/${runId}/`,
        method: 'GET',
        body: {
          session: {
            blocks: [],
            status: 'awaiting_user_input',
            pending_user_input: {
              id: 'input-1',
              input_type: 'ask_user_question',
              data: {questions: [{question: 'Which one?', options: [{label: 'A'}]}]},
            },
          },
        },
      });
      const onError = jest.fn();

      const {result} = renderHookWithProviders(() => useSeerExplorer(), {
        organization,
        additionalWrapper: SeerExplorerChatStateProvider,
      });
      act(() => {
        result.current.switchToRun(runId);
      });
      await waitFor(() => {
        expect(result.current.sessionData?.status).toBe('awaiting_user_input');
      });

      // Another tab answered, and the run moved on.
      MockApiClient.clearMockResponses();
      const reload = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/seer/explorer-chat/${runId}/`,
        method: 'GET',
        body: {session: {blocks: [], status: 'processing'}},
      });
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/seer/explorer-update/${runId}/`,
        method: 'POST',
        statusCode: 409,
        body: {detail: 'This input was already answered.', code: 'input_not_pending'},
      });
      act(() => {
        result.current.respondToUserInput('input-1', {answers: ['A']}, {onError});
      });

      await waitFor(() => expect(reload).toHaveBeenCalled());
      await waitFor(() => {
        expect(result.current.sessionData?.status).toBe('processing');
      });
      expect(result.current.sessionData?.pending_user_input).toBeUndefined();
      expect(result.current.requestError).toBeNull();
      expect(onError).not.toHaveBeenCalled();
    });

    it('clears an earlier error when another answer got there first', async () => {
      const runId = 'run-failed-then-answered-elsewhere';
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/seer/explorer-chat/${runId}/`,
        method: 'GET',
        body: {
          session: {
            blocks: [],
            status: 'awaiting_user_input',
            pending_user_input: {
              id: 'input-1',
              input_type: 'ask_user_question',
              data: {questions: [{question: 'Which one?', options: [{label: 'A'}]}]},
            },
          },
        },
      });
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/seer/explorer-update/${runId}/`,
        method: 'POST',
        statusCode: 500,
        body: {detail: 'Server error'},
      });

      const {result} = renderHookWithProviders(() => useSeerExplorer(), {
        organization,
        additionalWrapper: SeerExplorerChatStateProvider,
      });
      act(() => {
        result.current.switchToRun(runId);
      });
      await waitFor(() => {
        expect(result.current.sessionData?.status).toBe('awaiting_user_input');
      });

      // The first answer fails, which shows the error alert.
      act(() => {
        result.current.respondToUserInput('input-1', {answers: ['A']});
      });
      await waitFor(() => {
        expect(result.current.requestError).toEqual({});
      });

      // Before the retry, another tab answered and the run moved on.
      MockApiClient.clearMockResponses();
      const reload = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/seer/explorer-chat/${runId}/`,
        method: 'GET',
        body: {session: {blocks: [], status: 'processing'}},
      });
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/seer/explorer-update/${runId}/`,
        method: 'POST',
        statusCode: 409,
        body: {detail: 'This input was already answered.', code: 'input_not_pending'},
      });
      act(() => {
        result.current.respondToUserInput('input-1', {answers: ['A']});
      });

      await waitFor(() => expect(reload).toHaveBeenCalled());
      await waitFor(() => {
        expect(result.current.sessionData?.status).toBe('processing');
      });
      expect(result.current.requestError).toBeNull();
    });

    it('keeps a newer send in another chat when an older send fails', async () => {
      const runId = 'run-a';
      let failOldSend!: () => void;
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/seer/explorer-chat/${runId}/`,
        method: 'GET',
        body: {session: {blocks: [], status: 'completed'}},
      });
      const oldSendMock = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/seer/explorer-chat/${runId}/`,
        method: 'POST',
        statusCode: 500,
        body: {detail: 'Server error'},
        asyncDelay: new Promise<void>(resolve => {
          failOldSend = resolve;
        }),
      });
      // The new chat's send stays in flight for the rest of the test.
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/seer/explorer-chat/`,
        method: 'POST',
        body: {run_id: 1},
        asyncDelay: new Promise<void>(() => {}),
      });

      let queryClient!: QueryClient;
      const {result} = renderHookWithProviders(
        () => {
          queryClient = useQueryClient();
          return useSeerExplorer();
        },
        {organization, additionalWrapper: SeerExplorerChatStateProvider}
      );
      act(() => {
        result.current.switchToRun(runId);
      });
      await waitFor(() => {
        expect(result.current.sessionData?.status).toBe('completed');
      });

      act(() => {
        result.current.sendMessage('Old chat question');
      });
      act(() => {
        result.current.startNewSession();
      });
      act(() => {
        result.current.sendMessage('New chat question');
      });
      expect(result.current.sessionData?.blocks[0]?.message.content).toBe(
        'New chat question'
      );

      // Let the old request fail and its error handling run to completion.
      await act(async () => {
        failOldSend();
        for (let i = 0; i < 5; i++) {
          await new Promise(resolve => setTimeout(resolve, 0));
        }
      });
      expect(oldSendMock).toHaveBeenCalled();

      // The old failure must not drop the new chat's optimistic blocks or show its error.
      expect(result.current.sessionData?.blocks[0]?.message.content).toBe(
        'New chat question'
      );
      expect(result.current.requestError).toBeNull();

      // The old chat's optimistic "processing" status is rolled back in the background.
      expect(
        queryClient.getQueryData(
          seerExplorerUtils.makeSeerExplorerQueryKey(organization.slug, runId)
        )?.json.session?.status
      ).toBe('completed');
    });

    it('keeps fresher session data when a send fails after the cache was refreshed', async () => {
      const runId = 'run-refreshed';
      const queryKey = seerExplorerUtils.makeSeerExplorerQueryKey(
        organization.slug,
        runId
      );
      const freshData: SeerExplorerResponse = {
        session: {
          blocks: [
            {
              id: 'user-1',
              message: {role: 'user', content: 'Question'},
              timestamp: '2024-01-01T00:00:00Z',
              loading: false,
            },
            {
              id: 'assistant-1',
              message: {role: 'assistant', content: 'Answer from polling'},
              timestamp: '2024-01-01T00:00:01Z',
              loading: false,
            },
          ],
          status: 'completed',
          updated_at: '2024-01-01T00:00:01Z',
        },
      };
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/seer/explorer-chat/${runId}/`,
        method: 'GET',
        body: {session: {blocks: [], status: 'completed'}},
      });

      let queryClient!: QueryClient;
      const {result} = renderHookWithProviders(
        () => {
          queryClient = useQueryClient();
          return useSeerExplorer();
        },
        {organization, additionalWrapper: SeerExplorerChatStateProvider}
      );
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/seer/explorer-chat/${runId}/`,
        method: 'POST',
        statusCode: 500,
        // Polling stores fresher server data after the optimistic update, before the failure.
        body: () => {
          queryClient.setQueryData(queryKey, {
            json: freshData,
            headers: {'X-Hits': 7},
            status: 200,
          });
          return {detail: 'Server error'};
        },
      });
      act(() => {
        result.current.switchToRun(runId);
      });
      await waitFor(() => {
        expect(result.current.sessionData?.status).toBe('completed');
      });

      act(() => {
        result.current.sendMessage('Question');
      });
      await waitFor(() => {
        expect(result.current.requestError).toEqual({
          query: 'Question',
          isOutOfCredits: false,
        });
      });

      expect(queryClient.getQueryData(queryKey)?.json).toEqual(freshData);
      expect(queryClient.getQueryData(queryKey)).toMatchObject({
        headers: {'X-Hits': 7},
        status: 200,
      });
    });

    it('keeps a sent message on screen when a poll returns the old session mid-send', async () => {
      const runId = 'run-stale-poll';
      const url = `/organizations/${organization.slug}/seer/explorer-chat/${runId}/`;
      const block = (id: string, role: Block['message']['role'], content: string) => ({
        id,
        message: {role, content},
        timestamp: '2024-01-01T00:00:00Z',
        loading: role === 'assistant',
      });
      const question = block('user-1', 'user', 'Question');
      MockApiClient.addMockResponse({
        url,
        method: 'GET',
        body: {session: {blocks: [question], status: 'completed'}},
      });
      let finishSend!: () => void;
      MockApiClient.addMockResponse({
        url,
        method: 'POST',
        asyncDelay: new Promise<void>(resolve => {
          finishSend = resolve;
        }),
        body: {run_id: 1},
      });

      let queryClient!: QueryClient;
      const followUpOnScreen: boolean[] = []; // One entry per render.
      const {result} = renderHookWithProviders(
        () => {
          queryClient = useQueryClient();
          const explorer = useSeerExplorer();
          followUpOnScreen.push(
            !!explorer.sessionData?.blocks.some(b => b.message.content === 'Follow-up')
          );
          return explorer;
        },
        {organization, additionalWrapper: SeerExplorerChatStateProvider}
      );
      act(() => result.current.switchToRun(runId));
      await waitFor(() => expect(result.current.sessionData?.status).toBe('completed'));

      act(() => result.current.sendMessage('Follow-up'));
      expect(followUpOnScreen.at(-1)).toBe(true);
      // A poll during the slow send still gets the old session, without the message.
      await act(() =>
        queryClient.refetchQueries({
          queryKey: seerExplorerUtils.makeSeerExplorerQueryKey(organization.slug, runId),
        })
      );

      // The server saves the message, then the send finishes.
      MockApiClient.addMockResponse({
        url,
        method: 'GET',
        asyncDelay: 10,
        body: {
          session: {
            blocks: [
              question,
              block('user-2', 'user', 'Follow-up'),
              block('loading-3', 'assistant', 'Thinking...'),
            ],
            status: 'processing',
            updated_at: new Date().toISOString(),
          },
        },
      });
      act(() => finishSend());
      await waitFor(() =>
        expect(result.current.sessionData?.blocks.map(b => b.id)).toContain('user-2')
      );

      expect(followUpOnScreen.slice(followUpOnScreen.indexOf(true))).not.toContain(false);
    });

    it.each<
      [
        string,
        string,
        RequestError | null,
        (explorer: ReturnType<typeof useSeerExplorer>) => void,
      ]
    >([
      [
        'a message',
        'explorer-chat',
        null,
        explorer => explorer.sendMessage('Use acme/web instead'),
      ],
      [
        'an answer',
        'explorer-update',
        null,
        explorer => explorer.respondToUserInput('input-1', {decision: 'retry'}),
      ],
      [
        'an answer another tab already gave',
        'explorer-update',
        Object.assign(new RequestError('POST', '', new Error('Already answered')), {
          status: 409,
          responseJSON: {code: 'input_not_pending'},
        }),
        explorer => explorer.respondToUserInput('input-1', {decision: 'retry'}),
      ],
    ])(
      'keeps the prompt closed when a poll returns the old session while sending %s',
      async (_, sendEndpoint, error, send) => {
        const runId = 'run-stale-prompt';
        const url = `/organizations/${organization.slug}/seer/explorer-chat/${runId}/`;
        const queryKey = seerExplorerUtils.makeSeerExplorerQueryKey(
          organization.slug,
          runId
        );
        const block = (id: string, role: Block['message']['role'], content: string) => ({
          id,
          message: {role, content},
          timestamp: '2024-01-01T00:00:00Z',
          loading: role === 'assistant',
        });
        const question = block('user-1', 'user', 'Question');
        MockApiClient.addMockResponse({
          url,
          method: 'GET',
          body: {
            session: {
              blocks: [question],
              status: 'awaiting_user_input',
              pending_user_input: {
                id: 'input-1',
                input_type: 'connect_scm',
                data: {repo_name: 'acme/app', failure_reason: 'repo_not_in_sentry'},
              },
            },
          },
        });
        let finishSend!: () => void;
        MockApiClient.addMockResponse({
          url: `/organizations/${organization.slug}/seer/${sendEndpoint}/${runId}/`,
          method: 'POST',
          body: new Promise((resolve, reject) => {
            finishSend = () => (error ? reject(error) : resolve({run_id: 1}));
          }),
        });

        let queryClient!: QueryClient;
        const promptOnScreen: boolean[] = [];
        const {result} = renderHookWithProviders(
          () => {
            queryClient = useQueryClient();
            const explorer = useSeerExplorer();
            promptOnScreen.push(
              explorer.sessionData?.status === 'awaiting_user_input' &&
                !!explorer.sessionData.pending_user_input
            );
            return explorer;
          },
          {organization, additionalWrapper: SeerExplorerChatStateProvider}
        );
        act(() => result.current.switchToRun(runId));
        await waitFor(() =>
          expect(result.current.sessionData?.status).toBe('awaiting_user_input')
        );

        act(() => send(result.current));
        await waitFor(() =>
          expect(result.current.sessionData?.status).toBe('processing')
        );
        const sentAt = promptOnScreen.length;
        await act(() => queryClient.refetchQueries({queryKey}));
        expect(queryClient.getQueryData(queryKey)?.json.session?.status).toBe(
          'awaiting_user_input'
        );
        await waitFor(() => expect(promptOnScreen.length).toBeGreaterThan(sentAt));
        expect(result.current.sessionData?.pending_user_input?.id).toBe('input-1');

        MockApiClient.addMockResponse({
          url,
          method: 'GET',
          asyncDelay: 10,
          body: {
            session: {
              blocks: [
                question,
                block('user-2', 'user', 'Use acme/web instead'),
                block('loading-3', 'assistant', 'Thinking...'),
              ],
              status: 'processing',
              updated_at: new Date().toISOString(),
            },
          },
        });
        act(() => finishSend());
        await waitFor(() =>
          expect(result.current.sessionData?.blocks.map(b => b.id)).toContain('user-2')
        );

        expect(promptOnScreen.slice(sentAt)).not.toContain(true);
      }
    );

    it('keeps newer messages when replying from an out-of-date tab', async () => {
      const runId = 'run-out-of-date';
      const url = `/organizations/${organization.slug}/seer/explorer-chat/${runId}/`;
      const block = (id: string, role: Block['message']['role'], content: string) => ({
        id,
        message: {role, content},
        timestamp: '2024-01-01T00:00:00Z',
        loading: false,
      });
      const loaded = [
        block('user-1', 'user', 'Question'),
        block('assistant-1', 'assistant', 'Answer'),
      ];
      MockApiClient.addMockResponse({
        url,
        method: 'GET',
        body: {session: {blocks: loaded, input_revision: 2, status: 'completed'}},
      });
      const postMock = MockApiClient.addMockResponse({
        url,
        method: 'POST',
        body: {run_id: 1},
      });
      const {result} = renderHookWithProviders(() => useSeerExplorer(), {
        organization,
        additionalWrapper: SeerExplorerChatStateProvider,
      });
      act(() => result.current.switchToRun(runId));
      await waitFor(() => expect(result.current.sessionData?.blocks).toHaveLength(2));

      MockApiClient.addMockResponse({
        url,
        method: 'GET',
        body: {
          session: {
            blocks: [
              ...loaded,
              block('user-2', 'user', 'Teammate question'),
              block('assistant-2', 'assistant', 'Teammate answer'),
              block('user-3', 'user', 'My reply'),
            ],
            status: 'processing',
            updated_at: new Date().toISOString(),
          },
        },
      });
      act(() => result.current.sendMessage('My reply\n'));

      await waitFor(() =>
        expect(
          result.current.sessionData?.blocks.slice(0, -1).map(b => b.message.content)
        ).toEqual([
          'Question',
          'Answer',
          'Teammate question',
          'Teammate answer',
          'My reply\n',
        ])
      );
      expect(postMock.mock.calls[0][1].data.insert_index).toBeUndefined();
      expect(postMock.mock.calls[0][1].data.retry_block_id).toBeUndefined();
      expect(postMock.mock.calls[0][1].data.retry_input_revision).toBeUndefined();
    });

    it('reloads the chat when a retry is out of date', async () => {
      const runId = 'run-stale-retry';
      const url = `/organizations/${organization.slug}/seer/explorer-chat/${runId}/`;
      const block = (id: string, content: string) => ({
        id,
        message: {role: 'user', content},
        timestamp: '2024-01-01T00:00:00Z',
        loading: false,
      });
      const question = block('user-1', 'Question');
      MockApiClient.addMockResponse({
        url,
        method: 'GET',
        body: {session: {blocks: [question], status: 'completed'}},
      });
      const postMock = MockApiClient.addMockResponse({
        url,
        method: 'POST',
        statusCode: 409,
        body: {code: 'stale_retry'},
      });
      const {result} = renderHookWithProviders(() => useSeerExplorer(), {
        organization,
        additionalWrapper: SeerExplorerChatStateProvider,
      });
      act(() => result.current.switchToRun(runId));
      await waitFor(() => expect(result.current.sessionData?.blocks).toHaveLength(1));

      MockApiClient.addMockResponse({
        url,
        method: 'GET',
        body: {
          session: {
            blocks: [question, block('user-2', 'Teammate question')],
            status: 'completed',
          },
        },
      });
      act(() =>
        result.current.sendMessage('Question', {
          blockId: 'user-1',
          inputRevision: 0,
          insertIndex: 0,
        })
      );

      await waitFor(() =>
        expect(result.current.sessionData?.blocks.map(b => b.id)).toEqual([
          'user-1',
          'user-2',
        ])
      );
      expect(postMock).toHaveBeenCalledWith(
        url,
        expect.objectContaining({
          data: expect.objectContaining({
            insert_index: 0,
            retry_block_id: 'user-1',
            retry_input_revision: 0,
          }),
        })
      );
      expect(result.current.requestError).toBeNull();
    });

    it('keeps the alert when an older send succeeds after a newer send failed', async () => {
      const runId = 'run-stale';
      let settleFirstSend!: () => void;
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/seer/explorer-chat/${runId}/`,
        method: 'GET',
        body: {session: {blocks: [], status: 'completed'}},
      });
      const firstSendMock = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/seer/explorer-chat/${runId}/`,
        method: 'POST',
        body: {run_id: 1},
        asyncDelay: new Promise<void>(resolve => {
          settleFirstSend = resolve;
        }),
      });

      const {result} = renderHookWithProviders(() => useSeerExplorer(), {
        organization,
        additionalWrapper: SeerExplorerChatStateProvider,
      });
      act(() => {
        result.current.switchToRun(runId);
      });
      await waitFor(() => {
        expect(result.current.sessionData?.status).toBe('completed');
      });

      act(() => {
        result.current.sendMessage('First question');
      });
      await waitFor(() => {
        expect(firstSendMock).toHaveBeenCalled();
      });

      // Mocks are matched newest first, so only the second send gets the failure.
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/seer/explorer-chat/${runId}/`,
        method: 'POST',
        statusCode: 500,
        body: {detail: 'Server error'},
      });
      act(() => {
        result.current.sendMessage('Second question');
      });
      await waitFor(() => {
        expect(result.current.requestError).toEqual({
          query: 'Second question',
          isOutOfCredits: false,
        });
      });

      // Let the first request succeed and its callbacks run to completion.
      await act(async () => {
        settleFirstSend();
        for (let i = 0; i < 5; i++) {
          await new Promise(resolve => setTimeout(resolve, 0));
        }
      });

      expect(result.current.requestError).toEqual({
        query: 'Second question',
        isOutOfCredits: false,
      });
    });

    // TanStack only calls per-call `mutate` callbacks for an observer's latest mutation, so
    // a caller's rollback (e.g. showing an approval prompt again) never runs for a stale answer.
    it('skips the caller rollback when an older answer fails after a newer one', async () => {
      const runId = 'run-two-answers';
      const updateUrl = `/organizations/${organization.slug}/seer/explorer-update/${runId}/`;
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/seer/explorer-chat/${runId}/`,
        method: 'GET',
        body: {session: {blocks: [], status: 'awaiting_user_input'}},
      });
      const onOlderAnswerError = jest.fn();

      const {result} = renderHookWithProviders(() => useSeerExplorer(), {
        organization,
        additionalWrapper: SeerExplorerChatStateProvider,
      });
      const olderAnswerMock = MockApiClient.addMockResponse({
        url: updateUrl,
        method: 'POST',
        statusCode: 500,
        // The user answers again while the older request is in flight, before it fails.
        body: () => {
          result.current.respondToUserInput('input-2', {decision: 'reject'});
          return {detail: 'Server error'};
        },
        match: [
          MockApiClient.matchData({
            payload: {
              type: 'user_input_response',
              input_id: 'input-1',
              response_data: {decision: 'approve'},
            },
          }),
        ],
      });
      // The newer answer stays in flight for the rest of the test.
      MockApiClient.addMockResponse({
        url: updateUrl,
        method: 'POST',
        body: {run_id: 1},
        asyncDelay: new Promise<void>(() => {}),
        match: [
          MockApiClient.matchData({
            payload: {
              type: 'user_input_response',
              input_id: 'input-2',
              response_data: {decision: 'reject'},
            },
          }),
        ],
      });
      act(() => {
        result.current.switchToRun(runId);
      });
      await waitFor(() => {
        expect(result.current.sessionData?.status).toBe('awaiting_user_input');
      });

      await act(async () => {
        result.current.respondToUserInput(
          'input-1',
          {decision: 'approve'},
          {onError: onOlderAnswerError}
        );
        for (let i = 0; i < 5; i++) {
          await new Promise(resolve => setTimeout(resolve, 0));
        }
      });

      expect(olderAnswerMock).toHaveBeenCalled();
      expect(onOlderAnswerError).not.toHaveBeenCalled();
    });

    it('clears the request error when switching conversations', async () => {
      const runId = 'run-a';
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/seer/explorer-chat/${runId}/`,
        method: 'GET',
        body: {session: {blocks: [], status: 'completed'}},
      });
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/seer/explorer-chat/${runId}/`,
        method: 'POST',
        statusCode: 500,
        body: {detail: 'Server error'},
      });
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/seer/explorer-chat/run-b/`,
        method: 'GET',
        body: {session: {blocks: [], status: 'completed'}},
      });

      const {result} = renderHookWithProviders(() => useSeerExplorer(), {
        organization,
        additionalWrapper: SeerExplorerChatStateProvider,
      });
      act(() => {
        result.current.switchToRun(runId);
      });
      await waitFor(() => {
        expect(result.current.sessionData?.status).toBe('completed');
      });

      act(() => {
        result.current.sendMessage('Will fail');
      });
      await waitFor(() => {
        expect(result.current.requestError).toEqual({
          query: 'Will fail',
          isOutOfCredits: false,
        });
      });

      act(() => {
        result.current.switchToRun('run-b');
      });
      expect(result.current.requestError).toBeNull();

      // Coming back to the original conversation does not bring the stale error back.
      act(() => {
        result.current.switchToRun(runId);
      });
      expect(result.current.requestError).toBeNull();
    });
  });

  describe('table selection', () => {
    const rows = [
      {id: '1', shortId: 'PROJ-1', title: 'TypeError'},
      {id: '2', shortId: 'PROJ-2', title: 'KeyError'},
      {id: '3', shortId: 'PROJ-3', title: 'ValueError'},
    ];
    const selectedIds = ['1', '2'];
    const toSummary = ({shortId, title}: (typeof rows)[number]) => ({shortId, title});

    beforeEach(() => {
      // The selection reaches the page context through the real LLM context registry.
      jest.mocked(llmContextModule.useLLMContext).mockRestore();
    });

    function useExplorerWithSelection() {
      useSeerSelectionContext({itemType: 'issue', rows, selectedIds, toSummary});
      return {explorer: useSeerExplorer(), selection: useSeerSelection()};
    }

    function mockChat() {
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/seer/explorer-chat/`,
        method: 'GET',
        body: {session: null},
      });
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/seer/explorer-chat/1/`,
        method: 'GET',
        body: {session: {blocks: [], run_id: 1, status: 'completed', updated_at: ''}},
      });
      return MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/seer/explorer-chat/`,
        method: 'POST',
        body: {run_id: 1},
      });
    }

    it('sends the selected rows with the page context', async () => {
      const postMock = mockChat();
      const {result} = renderHookWithProviders(useExplorerWithSelection, {organization});
      await waitFor(() => expect(result.current.selection.selection).not.toBeNull());

      act(() => {
        result.current.explorer.sendMessage('what do these have in common?');
      });

      await waitFor(() => expect(postMock).toHaveBeenCalled());
      const snapshot = JSON.parse(postMock.mock.calls[0][1].data.on_page_context);
      expect(snapshot.nodes).toContainEqual(
        expect.objectContaining({
          nodeType: 'selection',
          priority: 0,
          data: expect.objectContaining({
            itemType: 'issue',
            selectedCount: 2,
            allSelected: false,
            selectedItems: [
              {shortId: 'PROJ-1', title: 'TypeError'},
              {shortId: 'PROJ-2', title: 'KeyError'},
            ],
          }),
        })
      );
    });

    it('sends no selection on a page without structured page context', async () => {
      jest
        .spyOn(seerExplorerUtils, 'usePageReferrer')
        .mockReturnValue({getPageReferrer: () => '/settings/account/details/'});
      const postMock = mockChat();
      const {result} = renderHookWithProviders(useExplorerWithSelection, {organization});
      await waitFor(() => expect(result.current.selection.selection).not.toBeNull());

      act(() => {
        result.current.explorer.sendMessage('what is on this page?');
      });

      await waitFor(() => expect(postMock).toHaveBeenCalled());
      const pageContext = postMock.mock.calls[0][1].data.on_page_context;
      expect(() => JSON.parse(pageContext)).toThrow();
      expect(pageContext).not.toContain('selectedCount');
    });

    it('leaves the selection out when it is turned off', async () => {
      const postMock = mockChat();
      const {result} = renderHookWithProviders(useExplorerWithSelection, {organization});
      await waitFor(() => expect(result.current.selection.selection).not.toBeNull());

      act(() => {
        result.current.selection.setIncluded(false);
      });
      act(() => {
        result.current.explorer.sendMessage('what is on this page?');
      });

      await waitFor(() => expect(postMock).toHaveBeenCalled());
      const snapshot = JSON.parse(postMock.mock.calls[0][1].data.on_page_context);
      expect(snapshot.nodes).not.toContainEqual(
        expect.objectContaining({nodeType: 'selection'})
      );
    });
  });

  describe('chat prompts', () => {
    it('clears a pending question only when a retry answers that same question', async () => {
      const postMock = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/seer/explorer-chat/`,
        method: 'POST',
        body: {run_id: 1},
      });
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/seer/explorer-chat/1/`,
        method: 'GET',
        body: {session: {run_id: 1, blocks: [], status: 'completed', updated_at: ''}},
      });
      const {result} = renderHookWithProviders(
        () => ({
          explorer: useSeerExplorer(),
          chatState: useSeerExplorerChatState(),
          dispatch: useSeerExplorerChatDispatch(),
        }),
        {organization, additionalWrapper: SeerExplorerChatStateProvider}
      );
      const pending = {text: 'What about this widget?'};

      act(() => {
        result.current.dispatch({type: 'set chat prompt', payload: pending});
      });
      act(() => {
        result.current.explorer.sendMessage('older reply', undefined, undefined, {
          text: 'Something else?',
        });
      });
      expect(result.current.chatState.chatPrompt).toBe(pending);

      act(() => {
        result.current.explorer.sendMessage('reply', undefined, undefined, {
          text: 'What about this widget?',
        });
      });
      expect(result.current.chatState.chatPrompt).toBeNull();
      await waitFor(() => expect(postMock).toHaveBeenCalledTimes(2));
    });
  });

  describe('switching sessions', () => {
    beforeEach(() => {
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/seer/explorer-chat/123/`,
        method: 'GET',
        body: {session: {blocks: [], status: 'completed'}},
      });
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/seer/explorer-chat/123/`,
        method: 'POST',
        body: {run_id: 123},
      });
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/seer/explorer-update/123/`,
        method: 'POST',
        body: {run_id: 123},
      });

      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/seer/explorer-chat/`,
        method: 'GET',
        body: {session: null},
      });
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/seer/explorer-chat/456/`,
        method: 'GET',
        body: {session: {blocks: [], status: 'completed'}},
      });
    });

    it('startNewSession resets session state', async () => {
      sessionStorage.setItem('seer-explorer-run-id', JSON.stringify(123));

      const {result} = renderHookWithProviders(() => useSeerExplorer(), {
        organization,
        additionalWrapper: SeerExplorerChatStateProvider,
      });

      act(() => {
        result.current.sendMessage('Test query');
        result.current.interruptRun();
      });

      // Wait for the interrupt mutation to complete before resetting
      await waitFor(() => {
        expect(result.current.hasSentInterrupt).toBe(true);
      });

      act(() => {
        result.current.startNewSession();
      });

      expect(result.current.runId).toBeNull();
      expect(result.current.hasSentInterrupt).toBe(false);
    });

    it('switchToRun sets runId and resets session state', async () => {
      sessionStorage.setItem('seer-explorer-run-id', JSON.stringify(123));

      const {result} = renderHookWithProviders(() => useSeerExplorer(), {
        organization,
        additionalWrapper: SeerExplorerChatStateProvider,
      });

      act(() => {
        result.current.sendMessage('Test query');
        result.current.interruptRun();
      });

      // Wait for the interrupt mutation to complete before switching
      await waitFor(() => {
        expect(result.current.hasSentInterrupt).toBe(true);
      });

      act(() => {
        result.current.switchToRun(456);
      });

      await waitFor(() => {
        expect(result.current.runId).toBe(456);
        expect(result.current.hasSentInterrupt).toBe(false);
      });
    });

    it('reads a session that carries no blocks as an empty conversation', async () => {
      // A run with no Seer state behind it (still mirroring, or failed to
      // start) comes back as a status-only session. Reading `blocks` off it
      // unguarded used to throw and take the whole page down with it.
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/seer/explorer-chat/789/`,
        method: 'GET',
        body: {session: {status: 'error'}},
      });

      const {result} = renderHookWithProviders(() => useSeerExplorer(), {
        organization,
        additionalWrapper: SeerExplorerChatStateProvider,
      });

      act(() => {
        result.current.switchToRun(789);
      });

      await waitFor(() => {
        expect(result.current.sessionData?.status).toBe('error');
      });
      expect(result.current.sessionData?.blocks).toEqual([]);
    });

    it.each([
      {owner_only: undefined, expected: true},
      {owner_only: false, expected: false},
    ])(
      'returns ownerOnly $expected when owner_only is $owner_only',
      async ({owner_only, expected}) => {
        MockApiClient.addMockResponse({
          url: `/organizations/${organization.slug}/seer/explorer-chat/123/`,
          method: 'GET',
          body: {session: {blocks: [], status: 'completed'}, owner_only},
        });
        const {result} = renderHookWithProviders(() => useSeerExplorer(), {
          organization,
          additionalWrapper: SeerExplorerChatStateProvider,
        });

        act(() => result.current.switchToRun(123));

        await waitFor(() => expect(result.current.sessionData).not.toBeNull());
        expect(result.current.ownerOnly).toBe(expected);
      }
    );

    it('URL-encodes the runId when building explorer-update URLs', async () => {
      // A runId carrying path separators must be encoded so the same-origin
      // POST can't traverse to another endpoint.
      const maliciousRunId = '../../foo';
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/seer/explorer-chat/..%2F..%2Ffoo/`,
        method: 'GET',
        body: {session: {blocks: [], status: 'processing'}},
      });
      const updateMock = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/seer/explorer-update/..%2F..%2Ffoo/`,
        method: 'POST',
        body: {run_id: 123},
      });

      const {result} = renderHookWithProviders(() => useSeerExplorer(), {
        organization,
        additionalWrapper: SeerExplorerChatStateProvider,
      });

      act(() => {
        result.current.switchToRun(maliciousRunId);
      });

      await waitFor(() => {
        expect(result.current.runId).toBe(maliciousRunId);
      });

      act(() => {
        result.current.interruptRun();
      });

      await waitFor(() => {
        expect(updateMock).toHaveBeenCalled();
      });
    });

    it('flags an errored session with no blocks as a load failure', async () => {
      // Seer can hand back `{session: {status: 'error'}}` with nothing else. Without
      // this flag the panel is indistinguishable from an idle new chat.
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/seer/explorer-chat/789/`,
        method: 'GET',
        body: {session: {status: 'error'}},
      });

      const {result} = renderHookWithProviders(() => useSeerExplorer(), {
        organization,
        additionalWrapper: SeerExplorerChatStateProvider,
      });

      act(() => {
        result.current.switchToRun(789);
      });

      await waitFor(() => {
        expect(result.current.hasSessionLoadError).toBe(true);
      });
      // The request itself succeeded, so the transport-level flag stays false.
      expect(result.current.isError).toBe(false);
    });

    it('does not flag an errored session that still has blocks to show', async () => {
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/seer/explorer-chat/790/`,
        method: 'GET',
        body: {
          session: {
            status: 'error',
            blocks: [
              {
                id: '1',
                message: {role: 'user', content: 'Hello'},
                timestamp: '2024-01-01T00:00:00Z',
              },
            ],
          },
        },
      });

      const {result} = renderHookWithProviders(() => useSeerExplorer(), {
        organization,
        additionalWrapper: SeerExplorerChatStateProvider,
      });

      act(() => {
        result.current.switchToRun(790);
      });

      await waitFor(() => {
        expect(result.current.sessionData?.blocks).toHaveLength(1);
      });
      expect(result.current.hasSessionLoadError).toBe(false);
    });
  });

  describe('Polling Logic', () => {
    const chatUrl = `/organizations/${organization.slug}/seer/explorer-chat/`;
    const runId = 999;

    it('returns false for polling when no session exists', () => {
      const {result} = renderHookWithProviders(() => useSeerExplorer(), {
        organization,
        additionalWrapper: SeerExplorerChatStateProvider,
      });

      expect(result.current.isBusy).toBe(false);
    });

    it('returns true for polling when session exists with processing status', async () => {
      MockApiClient.addMockResponse({
        url: `${chatUrl}${runId}/`,
        method: 'GET',
        body: {runId, session: {status: 'processing'}},
      });

      const {result} = renderHookWithProviders(() => useSeerExplorer(), {
        organization,
        additionalWrapper: SeerExplorerChatStateProvider,
      });
      act(() => {
        result.current.switchToRun(runId);
      });
      await waitFor(() => {
        expect(result.current.isBusy).toBe(true);
      });
    });

    it('returns true for polling when session exists with loading blocks', async () => {
      MockApiClient.addMockResponse({
        url: `${chatUrl}${runId}/`,
        method: 'GET',
        body: {runId, session: {blocks: [{loading: true}]}},
      });

      const {result} = renderHookWithProviders(() => useSeerExplorer(), {
        organization,
        additionalWrapper: SeerExplorerChatStateProvider,
      });
      act(() => {
        result.current.switchToRun(runId);
      });
      await waitFor(() => {
        expect(result.current.isBusy).toBe(true);
      });
    });

    it('returns true for polling when session exists with creating PR states', async () => {
      MockApiClient.addMockResponse({
        url: `${chatUrl}${runId}/`,
        method: 'GET',
        body: {
          runId,
          session: {repo_pr_states: {repo1: {pr_creation_status: 'creating'}}},
        },
      });

      const {result} = renderHookWithProviders(() => useSeerExplorer(), {
        organization,
        additionalWrapper: SeerExplorerChatStateProvider,
      });
      act(() => {
        result.current.switchToRun(runId);
      });
      await waitFor(() => {
        expect(result.current.isBusy).toBe(true);
      });
    });

    it('returns false for polling when session exists with completed status and no creating PRs', async () => {
      MockApiClient.addMockResponse({
        url: `${chatUrl}${runId}/`,
        method: 'GET',
        body: {
          runId,
          session: {
            status: 'completed',
            blocks: [],
            repo_pr_states: {repo1: {pr_creation_status: 'completed'}},
          },
        },
      });

      const {result} = renderHookWithProviders(() => useSeerExplorer(), {
        organization,
        additionalWrapper: SeerExplorerChatStateProvider,
      });
      act(() => {
        result.current.switchToRun(runId);
      });
      await waitFor(() => {
        expect(result.current.isBusy).toBe(false);
      });
    });
  });

  describe('PR creation errors', () => {
    const chatUrl = `/organizations/${organization.slug}/seer/explorer-chat/`;
    const runId = 789;

    function mockPRState(prState: Record<string, unknown>) {
      MockApiClient.addMockResponse({
        url: `${chatUrl}${runId}/`,
        method: 'GET',
        body: {
          session: {
            status: 'completed',
            blocks: [],
            updated_at: new Date().toISOString(),
            repo_pr_states: {
              'acme/web': {repo_name: 'acme/web', pr_number: null, ...prState},
            },
          },
        },
      });
    }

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

    it('toasts out-of-credits copy instead of the raw error', async () => {
      const errorSpy = jest.spyOn(toast, 'error');
      mockPRState({pr_creation_status: 'creating'});

      const {result} = renderHookWithProviders(() => useSeerExplorer(), {
        organization,
        additionalWrapper: SeerExplorerChatStateProvider,
      });
      act(() => {
        result.current.switchToRun(runId);
      });
      await waitFor(() => expect(result.current.isBusy).toBe(true));

      mockPRState({
        pr_creation_status: 'error',
        pr_creation_error: "Your organization doesn't have enough Seer credits for this.",
        pr_creation_error_code: 'out_of_credits',
      });

      // The next poll picks up the failure.
      await act(() => jest.advanceTimersByTimeAsync(500));
      await waitFor(() =>
        expect(errorSpy).toHaveBeenCalledWith(
          "Seer couldn't open a pull request in acme/web because your organization does not have enough credit."
        )
      );
    });

    it('toasts daily usage limit copy when the push hit the limit', async () => {
      const errorSpy = jest.spyOn(toast, 'error');
      mockPRState({pr_creation_status: 'creating'});

      const {result} = renderHookWithProviders(() => useSeerExplorer(), {
        organization,
        additionalWrapper: SeerExplorerChatStateProvider,
      });
      act(() => {
        result.current.switchToRun(runId);
      });
      await waitFor(() => expect(result.current.isBusy).toBe(true));

      mockPRState({
        pr_creation_status: 'error',
        pr_creation_error: "Your organization doesn't have enough Seer credits for this.",
        pr_creation_error_code: 'out_of_credits',
        credit_denial_reason: 'daily_cap_exceeded',
      });

      await act(() => jest.advanceTimersByTimeAsync(500));
      await waitFor(() =>
        expect(errorSpy).toHaveBeenCalledWith(
          "Seer couldn't open a pull request in acme/web because your organization hit its daily usage limit."
        )
      );
    });
  });

  describe('Optimistic Thinking Block', () => {
    it('sets optimistic blocks when session is processing with no user block in DB', async () => {
      const chatUrl = `/organizations/${organization.slug}/seer/explorer-chat/`;

      MockApiClient.addMockResponse({url: chatUrl, method: 'GET', body: {session: null}});
      MockApiClient.addMockResponse({url: chatUrl, method: 'POST', body: {run_id: 456}});
      MockApiClient.addMockResponse({
        url: `${chatUrl}456/`,
        method: 'GET',
        body: {
          session: {
            blocks: [],
            run_id: 456,
            status: 'processing',
            updated_at: new Date().toISOString(),
          },
        },
      });

      const {result} = renderHookWithProviders(() => useSeerExplorer(), {
        organization,
        additionalWrapper: SeerExplorerChatStateProvider,
      });

      act(() => {
        result.current.sendMessage('Test');
      });

      await waitFor(() => {
        expect((result.current.sessionData?.blocks ?? []).length).toBeGreaterThan(0);
      });

      const blocks = result.current.sessionData?.blocks ?? [];
      expect(blocks).toHaveLength(2);
      expect(
        blocks[0]?.message.role === 'user' && blocks[0]?.id.includes('optimistic')
      ).toBe(true);
      expect(
        blocks[1]?.message.role === 'assistant' &&
          blocks[1]?.id.includes('optimistic') &&
          blocks[1]?.loading
      ).toBe(true);
    });

    it('sets optimistic blocks when session is processing with no assistant response in DB', async () => {
      const chatUrl = `/organizations/${organization.slug}/seer/explorer-chat/`;

      MockApiClient.addMockResponse({url: chatUrl, method: 'GET', body: {session: null}});
      MockApiClient.addMockResponse({url: chatUrl, method: 'POST', body: {run_id: 456}});
      MockApiClient.addMockResponse({
        url: `${chatUrl}456/`,
        method: 'GET',
        body: {
          session: {
            blocks: [
              // Persisted user block with a future timestamp.
              {
                id: 'user-0',
                message: {role: 'user', content: 'Test'},
                timestamp: new Date(Date.now() + 30_000).toISOString(),
                loading: false,
              },
              // Missing assistant response.
            ],
            run_id: 456,
            status: 'processing',
            updated_at: new Date(Date.now() + 30_000).toISOString(),
          },
        },
      });

      const {result} = renderHookWithProviders(() => useSeerExplorer(), {
        organization,
        additionalWrapper: SeerExplorerChatStateProvider,
      });

      act(() => {
        result.current.sendMessage('Test');
      });

      await waitFor(() => {
        expect((result.current.sessionData?.blocks ?? []).length).toBeGreaterThan(0);
      });

      const blocks = result.current.sessionData?.blocks ?? [];
      expect(blocks).toHaveLength(2);
      expect(
        blocks[0]?.message.role === 'user' && blocks[0]?.id.includes('optimistic')
      ).toBe(true);
      expect(
        blocks[1]?.message.role === 'assistant' &&
          blocks[1]?.id.includes('optimistic') &&
          blocks[1]?.loading
      ).toBe(true);
    });

    it('does not set optimistic blocks when session is processing with user and assistant blocks in DB', async () => {
      const chatUrl = `/organizations/${organization.slug}/seer/explorer-chat/`;
      const serverSessionData = {
        blocks: [
          // Persisted user block with a future timestamp.
          {
            id: 'user-0',
            message: {role: 'user', content: 'Test'},
            timestamp: new Date(Date.now() + 30_000).toISOString(),
            loading: false,
          },
          // Assistant response with a future timestamp.
          {
            id: 'assistant-1-loading',
            message: {role: 'assistant', content: 'Loading...'},
            timestamp: new Date(Date.now() + 31_000).toISOString(),
            loading: true,
          },
        ],
        run_id: 456,
        status: 'processing',
        updated_at: new Date(Date.now() + 31_000).toISOString(),
      };

      MockApiClient.addMockResponse({url: chatUrl, method: 'GET', body: {session: null}});
      MockApiClient.addMockResponse({url: chatUrl, method: 'POST', body: {run_id: 456}});
      MockApiClient.addMockResponse({
        url: `${chatUrl}456/`,
        method: 'GET',
        body: {session: serverSessionData},
      });

      const {result} = renderHookWithProviders(() => useSeerExplorer(), {
        organization,
        additionalWrapper: SeerExplorerChatStateProvider,
      });

      act(() => {
        result.current.sendMessage('Test');
      });

      await waitFor(() => {
        expect(result.current.sessionData).toEqual(serverSessionData);
      });
    });

    it('does not set optimistic blocks when session is processing with user and tool blocks in DB', async () => {
      const chatUrl = `/organizations/${organization.slug}/seer/explorer-chat/`;
      const serverSessionData = {
        blocks: [
          // Persisted user block with a future timestamp.
          {
            id: 'user-0',
            message: {role: 'user', content: 'Test'},
            timestamp: new Date(Date.now() + 30_000).toISOString(),
            loading: false,
          },
          // Tool use with a future timestamp.
          {
            id: 'tool-1-loading',
            message: {role: 'tool_use', content: 'Loading...'},
            timestamp: new Date(Date.now() + 31_000).toISOString(),
            loading: true,
          },
        ],
        run_id: 456,
        status: 'processing',
        updated_at: new Date(Date.now() + 31_000).toISOString(),
      };

      MockApiClient.addMockResponse({url: chatUrl, method: 'GET', body: {session: null}});
      MockApiClient.addMockResponse({url: chatUrl, method: 'POST', body: {run_id: 456}});
      MockApiClient.addMockResponse({
        url: `${chatUrl}456/`,
        method: 'GET',
        body: {session: serverSessionData},
      });

      const {result} = renderHookWithProviders(() => useSeerExplorer(), {
        organization,
        additionalWrapper: SeerExplorerChatStateProvider,
      });

      act(() => {
        result.current.sendMessage('Test');
      });

      await waitFor(() => {
        expect(result.current.sessionData).toEqual(serverSessionData);
      });
    });

    it('does not set optimistic blocks when session is processing with user and multiple tool blocks in DB', async () => {
      const chatUrl = `/organizations/${organization.slug}/seer/explorer-chat/`;
      const serverSessionData = {
        blocks: [
          // Persisted user block with a future timestamp.
          {
            id: 'user-0',
            message: {role: 'user', content: 'Test'},
            timestamp: new Date(Date.now() + 30_000).toISOString(),
            loading: false,
          },
          // Tool uses with a future timestamp.
          {
            id: 'tool-1',
            message: {role: 'tool_use', content: 'Tool 1 result'},
            timestamp: new Date(Date.now() + 31_000).toISOString(),
            loading: false,
          },
          {
            id: 'tool-2',
            message: {role: 'tool_use', content: 'Tool 2 result'},
            timestamp: new Date(Date.now() + 32_000).toISOString(),
            loading: false,
          },
          {
            id: 'assistant-3-loading',
            message: {role: 'assistant', content: 'loading...'},
            timestamp: new Date(Date.now() + 33_000).toISOString(),
            loading: true,
          },
        ],
        run_id: 456,
        status: 'processing',
        updated_at: new Date(Date.now() + 33_000).toISOString(),
      };

      MockApiClient.addMockResponse({url: chatUrl, method: 'GET', body: {session: null}});
      MockApiClient.addMockResponse({url: chatUrl, method: 'POST', body: {run_id: 456}});
      MockApiClient.addMockResponse({
        url: `${chatUrl}456/`,
        method: 'GET',
        body: {session: serverSessionData},
      });

      const {result} = renderHookWithProviders(() => useSeerExplorer(), {
        organization,
        additionalWrapper: SeerExplorerChatStateProvider,
      });

      act(() => {
        result.current.sendMessage('Test');
      });

      await waitFor(() => {
        expect(result.current.sessionData).toEqual(serverSessionData);
      });
    });

    it('does not set optimistic blocks when session completes normally', async () => {
      const chatUrl = `/organizations/${organization.slug}/seer/explorer-chat/`;
      const serverSessionData = {
        blocks: [
          // Persisted user block with a future timestamp.
          {
            id: 'user-0',
            message: {role: 'user', content: 'Test'},
            timestamp: new Date(Date.now() + 30_000).toISOString(),
            loading: false,
          },
          // Assistant response with a future timestamp.
          {
            id: 'assistant-1',
            message: {role: 'assistant', content: 'Response content'},
            timestamp: new Date(Date.now() + 31_000).toISOString(),
            loading: false,
          },
        ],
        run_id: 456,
        status: 'completed',
        updated_at: new Date(Date.now() + 31_000).toISOString(),
      };

      MockApiClient.addMockResponse({url: chatUrl, method: 'GET', body: {session: null}});
      MockApiClient.addMockResponse({url: chatUrl, method: 'POST', body: {run_id: 456}});
      MockApiClient.addMockResponse({
        url: `${chatUrl}456/`,
        method: 'GET',
        body: {session: serverSessionData},
      });

      const {result} = renderHookWithProviders(() => useSeerExplorer(), {
        organization,
        additionalWrapper: SeerExplorerChatStateProvider,
      });

      act(() => {
        result.current.sendMessage('Test');
      });

      await waitFor(() => {
        expect(result.current.sessionData).toEqual(serverSessionData);
      });
    });

    it('does not set optimistic blocks when session completes without response', async () => {
      const chatUrl = `/organizations/${organization.slug}/seer/explorer-chat/`;
      const serverSessionData = {
        blocks: [],
        run_id: 321,
        status: 'completed',
        updated_at: new Date().toISOString(),
      };

      MockApiClient.addMockResponse({url: chatUrl, method: 'GET', body: {session: null}});
      MockApiClient.addMockResponse({url: chatUrl, method: 'POST', body: {run_id: 321}});
      MockApiClient.addMockResponse({
        url: `${chatUrl}321/`,
        method: 'GET',
        body: {session: serverSessionData},
      });

      const {result} = renderHookWithProviders(() => useSeerExplorer(), {
        organization,
        additionalWrapper: SeerExplorerChatStateProvider,
      });

      act(() => {
        result.current.sendMessage('Test');
      });

      await waitFor(() => {
        expect(result.current.sessionData).toEqual(serverSessionData);
      });
    });

    it('does not set optimistic blocks when session errors', async () => {
      const chatUrl = `/organizations/${organization.slug}/seer/explorer-chat/`;
      const serverSessionData = {
        blocks: [],
        run_id: 321,
        status: 'error',
        updated_at: new Date().toISOString(),
      };

      MockApiClient.addMockResponse({url: chatUrl, method: 'GET', body: {session: null}});
      MockApiClient.addMockResponse({url: chatUrl, method: 'POST', body: {run_id: 321}});
      MockApiClient.addMockResponse({
        url: `${chatUrl}321/`,
        method: 'GET',
        body: {session: serverSessionData},
      });

      const {result} = renderHookWithProviders(() => useSeerExplorer(), {
        organization,
        additionalWrapper: SeerExplorerChatStateProvider,
      });

      act(() => {
        result.current.sendMessage('Test');
      });

      await waitFor(() => {
        expect(result.current.sessionData).toEqual(serverSessionData);
      });
    });

    it('does not set optimistic blocks when send message errors', async () => {
      const chatUrl = `/organizations/${organization.slug}/seer/explorer-chat/`;

      MockApiClient.addMockResponse({url: chatUrl, method: 'GET', body: {session: null}});
      MockApiClient.addMockResponse({
        url: chatUrl,
        method: 'POST',
        statusCode: 500,
        body: {run_id: 321, detail: 'Server error'},
      });

      // runId = 321 should not be set on POST error, so it should never be fetched.
      const getMock = MockApiClient.addMockResponse({
        url: `${chatUrl}321/`,
        method: 'GET',
        body: {session: null},
      });

      const {result} = renderHookWithProviders(() => useSeerExplorer(), {
        organization,
        additionalWrapper: SeerExplorerChatStateProvider,
      });

      act(() => {
        result.current.sendMessage('Test');
      });

      await waitFor(() => {
        expect(result.current.sessionData).toBeNull();
        // Should not set api data when runId is null.
      });

      expect(getMock).not.toHaveBeenCalled();
    });
  });

  describe('Timeout Detection', () => {
    const chatUrl = `/organizations/${organization.slug}/seer/explorer-chat/`;
    const runId = 777;
    const staleUpdatedAt = new Date(Date.now() - 30 * 60 * 1000).toISOString();

    it('returns isTimedOut=true and isBusy=false and does not re-poll', async () => {
      const getMock = MockApiClient.addMockResponse({
        url: `${chatUrl}${runId}/`,
        method: 'GET',
        body: {
          session: {
            blocks: [],
            run_id: runId,
            status: 'processing',
            updated_at: staleUpdatedAt,
          },
        },
      });

      const {result} = renderHookWithProviders(() => useSeerExplorer(), {
        organization,
        additionalWrapper: SeerExplorerChatStateProvider,
      });

      act(() => {
        result.current.switchToRun(runId);
      });

      await waitFor(() => {
        expect(result.current.isTimedOut).toBe(true);
      });

      expect(result.current.isBusy).toBe(false);
      expect(getMock).toHaveBeenCalledTimes(1);
    });

    it('filters out loading blocks from sessionData when timed out', async () => {
      MockApiClient.addMockResponse({
        url: `${chatUrl}${runId}/`,
        method: 'GET',
        body: {
          session: {
            blocks: [
              {
                id: 'msg-1',
                message: {role: 'user', content: 'Hello'},
                timestamp: staleUpdatedAt,
                loading: false,
              },
              {
                id: 'msg-2',
                message: {role: 'assistant', content: 'Partial...'},
                timestamp: staleUpdatedAt,
                loading: true,
              },
              {
                id: 'msg-3',
                message: {role: 'tool_use', content: 'Running tool...'},
                timestamp: staleUpdatedAt,
                loading: true,
              },
            ],
            run_id: runId,
            status: 'processing',
            updated_at: staleUpdatedAt,
          },
        },
      });

      const {result} = renderHookWithProviders(() => useSeerExplorer(), {
        organization,
        additionalWrapper: SeerExplorerChatStateProvider,
      });

      act(() => {
        result.current.switchToRun(runId);
      });

      await waitFor(() => {
        expect(result.current.isTimedOut).toBe(true);
      });

      expect(result.current.isBusy).toBe(false);
      expect(result.current.sessionData?.blocks).toHaveLength(1);
      expect(result.current.sessionData?.blocks[0]?.id).toBe('msg-1');
    });
  });

  describe('hasSentInterrupt', () => {
    beforeEach(() => {
      sessionStorage.setItem('seer-explorer-run-id', JSON.stringify(123));
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/seer/explorer-chat/123/`,
        method: 'GET',
        body: {session: {blocks: [], status: 'completed'}},
      });
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/seer/explorer-chat/123/`,
        method: 'POST',
        body: {run_id: 123},
      });
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/seer/explorer-update/123/`,
        method: 'POST',
        body: {run_id: 123},
      });
    });

    it('clears after new message is sent', async () => {
      const {result} = renderHookWithProviders(() => useSeerExplorer(), {
        organization,
        additionalWrapper: SeerExplorerChatStateProvider,
      });

      expect(result.current.hasSentInterrupt).toBe(false);

      act(() => {
        result.current.interruptRun();
      });

      await waitFor(() => {
        expect(result.current.hasSentInterrupt).toBe(true);
      });

      act(() => {
        result.current.sendMessage('Test 2');
      });

      await waitFor(() => {
        expect(result.current.hasSentInterrupt).toBe(false);
      });
    });

    it('clears after respondToUserInput is called', async () => {
      const {result} = renderHookWithProviders(() => useSeerExplorer(), {
        organization,
        additionalWrapper: SeerExplorerChatStateProvider,
      });

      expect(result.current.hasSentInterrupt).toBe(false);

      act(() => {
        result.current.interruptRun();
      });

      await waitFor(() => {
        expect(result.current.hasSentInterrupt).toBe(true);
      });

      act(() => {
        result.current.respondToUserInput('test-input-id', {});
      });

      await waitFor(() => {
        expect(result.current.hasSentInterrupt).toBe(false);
      });
    });
  });

  describe('while a message is sending', () => {
    const chatUrl = `/organizations/${organization.slug}/seer/explorer-chat/`;
    const block = (id: string, role: Block['message']['role'], content: string) => ({
      id,
      message: {role, content},
      timestamp: '2024-01-01T00:00:00Z',
      loading: false,
    });
    const question = block('user-1', 'user', 'Question');
    const answer = block('assistant-3', 'assistant', 'Answer');

    function mockSession(runId: string | number, session: Record<string, unknown>) {
      MockApiClient.addMockResponse({url: `${chatUrl}${runId}/`, body: {session}});
    }

    function mockSlowSend(path: string) {
      let finishSend!: () => void;
      MockApiClient.addMockResponse({
        url: `${chatUrl}${path}`,
        method: 'POST',
        asyncDelay: new Promise<void>(resolve => {
          finishSend = resolve;
        }),
        body: {run_id: 321},
      });
      return () => finishSend();
    }

    function renderExplorer() {
      const busyUntilAnswered: boolean[] = [];
      const {result} = renderHookWithProviders(
        () => {
          const queryClient = useQueryClient();
          const explorer = useSeerExplorer();
          if (!explorer.sessionData?.blocks.some(b => b.id === answer.id)) {
            busyUntilAnswered.push(explorer.isBusy);
          }
          return {...explorer, queryClient, reopened: useSeerExplorer()};
        },
        {organization, additionalWrapper: SeerExplorerChatStateProvider}
      );
      return {result, busyUntilAnswered};
    }

    it('keeps only that chat busy and its message on screen until the answer', async () => {
      mockSession('first', {blocks: [question], status: 'completed'});
      mockSession('second', {blocks: [question], status: 'completed'});
      const finishSend = mockSlowSend('first/');
      mockSlowSend('second/');
      const {result, busyUntilAnswered} = renderExplorer();
      act(() => result.current.switchToRun('first'));
      await waitFor(() => expect(result.current.sessionData?.status).toBe('completed'));
      act(() => result.current.sendMessage('Follow-up'));
      await waitFor(() => expect(result.current.isBusy).toBe(true));

      act(() => result.current.switchToRun('second'));
      await waitFor(() => expect(result.current.sessionData?.status).toBe('completed'));
      expect(result.current.isBusy).toBe(false);
      act(() => result.current.sendMessage('Other follow-up'));
      await waitFor(() => expect(result.current.isBusy).toBe(true));

      busyUntilAnswered.length = 0;
      act(() => result.current.switchToRun('first'));
      await act(() => result.current.queryClient.refetchQueries());
      await waitFor(() => expect(result.current.sessionData?.status).toBe('completed'));
      expect(result.current.sessionData?.blocks.map(b => b.message.content)).toEqual([
        'Question',
        'Follow-up',
        expect.any(String),
      ]);

      mockSession('first', {
        blocks: [question, block('user-2', 'user', 'Follow-up'), answer],
        status: 'completed',
      });
      act(() => finishSend());
      await waitFor(() => expect(result.current.isBusy).toBe(false));
      expect(busyUntilAnswered).not.toContain(false);
    });

    it('hides the timeout being retried', async () => {
      mockSession('timed-out', {
        blocks: [question],
        status: 'error',
        failure_reason: 'timeout',
        updated_at: '2024-01-01T00:00:00Z',
      });
      mockSlowSend('timed-out/');
      const {result} = renderExplorer();
      act(() => result.current.switchToRun('timed-out'));
      await waitFor(() => expect(result.current.isTimedOut).toBe(true));
      act(() =>
        result.current.sendMessage('Question', {blockId: question.id, insertIndex: 0})
      );
      await waitFor(() => expect(result.current.sessionData?.status).toBe('processing'));

      await act(() => result.current.queryClient.refetchQueries());
      await waitFor(() => expect(result.current.sessionData?.status).toBe('error'));
      expect(result.current.isTimedOut).toBe(false);
    });

    it('keeps a new chat busy and stops it once it is created', async () => {
      const finishSend = mockSlowSend('');
      mockSession(321, {run_id: 321, blocks: [], status: 'processing'});
      const interrupt = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/seer/explorer-update/321/`,
        method: 'POST',
        body: {run_id: 321},
      });
      const {result, busyUntilAnswered} = renderExplorer();
      act(() => result.current.sendMessage('Hello'));
      await waitFor(() => expect(result.current.isBusy).toBe(true));
      busyUntilAnswered.length = 0;

      act(() => result.current.reopened.interruptRun());
      expect(result.current.reopened.hasSentInterrupt).toBe(true);
      expect(interrupt).not.toHaveBeenCalled();

      act(() => finishSend());
      await waitFor(() => expect(interrupt).toHaveBeenCalledTimes(1));
      await waitFor(() => expect(result.current.runId).toBe(321));
      expect(busyUntilAnswered).not.toContain(false);
    });

    it('leaves another new chat free and on screen', async () => {
      const finishSend = mockSlowSend('');
      const interrupt = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/seer/explorer-update/321/`,
        method: 'POST',
        body: {run_id: 321},
      });
      const {result} = renderExplorer();
      act(() => result.current.sendMessage('Hello'));
      await waitFor(() => expect(result.current.isBusy).toBe(true));
      act(() => result.current.interruptRun());

      act(() => result.current.startNewSession());
      expect(result.current.isBusy).toBe(false);
      expect(result.current.sessionData).toBeNull();

      act(() => finishSend());
      await waitFor(() => expect(interrupt).toHaveBeenCalledTimes(1));
      await waitFor(() => expect(result.current.queryClient.isMutating()).toBe(0));
      expect(result.current.runId).toBeNull();
      expect(result.current.hasSentInterrupt).toBe(false);
    });
  });

  describe('model selection', () => {
    const runId = 'run-with-model';
    const sessionBody = {
      session: {
        blocks: [
          {
            id: 'user-1',
            message: {role: 'user', content: 'First question'},
            timestamp: '2024-01-01T00:00:00Z',
            loading: false,
          },
        ],
        status: 'completed',
      },
    };
    const tokenBilledOrg = OrganizationFixture({
      features: [
        'seer-explorer',
        'token-billed-seer-enabled',
        'seer-chat-model-selection',
      ],
      hideAiFeatures: false,
      openMembership: true,
    });
    const pickUrl = `/organizations/${tokenBilledOrg.slug}/seer/chat-model-selection/`;
    const chatUrl = `/organizations/${tokenBilledOrg.slug}/seer/explorer-chat/`;

    beforeEach(() => {
      MockApiClient.addMockResponse({
        url: `/organizations/${tokenBilledOrg.slug}/seer/chat-models/`,
        body: SeerModelsFixture(),
      });
    });

    it("locks a new chat's model while its first message is on its way", async () => {
      MockApiClient.addMockResponse({
        url: pickUrl,
        body: {
          last_model_selection: {model: 'opus-5.5', reasoning_effort: 'high'},
          default_model_selection: {model: 'sonnet-5.5', reasoning_effort: 'medium'},
        },
      });
      const newChatPost = MockApiClient.addMockResponse({
        url: chatUrl,
        method: 'POST',
        body: {run_id: runId},
        asyncDelay: new Promise<void>(() => {}),
      });

      const {result} = renderHookWithProviders(() => useSeerExplorer(), {
        organization: tokenBilledOrg,
        additionalWrapper: SeerExplorerChatStateProvider,
      });
      await waitFor(() => {
        expect(result.current.chatModelSelection?.selection).toBeDefined();
      });
      expect(result.current.chatModelSelection?.readOnly).toBe(false);
      act(() => {
        result.current.sendMessage('First question');
      });
      await waitFor(() => {
        expect(newChatPost).toHaveBeenCalledTimes(1);
      });

      expect(result.current.runId).toBeNull();
      expect(result.current.chatModelSelection?.readOnly).toBe(true);
    });

    it('refetches the models when a new chat sends one chat no longer offers', async () => {
      const picks = MockApiClient.addMockResponse({
        url: pickUrl,
        body: {
          last_model_selection: {model: 'opus-5.5', reasoning_effort: 'high'},
          default_model_selection: {model: 'sonnet-5.5', reasoning_effort: 'medium'},
        },
      });
      const seerModels = MockApiClient.addMockResponse({
        url: `/organizations/${tokenBilledOrg.slug}/seer/chat-models/`,
        body: SeerModelsFixture(),
      });
      MockApiClient.addMockResponse({
        url: chatUrl,
        method: 'POST',
        statusCode: 400,
        body: {model_selection: {model: ['Seer chat does not offer this model.']}},
      });

      const {result} = renderHookWithProviders(() => useSeerExplorer(), {
        organization: tokenBilledOrg,
        additionalWrapper: SeerExplorerChatStateProvider,
      });
      await waitFor(() => {
        expect(result.current.chatModelSelection?.selection).toBeDefined();
      });
      expect(picks).toHaveBeenCalledTimes(1);
      expect(seerModels).toHaveBeenCalledTimes(1);
      act(() => {
        result.current.sendMessage('First question');
      });

      await waitFor(() => {
        expect(picks).toHaveBeenCalledTimes(2);
      });
      expect(seerModels).toHaveBeenCalledTimes(2);
    });

    it("sends the starting model with a new chat's first message", async () => {
      MockApiClient.addMockResponse({
        url: pickUrl,
        body: {
          last_model_selection: {model: 'opus-5.5', reasoning_effort: 'high'},
          default_model_selection: {model: 'sonnet-5.5', reasoning_effort: 'medium'},
        },
      });
      MockApiClient.addMockResponse({
        url: `${chatUrl}${runId}/`,
        method: 'GET',
        body: sessionBody,
      });
      const newChatPost = MockApiClient.addMockResponse({
        url: chatUrl,
        method: 'POST',
        body: {run_id: runId},
      });

      const {result} = renderHookWithProviders(() => useSeerExplorer(), {
        organization: tokenBilledOrg,
        additionalWrapper: SeerExplorerChatStateProvider,
      });
      await waitFor(() => {
        expect(result.current.chatModelSelection?.selection).toEqual({
          model: 'opus-5.5',
          reasoning_effort: 'high',
        });
      });

      act(() => {
        result.current.sendMessage('First question');
      });
      await waitFor(() => {
        expect(newChatPost).toHaveBeenCalledTimes(1);
      });
      expect(newChatPost.mock.calls[0][1].data.model_selection).toEqual({
        model: 'opus-5.5',
        reasoning_effort: 'high',
      });
    });

    it('shows a started chat its own model read-only and sends none', async () => {
      MockApiClient.addMockResponse({
        url: pickUrl,
        body: {
          last_model_selection: {model: 'opus-5.5', reasoning_effort: 'high'},
          default_model_selection: {model: 'sonnet-5.5', reasoning_effort: 'medium'},
        },
      });
      MockApiClient.addMockResponse({
        url: `${chatUrl}${runId}/`,
        method: 'GET',
        body: {
          session: {
            ...sessionBody.session,
            model_selection: {model: 'haiku-5.5', reasoning_effort: 'low'},
          },
          is_chat: true,
        },
      });
      const postMock = MockApiClient.addMockResponse({
        url: `${chatUrl}${runId}/`,
        method: 'POST',
        body: {run_id: runId},
      });

      const {result} = renderHookWithProviders(() => useSeerExplorer(), {
        organization: tokenBilledOrg,
        additionalWrapper: SeerExplorerChatStateProvider,
      });
      act(() => {
        result.current.switchToRun(runId);
      });
      await waitFor(() => {
        expect(result.current.chatModelSelection?.selection).toEqual({
          model: 'haiku-5.5',
          reasoning_effort: 'low',
        });
      });
      expect(result.current.chatModelSelection?.readOnly).toBe(true);

      act(() => {
        result.current.sendMessage('Second question');
      });
      await waitFor(() => {
        expect(postMock).toHaveBeenCalledTimes(1);
      });
      expect(postMock.mock.calls[0][1].data.model_selection).toBeUndefined();
    });

    it("shows and sends the model that replaced a chat's retired one", async () => {
      MockApiClient.addMockResponse({
        url: pickUrl,
        body: {
          last_model_selection: null,
          default_model_selection: {model: 'sonnet-5.5', reasoning_effort: 'medium'},
        },
      });
      MockApiClient.addMockResponse({
        url: `${chatUrl}${runId}/`,
        method: 'GET',
        body: {
          session: {
            ...sessionBody.session,
            model_selection: {model: 'opus-6', reasoning_effort: 'high'},
          },
          is_chat: true,
          model_selection_replaced: true,
        },
      });
      const postMock = MockApiClient.addMockResponse({
        url: `${chatUrl}${runId}/`,
        method: 'POST',
        body: {run_id: runId},
      });

      const {result} = renderHookWithProviders(() => useSeerExplorer(), {
        organization: tokenBilledOrg,
        additionalWrapper: SeerExplorerChatStateProvider,
      });
      act(() => {
        result.current.switchToRun(runId);
      });
      await waitFor(() => {
        expect(result.current.chatModelSelection?.selection).toEqual({
          model: 'opus-6',
          reasoning_effort: 'high',
        });
      });
      expect(result.current.chatModelSelection?.readOnly).toBe(true);

      act(() => {
        result.current.sendMessage('Second question');
      });
      await waitFor(() => {
        expect(postMock).toHaveBeenCalledTimes(1);
      });
      expect(postMock.mock.calls[0][1].data.model_selection).toEqual({
        model: 'opus-6',
        reasoning_effort: 'high',
      });
    });

    it("refetches a chat's state when chat no longer offers its successor", async () => {
      MockApiClient.addMockResponse({
        url: pickUrl,
        body: {
          last_model_selection: null,
          default_model_selection: {model: 'sonnet-5.5', reasoning_effort: 'medium'},
        },
      });
      const getMock = MockApiClient.addMockResponse({
        url: `${chatUrl}${runId}/`,
        method: 'GET',
        body: {
          session: {
            ...sessionBody.session,
            model_selection: {model: 'opus-6', reasoning_effort: 'high'},
          },
          is_chat: true,
          model_selection_replaced: true,
        },
      });
      MockApiClient.addMockResponse({
        url: `${chatUrl}${runId}/`,
        method: 'POST',
        statusCode: 400,
        body: {model_selection: {model: ['Seer chat does not offer this model.']}},
      });

      const {result} = renderHookWithProviders(() => useSeerExplorer(), {
        organization: tokenBilledOrg,
        additionalWrapper: SeerExplorerChatStateProvider,
      });
      act(() => {
        result.current.switchToRun(runId);
      });
      await waitFor(() => {
        expect(result.current.chatModelSelection?.sentSelection).toBeDefined();
      });
      expect(getMock).toHaveBeenCalledTimes(1);
      act(() => {
        result.current.sendMessage('Second question');
      });

      await waitFor(() => {
        expect(getMock).toHaveBeenCalledTimes(2);
      });
    });

    it("keeps a new chat's pick open when its first message fails", async () => {
      MockApiClient.addMockResponse({
        url: pickUrl,
        body: {
          last_model_selection: null,
          default_model_selection: {model: 'sonnet-5.5', reasoning_effort: 'medium'},
        },
      });
      MockApiClient.addMockResponse({
        url: pickUrl,
        method: 'PUT',
        body: {
          last_model_selection: {model: 'opus-5.5', reasoning_effort: 'max'},
          default_model_selection: {model: 'sonnet-5.5', reasoning_effort: 'medium'},
        },
      });
      const newChatPost = MockApiClient.addMockResponse({
        url: chatUrl,
        method: 'POST',
        statusCode: 500,
        body: {detail: 'Seer is unavailable'},
      });

      const {result} = renderHookWithProviders(() => useSeerExplorer(), {
        organization: tokenBilledOrg,
        additionalWrapper: SeerExplorerChatStateProvider,
      });
      await waitFor(() => {
        expect(result.current.chatModelSelection?.selection).toBeDefined();
      });
      act(() => {
        result.current.chatModelSelection?.setSelection({
          model: 'opus-5.5',
          reasoning_effort: 'max',
        });
      });
      await waitFor(() => {
        expect(result.current.chatModelSelection?.selection).toEqual({
          model: 'opus-5.5',
          reasoning_effort: 'max',
        });
      });
      act(() => {
        result.current.sendMessage('First question');
      });
      await waitFor(() => {
        expect(result.current.requestError).not.toBeNull();
      });

      expect(newChatPost).toHaveBeenCalledTimes(1);
      expect(result.current.chatModelSelection?.readOnly).toBe(false);
      expect(result.current.chatModelSelection?.selection).toEqual({
        model: 'opus-5.5',
        reasoning_effort: 'max',
      });
    });

    it('shows no model and sends none for a chat Seer stored no model for', async () => {
      MockApiClient.addMockResponse({
        url: pickUrl,
        body: {
          last_model_selection: {model: 'opus-5.5', reasoning_effort: 'high'},
          default_model_selection: {model: 'sonnet-5.5', reasoning_effort: 'medium'},
        },
      });
      MockApiClient.addMockResponse({
        url: `${chatUrl}${runId}/`,
        method: 'GET',
        body: {session: {...sessionBody.session, model_selection: null}, is_chat: true},
      });
      const postMock = MockApiClient.addMockResponse({
        url: `${chatUrl}${runId}/`,
        method: 'POST',
        body: {run_id: runId},
      });

      const {result} = renderHookWithProviders(() => useSeerExplorer(), {
        organization: tokenBilledOrg,
        additionalWrapper: SeerExplorerChatStateProvider,
      });
      act(() => {
        result.current.switchToRun(runId);
      });
      await waitFor(() => {
        expect(result.current.sessionData?.blocks).toHaveLength(1);
      });
      expect(result.current.chatModelSelection).toBeNull();

      act(() => {
        result.current.sendMessage('Second question');
      });
      await waitFor(() => {
        expect(postMock).toHaveBeenCalledTimes(1);
      });
      expect(postMock.mock.calls[0][1].data.model_selection).toBeUndefined();
    });

    it('keeps showing the model of a chat it created before the chat loads', async () => {
      MockApiClient.addMockResponse({
        url: pickUrl,
        body: {
          last_model_selection: null,
          default_model_selection: {model: 'sonnet-5.5', reasoning_effort: 'medium'},
        },
      });
      MockApiClient.addMockResponse({
        url: chatUrl,
        method: 'POST',
        body: {run_id: runId},
      });
      // A state without is_chat stands in for one that hasn't loaded yet.
      MockApiClient.addMockResponse({
        url: `${chatUrl}${runId}/`,
        method: 'GET',
        body: sessionBody,
      });

      const {result} = renderHookWithProviders(() => useSeerExplorer(), {
        organization: tokenBilledOrg,
        additionalWrapper: SeerExplorerChatStateProvider,
      });
      await waitFor(() => {
        expect(result.current.chatModelSelection?.selection).toBeDefined();
      });

      act(() => {
        result.current.sendMessage('First question');
      });
      await waitFor(() => {
        expect(result.current.runId).toBe(runId);
      });
      expect(result.current.chatModelSelection?.selection).toEqual({
        model: 'sonnet-5.5',
        reasoning_effort: 'medium',
      });
      expect(result.current.chatModelSelection?.readOnly).toBe(true);
    });

    it("keeps a new chat's picker open while another chat's message is on its way", async () => {
      MockApiClient.addMockResponse({
        url: pickUrl,
        body: {
          last_model_selection: {model: 'opus-5.5', reasoning_effort: 'high'},
          default_model_selection: {model: 'sonnet-5.5', reasoning_effort: 'medium'},
        },
      });
      MockApiClient.addMockResponse({
        url: `${chatUrl}${runId}/`,
        method: 'GET',
        body: {
          session: {
            ...sessionBody.session,
            model_selection: {model: 'haiku-5.5', reasoning_effort: 'low'},
          },
          is_chat: true,
        },
      });
      const postMock = MockApiClient.addMockResponse({
        url: `${chatUrl}${runId}/`,
        method: 'POST',
        body: {run_id: runId},
        asyncDelay: new Promise<void>(() => {}),
      });

      const {result} = renderHookWithProviders(() => useSeerExplorer(), {
        organization: tokenBilledOrg,
        additionalWrapper: SeerExplorerChatStateProvider,
      });
      act(() => {
        result.current.switchToRun(runId);
      });
      await waitFor(() => {
        expect(result.current.chatModelSelection?.readOnly).toBe(true);
      });
      act(() => {
        result.current.sendMessage('Second question');
      });
      await waitFor(() => {
        expect(postMock).toHaveBeenCalledTimes(1);
      });

      act(() => {
        result.current.startNewSession();
      });

      await waitFor(() => {
        expect(result.current.chatModelSelection?.selection).toEqual({
          model: 'opus-5.5',
          reasoning_effort: 'high',
        });
      });
      expect(result.current.chatModelSelection?.readOnly).toBe(false);
    });

    it('offers no model for a run that is not a chat', async () => {
      MockApiClient.addMockResponse({
        url: pickUrl,
        body: {
          last_model_selection: {model: 'opus-5.5', reasoning_effort: 'high'},
          default_model_selection: {model: 'sonnet-5.5', reasoning_effort: 'medium'},
        },
      });
      MockApiClient.addMockResponse({
        url: `${chatUrl}${runId}/`,
        method: 'GET',
        body: {...sessionBody, is_chat: false},
      });
      const postMock = MockApiClient.addMockResponse({
        url: `${chatUrl}${runId}/`,
        method: 'POST',
        body: {run_id: runId},
      });

      const {result} = renderHookWithProviders(() => useSeerExplorer(), {
        organization: tokenBilledOrg,
        additionalWrapper: SeerExplorerChatStateProvider,
      });
      act(() => {
        result.current.switchToRun(runId);
      });
      await waitFor(() => {
        expect(result.current.sessionData?.blocks).toHaveLength(1);
      });
      expect(result.current.chatModelSelection).toBeNull();

      act(() => {
        result.current.sendMessage('Second question');
      });
      await waitFor(() => {
        expect(postMock).toHaveBeenCalledTimes(1);
      });
      expect(postMock.mock.calls[0][1].data.model_selection).toBeUndefined();
    });

    it('sends no model for organizations without token billing', async () => {
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/seer/explorer-chat/${runId}/`,
        method: 'GET',
        body: sessionBody,
      });
      const postMock = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/seer/explorer-chat/`,
        method: 'POST',
        body: {run_id: runId},
      });

      const {result} = renderHookWithProviders(() => useSeerExplorer(), {
        organization,
        additionalWrapper: SeerExplorerChatStateProvider,
      });
      expect(result.current.chatModelSelection).toBeNull();

      act(() => {
        result.current.sendMessage('First question');
      });
      await waitFor(() => {
        expect(postMock).toHaveBeenCalledTimes(1);
      });
      expect(postMock.mock.calls[0][1].data.model_selection).toBeUndefined();
    });
  });

  describe('timeout logic', () => {});
});
