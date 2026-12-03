import * as Sentry from '@sentry/react';

import {render, screen, userEvent, within} from 'sentry-test/reactTestingLibrary';

import {annotate, hasAnnotations} from '@sentry/scraps/markdown/annotation';

import {
  type CollapsibleExpandAll,
  CollapsibleExpandAllContext,
} from 'sentry/components/ai/chat/collapsibleContent';
import {EMPTY_TEXT_CONTENT} from 'sentry/views/insights/pages/agents/utils/aiMessageNormalizer';
import {SpanFields} from 'sentry/views/insights/types';

import {MessagesPanel, type TraceNavigation} from './messagesPanel';

function createMockNode(overrides: {
  id: string;
  attributes?: Record<string, string | number>;
  endTimestamp?: number;
  parentId?: string;
  startTimestamp?: number;
}) {
  const {id, attributes = {}, parentId, startTimestamp = 1000, endTimestamp} = overrides;
  const end = endTimestamp ?? startTimestamp + 100;
  return {
    id,
    type: 'span' as const,
    op: 'gen_ai.generate',
    startTimestamp,
    endTimestamp: end,
    value: {
      start_timestamp: startTimestamp,
      end_timestamp: end,
      parent_span_id: parentId,
    },
    attributes: {[SpanFields.GEN_AI_OPERATION_TYPE]: 'ai_client', ...attributes},
    errors: new Set(),
  };
}

function createMockToolNode(overrides: {
  id: string;
  toolName: string;
  endTimestamp?: number;
  hasError?: boolean;
  output?: string;
  parentId?: string;
  startTimestamp?: number;
}) {
  const {
    id,
    toolName,
    startTimestamp = 1000,
    hasError = false,
    output,
    parentId,
    endTimestamp,
  } = overrides;
  const end = endTimestamp ?? startTimestamp + 100;
  return {
    id,
    type: 'span' as const,
    op: 'gen_ai.execute_tool',
    startTimestamp,
    endTimestamp: end,
    value: {
      start_timestamp: startTimestamp,
      end_timestamp: end,
      parent_span_id: parentId,
    },
    attributes: {
      [SpanFields.GEN_AI_OPERATION_TYPE]: 'tool',
      [SpanFields.GEN_AI_TOOL_NAME]: toolName,
      ...(hasError ? {[SpanFields.SPAN_STATUS]: 'internal_error'} : {}),
      ...(output === undefined ? {} : {'gen_ai.tool.call.result': output}),
    },
    errors: new Set(),
  };
}

// Mirrors the node `useConversation` produces for an evaluation span: it reports
// gen_ai.operation.type "ai_client" like an LLM call and is recognized by
// gen_ai.operation.name.
function createMockEvaluationNode(overrides: {id: string; startTimestamp?: number}) {
  const {id, startTimestamp = 1000} = overrides;
  const end = startTimestamp + 500;
  return {
    id,
    type: 'span' as const,
    op: 'gen_ai.evaluate',
    startTimestamp,
    endTimestamp: end,
    value: {start_timestamp: startTimestamp, end_timestamp: end},
    attributes: {
      [SpanFields.GEN_AI_OPERATION_TYPE]: 'ai_client',
      [SpanFields.GEN_AI_OPERATION_NAME]: 'evaluate',
      [SpanFields.GEN_AI_REQUEST_MODEL]: 'typesafe/jev-1.13',
      [SpanFields.GEN_AI_INPUT_MESSAGES]: JSON.stringify([
        {
          type: 'evaluation',
          state: 'I cannot log in.',
          questions: {
            urgency: {
              type: 'score',
              instructions: 'How urgent is this ticket?',
              criteria: ['low', 'medium', 'high'],
            },
          },
        },
      ]),
      [SpanFields.GEN_AI_OUTPUT_MESSAGES]: JSON.stringify([
        {type: 'evaluation', answers: {urgency: {type: 'score', score: 1.6}}},
      ]),
    },
    errors: new Set(),
  };
}

function createMockExtractionNode(overrides: {id: string; startTimestamp?: number}) {
  const {id, startTimestamp = 1000} = overrides;
  const end = startTimestamp + 500;
  return {
    id,
    type: 'span' as const,
    op: 'gen_ai.extract',
    startTimestamp,
    endTimestamp: end,
    value: {start_timestamp: startTimestamp, end_timestamp: end},
    attributes: {
      [SpanFields.GEN_AI_OPERATION_TYPE]: 'ai_client',
      [SpanFields.GEN_AI_OPERATION_NAME]: 'extract',
      [SpanFields.GEN_AI_REQUEST_MODEL]: '@cf/cloudflare/clairic',
      [SpanFields.GEN_AI_OUTPUT_MESSAGES]: JSON.stringify([
        {
          answers: {
            invoice_number: {type: 'text', value: 'INV-2291'},
            po_number: {type: 'text', value: null},
          },
        },
      ]),
    },
    errors: new Set(),
  };
}

function createMockEmbeddingNode(overrides: {
  id: string;
  endTimestamp?: number;
  input?: string;
  model?: string;
  startTimestamp?: number;
  tokens?: number;
}) {
  const {
    id,
    input = 'search query',
    model = 'text-embedding-005',
    startTimestamp = 1000,
    endTimestamp,
    tokens,
  } = overrides;
  const end = endTimestamp ?? startTimestamp + 100;
  return {
    id,
    type: 'span' as const,
    op: 'gen_ai.embeddings',
    startTimestamp,
    endTimestamp: end,
    value: {start_timestamp: startTimestamp, end_timestamp: end},
    attributes: {
      [SpanFields.GEN_AI_OPERATION_TYPE]: 'ai_client',
      [SpanFields.GEN_AI_OPERATION_NAME]: 'embeddings',
      [SpanFields.GEN_AI_EMBEDDINGS_INPUT]: input,
      [SpanFields.GEN_AI_RESPONSE_MODEL]: model,
      ...(tokens === undefined ? {} : {[SpanFields.GEN_AI_USAGE_TOTAL_TOKENS]: tokens}),
    },
    errors: new Set(),
  };
}

function createMockMemoryNode(overrides: {
  id: string;
  records?: string;
  startTimestamp?: number;
}) {
  const {id, records, startTimestamp = 1000} = overrides;
  const end = startTimestamp + 100;
  return {
    id,
    type: 'span' as const,
    op: 'gen_ai.search_memory',
    startTimestamp,
    endTimestamp: end,
    value: {start_timestamp: startTimestamp, end_timestamp: end},
    attributes: {
      [SpanFields.GEN_AI_OPERATION_TYPE]: 'ai_client',
      [SpanFields.GEN_AI_OPERATION_NAME]: 'search_memory',
      [SpanFields.GEN_AI_MEMORY_STORE_ID]: 'user-prefs',
      [SpanFields.GEN_AI_MEMORY_QUERY_TEXT]: 'dietary preferences',
      ...(records === undefined ? {} : {[SpanFields.GEN_AI_MEMORY_RECORDS]: records}),
    },
    errors: new Set(),
  };
}

// Builds a turn whose assistant message carries `toolNames.length` tool calls,
// with the tool spans sitting between two generations so they merge onto the
// second turn.
function createNodesWithToolCalls(
  toolNames: string[],
  {errorToolNames = []}: {errorToolNames?: string[]} = {}
) {
  const requestMessages = JSON.stringify([{role: 'user', content: 'Question?'}]);
  const firstGeneration = createMockNode({
    id: 'span-1',
    startTimestamp: 1000,
    attributes: {
      [SpanFields.GEN_AI_REQUEST_MESSAGES]: requestMessages,
      [SpanFields.GEN_AI_RESPONSE_TEXT]: 'Let me check',
    },
  });
  const toolNodes = toolNames.map((toolName, index) =>
    createMockToolNode({
      id: `tool-${index}`,
      toolName,
      startTimestamp: 1500 + index * 100,
      hasError: errorToolNames.includes(toolName),
    })
  );
  const secondGeneration = createMockNode({
    id: 'span-2',
    startTimestamp: 3000,
    attributes: {
      [SpanFields.GEN_AI_REQUEST_MESSAGES]: requestMessages,
      [SpanFields.GEN_AI_RESPONSE_TEXT]: 'Here is the answer',
    },
  });
  return [firstGeneration, ...toolNodes, secondGeneration];
}

describe('MessagesPanel', () => {
  const mockOnSelectNode = jest.fn();

  beforeEach(() => {
    jest.clearAllMocks();
  });

  it('explains when a conversation has no inference spans', () => {
    const toolNode = createMockToolNode({id: 'tool-1', toolName: 'search'});

    render(
      <MessagesPanel
        nodes={[toolNode] as any}
        selectedNodeId={null}
        onSelectNode={mockOnSelectNode}
      />
    );

    expect(
      screen.getByText("This conversation doesn't include any inference spans")
    ).toBeInTheDocument();
  });

  it('offers a shortcut to the Timeline when there are no inference spans', async () => {
    const onViewTimeline = jest.fn();
    const toolNode = createMockToolNode({id: 'tool-1', toolName: 'search'});

    render(
      <MessagesPanel
        nodes={[toolNode] as any}
        selectedNodeId={null}
        onSelectNode={mockOnSelectNode}
        onViewTimeline={onViewTimeline}
      />
    );

    await userEvent.click(screen.getByRole('button', {name: 'View Timeline'}));
    expect(onViewTimeline).toHaveBeenCalledTimes(1);
  });

  it('renders not-reported placeholders when inference spans captured no input/output', () => {
    // A generation span exists, but it carries no request/response content.
    const node = createMockNode({
      id: 'span-1',
      attributes: {
        [SpanFields.GEN_AI_USAGE_INPUT_TOKENS]: 10,
        [SpanFields.GEN_AI_USAGE_REASONING_OUTPUT_TOKENS]: 5,
      },
    });

    render(
      <MessagesPanel
        nodes={[node] as any}
        selectedNodeId={null}
        onSelectNode={mockOnSelectNode}
      />
    );

    expect(screen.getAllByText('<not reported>')).toHaveLength(2);
    expect(screen.getByText('Thinking... <not reported>')).toBeInTheDocument();
    expect(
      screen.queryByText("This conversation doesn't include any inference spans")
    ).not.toBeInTheDocument();
  });

  it('links to docs in a dismissible alert when inputs/outputs were not captured', async () => {
    const node = createMockNode({id: 'span-1'});

    render(
      <MessagesPanel
        nodes={[node] as any}
        selectedNodeId={null}
        onSelectNode={mockOnSelectNode}
      />
    );

    expect(
      screen.getByRole('link', {name: 'Enable capturing inputs and outputs'})
    ).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', {name: 'Dismiss banner'}));

    expect(
      screen.queryByRole('link', {name: 'Enable capturing inputs and outputs'})
    ).not.toBeInTheDocument();
    expect(screen.getByText('<not reported>')).toBeInTheDocument();
  });

  it('renders user and assistant messages', () => {
    const node = createMockNode({
      id: 'span-1',
      attributes: {
        [SpanFields.GEN_AI_REQUEST_MESSAGES]: JSON.stringify([
          {role: 'user', content: 'Hello there'},
        ]),
        [SpanFields.GEN_AI_RESPONSE_TEXT]: 'Assistant response text',
      },
    });

    render(
      <MessagesPanel
        nodes={[node] as any}
        selectedNodeId={null}
        onSelectNode={mockOnSelectNode}
      />
    );

    expect(screen.getByText('Hello there')).toBeInTheDocument();
    expect(screen.getByText('Assistant response text')).toBeInTheDocument();
  });

  it('marks the values PII scrubbing changed without showing their marks', async () => {
    const rule = (ruleId: string) => JSON.stringify({ruleId, remark: 's'});
    const email = annotate('[email]', rule('@email:replace'));
    const node = createMockNode({
      id: 'span-1',
      attributes: {
        [SpanFields.GEN_AI_INPUT_MESSAGES]: annotate(
          '[Filtered]',
          rule('@password:filter')
        ),
        [SpanFields.GEN_AI_OUTPUT_MESSAGES]: JSON.stringify([
          {role: 'assistant', content: `Mail ${email} now`},
        ]),
      },
    });

    const {container} = render(
      <MessagesPanel
        nodes={[node] as any}
        selectedNodeId={null}
        onSelectNode={mockOnSelectNode}
      />
    );

    expect(screen.getByText('[Filtered]')).toBeInTheDocument();
    expect(hasAnnotations(container.textContent ?? '')).toBe(false);

    await userEvent.hover(screen.getByText('[email]'));

    expect(await screen.findByText(/Replaced because of/)).toBeInTheDocument();
  });

  it('does not render an agent header (name/model/email)', () => {
    const node = createMockNode({
      id: 'span-1',
      attributes: {
        [SpanFields.GEN_AI_REQUEST_MESSAGES]: JSON.stringify([
          {role: 'user', content: 'User message'},
        ]),
        [SpanFields.GEN_AI_RESPONSE_TEXT]: 'Response',
        [SpanFields.GEN_AI_AGENT_NAME]: 'my-cool-agent',
        [SpanFields.USER_EMAIL]: 'test@example.com',
      },
    });

    render(
      <MessagesPanel
        nodes={[node] as any}
        selectedNodeId={null}
        onSelectNode={mockOnSelectNode}
      />
    );

    expect(screen.queryByText('my-cool-agent')).not.toBeInTheDocument();
    expect(screen.queryByText('test@example.com')).not.toBeInTheDocument();
    expect(screen.queryByText('Assistant')).not.toBeInTheDocument();
  });

  it('renders a placeholder when output text content is missing', () => {
    const node = createMockNode({
      id: 'span-1',
      attributes: {
        [SpanFields.GEN_AI_REQUEST_MESSAGES]: JSON.stringify([
          {role: 'user', content: 'User message'},
        ]),
        [SpanFields.GEN_AI_OUTPUT_MESSAGES]: JSON.stringify([
          {role: 'assistant', content: [{type: 'text', chars: 56}]},
        ]),
      },
    });

    render(
      <MessagesPanel
        nodes={[node] as any}
        selectedNodeId={null}
        onSelectNode={mockOnSelectNode}
      />
    );

    expect(screen.getByText(EMPTY_TEXT_CONTENT)).toBeInTheDocument();
  });

  it('displays tool calls on assistant messages', () => {
    const requestMessages = JSON.stringify([{role: 'user', content: 'Weather?'}]);
    const generationNode1 = createMockNode({
      id: 'span-1',
      startTimestamp: 1000,
      attributes: {
        [SpanFields.GEN_AI_REQUEST_MESSAGES]: requestMessages,
        [SpanFields.GEN_AI_RESPONSE_TEXT]: 'Let me check',
      },
    });
    const toolNode1 = createMockToolNode({
      id: 'tool-1',
      toolName: 'weather',
      startTimestamp: 1500,
    });
    const generationNode2 = createMockNode({
      id: 'span-2',
      startTimestamp: 2000,
      attributes: {
        [SpanFields.GEN_AI_REQUEST_MESSAGES]: requestMessages,
        [SpanFields.GEN_AI_RESPONSE_TEXT]: 'The weather is sunny',
      },
    });

    render(
      <MessagesPanel
        nodes={[generationNode1, toolNode1, generationNode2] as any}
        selectedNodeId={null}
        onSelectNode={mockOnSelectNode}
      />
    );

    expect(screen.getByText('weather')).toBeInTheDocument();
  });

  it('preserves Code Mode tool names', () => {
    render(
      <MessagesPanel
        nodes={createNodesWithToolCalls(['sentry_api_execute']) as any}
        selectedNodeId={null}
        onSelectNode={mockOnSelectNode}
      />
    );

    expect(screen.getByText('sentry_api_execute')).toBeInTheDocument();
  });

  it('renders a short run of tool calls inline without a summary', () => {
    render(
      <MessagesPanel
        nodes={createNodesWithToolCalls(['alpha', 'beta', 'gamma']) as any}
        selectedNodeId={null}
        onSelectNode={mockOnSelectNode}
      />
    );

    expect(screen.getByText('alpha')).toBeInTheDocument();
    expect(screen.getByText('gamma')).toBeInTheDocument();
    expect(screen.queryByText('3 tool calls')).not.toBeInTheDocument();
  });

  it('collapses a long run of tool calls behind a summary and expands on click or with expand all', async () => {
    const renderPanel = (expandAll: CollapsibleExpandAll | null) => (
      <CollapsibleExpandAllContext value={expandAll}>
        <MessagesPanel
          nodes={createNodesWithToolCalls(['t1', 't2', 't3', 't4', 't5']) as any}
          selectedNodeId={null}
          onSelectNode={mockOnSelectNode}
        />
      </CollapsibleExpandAllContext>
    );
    const {rerender} = render(renderPanel(null));

    // Collapsed by default: the summary is shown inside a closed details.
    const summary = screen.getByText('5 tool calls');
    expect(summary).toBeInTheDocument();
    const details = summary.closest('details');
    expect(details).not.toHaveAttribute('open');

    // Expanding reveals every tool call.
    await userEvent.click(summary);
    expect(details).toHaveAttribute('open');
    expect(screen.getByText('t1')).toBeInTheDocument();
    expect(screen.getByText('t5')).toBeInTheDocument();

    rerender(renderPanel({open: false, requestId: Symbol()}));
    expect(details).not.toHaveAttribute('open');

    rerender(renderPanel({open: true, requestId: Symbol()}));
    expect(details).toHaveAttribute('open');
  });

  it('shows the error count in the tool call summary', () => {
    render(
      <MessagesPanel
        nodes={
          createNodesWithToolCalls(['t1', 't2', 't3', 't4', 't5'], {
            errorToolNames: ['t2', 't4'],
          }) as any
        }
        selectedNodeId={null}
        onSelectNode={mockOnSelectNode}
      />
    );

    expect(screen.getByText('5 tool calls')).toBeInTheDocument();
    expect(screen.getByText('2 errors')).toBeInTheDocument();
  });

  it('summarizes the combined output size and time in the tool call summary', () => {
    const requestMessages = JSON.stringify([{role: 'user', content: 'Question?'}]);
    const firstGeneration = createMockNode({
      id: 'span-1',
      startTimestamp: 1000,
      attributes: {
        [SpanFields.GEN_AI_REQUEST_MESSAGES]: requestMessages,
        [SpanFields.GEN_AI_RESPONSE_TEXT]: 'Let me check',
      },
    });
    // Five calls, each 30 bytes of output over 0.1s, so the summary totals
    // 150 B across 500.00ms — distinct from every per-row "30 B" / "100.00ms".
    const toolNodes = Array.from({length: 5}, (_, index) => {
      const start = 1500 + index * 100;
      return createMockToolNode({
        id: `tool-${index}`,
        toolName: `t${index}`,
        startTimestamp: start,
        endTimestamp: start + 0.1,
        output: 'x'.repeat(30),
      });
    });
    const secondGeneration = createMockNode({
      id: 'span-2',
      startTimestamp: 3000,
      attributes: {
        [SpanFields.GEN_AI_REQUEST_MESSAGES]: requestMessages,
        [SpanFields.GEN_AI_RESPONSE_TEXT]: 'Here is the answer',
      },
    });

    render(
      <MessagesPanel
        nodes={[firstGeneration, ...toolNodes, secondGeneration] as any}
        selectedNodeId={null}
        onSelectNode={mockOnSelectNode}
      />
    );

    expect(screen.getByText('5 tool calls')).toBeInTheDocument();
    expect(screen.getByText('150 B')).toBeInTheDocument();
    expect(screen.getByText('500.00ms')).toBeInTheDocument();
  });

  it('expands the tool call group when one of its calls is selected', () => {
    render(
      <MessagesPanel
        nodes={createNodesWithToolCalls(['t1', 't2', 't3', 't4', 't5']) as any}
        selectedNodeId="tool-1"
        onSelectNode={mockOnSelectNode}
      />
    );

    const details = screen.getByText('5 tool calls').closest('details');
    expect(details).toHaveAttribute('open');
  });

  it('collapses a long run of mixed events across turns, up to the next bubble', () => {
    const thinkingTurn = (id: string, startTimestamp: number, text?: string) =>
      createMockNode({
        id,
        startTimestamp,
        attributes: {
          // Later turns carry history, so the question isn't repeated.
          [SpanFields.GEN_AI_REQUEST_MESSAGES]: JSON.stringify([
            {role: 'user', content: 'Question?'},
            ...(text ? [{role: 'assistant', content: 'Working on it'}] : []),
          ]),
          [SpanFields.GEN_AI_OUTPUT_MESSAGES]: JSON.stringify([
            {
              role: 'assistant',
              parts: [
                {type: 'reasoning', content: `thought ${id}`},
                ...(text ? [{type: 'text', text}] : []),
              ],
            },
          ]),
        },
      });

    render(
      <MessagesPanel
        nodes={
          [
            thinkingTurn('span-1', 1000),
            createMockEmbeddingNode({id: 'embed-1', startTimestamp: 1200}),
            createMockToolNode({id: 'tool-1', toolName: 'search', startTimestamp: 1400}),
            createMockMemoryNode({id: 'memory-1', startTimestamp: 1500}),
            thinkingTurn('span-2', 1600, 'Here is the answer'),
          ] as any
        }
        selectedNodeId={null}
        onSelectNode={mockOnSelectNode}
      />
    );

    const details = screen
      .getByText('1 tool call, 2 thinking steps, 2 other spans')
      .closest('details');
    expect(details).not.toHaveAttribute('open');
    expect(details).not.toContainElement(screen.getByText('Here is the answer'));
  });

  describe('across traces', () => {
    const traceA = 'aaaaaaaa11111111aaaaaaaa11111111';
    const traceB = 'bbbbbbbb22222222bbbbbbbb22222222';

    // A turn whose request carries history, so its question isn't repeated.
    const turn = (
      id: string,
      startTimestamp: number,
      {reasoning, text}: {reasoning?: string; text?: string}
    ) =>
      createMockNode({
        id,
        startTimestamp,
        attributes: {
          [SpanFields.GEN_AI_REQUEST_MESSAGES]: JSON.stringify([
            {role: 'user', content: 'Question?'},
            {role: 'assistant', content: 'Working on it'},
          ]),
          [SpanFields.GEN_AI_OUTPUT_MESSAGES]: JSON.stringify([
            {
              role: 'assistant',
              parts: [
                ...(reasoning ? [{type: 'reasoning', content: reasoning}] : []),
                ...(text ? [{type: 'text', text}] : []),
              ],
            },
          ]),
        },
      });

    const tools = (prefix: string, count: number, startTimestamp: number) =>
      Array.from({length: count}, (_, index) =>
        createMockToolNode({
          id: `${prefix}-${index}`,
          toolName: `${prefix}${index}`,
          startTimestamp: startTimestamp + index * 10,
        })
      );

    const traceMap = (entries: Array<[string, Array<{id: string}>]>) =>
      new Map(
        entries.flatMap(([traceId, nodes]) =>
          nodes.map(node => [node.id, traceId] as [string, string])
        )
      );

    const summary = (traceId: string, overrides: {errors?: number} = {}) => ({
      traceId,
      startTimestamp: 1_000_000,
      endTimestamp: 1_002_500,
      errors: overrides.errors ?? 0,
    });

    const navigation = (
      traces: Array<ReturnType<typeof summary>>,
      overrides: Partial<TraceNavigation> = {}
    ): TraceNavigation => ({traces, hasMoreTraces: false, stickyTop: 0, ...overrides});

    it('gives each trace a header with a link to it', () => {
      const first = createNodesWithToolCalls(['search']);
      const second = turn('span-3', 5000, {text: 'Follow-up answer'});

      render(
        <MessagesPanel
          nodes={[...first, second] as any}
          nodeTraceMap={traceMap([
            [traceA, first],
            [traceB, [second]],
          ])}
          traceNavigation={navigation([summary(traceA), summary(traceB, {errors: 2})])}
          selectedNodeId={null}
          onSelectNode={mockOnSelectNode}
        />
      );

      expect(screen.getByRole('button', {name: 'Trace 1 of 2'})).toBeInTheDocument();
      expect(screen.getByRole('button', {name: 'Trace 2 of 2'})).toBeInTheDocument();
      expect(screen.getByText('aaaaaaaa')).toBeInTheDocument();
      expect(screen.getByText('2 failed')).toBeInTheDocument();
      const links = screen.getAllByRole('link', {name: /^Open trace /});
      expect(links).toHaveLength(2);
      expect(links[0]).toHaveAttribute(
        'href',
        expect.stringContaining(`/trace/${traceA}/?node=span-span-1&timestamp=1000`)
      );
      expect(links[1]).toHaveAttribute(
        'href',
        expect.stringContaining(`/trace/${traceB}/?node=span-span-3&timestamp=5000`)
      );
    });

    it('marks where each loaded trace starts without trace navigation', () => {
      const first = createNodesWithToolCalls(['search']);
      const second = turn('span-3', 5000, {text: 'Follow-up answer'});

      render(
        <MessagesPanel
          nodes={[...first, second] as any}
          nodeTraceMap={traceMap([
            [traceA, first],
            [traceB, [second]],
          ])}
          selectedNodeId={null}
          onSelectNode={mockOnSelectNode}
        />
      );

      expect(screen.queryByTestId('trace-section-header')).not.toBeInTheDocument();
      const links = screen.getAllByRole('link', {name: /^Trace /});
      expect(links).toHaveLength(2);
      expect(links[1]).toHaveAttribute(
        'href',
        expect.stringContaining(`/trace/${traceB}/?node=span-span-3&timestamp=5000`)
      );
    });

    it('numbers traces from the full list before they load', () => {
      const first = turn('span-1', 1000, {text: 'First'});

      render(
        <MessagesPanel
          nodes={[first] as any}
          nodeTraceMap={traceMap([[traceA, [first]]])}
          traceNavigation={navigation([summary(traceA), summary(traceB)], {
            hasMoreTraces: true,
          })}
          selectedNodeId={null}
          onSelectNode={mockOnSelectNode}
        />
      );

      expect(screen.getByRole('button', {name: 'Trace 1 of 2+'})).toBeInTheDocument();
    });

    it('does not mark a conversation within a single trace', () => {
      const nodes = createNodesWithToolCalls(['search']);

      render(
        <MessagesPanel
          nodes={nodes as any}
          nodeTraceMap={traceMap([[traceA, nodes]])}
          traceNavigation={navigation([summary(traceA)])}
          selectedNodeId={null}
          onSelectNode={mockOnSelectNode}
        />
      );

      expect(screen.queryByTestId('trace-section-header')).not.toBeInTheDocument();
    });

    it('jumps to the next trace', async () => {
      // jsdom doesn't implement scrolling.
      const scrollIntoView = jest.fn();
      Element.prototype.scrollIntoView = scrollIntoView;
      const first = turn('span-1', 1000, {text: 'First'});
      const second = turn('span-2', 2000, {text: 'Second'});

      render(
        <MessagesPanel
          nodes={[first, second] as any}
          nodeTraceMap={traceMap([
            [traceA, [first]],
            [traceB, [second]],
          ])}
          traceNavigation={navigation([summary(traceA), summary(traceB)])}
          selectedNodeId={null}
          onSelectNode={mockOnSelectNode}
        />
      );

      const [firstHeader] = screen.getAllByTestId('trace-section-header');
      await userEvent.click(
        within(firstHeader!).getByRole('button', {name: 'Next trace'})
      );

      expect(scrollIntoView).toHaveBeenCalledWith({block: 'start'});
      expect(scrollIntoView.mock.contexts[0]).toHaveAttribute(
        'data-trace-section',
        traceB
      );
    });

    it('loads the rest of the conversation to jump to a trace that has not loaded', async () => {
      const loadRemainingPages = jest.fn(() => new Promise<number>(() => {}));
      const first = turn('span-1', 1000, {text: 'First question'});

      render(
        <MessagesPanel
          nodes={[first] as any}
          nodeTraceMap={traceMap([[traceA, [first]]])}
          traceNavigation={navigation([summary(traceA), summary(traceB)], {
            loadRemainingPages,
          })}
          selectedNodeId={null}
          onSelectNode={mockOnSelectNode}
        />
      );

      await userEvent.click(screen.getByRole('button', {name: 'Trace 1 of 2'}));
      // Loaded traces are named after their first message.
      expect(screen.getByRole('option', {name: /Question?/})).toBeInTheDocument();
      await userEvent.click(screen.getByRole('option', {name: /Trace bbbbbbbb/}));

      expect(loadRemainingPages).toHaveBeenCalledWith(expect.any(AbortSignal));
    });

    it('loads again when a trace is picked again after a load that did not reach it', async () => {
      const loadRemainingPages = jest.fn(() => Promise.resolve(0));
      const first = turn('span-1', 1000, {text: 'First question'});

      render(
        <MessagesPanel
          nodes={[first] as any}
          nodeTraceMap={traceMap([[traceA, [first]]])}
          traceNavigation={navigation([summary(traceA), summary(traceB)], {
            loadRemainingPages,
          })}
          selectedNodeId={null}
          onSelectNode={mockOnSelectNode}
        />
      );

      for (let attempt = 0; attempt < 2; attempt++) {
        await userEvent.click(screen.getByRole('button', {name: 'Trace 1 of 2'}));
        await userEvent.click(screen.getByRole('option', {name: /Trace bbbbbbbb/}));
      }

      expect(loadRemainingPages).toHaveBeenCalledTimes(2);
    });

    it('splits an event run at a trace boundary', () => {
      const firstTraceNodes = [
        turn('span-1', 1000, {text: 'Let me check'}),
        ...tools('a', 5, 1100),
        turn('span-2', 2000, {reasoning: 'thinking'}),
      ];
      const secondTraceNodes = [
        ...tools('b', 3, 3000),
        turn('span-3', 4000, {text: 'Here is the answer'}),
      ];

      render(
        <MessagesPanel
          nodes={[...firstTraceNodes, ...secondTraceNodes] as any}
          nodeTraceMap={traceMap([
            [traceA, firstTraceNodes],
            [traceB, secondTraceNodes],
          ])}
          traceNavigation={navigation([summary(traceA), summary(traceB)])}
          selectedNodeId={null}
          onSelectNode={mockOnSelectNode}
        />
      );

      // The first trace's run collapses; the second's is too short to.
      const details = screen
        .getByText('5 tool calls, 1 thinking step')
        .closest('details')!;
      expect(details).not.toHaveAttribute('open');
      expect(within(details).queryByText('b0')).not.toBeInTheDocument();
      expect(screen.getByText('b0')).toBeInTheDocument();
      expect(screen.queryByText(/8 tool calls/)).not.toBeInTheDocument();
    });

    it('reports interleaved traces', () => {
      const captureMessage = jest.spyOn(Sentry, 'captureMessage');
      const first = turn('span-1', 1000, {text: 'First'});
      const second = turn('span-2', 2000, {text: 'Second'});
      const third = turn('span-3', 3000, {text: 'Third'});

      render(
        <MessagesPanel
          nodes={[first, second, third] as any}
          nodeTraceMap={traceMap([
            [traceA, [first, third]],
            [traceB, [second]],
          ])}
          traceNavigation={navigation([summary(traceA), summary(traceB)])}
          selectedNodeId={null}
          onSelectNode={mockOnSelectNode}
        />
      );

      expect(screen.getAllByRole('button', {name: 'Trace 1 of 2'})).toHaveLength(2);
      expect(captureMessage).toHaveBeenCalledWith(
        'Interleaved traces detected in conversation transcript',
        {level: 'warning'}
      );
    });
  });

  it('selects assistant messages on click but not user messages', async () => {
    const node = createMockNode({
      id: 'span-1',
      attributes: {
        [SpanFields.GEN_AI_REQUEST_MESSAGES]: JSON.stringify([
          {role: 'user', content: 'Hello there'},
        ]),
        [SpanFields.GEN_AI_RESPONSE_TEXT]: 'Assistant response',
      },
    });

    render(
      <MessagesPanel
        nodes={[node] as any}
        selectedNodeId={null}
        onSelectNode={mockOnSelectNode}
      />
    );

    // User messages are not interactive
    await userEvent.click(screen.getByText('Hello there'));
    expect(mockOnSelectNode).not.toHaveBeenCalled();
    expect(screen.queryByRole('button', {name: /Hello there/})).not.toBeInTheDocument();

    // Assistant messages select the corresponding node
    await userEvent.click(screen.getByText('Assistant response'));
    expect(mockOnSelectNode).toHaveBeenCalledWith(node);
    expect(
      screen.getByText('Assistant response').closest('[role="button"]')
    ).toBeInTheDocument();
  });

  it('shows the system prompt collapsed at the top of the transcript', async () => {
    // An embedding that runs before the first LLM call renders above its
    // turns; the system prompt still goes first.
    const embeddingNode = createMockEmbeddingNode({
      id: 'embed-1',
      input: 'find labels',
      startTimestamp: 500,
    });
    const node = createMockNode({
      id: 'span-1',
      attributes: {
        [SpanFields.GEN_AI_INPUT_MESSAGES]: JSON.stringify([
          {role: 'system', content: 'You sort emails into labels.'},
          {role: 'user', content: 'Label this email'},
        ]),
        [SpanFields.GEN_AI_RESPONSE_TEXT]: 'newsletter',
      },
    });

    render(
      <MessagesPanel
        nodes={[node, embeddingNode] as any}
        selectedNodeId={null}
        onSelectNode={mockOnSelectNode}
      />
    );

    const summary = screen.getByText('System prompt', {exact: false});
    const details = summary.closest('details');
    expect(details).not.toHaveAttribute('open');
    // The collapsed row previews the prompt
    expect(summary).toHaveTextContent('You sort emails into labels.');
    expect(
      summary.compareDocumentPosition(screen.getByText('Creating embedding...')) &
        Node.DOCUMENT_POSITION_FOLLOWING
    ).toBeTruthy();

    await userEvent.click(summary);
    expect(details).toHaveAttribute('open');
    expect(mockOnSelectNode).not.toHaveBeenCalled();
  });

  it('renders XML sections of the system prompt', () => {
    const node = createMockNode({
      id: 'span-1',
      attributes: {
        [SpanFields.GEN_AI_INPUT_MESSAGES]: JSON.stringify([
          {
            role: 'system',
            content: 'You are a helper.\n\n<rules>\nBe concise.\n</rules>',
          },
          {role: 'user', content: 'Hello there'},
        ]),
        [SpanFields.GEN_AI_RESPONSE_TEXT]: 'Hi',
      },
    });

    render(
      <MessagesPanel
        nodes={[node] as any}
        selectedNodeId={null}
        onSelectNode={mockOnSelectNode}
      />
    );

    expect(screen.getByText('<rules>')).toBeInTheDocument();
  });

  it('reads the system prompt from gen_ai.system_instructions', () => {
    const node = createMockNode({
      id: 'span-1',
      attributes: {
        [SpanFields.GEN_AI_SYSTEM_INSTRUCTIONS]: JSON.stringify([
          {type: 'text', content: 'Be concise.'},
        ]),
        [SpanFields.GEN_AI_INPUT_MESSAGES]: JSON.stringify([
          {role: 'user', content: 'Hello there'},
        ]),
        [SpanFields.GEN_AI_RESPONSE_TEXT]: 'Hi',
      },
    });

    render(
      <MessagesPanel
        nodes={[node] as any}
        selectedNodeId={null}
        onSelectNode={mockOnSelectNode}
      />
    );

    expect(screen.getByText('System prompt', {exact: false})).toHaveTextContent(
      'Be concise.'
    );
  });

  it('shows only the first system prompt of the conversation', () => {
    const turn = (id: string, startTimestamp: number, system: string, user: string) =>
      createMockNode({
        id,
        startTimestamp,
        attributes: {
          [SpanFields.GEN_AI_INPUT_MESSAGES]: JSON.stringify([
            {role: 'system', content: system},
            {role: 'user', content: user},
          ]),
          [SpanFields.GEN_AI_RESPONSE_TEXT]: `Answer to ${user}`,
        },
      });

    render(
      <MessagesPanel
        nodes={
          [
            turn('span-3', 3000, 'Prompt B', 'Third'),
            turn('span-1', 1000, 'Prompt A', 'First'),
            turn('span-2', 2000, 'Prompt A', 'Second'),
          ] as any
        }
        selectedNodeId={null}
        onSelectNode={mockOnSelectNode}
      />
    );

    const rows = screen.getAllByText('System prompt', {exact: false});
    expect(rows).toHaveLength(1);
    expect(rows[0]).toHaveTextContent('Prompt A');
    expect(screen.queryByText('Prompt B')).not.toBeInTheDocument();
  });

  it('reads the system prompt from messages on the agent span', () => {
    const agent = createMockNode({
      id: 'agent',
      startTimestamp: 1000,
      endTimestamp: 2000,
      attributes: {
        [SpanFields.GEN_AI_OPERATION_TYPE]: 'agent',
        [SpanFields.GEN_AI_INPUT_MESSAGES]: JSON.stringify([
          {role: 'system', content: 'You sort emails into labels.'},
          {role: 'user', content: 'Label this email'},
        ]),
        [SpanFields.GEN_AI_OUTPUT_MESSAGES]: JSON.stringify([
          {role: 'assistant', content: 'newsletter'},
        ]),
      },
    });
    const generation = createMockNode({
      id: 'gen-1',
      parentId: 'agent',
      startTimestamp: 1100,
      endTimestamp: 1900,
    });

    render(
      <MessagesPanel
        nodes={[agent, generation] as any}
        selectedNodeId={null}
        onSelectNode={mockOnSelectNode}
      />
    );

    expect(screen.getByText('System prompt', {exact: false})).toHaveTextContent(
      'You sort emails into labels.'
    );
  });

  it('reads gen_ai.system_instructions from the agent span', () => {
    const agent = createMockNode({
      id: 'agent',
      startTimestamp: 1000,
      endTimestamp: 2000,
      attributes: {
        [SpanFields.GEN_AI_OPERATION_TYPE]: 'agent',
        [SpanFields.GEN_AI_SYSTEM_INSTRUCTIONS]: 'You sort emails into labels.',
      },
    });
    // The LLM call has its own messages, so the agent span's aren't copied.
    const generation = createMockNode({
      id: 'gen-1',
      parentId: 'agent',
      startTimestamp: 1100,
      endTimestamp: 1900,
      attributes: {
        [SpanFields.GEN_AI_INPUT_MESSAGES]: JSON.stringify([
          {role: 'user', content: 'Label this email'},
        ]),
        [SpanFields.GEN_AI_RESPONSE_TEXT]: 'newsletter',
      },
    });

    render(
      <MessagesPanel
        nodes={[agent, generation] as any}
        selectedNodeId={null}
        onSelectNode={mockOnSelectNode}
      />
    );

    expect(screen.getByText('System prompt', {exact: false})).toHaveTextContent(
      'You sort emails into labels.'
    );
  });

  it('keeps reasoning text in the DOM inside a collapsed details element', () => {
    const node = createMockNode({
      id: 'span-1',
      attributes: {
        [SpanFields.GEN_AI_REQUEST_MESSAGES]: JSON.stringify([
          {role: 'user', content: 'User message'},
        ]),
        [SpanFields.GEN_AI_OUTPUT_MESSAGES]: JSON.stringify([
          {
            role: 'assistant',
            parts: [
              {type: 'reasoning', content: 'My secret thinking text'},
              {type: 'text', text: 'The final answer'},
            ],
          },
        ]),
      },
    });

    render(
      <MessagesPanel
        nodes={[node] as any}
        selectedNodeId={null}
        onSelectNode={mockOnSelectNode}
      />
    );

    // The reasoning appears both as the collapsed preview and the full content.
    const matches = screen.getAllByText('My secret thinking text');
    expect(matches.length).toBeGreaterThan(0);
    const details = matches[0]!.closest('details');
    expect(details).not.toBeNull();
    expect(details).not.toHaveAttribute('open');
  });

  it('renders an embeddings-only conversation instead of the no-inference-spans notice', () => {
    const embeddingNode = createMockEmbeddingNode({id: 'embed-1', input: 'find docs'});

    render(
      <MessagesPanel
        nodes={[embeddingNode] as any}
        selectedNodeId={null}
        onSelectNode={mockOnSelectNode}
      />
    );

    expect(
      screen.queryByText("This conversation doesn't include any inference spans")
    ).not.toBeInTheDocument();
    expect(screen.getByText('Creating embedding...')).toBeInTheDocument();
  });

  it('renders a memory operation as a row with its preview', () => {
    const records = JSON.stringify([{content: 'User prefers dark mode', score: 0.95}]);
    const memoryNode = createMockMemoryNode({id: 'mem-1', records});

    render(
      <MessagesPanel
        nodes={[memoryNode] as any}
        selectedNodeId={null}
        onSelectNode={mockOnSelectNode}
      />
    );

    expect(screen.getByText('search_memory')).toBeInTheDocument();
    expect(screen.getByText('“dietary preferences”')).toBeInTheDocument();
    // The records are shown in the span detail, not inline in the transcript.
    expect(screen.queryByText('User prefers dark mode')).not.toBeInTheDocument();
  });

  it('selects the memory span when its row is clicked', async () => {
    const memoryNode = createMockMemoryNode({id: 'mem-1'});

    render(
      <MessagesPanel
        nodes={[memoryNode] as any}
        selectedNodeId={null}
        onSelectNode={mockOnSelectNode}
      />
    );

    await userEvent.click(
      screen.getByRole('button', {name: 'Select memory search_memory'})
    );

    expect(mockOnSelectNode).toHaveBeenCalledWith(memoryNode);
  });

  it('shows no preview in the toggle and reveals the input only when expanded', async () => {
    const embeddingNode = createMockEmbeddingNode({
      id: 'embed-1',
      input: 'a very specific search query',
    });

    render(
      <MessagesPanel
        nodes={[embeddingNode] as any}
        selectedNodeId={null}
        onSelectNode={mockOnSelectNode}
      />
    );

    // The toggle label carries no preview of the input — the input lives in the
    // collapsible body (kept in the DOM by the native <details>), not the summary.
    const toggle = screen.getByText('Creating embedding...');
    const summary = toggle.closest('summary');
    expect(summary).not.toBeNull();
    const details = toggle.closest('details');
    expect(details).not.toHaveAttribute('open');

    const inputEl = screen.getByText('a very specific search query');
    expect(summary).not.toContainElement(inputEl);

    await userEvent.click(toggle);
    expect(details).toHaveAttribute('open');
    expect(inputEl).toBeInTheDocument();
  });

  it('renders an evaluation as a row with the evaluator and its result', () => {
    render(
      <MessagesPanel
        nodes={[createMockEvaluationNode({id: 'eval-1'})] as any}
        selectedNodeId={null}
        onSelectNode={jest.fn()}
      />
    );

    expect(screen.getByText('typesafe/jev-1.13')).toBeInTheDocument();
    expect(screen.getByText('urgency: high (1.6)')).toBeInTheDocument();
    expect(
      screen.queryByText(/doesn't include any inference spans/)
    ).not.toBeInTheDocument();
  });

  it('selects the evaluation span when its row is clicked', async () => {
    const onSelectNode = jest.fn();
    const evaluationNode = createMockEvaluationNode({id: 'eval-1'});
    render(
      <MessagesPanel
        nodes={[evaluationNode] as any}
        selectedNodeId={null}
        onSelectNode={onSelectNode}
      />
    );

    await userEvent.click(
      screen.getByRole('button', {name: 'Select evaluation typesafe/jev-1.13'})
    );

    expect(onSelectNode).toHaveBeenCalledWith(evaluationNode);
  });

  it('renders an extraction as a row with the extractor and the values found', () => {
    render(
      <MessagesPanel
        nodes={[createMockExtractionNode({id: 'extract-1'})] as any}
        selectedNodeId={null}
        onSelectNode={jest.fn()}
      />
    );

    expect(screen.getByText('@cf/cloudflare/clairic')).toBeInTheDocument();
    expect(screen.getByText('invoice_number: INV-2291')).toBeInTheDocument();
    expect(
      screen.queryByText(/doesn't include any inference spans/)
    ).not.toBeInTheDocument();
  });

  it('selects the extraction span when its row is clicked', async () => {
    const onSelectNode = jest.fn();
    const extractionNode = createMockExtractionNode({id: 'extract-1'});
    render(
      <MessagesPanel
        nodes={[extractionNode] as any}
        selectedNodeId={null}
        onSelectNode={onSelectNode}
      />
    );

    await userEvent.click(
      screen.getByRole('button', {name: 'Select extraction @cf/cloudflare/clairic'})
    );

    expect(onSelectNode).toHaveBeenCalledWith(extractionNode);
  });

  it('does not render an embedding row when the input is unavailable', () => {
    // The dev-ui/older-deploy shape: an embeddings span with no
    // gen_ai.embeddings.input in the bulk response. Without the input there's
    // nothing worth showing, so the row is dropped entirely.
    const embeddingNode = createMockEmbeddingNode({
      id: 'embed-1',
      input: '',
      model: 'text-embedding-005',
    });

    render(
      <MessagesPanel
        nodes={[embeddingNode] as any}
        selectedNodeId={null}
        onSelectNode={mockOnSelectNode}
      />
    );

    expect(screen.queryByText('Creating embedding...')).not.toBeInTheDocument();
  });

  it('shows the token count in the embedding meta when available', () => {
    const embeddingNode = createMockEmbeddingNode({
      id: 'embed-1',
      input: 'find docs',
      tokens: 6,
    });

    render(
      <MessagesPanel
        nodes={[embeddingNode] as any}
        selectedNodeId={null}
        onSelectNode={mockOnSelectNode}
      />
    );

    expect(screen.getByText('tokens')).toBeInTheDocument();
    expect(screen.getByText('6')).toBeInTheDocument();
  });

  it('positions the embedding row between the user and assistant turns around it', () => {
    // A wide generation span (1000 -> 1200) so the embedding's own timestamp
    // (1150) falls between the user turn's timestamp (the span's start, 1000)
    // and the assistant turn's timestamp (the span's end, 1200).
    const node = createMockNode({
      id: 'span-1',
      startTimestamp: 1000,
      endTimestamp: 1200,
      attributes: {
        [SpanFields.GEN_AI_REQUEST_MESSAGES]: JSON.stringify([
          {role: 'user', content: 'Find the docs'},
        ]),
        [SpanFields.GEN_AI_RESPONSE_TEXT]: 'Here they are',
      },
    });
    const embeddingNode = createMockEmbeddingNode({
      id: 'embed-1',
      input: 'find docs embedding',
      startTimestamp: 1050,
      endTimestamp: 1150,
    });

    const {container} = render(
      <MessagesPanel
        nodes={[node, embeddingNode] as any}
        selectedNodeId={null}
        onSelectNode={mockOnSelectNode}
      />
    );

    const text = container.textContent ?? '';
    expect(text.indexOf('Find the docs')).toBeLessThan(
      text.indexOf('Creating embedding...')
    );
    expect(text.indexOf('Creating embedding...')).toBeLessThan(
      text.indexOf('Here they are')
    );
  });

  describe('with sub-agents', () => {
    function userInput(content: string) {
      return JSON.stringify([{role: 'user', content}]);
    }

    // A dashboard agent running a query agent from its "Execute Sentry Data
    // Query" tool.
    function createNodes() {
      return [
        createMockNode({
          id: 'dash',
          startTimestamp: 6,
          endTimestamp: 60,
          attributes: {
            [SpanFields.GEN_AI_OPERATION_TYPE]: 'agent',
            [SpanFields.GEN_AI_AGENT_NAME]: 'dashboard_generation',
          },
        }),
        createMockNode({
          id: 'g1',
          parentId: 'dash',
          startTimestamp: 6,
          endTimestamp: 10,
          attributes: {
            [SpanFields.GEN_AI_INPUT_MESSAGES]: userInput('Build a dashboard'),
          },
        }),
        createMockToolNode({
          id: 't1',
          toolName: 'Execute Sentry Data Query',
          output: 'Finalized query',
          parentId: 'dash',
          startTimestamp: 11,
          endTimestamp: 40,
        }),
        createMockNode({
          id: 'query',
          parentId: 't1',
          startTimestamp: 12,
          endTimestamp: 39,
          attributes: {
            [SpanFields.GEN_AI_OPERATION_TYPE]: 'agent',
            [SpanFields.GEN_AI_AGENT_NAME]: 'assisted_query',
          },
        }),
        createMockNode({
          id: 'q1',
          parentId: 'query',
          startTimestamp: 12,
          endTimestamp: 38,
          attributes: {
            [SpanFields.GEN_AI_INPUT_MESSAGES]: userInput('Find c2pa failures'),
            [SpanFields.GEN_AI_RESPONSE_TEXT]: 'Query agent answer',
          },
        }),
        createMockNode({
          id: 'g2',
          parentId: 'dash',
          startTimestamp: 41,
          endTimestamp: 60,
          attributes: {[SpanFields.GEN_AI_RESPONSE_TEXT]: 'Here is your dashboard'},
        }),
      ];
    }

    it('renders a collapsed sub-agent row instead of its turns', () => {
      render(
        <MessagesPanel
          nodes={createNodes() as any}
          selectedNodeId={null}
          onSelectNode={mockOnSelectNode}
        />
      );

      expect(screen.getByText('assisted_query')).toBeInTheDocument();
      // The task previews in the row; its bubble stays hidden until expanded.
      expect(screen.getAllByText('Find c2pa failures')[0]).toBeVisible();
      expect(screen.getByText('Query agent answer')).not.toBeVisible();
      expect(screen.queryByText('Execute Sentry Data Query')).not.toBeInTheDocument();
    });

    it('expands a sub-agent into its transcript, ending with its result', async () => {
      const {container} = render(
        <MessagesPanel
          nodes={createNodes() as any}
          selectedNodeId={null}
          onSelectNode={mockOnSelectNode}
        />
      );

      await userEvent.click(screen.getByText('assisted_query'));

      expect(screen.getByText('Query agent answer')).toBeVisible();
      expect(screen.getByText('Finalized query')).toBeVisible();
      // The task is a user bubble, so the collapsed preview is gone.
      expect(screen.getAllByText('Find c2pa failures')).toHaveLength(1);
      const text = container.textContent ?? '';
      expect(text.indexOf('Find c2pa failures')).toBeLessThan(
        text.indexOf('Query agent answer')
      );
      expect(text.indexOf('Query agent answer')).toBeLessThan(
        text.indexOf('Finalized query')
      );
      expect(mockOnSelectNode).not.toHaveBeenCalled();
    });

    it('selects a span inside an expanded sub-agent', async () => {
      const nodes = createNodes();
      render(
        <MessagesPanel
          nodes={nodes as any}
          selectedNodeId={null}
          onSelectNode={mockOnSelectNode}
        />
      );

      await userEvent.click(screen.getByText('assisted_query'));
      await userEvent.click(screen.getByText('Query agent answer'));

      expect(mockOnSelectNode).toHaveBeenCalledWith(nodes.find(node => node.id === 'q1'));
    });

    it('opens the sub-agent when the selected span inside it loads later', () => {
      // The selected span is on a later page: the row first renders without it.
      const nodes = createNodes();
      const {rerender} = render(
        <MessagesPanel
          nodes={nodes.filter(node => node.id !== 'q1') as any}
          selectedNodeId="q1"
          onSelectNode={mockOnSelectNode}
        />
      );

      rerender(
        <MessagesPanel
          nodes={nodes as any}
          selectedNodeId="q1"
          onSelectNode={mockOnSelectNode}
        />
      );

      expect(screen.getByText('Query agent answer')).toBeVisible();
    });

    it('reopens a collapsed sub-agent when the selection moves to another span in it', async () => {
      const nodes = createNodes();
      const {rerender} = render(
        <MessagesPanel
          nodes={nodes as any}
          selectedNodeId="q1"
          onSelectNode={mockOnSelectNode}
        />
      );
      await userEvent.click(screen.getByText('assisted_query'));
      expect(screen.getByText('Query agent answer')).not.toBeVisible();

      // The tool call the sub-agent replaced is also inside its row.
      rerender(
        <MessagesPanel
          nodes={nodes as any}
          selectedNodeId="t1"
          onSelectNode={mockOnSelectNode}
        />
      );

      expect(screen.getByText('Query agent answer')).toBeVisible();
    });

    it('opens the sub-agent that contains the selected span', () => {
      render(
        <MessagesPanel
          nodes={createNodes() as any}
          selectedNodeId="q1"
          onSelectNode={mockOnSelectNode}
        />
      );

      expect(screen.getByText('Query agent answer')).toBeVisible();
    });
  });
});
