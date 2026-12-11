import type {ComponentProps} from 'react';

import {render, screen} from 'sentry-test/reactTestingLibrary';

import {AIOutputSection, getAIToolOutput} from './aiOutput';

function makeAiNodeWithAttributes(
  attributes: Record<string, unknown>
): ComponentProps<typeof AIOutputSection>['node'] {
  return {
    id: 'span-id',
    attributes: {'gen_ai.operation.type': 'chat', ...attributes},
    value: {},
  } as unknown as ComponentProps<typeof AIOutputSection>['node'];
}

function makeAiNode(
  messages: Array<{role: string; content?: unknown; parts?: unknown[]}>
): ComponentProps<typeof AIOutputSection>['node'] {
  return makeAiNodeWithAttributes({'gen_ai.output.messages': JSON.stringify(messages)});
}

describe('AIOutputSection', () => {
  it('renders reasoning output under a Thinking label', () => {
    render(
      <AIOutputSection
        node={makeAiNode([
          {
            role: 'assistant',
            parts: [
              {type: 'reasoning', content: 'Let me think step by step...'},
              {type: 'text', content: 'The answer is 42'},
            ],
          },
        ])}
      />
    );

    expect(screen.getByText('Thinking')).toBeInTheDocument();
    expect(screen.getByText('Let me think step by step...')).toBeVisible();
    expect(screen.getByText('Response')).toBeInTheDocument();
    expect(screen.getByText('The answer is 42')).toBeVisible();
  });

  it('renders reasoning from a realistic payload with braces and code', () => {
    const reasoning =
      'Let me analyze this error. The issue is ALTITUDE-69 with title "Error: {" which is a bit cryptic.\n\nThe actual error is an `AbortError` serialized as `{"name": "AbortError", "message": "Aborted"}`.';
    const response =
      'This is an **`AbortError`** being incorrectly captured by the logger.';

    render(
      <AIOutputSection
        node={makeAiNode([
          {
            role: 'assistant',
            parts: [
              {type: 'reasoning', content: reasoning},
              {type: 'text', content: response},
            ],
          },
        ])}
      />
    );

    expect(screen.getByText('Thinking')).toBeInTheDocument();
    expect(screen.getByText(/Let me analyze this error/)).toBeVisible();
  });

  it('renders reasoning even when there is no response text', () => {
    render(
      <AIOutputSection
        node={makeAiNode([
          {role: 'assistant', parts: [{type: 'reasoning', content: 'Thinking only...'}]},
        ])}
      />
    );

    expect(screen.getByText('Thinking')).toBeInTheDocument();
    expect(screen.getByText('Thinking only...')).toBeVisible();
    expect(screen.queryByText('Response')).not.toBeInTheDocument();
  });

  it('does not render a Thinking label when there is no reasoning', () => {
    render(
      <AIOutputSection
        node={makeAiNode([{role: 'assistant', content: 'Just a response'}])}
      />
    );

    expect(screen.getByText('Just a response')).toBeVisible();
    expect(screen.queryByText('Thinking')).not.toBeInTheDocument();
  });

  it('renders tool results and other parts', () => {
    render(
      <AIOutputSection
        node={makeAiNode([
          {
            role: 'assistant',
            parts: [
              {type: 'tool_call_response', id: 'call_1', response: 'sunny and warm'},
              {type: 'openai.program', id: 'prog_1', code: 'return 42'},
            ],
          },
        ])}
      />
    );

    expect(screen.getByText('Tool Results')).toBeInTheDocument();
    expect(screen.getByText(/sunny and warm/)).toBeInTheDocument();
    expect(screen.getByText('Other Parts')).toBeInTheDocument();
    expect(screen.getByText(/return 42/)).toBeInTheDocument();
  });

  it('falls back to gen_ai.response.text when output messages only have other parts', () => {
    render(
      <AIOutputSection
        node={makeAiNodeWithAttributes({
          'gen_ai.output.messages': JSON.stringify([
            {role: 'assistant', parts: [{type: 'compaction', id: 'compact_1'}]},
          ]),
          'gen_ai.response.text': 'The answer is 42',
        })}
      />
    );

    expect(screen.getByText('Response')).toBeInTheDocument();
    expect(screen.getByText('The answer is 42')).toBeVisible();
    expect(screen.getByText('Other Parts')).toBeInTheDocument();
  });

  it('renders only the output from an input/output result envelope', () => {
    render(
      <AIOutputSection
        node={makeAiNodeWithAttributes({
          'gen_ai.tool.call.result': JSON.stringify({
            input: {code: 'captured input'},
            output: {answer: 'computed result'},
          }),
        })}
      />
    );
    expect(screen.getByText(/computed result/)).toBeVisible();
    expect(screen.queryByText(/captured input/)).not.toBeInTheDocument();
  });

  it.each([false, 0, ''])('renders a raw falsy tool result %p', result => {
    render(
      <AIOutputSection
        node={makeAiNodeWithAttributes({'gen_ai.tool.call.result': result})}
      />
    );
    expect(
      screen.getByText(result === '' ? 'Empty string' : String(result))
    ).toBeVisible();
  });
});

describe('getAIToolOutput', () => {
  it.each([false, 0, null, ''])(
    'preserves falsy output %p when unwrapping an envelope',
    output => {
      const node = makeAiNodeWithAttributes({
        'gen_ai.tool.call.result': JSON.stringify({input: {a: 12, b: 8}, output}),
      });
      expect(getAIToolOutput(node)).toBe(JSON.stringify(output));
    }
  );

  it('accepts an already-parsed envelope', () => {
    const node = makeAiNodeWithAttributes({
      'gen_ai.tool.call.result': {input: {}, output: {answer: 20}},
    });
    expect(getAIToolOutput(node)).toBe('{"answer":20}');
  });

  it.each(['plain text', '{"input":1}', '{"output":2}', '[{"input":1,"output":2}]'])(
    'preserves non-envelope results: %s',
    result => {
      expect(
        getAIToolOutput(makeAiNodeWithAttributes({'gen_ai.tool.call.result': result}))
      ).toBe(result);
    }
  );

  it('reads fetched span attributes', () => {
    expect(
      getAIToolOutput(makeAiNodeWithAttributes({}), [
        {
          name: 'gen_ai.tool.call.result',
          type: 'str',
          value: JSON.stringify({input: {}, output: {answer: 20}}),
        },
      ])
    ).toBe('{"answer":20}');
  });

  it('leaves the legacy fallback unchanged', () => {
    const result = JSON.stringify({input: {}, output: 20});
    expect(
      getAIToolOutput(makeAiNodeWithAttributes({'gen_ai.tool.output': result}))
    ).toBe(result);
  });
});
