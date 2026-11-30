import {annotate} from '@sentry/scraps/markdown/annotation';

import {
  EMPTY_TEXT_CONTENT,
  extractAssistantOutput,
  normalizeToMessages,
} from './aiMessageNormalizer';

describe('normalizeToMessages', () => {
  describe('parts-format array', () => {
    it('collapses text parts across messages', () => {
      const input = JSON.stringify([
        {role: 'user', parts: [{type: 'text', content: 'Hello, world!'}]},
        {role: 'assistant', parts: [{type: 'text', text: 'Hi there!'}]},
      ]);

      const {messages, fixedInvalidJson} = normalizeToMessages(input, {
        defaultRole: 'user',
      });

      expect(fixedInvalidJson).toBe(false);
      expect(messages).toEqual([
        {role: 'user', content: 'Hello, world!'},
        {role: 'assistant', content: 'Hi there!'},
      ]);
    });

    it('concatenates multiple text parts within a single message', () => {
      const input = JSON.stringify([
        {
          role: 'user',
          parts: [
            {type: 'text', text: 'First part.'},
            {type: 'text', text: 'Second part.'},
          ],
        },
      ]);

      const {messages} = normalizeToMessages(input, {defaultRole: 'user'});

      expect(messages).toEqual([{role: 'user', content: 'First part.\nSecond part.'}]);
    });

    it('redacts file parts with a placeholder', () => {
      const input = JSON.stringify([
        {
          role: 'user',
          parts: [
            {type: 'text', text: 'See attached:'},
            {type: 'file', mime_type: 'image/png'},
          ],
        },
      ]);

      const {messages} = normalizeToMessages(input, {defaultRole: 'user'});

      expect(messages?.[0]?.content).toContain('See attached:');
      expect(messages?.[0]?.content).toContain('[redacted content of type "image/png"]');
    });

    it('falls back to object parts when no text is present', () => {
      const input = JSON.stringify([
        {role: 'assistant', parts: [{type: 'object', schema: 'x', data: {k: 'v'}}]},
      ]);

      const {messages} = normalizeToMessages(input, {defaultRole: 'assistant'});

      expect(messages?.[0]?.role).toBe('assistant');
      expect(messages?.[0]?.content).toEqual({
        type: 'object',
        schema: 'x',
        data: {k: 'v'},
      });
    });

    it('falls back to tool_calls when no text or object parts exist', () => {
      const input = JSON.stringify([
        {
          role: 'assistant',
          parts: [{type: 'tool_call', name: 'lookup', arguments: {q: 'foo'}}],
        },
      ]);

      const {messages} = normalizeToMessages(input, {defaultRole: 'assistant'});

      expect(messages?.[0]?.content).toEqual([
        {type: 'tool_call', name: 'lookup', arguments: {q: 'foo'}},
      ]);
    });

    it('reads the response field of tool_call_response parts', () => {
      const input = JSON.stringify([
        {
          role: 'tool',
          parts: [{type: 'tool_call_response', id: 'tc1', response: 'rainy, 57°F'}],
        },
      ]);

      const {messages} = normalizeToMessages(input, {defaultRole: 'user'});

      expect(messages).toEqual([{role: 'tool', content: 'rainy, 57°F'}]);
    });

    it('falls back to the result field of tool_call_response parts', () => {
      const input = JSON.stringify([
        {
          role: 'tool',
          parts: [{type: 'tool_call_response', id: 'tc1', result: 'rainy, 57°F'}],
        },
      ]);

      const {messages} = normalizeToMessages(input, {defaultRole: 'user'});

      expect(messages).toEqual([{role: 'tool', content: 'rainy, 57°F'}]);
    });
  });

  describe('OTel message parts', () => {
    function normalizeParts(role: string, parts: unknown[]) {
      return normalizeToMessages(JSON.stringify([{role, parts}]), {defaultRole: 'user'})
        .messages;
    }

    it('renders server_tool_call parts like tool calls', () => {
      const part = {
        type: 'server_tool_call',
        id: 'ws_1',
        name: 'web_search',
        server_tool_call: {type: 'search', query: 'weather'},
      };

      expect(normalizeParts('assistant', [part])).toEqual([
        {role: 'assistant', content: [part]},
      ]);
    });

    it('keeps tool_call and server_tool_call parts of one message in order', () => {
      const serverCall = {
        type: 'server_tool_call',
        id: 'fs_1',
        name: 'file_search',
        server_tool_call: {type: 'file_search', queries: ['q']},
      };
      const toolCall = {
        type: 'tool_call',
        id: 'call_1',
        name: 'get_weather',
        arguments: {location: 'Vienna'},
      };

      expect(normalizeParts('assistant', [serverCall, toolCall])).toEqual([
        {role: 'assistant', content: [serverCall, toolCall]},
      ]);
    });

    it('renders the payload of server_tool_call_response parts', () => {
      expect(
        normalizeParts('tool', [
          {
            type: 'server_tool_call_response',
            id: 'call_patch_1',
            server_tool_call_response: {type: 'apply_patch', output: 'patched'},
          },
        ])
      ).toEqual([{role: 'tool', content: {type: 'apply_patch', output: 'patched'}}]);
    });

    it('keeps object tool responses structured instead of stringifying them', () => {
      expect(
        normalizeParts('tool', [
          {type: 'tool_call_response', id: 'call_1', response: {temperature: '72F'}},
        ])
      ).toEqual([{role: 'tool', content: {temperature: '72F'}}]);
    });

    it('renders a placeholder for tool responses without a value', () => {
      expect(
        normalizeParts('tool', [
          {type: 'tool_call_response', id: 'call_1', response: null},
        ])
      ).toEqual([{role: 'tool', content: EMPTY_TEXT_CONTENT}]);
    });

    it('returns every value when one message has several non-string tool responses', () => {
      expect(
        normalizeParts('tool', [
          {type: 'tool_call_response', id: 'call_1', response: 'sunny'},
          {type: 'tool_call_response', id: 'call_2', response: {temperature: '72F'}},
        ])
      ).toEqual([{role: 'tool', content: ['sunny', {temperature: '72F'}]}]);
    });

    it('renders reasoning-only messages as their reasoning text', () => {
      expect(
        normalizeParts('assistant', [{type: 'reasoning', content: 'Thinking it over.'}])
      ).toEqual([{role: 'assistant', content: 'Thinking it over.'}]);
    });

    it('keeps tool calls over reasoning in the same message', () => {
      const toolCall = {type: 'tool_call', id: 'call_1', name: 'lookup', arguments: {}};

      expect(
        normalizeParts('assistant', [{type: 'reasoning', content: 'Hmm.'}, toolCall])
      ).toEqual([{role: 'assistant', content: [toolCall]}]);
    });

    it('renders provider-prefixed generic parts as structured data', () => {
      const part = {
        type: 'openai.mcp_list_tools',
        id: 'mcp_lt_1',
        server_label: 'test-server',
        tools: [{name: 'my_tool'}],
      };

      expect(normalizeParts('assistant', [part])).toEqual([
        {role: 'assistant', content: [part]},
      ]);
    });

    it('renders part types it does not know, such as compaction', () => {
      const part = {type: 'compaction', id: 'compact_1'};

      expect(normalizeParts('assistant', [part])).toEqual([
        {role: 'assistant', content: [part]},
      ]);
    });

    it('shows the uri and modality of uri parts', () => {
      const [message] = normalizeParts('user', [
        {type: 'text', content: 'What is in this photo?'},
        {type: 'uri', modality: 'image', uri: 'https://example.com/photo.jpg'},
      ])!;

      expect(message!.content).toContain('What is in this photo?');
      expect(message!.content).toContain('[image: https://example.com/photo.jpg]');
    });

    it('shows the file id and modality of file parts', () => {
      const [message] = normalizeParts('user', [
        {type: 'file', modality: 'document', file_id: 'file_123'},
      ])!;

      expect(message!.content).toContain('[document: file_123]');
    });

    it('falls back to the modality when a redacted part has no mime type', () => {
      const [message] = normalizeParts('user', [{type: 'blob', modality: 'audio'}])!;

      expect(message!.content).toContain('[redacted content of type "audio"]');
    });

    it('renders every message of an OpenAI Responses history', () => {
      const history = [
        {role: 'user', parts: [{type: 'text', content: 'Hi'}]},
        {
          role: 'assistant',
          parts: [
            {
              type: 'server_tool_call',
              id: 'ci_1',
              name: 'code_interpreter',
              server_tool_call: {type: 'code_interpreter', code: 'print(1)'},
            },
          ],
        },
        {
          role: 'tool',
          parts: [
            {
              type: 'server_tool_call_response',
              id: 'call_shell_1',
              server_tool_call_response: {type: 'shell'},
            },
          ],
        },
        {role: 'assistant', parts: [{type: 'tool_call', id: 'call_cu_1', name: 'cu'}]},
        {
          role: 'tool',
          parts: [{type: 'tool_call_response', id: 'call_cu_1', response: null}],
        },
        {role: 'assistant', parts: [{type: 'reasoning', content: 'Considering.'}]},
        {role: 'assistant', parts: [{type: 'compaction', id: 'compact_1'}]},
        {role: 'assistant', parts: [{type: 'openai.configuration_update', id: null}]},
        {role: 'assistant', parts: [{type: 'openai.item_reference', id: 'ref_1'}]},
      ];

      const {messages} = normalizeToMessages(JSON.stringify(history), {
        defaultRole: 'user',
      });

      expect(messages?.map(m => m.role)).toEqual(history.map(m => m.role));
    });
  });

  describe('content-format array', () => {
    it('passes through standard {role, content} messages', () => {
      const input = JSON.stringify([
        {role: 'system', content: 'You are helpful.'},
        {role: 'user', content: 'Hi!'},
      ]);

      const {messages} = normalizeToMessages(input, {defaultRole: 'user'});

      expect(messages).toEqual([
        {role: 'system', content: 'You are helpful.'},
        {role: 'user', content: 'Hi!'},
      ]);
    });

    it('extracts text from untyped {text} array items (legacy Anthropic shape)', () => {
      const input = JSON.stringify([{role: 'user', content: [{text: 'a'}, {text: 'b'}]}]);

      const {messages} = normalizeToMessages(input, {defaultRole: 'user'});

      expect(messages?.[0]?.content).toBe('a\nb');
    });

    it('extracts text from structured content arrays', () => {
      const input = JSON.stringify([
        {
          role: 'user',
          content: [
            {type: 'text', text: 'part one'},
            {type: 'text', text: 'part two'},
          ],
        },
      ]);

      const {messages} = normalizeToMessages(input, {defaultRole: 'user'});

      expect(messages?.[0]?.content).toBe('part one\npart two');
    });

    it('renders a placeholder for text parts with no usable text', () => {
      const input = JSON.stringify([
        {role: 'assistant', content: [{type: 'text', chars: 56}]},
      ]);

      const {messages} = normalizeToMessages(input, {defaultRole: 'assistant'});

      expect(messages?.[0]?.content).toBe(EMPTY_TEXT_CONTENT);
    });

    it('renders a single placeholder when multiple text parts all have no usable text', () => {
      const input = JSON.stringify([
        {
          role: 'assistant',
          content: [
            {type: 'text', chars: 56},
            {type: 'text', chars: 100},
          ],
        },
      ]);

      const {messages} = normalizeToMessages(input, {defaultRole: 'assistant'});

      expect(messages?.[0]?.content).toBe(EMPTY_TEXT_CONTENT);
    });

    it('keeps tool role content as-is (not re-rendered)', () => {
      const input = JSON.stringify([
        {role: 'tool', content: [{type: 'text', text: 'result'}]},
      ]);

      const {messages} = normalizeToMessages(input, {defaultRole: 'user'});

      expect(messages?.[0]?.role).toBe('tool');
      expect(messages?.[0]?.content).toEqual([{type: 'text', text: 'result'}]);
    });

    it('drops messages that have no role and no content', () => {
      const input = JSON.stringify([{role: 'user', content: 'ok'}, {foo: 'bar'}]);

      const {messages} = normalizeToMessages(input, {defaultRole: 'user'});

      expect(messages).toEqual([{role: 'user', content: 'ok'}]);
    });

    it('defaults missing role to defaultRole', () => {
      const input = JSON.stringify([{content: 'floating message'}]);

      const {messages} = normalizeToMessages(input, {defaultRole: 'assistant'});

      expect(messages).toEqual([{role: 'assistant', content: 'floating message'}]);
    });
  });

  describe('{messages: ...} wrapper', () => {
    it('unwraps a direct array', () => {
      const input = JSON.stringify({messages: [{role: 'user', content: 'hi'}]});

      const {messages} = normalizeToMessages(input, {defaultRole: 'user'});

      expect(messages).toEqual([{role: 'user', content: 'hi'}]);
    });

    it('unwraps a stringified inner array (OpenRouter)', () => {
      const input = JSON.stringify({
        messages: JSON.stringify([{role: 'user', content: 'hi'}]),
      });

      const {messages} = normalizeToMessages(input, {defaultRole: 'user'});

      expect(messages).toEqual([{role: 'user', content: 'hi'}]);
    });

    it('prepends a system field when present', () => {
      const input = JSON.stringify({
        system: 'You are helpful.',
        messages: [{role: 'user', content: 'Hi!'}],
      });

      const {messages} = normalizeToMessages(input, {defaultRole: 'user'});

      expect(messages).toEqual([
        {role: 'system', content: 'You are helpful.'},
        {role: 'user', content: 'Hi!'},
      ]);
    });

    it('prepends a structured system field when present', () => {
      const input = JSON.stringify({
        system: {instructions: ['Be concise'], priority: 'high'},
        messages: [{role: 'user', content: 'Hi!'}],
      });

      const {messages} = normalizeToMessages(input, {defaultRole: 'user'});

      expect(messages).toEqual([
        {role: 'system', content: {instructions: ['Be concise'], priority: 'high'}},
        {role: 'user', content: 'Hi!'},
      ]);
    });
  });

  describe('legacy shapes', () => {
    it('expands {system, prompt} into two messages', () => {
      const input = JSON.stringify({system: 'sys', prompt: 'do the thing'});

      const {messages} = normalizeToMessages(input, {defaultRole: 'user'});

      expect(messages).toEqual([
        {role: 'system', content: 'sys'},
        {role: 'user', content: 'do the thing'},
      ]);
    });

    it('expands structured {system, prompt} into two messages', () => {
      const input = JSON.stringify({
        system: {instructions: ['Be concise'], priority: 'high'},
        prompt: 'do the thing',
      });

      const {messages} = normalizeToMessages(input, {defaultRole: 'user'});

      expect(messages).toEqual([
        {role: 'system', content: {instructions: ['Be concise'], priority: 'high'}},
        {role: 'user', content: 'do the thing'},
      ]);
    });

    it('yields a single user message when only prompt is provided', () => {
      const input = JSON.stringify({prompt: 'do the thing'});

      const {messages} = normalizeToMessages(input, {defaultRole: 'assistant'});

      expect(messages).toEqual([{role: 'user', content: 'do the thing'}]);
    });
  });

  describe('plain strings and edge cases', () => {
    it('wraps a plain string as a single defaultRole message', () => {
      const {messages} = normalizeToMessages('Hello', {defaultRole: 'user'});

      expect(messages).toEqual([{role: 'user', content: 'Hello'}]);
    });

    it('returns null for an empty string', () => {
      const {messages} = normalizeToMessages('', {defaultRole: 'user'});

      expect(messages).toBeNull();
    });

    it('returns null for whitespace', () => {
      const {messages} = normalizeToMessages('   \n\t  ', {defaultRole: 'user'});

      expect(messages).toBeNull();
    });

    it('returns null when everything is [Filtered]', () => {
      const {messages, fixedInvalidJson} = normalizeToMessages('[Filtered]', {
        defaultRole: 'user',
      });

      expect(messages).toBeNull();
      expect(fixedInvalidJson).toBe(true);
    });

    it('returns null when everything is a marked [Filtered]', () => {
      const marked = annotate(
        '[Filtered]',
        JSON.stringify({ruleId: '@password:filter', remark: 's'})
      );

      expect(normalizeToMessages(marked, {defaultRole: 'user'})).toEqual({
        messages: null,
        fixedInvalidJson: true,
      });
    });

    it('does not throw on malformed JSON with [Filtered]', () => {
      expect(() =>
        normalizeToMessages('[{"role":"user","content":[Filtered]}]', {
          defaultRole: 'user',
        })
      ).not.toThrow();
    });

    it('does not throw on truncated JSON', () => {
      expect(() =>
        normalizeToMessages('[{"role":"user","content":"hello \\', {defaultRole: 'user'})
      ).not.toThrow();
    });

    it('accepts a single {role, content} object (not wrapped in array)', () => {
      const input = JSON.stringify({role: 'user', content: 'hello'});

      const {messages} = normalizeToMessages(input, {defaultRole: 'assistant'});

      expect(messages).toEqual([{role: 'user', content: 'hello'}]);
    });
  });

  describe('Python dict format', () => {
    it('parses Python repr with single-quoted messages', () => {
      const input = "[{'role': 'user', 'content': 'Hello!'}]";

      const {messages} = normalizeToMessages(input, {defaultRole: 'user'});

      expect(messages).toEqual([{role: 'user', content: 'Hello!'}]);
    });

    it('returns null for mixed-quote Python repr (known limitation)', () => {
      const input = `[{'role': 'user', 'content': "the user's message"}]`;

      const {messages} = normalizeToMessages(input, {defaultRole: 'user'});

      expect(messages).toBeNull();
    });
  });
});

describe('extractAssistantOutput', () => {
  describe('parts-format array', () => {
    it('splits text, tool_calls, and object parts', () => {
      const input = JSON.stringify([
        {role: 'user', parts: [{type: 'text', text: 'q'}]},
        {
          role: 'assistant',
          parts: [
            {type: 'text', content: 'Here is the result.'},
            {type: 'tool_call', name: 'search', arguments: {q: 'x'}},
            {type: 'object', data: {k: 'v'}},
          ],
        },
      ]);

      const result = extractAssistantOutput(input, {defaultRole: 'assistant'});

      expect(result.responseText).toBe('Here is the result.');
      expect(JSON.parse(result.toolCalls!)).toEqual([
        {type: 'tool_call', name: 'search', arguments: {q: 'x'}},
      ]);
      expect(JSON.parse(result.responseObject!)).toEqual({
        type: 'object',
        data: {k: 'v'},
      });
    });

    it('returns the placeholder when the only text part has no usable text', () => {
      const input = JSON.stringify([
        {role: 'assistant', content: [{type: 'text', chars: 56}]},
      ]);

      const {responseText} = extractAssistantOutput(input, {defaultRole: 'assistant'});

      expect(responseText).toBe(EMPTY_TEXT_CONTENT);
    });

    it('returns the placeholder for empty text parts in parts-format output', () => {
      const input = JSON.stringify([{role: 'assistant', parts: [{type: 'text'}]}]);

      const {responseText} = extractAssistantOutput(input, {defaultRole: 'assistant'});

      expect(responseText).toBe(EMPTY_TEXT_CONTENT);
    });

    it('returns a single placeholder when multiple parts-format text parts are all empty', () => {
      const input = JSON.stringify([
        {role: 'assistant', parts: [{type: 'text'}, {type: 'text'}, {type: 'text'}]},
      ]);

      const {responseText} = extractAssistantOutput(input, {defaultRole: 'assistant'});

      expect(responseText).toBe(EMPTY_TEXT_CONTENT);
    });

    it('returns a single placeholder when multiple content-format text parts are all empty', () => {
      const input = JSON.stringify([
        {
          role: 'assistant',
          content: [
            {type: 'text', chars: 56},
            {type: 'text', chars: 100},
          ],
        },
      ]);

      const {responseText} = extractAssistantOutput(input, {defaultRole: 'assistant'});

      expect(responseText).toBe(EMPTY_TEXT_CONTENT);
    });

    it('joins text across multiple assistant messages', () => {
      const input = JSON.stringify([
        {role: 'assistant', parts: [{type: 'text', text: 'one'}]},
        {role: 'user', parts: [{type: 'text', text: 'mid'}]},
        {role: 'assistant', parts: [{type: 'text', text: 'two'}]},
      ]);

      const {responseText} = extractAssistantOutput(input, {defaultRole: 'assistant'});

      expect(responseText).toBe('one\ntwo');
    });

    it('returns multiple objects as an array when more than one is present', () => {
      const input = JSON.stringify([
        {
          role: 'assistant',
          parts: [
            {type: 'object', data: {a: 1}},
            {type: 'object', data: {b: 2}},
          ],
        },
      ]);

      const {responseObject} = extractAssistantOutput(input, {defaultRole: 'assistant'});

      expect(JSON.parse(responseObject!)).toEqual([
        {type: 'object', data: {a: 1}},
        {type: 'object', data: {b: 2}},
      ]);
    });
  });

  describe('OTel message parts', () => {
    function extractParts(parts: unknown[]) {
      return extractAssistantOutput(JSON.stringify([{role: 'assistant', parts}]), {
        defaultRole: 'assistant',
      });
    }

    it('includes server_tool_call parts in tool calls, in order', () => {
      const toolCall = {type: 'tool_call', id: 'call_1', name: 'get_weather'};
      const serverCall = {
        type: 'server_tool_call',
        id: 'ws_1',
        name: 'web_search',
        server_tool_call: {type: 'search', query: 'weather'},
      };

      const {toolCalls} = extractParts([toolCall, serverCall]);

      expect(JSON.parse(toolCalls!)).toEqual([toolCall, serverCall]);
    });

    it('returns tool_call_response and server_tool_call_response parts as tool results', () => {
      const toolResponse = {
        type: 'tool_call_response',
        id: 'call_1',
        response: {temperature: '72F'},
      };
      const serverResponse = {
        type: 'server_tool_call_response',
        id: 'tso_1',
        server_tool_call_response: {type: 'tool_search'},
      };

      const {toolResults, toolCalls} = extractParts([toolResponse, serverResponse]);

      expect(JSON.parse(toolResults!)).toEqual([toolResponse, serverResponse]);
      expect(toolCalls).toBeNull();
    });

    it('returns provider-prefixed and unknown parts as other parts', () => {
      const program = {type: 'openai.program', id: 'prog_1', code: 'return 42'};
      const compaction = {type: 'compaction', id: 'compact_1'};

      const {otherParts, responseText} = extractParts([
        {type: 'text', content: 'Done.'},
        program,
        compaction,
      ]);

      expect(responseText).toBe('Done.');
      expect(JSON.parse(otherParts!)).toEqual([program, compaction]);
    });

    it('shows the uri of uri parts in the response text', () => {
      const {responseText} = extractParts([
        {type: 'uri', modality: 'image', uri: 'https://example.com/out.png'},
      ]);

      expect(responseText).toContain('[image: https://example.com/out.png]');
    });

    it('returns null tool results and other parts when there are none', () => {
      const {toolResults, otherParts} = extractParts([{type: 'text', content: 'Hi'}]);

      expect(toolResults).toBeNull();
      expect(otherParts).toBeNull();
    });
  });

  describe('content-format array', () => {
    it('extracts string content from assistant messages', () => {
      const input = JSON.stringify([
        {role: 'user', content: 'q'},
        {role: 'assistant', content: 'the answer'},
      ]);

      const {responseText} = extractAssistantOutput(input, {defaultRole: 'assistant'});

      expect(responseText).toBe('the answer');
    });

    it('parses JSON-encoded string content from assistant messages', () => {
      const input = JSON.stringify([
        {role: 'assistant', content: JSON.stringify('the answer')},
      ]);

      const {responseText} = extractAssistantOutput(input, {defaultRole: 'assistant'});

      expect(responseText).toBe('the answer');
    });

    it('parses JSON-encoded content parts from assistant messages', () => {
      const input = JSON.stringify([
        {
          role: 'assistant',
          content: JSON.stringify([{type: 'text', text: 'the answer'}]),
        },
      ]);

      const {responseText} = extractAssistantOutput(input, {defaultRole: 'assistant'});

      expect(responseText).toBe('the answer');
    });

    it('ignores empty string content from assistant messages', () => {
      const input = JSON.stringify([
        {role: 'assistant', content: ''},
        {role: 'assistant', content: 'the answer'},
      ]);

      const {responseText} = extractAssistantOutput(input, {defaultRole: 'assistant'});

      expect(responseText).toBe('the answer');
    });

    it('preserves JSON primitive content strings from assistant messages', () => {
      const numeric = extractAssistantOutput(
        JSON.stringify([{role: 'assistant', content: '42'}]),
        {defaultRole: 'assistant'}
      );
      const boolean = extractAssistantOutput(
        JSON.stringify([{role: 'assistant', content: 'true'}]),
        {defaultRole: 'assistant'}
      );
      const nullable = extractAssistantOutput(
        JSON.stringify([{role: 'assistant', content: 'null'}]),
        {defaultRole: 'assistant'}
      );

      expect(numeric.responseText).toBe('42');
      expect(boolean.responseText).toBe('true');
      expect(nullable.responseText).toBe('null');
    });

    it('treats object content as a response object', () => {
      const input = JSON.stringify([
        {role: 'assistant', content: {schema: 's', data: {k: 1}}},
      ]);

      const {responseObject, responseText} = extractAssistantOutput(input, {
        defaultRole: 'assistant',
      });

      expect(responseText).toBeNull();
      expect(JSON.parse(responseObject!)).toEqual({schema: 's', data: {k: 1}});
    });
  });

  describe('role selection', () => {
    it('filters to assistant when any message has a role', () => {
      const input = JSON.stringify([
        {role: 'user', content: 'ignored'},
        {role: 'assistant', content: 'picked'},
        {role: 'user', content: 'also ignored'},
      ]);

      const {responseText} = extractAssistantOutput(input, {defaultRole: 'assistant'});

      expect(responseText).toBe('picked');
    });

    it('falls back to the last message when no roles are present', () => {
      const input = JSON.stringify([
        {content: 'first'},
        {content: 'middle'},
        {content: 'last'},
      ]);

      const {responseText} = extractAssistantOutput(input, {defaultRole: 'assistant'});

      expect(responseText).toBe('last');
    });

    it('treats declared defaultRole values as explicit roles', () => {
      const input = JSON.stringify([
        {role: 'assistant', content: 'A'},
        {role: 'assistant', content: 'B'},
      ]);

      const {responseText} = extractAssistantOutput(input, {defaultRole: 'assistant'});

      expect(responseText).toBe('A\nB');
    });

    it('treats declared completion roles as explicit roles', () => {
      const input = JSON.stringify([
        {role: 'assistant', completion: 'A'},
        {role: 'assistant', completion: 'B'},
      ]);

      const {responseText} = extractAssistantOutput(input, {defaultRole: 'assistant'});

      expect(responseText).toBe('A\nB');
    });
  });

  describe('plain strings and non-array inputs', () => {
    it('returns a plain string as responseText', () => {
      const result = extractAssistantOutput('just a response', {
        defaultRole: 'assistant',
      });

      expect(result.responseText).toBe('just a response');
      expect(result.responseObject).toBeNull();
      expect(result.toolCalls).toBeNull();
    });

    it('extracts content from a single {role, content} object', () => {
      const input = JSON.stringify({role: 'assistant', content: 'direct'});

      const {responseText} = extractAssistantOutput(input, {defaultRole: 'assistant'});

      expect(responseText).toBe('direct');
    });

    it('extracts content from a single {content} object', () => {
      const input = JSON.stringify({content: 'direct without role'});

      const {responseText} = extractAssistantOutput(input, {defaultRole: 'assistant'});

      expect(responseText).toBe('direct without role');
    });

    it('extracts content from a single {completion} object', () => {
      const input = JSON.stringify({completion: 'completion text'});

      const {responseText} = extractAssistantOutput(input, {defaultRole: 'assistant'});

      expect(responseText).toBe('completion text');
    });

    it('returns all null fields for empty input', () => {
      const result = extractAssistantOutput('', {defaultRole: 'assistant'});

      expect(result.responseText).toBeNull();
      expect(result.responseObject).toBeNull();
      expect(result.toolCalls).toBeNull();
    });

    it('does not throw on malformed JSON', () => {
      expect(() =>
        extractAssistantOutput('[Filtered]', {defaultRole: 'assistant'})
      ).not.toThrow();
    });
  });

  describe('cross-format tolerance', () => {
    it('accepts {messages: [...]} wrapper on an output field', () => {
      const input = JSON.stringify({messages: [{role: 'assistant', content: 'wrapped'}]});

      const {responseText} = extractAssistantOutput(input, {defaultRole: 'assistant'});

      expect(responseText).toBe('wrapped');
    });
  });
});
