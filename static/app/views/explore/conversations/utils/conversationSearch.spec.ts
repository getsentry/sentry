import {hasConversationOnlyFilter} from './conversationSearch';

describe('hasConversationOnlyFilter', () => {
  it.each([
    'conversation.errors:>0',
    '!conversation.errors:0',
    'trace:abc (conversation.toolCalls:>2 OR id:def)',
    'sentry.enrichment.user_frustration:false',
  ])('detects %s', query => {
    expect(hasConversationOnlyFilter(query)).toBe(true);
  });

  it.each([
    'trace:abc',
    'gen_ai.conversation.id:abc',
    'gen_ai.input.messages:"*conversation.errors:0*"',
    'free text',
  ])('ignores %s', query => {
    expect(hasConversationOnlyFilter(query)).toBe(false);
  });
});
