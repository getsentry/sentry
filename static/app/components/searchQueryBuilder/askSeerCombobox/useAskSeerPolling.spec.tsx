import {useQueryClient} from '@tanstack/react-query';
import {OrganizationFixture} from 'sentry-fixture/organization';

import {
  act,
  cleanup,
  renderHookWithProviders,
  waitFor,
} from 'sentry-test/reactTestingLibrary';

import {apiOptions} from 'sentry/utils/api/apiOptions';

import {useAskSeerPolling} from './useAskSeerPolling';

describe('Assisted Query polling', () => {
  beforeEach(() => {
    MockApiClient.clearMockResponses();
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

  it('keeps a throttled run pending and caches its completed feed', async () => {
    const organization = OrganizationFixture({
      features: [
        'enable-harness-v2',
        'seer-explorer',
        'use-harness-v2-for-assisted-query',
      ],
      openMembership: true,
    });
    const baseUrl = `/organizations/${organization.slug}/agents/assisted_query/conversations/`;
    const conversationId = 'conv_abc123';
    const messagesUrl = `${baseUrl}${conversationId}/messages/`;
    MockApiClient.addMockResponse({
      url: baseUrl,
      method: 'POST',
      body: {conversation: {id: conversationId}},
    });
    const throttled = MockApiClient.addMockResponse({url: messagesUrl, statusCode: 429});
    const {result} = renderHookWithProviders(
      () => ({
        queryClient: useQueryClient(),
        polling: useAskSeerPolling({
          projectIds: [7],
          strategy: 'Traces',
          referrer: 'search_bar',
        }),
      }),
      {organization}
    );

    await act(() => result.current.polling.submitQuery('find slow spans'));
    await waitFor(() => expect(throttled).toHaveBeenCalledTimes(1));
    expect(result.current.polling.isSessionPending).toBe(true);
    expect(result.current.polling.isSessionError).toBe(false);

    const feed = {
      events: [{type: 'run_completed', id: 'e1'}],
      messages: [
        {
          content: [
            {
              type: 'tool_result',
              structuredContent: {
                assisted_query_result: {
                  responses: [{query: 'span.duration:>30s'}],
                  unsupported_reason: null,
                },
              },
            },
          ],
        },
      ],
      queuedMessages: [],
    };
    const completed = MockApiClient.addMockResponse({url: messagesUrl, body: feed});
    await act(() => jest.advanceTimersByTimeAsync(1000));
    expect(completed).not.toHaveBeenCalled();
    await act(() => jest.advanceTimersByTimeAsync(4000));
    await waitFor(() =>
      expect(result.current.polling.queries).toEqual([
        expect.objectContaining({query: 'span.duration:>30s'}),
      ])
    );

    const {queryKey} = apiOptions.as<unknown>()(
      '/organizations/$organizationIdOrSlug/agents/$agent/conversations/$conversationId/messages/',
      {
        path: {
          organizationIdOrSlug: organization.slug,
          agent: 'assisted_query',
          conversationId,
        },
        staleTime: 0,
      }
    );
    expect(result.current.queryClient.getQueryData(queryKey)).toMatchObject({json: feed});
  });
});
