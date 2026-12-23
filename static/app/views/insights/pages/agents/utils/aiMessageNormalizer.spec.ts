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

    it('renders file, uri, and blob parts as placeholders', () => {
      const input = JSON.stringify([
        {
          role: 'user',
          parts: [
            {type: 'text', text: 'See attached:'},
            {type: 'file', mime_type: 'image/png'},
            {type: 'file', modality: 'document', file_id: 'file_123'},
            {type: 'uri', modality: 'image', uri: 'https://example.com/photo.jpg'},
            {type: 'blob', modality: 'audio'},
          ],
        },
      ]);

      const {messages} = normalizeToMessages(input, {defaultRole: 'user'});

      const content = messages?.[0]?.content;
      expect(content).toContain('See attached:');
      expect(content).toContain('[redacted content of type "image/png"]');
      expect(content).toContain('[document: file_123]');
      expect(content).toContain('[image: https://example.com/photo.jpg]');
      expect(content).toContain('[redacted content of type "audio"]');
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

    it('falls back to tool calls, then reasoning, then other parts when no text or object parts exist', () => {
      const toolCall = {type: 'tool_call', name: 'lookup', arguments: {q: 'foo'}};
      const serverToolCall = {
        type: 'server_tool_call',
        name: 'web_search',
        server_tool_call: {type: 'search', query: 'foo'},
      };
      const otherParts = [
        {type: 'compaction', id: 'compact_1'},
        {type: 'openai.mcp_list_tools', server_label: 'test-server'},
      ];
      const input = JSON.stringify([
        {
          role: 'assistant',
          parts: [{type: 'reasoning', content: 'Hmm.'}, toolCall, serverToolCall],
        },
        {role: 'assistant', parts: [{type: 'reasoning', content: 'Thinking it over.'}]},
        {role: 'assistant', parts: otherParts},
      ]);

      const {messages} = normalizeToMessages(input, {defaultRole: 'assistant'});

      expect(messages).toEqual([
        {role: 'assistant', content: [toolCall, serverToolCall]},
        {role: 'assistant', content: 'Thinking it over.'},
        {role: 'assistant', content: otherParts},
      ]);
    });

    it('reads the response of tool_call_response and server_tool_call_response parts', () => {
      const input = JSON.stringify([
        {
          role: 'tool',
          parts: [{type: 'tool_call_response', id: 'tc1', response: 'rainy, 57°F'}],
        },
        {
          role: 'tool',
          parts: [{type: 'tool_call_response', id: 'tc2', response: {temp: '57°F'}}],
        },
        {role: 'tool', parts: [{type: 'tool_call_response', id: 'tc3', response: null}]},
        {
          role: 'tool',
          parts: [
            {
              type: 'server_tool_call_response',
              id: 'tc4',
              server_tool_call_response: {type: 'apply_patch', output: 'patched'},
            },
          ],
        },
        {
          role: 'tool',
          parts: [
            {type: 'tool_call_response', id: 'tc5', response: 'sunny'},
            {type: 'tool_call_response', id: 'tc6', response: {temp: '72°F'}},
          ],
        },
      ]);

      const {messages} = normalizeToMessages(input, {defaultRole: 'user'});

      expect(messages).toEqual([
        {role: 'tool', content: 'rainy, 57°F'},
        {role: 'tool', content: {temp: '57°F'}},
        {role: 'tool', content: EMPTY_TEXT_CONTENT},
        {role: 'tool', content: {type: 'apply_patch', output: 'patched'}},
        {role: 'tool', content: ['sunny', {temp: '72°F'}]},
      ]);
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
    it('splits text, tool calls, tool results, object, and other parts', () => {
      const toolCall = {type: 'tool_call', name: 'search', arguments: {q: 'x'}};
      const serverToolCall = {
        type: 'server_tool_call',
        name: 'web_search',
        server_tool_call: {type: 'search', query: 'x'},
      };
      const toolResponse = {type: 'tool_call_response', id: 'tc1', response: {k: 'v'}};
      const serverToolResponse = {
        type: 'server_tool_call_response',
        id: 'tc2',
        server_tool_call_response: {type: 'tool_search'},
      };
      const program = {type: 'openai.program', code: 'return 42'};
      const compaction = {type: 'compaction', id: 'compact_1'};
      const input = JSON.stringify([
        {role: 'user', parts: [{type: 'text', text: 'q'}]},
        {
          role: 'assistant',
          parts: [
            {type: 'text', content: 'Here is the result.'},
            toolCall,
            serverToolCall,
            toolResponse,
            serverToolResponse,
            {type: 'object', data: {k: 'v'}},
            program,
            compaction,
          ],
        },
      ]);

      const result = extractAssistantOutput(input, {defaultRole: 'assistant'});

      expect(result.responseText).toBe('Here is the result.');
      expect(JSON.parse(result.toolCalls!)).toEqual([toolCall, serverToolCall]);
      expect(JSON.parse(result.toolResults!)).toEqual([toolResponse, serverToolResponse]);
      expect(JSON.parse(result.responseObject!)).toEqual({
        type: 'object',
        data: {k: 'v'},
      });
      expect(JSON.parse(result.otherParts!)).toEqual([program, compaction]);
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
      expect(result.toolResults).toBeNull();
      expect(result.otherParts).toBeNull();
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
