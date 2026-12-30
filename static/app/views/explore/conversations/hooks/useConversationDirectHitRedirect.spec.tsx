import {OrganizationFixture} from 'sentry-fixture/organization';

import {renderHookWithProviders, waitFor} from 'sentry-test/reactTestingLibrary';

import {useConversationDirectHitRedirect} from './useConversationDirectHitRedirect';
import type {Conversation} from './useConversations';

const CONVERSATION: Conversation = {
  conversationId: 'conv-1',
  endTimestamp: 2000,
  errors: 0,
  firstInput: null,
  flow: [],
  generationDuration: 500,
  inputTokens: 0,
  lastOutput: null,
  llmCalls: 1,
  outputTokens: 0,
  projectId: null,
  startTimestamp: 1000,
  timeSpan: 1000,
  title: null,
  toolCalls: 0,
  toolErrors: 0,
  toolNames: [],
  totalCost: null,
  totalTokens: 100,
  traceCount: 1,
  traceIds: ['trace-1'],
  user: null,
};

describe('useConversationDirectHitRedirect', () => {
  const organization = OrganizationFixture();

  it('redirects to the conversation detail on a single direct hit', async () => {
    const {router} = renderHookWithProviders(useConversationDirectHitRedirect, {
      organization,
      initialProps: {isDirectHit: true, conversations: [CONVERSATION]},
    });

    await waitFor(() => {
      expect(router.location.pathname).toBe(
        `/organizations/${organization.slug}/explore/agents/conversations/conv-1/`
      );
    });
    expect(router.location.query).toEqual(
      expect.objectContaining({
        start: new Date(1000).toISOString(),
        end: new Date(2000).toISOString(),
        referrer: 'conversations-table',
      })
    );
  });

  it('does not redirect when it is not a direct hit', () => {
    const {router} = renderHookWithProviders(useConversationDirectHitRedirect, {
      organization,
      initialRouterConfig: {location: {pathname: '/conversations-list/'}},
      initialProps: {isDirectHit: false, conversations: [CONVERSATION]},
    });

    expect(router.location.pathname).toBe('/conversations-list/');
  });

  it('does not redirect when more than one conversation is returned', () => {
    const {router} = renderHookWithProviders(useConversationDirectHitRedirect, {
      organization,
      initialRouterConfig: {location: {pathname: '/conversations-list/'}},
      initialProps: {
        isDirectHit: true,
        conversations: [CONVERSATION, {...CONVERSATION, conversationId: 'conv-2'}],
      },
    });

    expect(router.location.pathname).toBe('/conversations-list/');
  });
});
