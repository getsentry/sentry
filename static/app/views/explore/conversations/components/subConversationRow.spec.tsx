import {ConversationFixture} from 'sentry-fixture/conversation';

import {act, render, screen, userEvent, within} from 'sentry-test/reactTestingLibrary';

import {CollapsibleExpandAllContext} from 'sentry/components/ai/chat/collapsibleContent';
import {PageFiltersStore} from 'sentry/components/pageFilters/store';
import {trackAnalytics} from 'sentry/utils/analytics';
import {attachSubConversations} from 'sentry/views/explore/conversations/utils/conversationMessages';

import {MessagesPanel} from './messagesPanel';

jest.mock('sentry/utils/analytics');

const CHILD_ID = 'child-1';

const CHILD = ConversationFixture({
  conversationId: CHILD_ID,
  flow: ['researcher'],
  firstInput: 'Find sources',
  totalTokens: 1200,
  totalCost: 0.5,
  projectId: 2,
  startTimestamp: 1_000_000,
  endTimestamp: 1_003_000,
  timeSpan: 3000,
});

function childSpan(overrides: Record<string, unknown>) {
  return {
    'gen_ai.conversation.id': CHILD_ID,
    parent_span: 'parent-1',
    project: 'child-project',
    'project.id': 2,
    'span.status': 'ok',
    trace: 'trace-2',
    ...overrides,
  };
}

function mockChild() {
  return MockApiClient.addMockResponse({
    url: `/organizations/org-slug/agents/conversations/${CHILD_ID}/`,
    body: {
      conversationId: CHILD_ID,
      title: null,
      spans: [
        childSpan({
          span_id: 'child-tool',
          'span.name': 'search',
          'gen_ai.operation.type': 'tool',
          'gen_ai.tool.name': 'web_search',
          'precise.start_ts': 1000.2,
          'precise.finish_ts': 1000.4,
        }),
        childSpan({
          span_id: 'child-generation',
          'span.name': 'answer',
          'gen_ai.operation.type': 'ai_client',
          'precise.start_ts': 1000.5,
          'precise.finish_ts': 1001,
          'gen_ai.input.messages': JSON.stringify([
            {role: 'user', content: 'Find sources'},
          ]),
          'gen_ai.output.messages': JSON.stringify([
            {role: 'assistant', content: 'Child answer'},
          ]),
        }),
      ],
    },
  });
}

function renderPanel() {
  return (
    <MessagesPanel
      nodes={[]}
      messages={attachSubConversations([], [CHILD], [])}
      selectedNodeId={null}
      onSelectNode={jest.fn()}
    />
  );
}

describe('SubConversationRow', () => {
  beforeEach(() => {
    MockApiClient.clearMockResponses();
    act(() => {
      PageFiltersStore.reset();
      PageFiltersStore.init();
    });
  });

  it('summarizes the sub-conversation and loads nothing until it is opened', () => {
    const request = mockChild();
    render(renderPanel());

    expect(screen.getByText('researcher')).toBeInTheDocument();
    expect(screen.getByText(/tokens/)).toHaveTextContent('1.2K tokens');
    expect(screen.getByText('Find sources')).toBeInTheDocument();
    expect(screen.getByText('3.00s')).toBeInTheDocument();
    expect(request).not.toHaveBeenCalled();
  });

  it('shows its transcript read-only when opened', async () => {
    const request = mockChild();
    render(renderPanel());

    await userEvent.click(screen.getByText('researcher'));

    expect(await screen.findByText('Child answer')).toBeInTheDocument();
    expect(request).toHaveBeenCalledTimes(1);
    expect(trackAnalytics).toHaveBeenCalledWith(
      'conversations.detail.expand-sub-conversation',
      expect.objectContaining({expanded: true})
    );
    // Its spans belong to another conversation, so they can't be selected here.
    expect(screen.getByText('web_search')).toBeInTheDocument();
    expect(
      screen.queryByRole('button', {name: /Select tool call/})
    ).not.toBeInTheDocument();
    const link = screen.getByRole('link', {name: 'Open conversation'});
    expect(link).toHaveAttribute(
      'href',
      expect.stringContaining(`/explore/agents/conversations/${CHILD_ID}/?`)
    );
    expect(link).toHaveAttribute(
      'href',
      expect.stringContaining('referrer=conversation-tree-child')
    );
    expect(link).toHaveAttribute('href', expect.stringContaining('project=2'));
  });

  it('stays closed on expand all', () => {
    const request = mockChild();
    render(
      <CollapsibleExpandAllContext value={{open: true, requestId: Symbol()}}>
        {renderPanel()}
      </CollapsibleExpandAllContext>
    );

    const details = screen.getByText('researcher').closest('details');
    expect(details).not.toHaveAttribute('open');
    expect(within(details!).queryByText('Open conversation')).not.toBeInTheDocument();
    expect(request).not.toHaveBeenCalled();
  });
});
