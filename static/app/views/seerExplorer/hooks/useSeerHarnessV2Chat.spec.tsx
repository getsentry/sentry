import {OrganizationFixture} from 'sentry-fixture/organization';

import {act, renderHookWithProviders, waitFor} from 'sentry-test/reactTestingLibrary';

import {SeerExplorerChatStateProvider} from 'sentry/views/seerExplorer/seerExplorerChatStateContext';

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
});
