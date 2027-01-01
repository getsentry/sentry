import {SpanFields} from 'sentry/views/insights/types';

import {getModelTitle, getToolInputPreview, hasError} from './aiTraceNodes';
import type {AITraceSpanNode} from './types';

function makeToolNode(toolInput?: unknown): AITraceSpanNode {
  const attributes: Record<string, unknown> = {};
  if (toolInput !== undefined) {
    attributes['gen_ai.tool.call.arguments'] =
      typeof toolInput === 'string' ? toolInput : JSON.stringify(toolInput);
  }
  return {errors: new Set(), attributes} as unknown as AITraceSpanNode;
}

function makeNode({
  errorCount = 0,
  spanStatus,
  status,
}: {errorCount?: number; spanStatus?: unknown; status?: unknown} = {}): AITraceSpanNode {
  const attributes: Record<string, unknown> = {};

  if (spanStatus !== undefined) {
    attributes[SpanFields.SPAN_STATUS] = spanStatus;
  }
  if (status !== undefined) {
    attributes.status = status;
  }

  return {
    errors: new Set(Array.from({length: errorCount}, (_, index) => index)),
    attributes,
  } as unknown as AITraceSpanNode;
}

describe('getToolInputPreview', () => {
  it('returns undefined when there is no tool input', () => {
    expect(getToolInputPreview(makeToolNode())).toBeUndefined();
  });

  it('renders multiple object keys as `key: value` pairs', () => {
    const node = makeToolNode({path: 'src/foo.ts', limit: 10, recursive: true});
    expect(getToolInputPreview(node)).toBe(
      'path: "src/foo.ts", limit: 10, recursive: true'
    );
  });

  it('caps the preview at four keys', () => {
    const node = makeToolNode({a: 1, b: 2, c: 3, d: 4, e: 5});
    expect(getToolInputPreview(node)).toBe('a: 1, b: 2, c: 3, d: 4');
  });

  it('truncates long string values', () => {
    const node = makeToolNode({query: 'x'.repeat(60)});
    const preview = getToolInputPreview(node)!;
    expect(preview.startsWith('query: "')).toBe(true);
    expect(preview).toContain('...');
    expect(preview.length).toBeLessThan(60);
  });

  it('previews non-object JSON (array) as a truncated string', () => {
    const node = makeToolNode(['a', 'b', 'c']);
    expect(getToolInputPreview(node)).toBe('["a","b","c"]');
  });

  it('falls back to the raw string for invalid JSON', () => {
    const node = makeToolNode('not json');
    expect(getToolInputPreview(node)).toBe('not json');
  });

  it('returns undefined for an empty object', () => {
    expect(getToolInputPreview(makeToolNode({}))).toBeUndefined();
  });
});

describe('getModelTitle', () => {
  const title = (requested?: string, answered?: string) =>
    getModelTitle({
      attributes: {
        [SpanFields.GEN_AI_REQUEST_MODEL]: requested,
        [SpanFields.GEN_AI_RESPONSE_MODEL]: answered,
      },
    } as unknown as AITraceSpanNode);

  it.each([
    ['typesafe/jev-1.13', 'typesafe/jev-1.13-20260917'],
    ['gpt-5', 'gpt-5-2025-08-07'],
    ['gpt-4', 'gpt-4-0613'],
    ['gemini-2.0-flash', 'gemini-2.0-flash-001'],
    ['@cf/cloudflare/clairic', 'clairic'],
    ['typesafe/jev-1.13', undefined],
  ])('keeps the requested name %s when %s answered', (requested, answered) => {
    expect(title(requested, answered)).toBe(requested);
  });

  it.each([
    ['gemini-3.5-flash', 'gemini-3.5-flash-lite'],
    ['gemini-3.5-flash', 'gemini-3.6-flash'],
    ['claude-sonnet-4', 'claude-sonnet-4-5-20250929'],
    ['claude-opus-4', 'claude-opus-4-1'],
    ['openrouter/auto', 'openai/gpt-5-mini'],
    [undefined, 'gemini-3.5-flash-lite'],
  ])('shows who answered when %s was asked and %s answered', (requested, answered) => {
    expect(title(requested, answered)).toBe(answered);
  });
});

describe('hasError', () => {
  it('returns true when node has explicit errors', () => {
    expect(hasError(makeNode({errorCount: 1}))).toBe(true);
  });

  it('uses span.status as authoritative when present', () => {
    const node = makeNode({spanStatus: 'ok', status: 'error'});
    expect(hasError(node)).toBe(false);
  });

  it('falls back to legacy status when span.status is missing', () => {
    const node = makeNode({status: 'error'});
    expect(hasError(node)).toBe(true);
  });
});
