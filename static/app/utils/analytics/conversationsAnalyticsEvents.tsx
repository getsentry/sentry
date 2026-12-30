import type {AgentsTableTab} from 'sentry/views/explore/conversations/components/agentsTable';

export type ConversationsEventParameters = {
  'conversations.detail.click-errors-link': Record<string, unknown>;
  'conversations.detail.click-trace-link': Record<string, unknown>;
  'conversations.detail.copy-conversation': Record<string, unknown>;
  'conversations.detail.copy-conversation-id': Record<string, unknown>;
  'conversations.detail.expand-embedding': {expanded: boolean};
  'conversations.detail.expand-sub-conversation': {expanded: boolean};
  'conversations.detail.expand-subagent': {expanded: boolean};
  'conversations.detail.expand-system-prompt': {expanded: boolean};
  'conversations.detail.expand-thinking': {expanded: boolean};
  'conversations.detail.expand-tool-calls': {expanded: boolean};
  'conversations.detail.export-conversation': {format: 'atif' | 'markdown'};
  'conversations.detail.jump-to-end': Record<string, unknown>;
  // `referrer` names the link the page was opened from, such as a parent's
  // sub-conversation (`conversation-tree-child`).
  'conversations.detail.page-view': {referrer: string | null};
  'conversations.detail.select-span': Record<string, unknown>;
  'conversations.detail.span-limit-reached': Record<string, unknown>;
  'conversations.detail.tab-switch': {fromTab: string; toTab: string};
  // Opened a conversation that is part of a tree.
  'conversations.detail.tree-view': {
    child_count: number;
    // Ancestors above the conversation; 0 for a root.
    depth: number;
    has_more_children: boolean;
  };
  'conversations.message.click': {message: 'user' | 'assistant'};
  'conversations.message.click-evaluation': Record<string, unknown>;
  'conversations.message.click-extraction': Record<string, unknown>;
  'conversations.message.click-memory': Record<string, unknown>;
  'conversations.message.click-tool-call': Record<string, unknown>;
  'conversations.onboarding.interaction': {
    action:
      | 'collapse_prompt'
      | 'copy_agent_prompt'
      | 'expand_prompt'
      | 'next_step'
      | 'previous_step'
      | 'select_setup_option'
      | 'switch_tab'
      | 'view_conversations'
      | 'view_other_projects';
    option?: string;
    step?: number;
    tab?: 'agent' | 'human';
    value?: string;
  };
  'conversations.onboarding.page-view': {
    empty_state: 'no_agent_spans' | 'no_conversations';
    other_projects_with_data: number;
  };
  'conversations.page-view': Record<string, unknown>;
  'conversations.save_as': {chart: string; save_type: 'alert' | 'dashboard'};
  'conversations.save_query_modal': {
    action: 'open' | 'submit';
    save_type?: 'save_new_query' | 'rename_query';
    ui_source?: 'table';
  };
  'conversations.table.page-view': {tab: AgentsTableTab};
  'conversations.table.paginate': {direction: 'next' | 'previous'};
};

export const conversationsEventMap: Record<keyof ConversationsEventParameters, string> = {
  'conversations.onboarding.page-view': 'Conversations: Onboarding Page View',
  'conversations.onboarding.interaction': 'Conversations: Onboarding Interaction',
  'conversations.page-view': 'Conversations: Page View',
  'conversations.save_as': 'Conversations: Save As',
  'conversations.save_query_modal': 'Conversations: Save Query Modal',
  'conversations.table.page-view': 'Conversations: Table Page View',
  'conversations.table.paginate': 'Conversations: Table Paginate',
  'conversations.detail.expand-embedding': 'Conversations: Detail Expand Embedding',
  'conversations.detail.expand-sub-conversation':
    'Conversations: Detail Expand Sub-Conversation',
  'conversations.detail.expand-subagent': 'Conversations: Detail Expand Sub-Agent',
  'conversations.detail.expand-system-prompt':
    'Conversations: Detail Expand System Prompt',
  'conversations.detail.expand-thinking': 'Conversations: Detail Expand Thinking',
  'conversations.detail.expand-tool-calls': 'Conversations: Detail Expand Tool Calls',
  'conversations.detail.jump-to-end': 'Conversations: Detail Jump To End',
  'conversations.detail.page-view': 'Conversations: Detail Page View',
  'conversations.detail.tab-switch': 'Conversations: Detail Tab Switch',
  'conversations.detail.tree-view': 'Conversations: Detail Tree View',
  'conversations.detail.select-span': 'Conversations: Detail Select Span',
  'conversations.detail.span-limit-reached': 'Conversations: Detail Span Limit Reached',
  'conversations.detail.copy-conversation': 'Conversations: Detail Copy Conversation',
  'conversations.detail.copy-conversation-id':
    'Conversations: Detail Copy Conversation ID',
  'conversations.detail.export-conversation': 'Conversations: Detail Export Conversation',
  'conversations.detail.click-trace-link': 'Conversations: Detail Click Trace Link',
  'conversations.detail.click-errors-link': 'Conversations: Detail Click Errors Link',
  'conversations.message.click': 'Conversations: Message Click',
  'conversations.message.click-evaluation': 'Conversations: Message Click Evaluation',
  'conversations.message.click-extraction': 'Conversations: Message Click Extraction',
  'conversations.message.click-memory': 'Conversations: Message Click Memory',
  'conversations.message.click-tool-call': 'Conversations: Message Click Tool Call',
};
