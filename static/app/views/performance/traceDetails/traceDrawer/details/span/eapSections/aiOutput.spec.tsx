import type {EapSpanNode} from 'sentry/views/performance/traceDetails/traceModels/traceTreeNode/eapSpanNode';

import {getAIToolOutput} from './aiOutput';

function makeAiNodeWithAttributes(attributes: Record<string, unknown>): EapSpanNode {
  return {
    id: 'span-id',
    attributes: {'gen_ai.operation.type': 'chat', ...attributes},
    value: {},
  } as unknown as EapSpanNode;
}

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
