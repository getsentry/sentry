import {OrganizationFixture} from 'sentry-fixture/organization';

import {act, renderHookWithProviders, waitFor} from 'sentry-test/reactTestingLibrary';

import * as analytics from 'sentry/utils/analytics';
import {
  SeerExplorerChatStateProvider,
  useSeerExplorerChatState,
} from 'sentry/views/seerExplorer/seerExplorerChatStateContext';

import {useSeerHarnessV2Chat} from './useSeerHarnessV2Chat';

const CONVERSATION_ID = 'conv_4fT9kQ2xLmP8rZ1a';

describe('useSeerHarnessV2Chat', () => {
  const organization = OrganizationFixture({features: ['use-harness-v2-for-ask-seer']});
  const base = `/organizations/${organization.slug}/agents/chat/conversations/`;

  beforeEach(() => {
    MockApiClient.clearMockResponses();
    sessionStorage.clear();
  });

  it('starts a conversation and shows its answer', async () => {
    const createMock = MockApiClient.addMockResponse({
      url: base,
      method: 'POST',
      body: {conversation: {id: CONVERSATION_ID}},
    });
    MockApiClient.addMockResponse({
      url: `${base}${CONVERSATION_ID}/messages/`,
      method: 'GET',
      body: {
        messages: [
          {
            id: 'm1',
            role: 'user',
            status: 'stored',
            dateCreated: '2026-12-11T10:00:00Z',
            content: [{type: 'text', text: 'Why is checkout slow?'}],
          },
          {
            id: 'm2',
            role: 'assistant',
            status: 'stored',
            dateCreated: '2026-12-11T10:00:01Z',
            content: [
              {
                type: 'tool_call',
                id: 'call-1',
                name: 'final_result',
                arguments: {answer: 'A slow query.'},
              },
            ],
          },
        ],
        queuedMessages: [],
        events: [{type: 'run_completed', id: 'e1'}],
      },
    });

    const {result} = renderHookWithProviders(() => useSeerHarnessV2Chat(), {
      organization,
      additionalWrapper: SeerExplorerChatStateProvider,
    });
    act(() => result.current.sendMessage('Why is checkout slow?'));

    await waitFor(() => expect(result.current.sessionData?.status).toBe('completed'));
    expect(result.current.runId).toBe(CONVERSATION_ID);
    expect(createMock).toHaveBeenCalledWith(
      base,
      expect.objectContaining({
        data: {
          title: 'Why is checkout slow?',
          message: {content: [{type: 'text', text: 'Why is checkout slow?'}]},
        },
      })
    );
    expect(
      result.current.sessionData?.blocks.map(block => [
        block.message.role,
        block.message.content,
      ])
    ).toEqual([
      ['user', 'Why is checkout slow?'],
      ['assistant', 'A slow query.'],
    ]);
  });

  it.each([
    {from: 'an unsaved chat', openRunId: null},
    {from: 'another conversation', openRunId: 'conv_0000000000000000'},
  ])(
    'stays the same chat when a conversation sent from $from is created',
    async ({openRunId}) => {
      MockApiClient.addMockResponse({
        url: base,
        method: 'POST',
        body: {conversation: {id: CONVERSATION_ID}},
        asyncDelay: 50,
      });
      for (const id of [CONVERSATION_ID, 'conv_0000000000000000']) {
        MockApiClient.addMockResponse({
          url: `${base}${id}/messages/`,
          method: 'GET',
          body: {messages: [], queuedMessages: [], events: []},
        });
      }

      const {result} = renderHookWithProviders(
        () => ({chat: useSeerHarnessV2Chat(), state: useSeerExplorerChatState()}),
        {organization, additionalWrapper: SeerExplorerChatStateProvider}
      );
      act(() => result.current.chat.switchToRun(openRunId));
      act(() => result.current.chat.sendMessage('Why?', undefined, null));
      expect(result.current.chat.runId).toBeNull();
      const {newChatId} = result.current.state;

      await waitFor(() => expect(result.current.chat.runId).toBe(CONVERSATION_ID));
      expect(result.current.state.newChatId).toBe(newChatId);
    }
  );

  it('tracks a new conversation once, with its entry point, after a failed send', async () => {
    const trackAnalytics = jest.spyOn(analytics, 'trackAnalytics');
    MockApiClient.addMockResponse({url: base, method: 'POST', statusCode: 500, body: {}});
    const {result} = renderHookWithProviders(() => useSeerHarnessV2Chat(), {
      organization,
      additionalWrapper: SeerExplorerChatStateProvider,
    });
    const send = () =>
      act(() =>
        result.current.sendMessage(
          'dsn',
          undefined,
          undefined,
          undefined,
          'command_palette.tab'
        )
      );

    send();
    await waitFor(() =>
      expect(result.current.requestError).toEqual(
        expect.objectContaining({query: 'dsn', referrer: 'command_palette.tab'})
      )
    );
    expect(trackAnalytics).not.toHaveBeenCalled();

    MockApiClient.addMockResponse({
      url: base,
      method: 'POST',
      body: {conversation: {id: CONVERSATION_ID}},
    });
    MockApiClient.addMockResponse({
      url: `${base}${CONVERSATION_ID}/messages/`,
      method: 'GET',
      body: {
        messages: [],
        queuedMessages: [],
        events: [{type: 'run_completed', id: 'e1'}],
      },
    });
    send();
    await waitFor(() => expect(result.current.runId).toBe(CONVERSATION_ID));

    expect(trackAnalytics).toHaveBeenCalledTimes(1);
    expect(trackAnalytics).toHaveBeenCalledWith(
      'seer.explorer.session_created',
      expect.objectContaining({
        entry_point: 'command_palette.tab',
        surface: 'global_panel',
      })
    );
  });
});
