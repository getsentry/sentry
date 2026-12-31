import {render, screen, userEvent} from 'sentry-test/reactTestingLibrary';

import {SpanFields} from 'sentry/views/insights/types';

import {MessageToolCalls} from './messageToolCalls';

const TOOL_NODE = {
  id: 'tool-1',
  type: 'span' as const,
  op: 'gen_ai.execute_tool',
  startTimestamp: 1000,
  endTimestamp: 1001,
  value: {start_timestamp: 1000, end_timestamp: 1001},
  attributes: {
    [SpanFields.GEN_AI_OPERATION_TYPE]: 'tool',
    [SpanFields.GEN_AI_TOOL_NAME]: 'search',
  },
  errors: new Set(),
} as any;

function ExampleMessageToolCalls({onSelectNode}: {onSelectNode?: jest.Mock}) {
  return (
    <MessageToolCalls
      toolCalls={[{kind: 'tool', name: 'search', nodeId: 'tool-1', hasError: false}]}
      nodeMap={new Map([['tool-1', TOOL_NODE]])}
      selectedToolCallId={null}
      renderMessages={() => null}
      onSelectNode={onSelectNode}
    />
  );
}

describe('MessageToolCalls', () => {
  it('selects a tool call when clicked', async () => {
    const onSelectNode = jest.fn();
    render(<ExampleMessageToolCalls onSelectNode={onSelectNode} />);

    await userEvent.click(screen.getByRole('button', {name: 'Select tool call search'}));
    expect(onSelectNode).toHaveBeenCalledWith(TOOL_NODE);
  });

  it('shows tool calls read-only without a select handler', () => {
    render(<ExampleMessageToolCalls />);

    expect(screen.getByText('search')).toBeInTheDocument();
    expect(
      screen.queryByRole('button', {name: 'Select tool call search'})
    ).not.toBeInTheDocument();
  });
});
