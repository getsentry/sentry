import type {LLMContextSnapshot} from './contexts/llmContextTypes';
import {
  addContextChipsToPageContext,
  getContextChipKey,
  getContextChipLabel,
  serializeContextChips,
  toContextChipData,
  type ContextChip,
} from './contextChips';

const widget: ContextChip = {
  type: 'widget',
  id: '7',
  title: 'p95 latency',
  data: {title: 'p95 latency'},
};
const rootCause: ContextChip = {
  type: 'autofix-step',
  id: 'root_cause',
  step: 'root_cause',
  title: 'Root Cause',
  data: {autofixStep: 'root_cause'},
};

describe('context chips', () => {
  it('keys a chip by its type and id', () => {
    expect(getContextChipKey(widget)).toBe('widget:7');
    expect(getContextChipKey({...widget, type: 'investigation'})).toBe('investigation:7');
  });

  it('labels a chip with how many items it stands for', () => {
    expect(getContextChipLabel(widget)).toBe('1 widget');
    expect(getContextChipLabel({...widget, type: 'hypothesis', count: 4})).toBe(
      '4 hypotheses'
    );
    expect(getContextChipLabel(rootCause)).toBe('1 autofix step');
  });

  it('copies data as plain JSON and drops what cannot be serialized', () => {
    const data = {when: new Date('2024-01-01T00:00:00Z'), skip: undefined};
    expect(toContextChipData(data)).toEqual({when: '2024-01-01T00:00:00.000Z'});

    const circular: Record<string, unknown> = {};
    circular.self = circular;
    expect(toContextChipData(circular)).toBeUndefined();
  });

  it('serializes only what Seer needs', () => {
    expect(serializeContextChips([widget, rootCause])).toEqual([
      {type: 'widget', title: 'p95 latency', data: {title: 'p95 latency'}},
      {type: 'autofix-step', title: 'Root Cause', data: {autofixStep: 'root_cause'}},
    ]);
  });

  describe('addContextChipsToPageContext', () => {
    const snapshot: LLMContextSnapshot = {
      version: 1,
      nodes: [{nodeType: 'issue-list', priority: 2, data: {}, children: []}],
    };

    it('leaves the page context alone without chips', () => {
      expect(
        addContextChipsToPageContext({
          chips: [],
          isStructured: true,
          screenshot: 'ascii',
          snapshot,
        })
      ).toBe('ascii');
    });

    it('puts the chips first in a structured snapshot, at its top priority', () => {
      const result = JSON.parse(
        addContextChipsToPageContext({
          chips: [widget],
          isStructured: true,
          screenshot: undefined,
          snapshot,
        })!
      );
      expect(result.nodes).toEqual([
        {
          nodeType: 'context_items',
          priority: 2,
          data: {description: 'The user attached these items to their message.'},
          children: [
            {
              nodeType: 'widget',
              priority: 2,
              data: {title: 'p95 latency', data: {title: 'p95 latency'}},
              children: [],
            },
          ],
        },
        snapshot.nodes[0],
      ]);
    });

    it('adds a section after an ASCII rendering', () => {
      const result = addContextChipsToPageContext({
        chips: [widget],
        isStructured: false,
        screenshot: 'ascii',
        snapshot,
      });
      expect(result).toBe(
        [
          'ascii',
          '',
          '## Attached context',
          'The user attached these items to their message.',
          '```json',
          JSON.stringify(serializeContextChips([widget]), null, 2),
          '```',
        ].join('\n')
      );
    });

    it('sends the section alone when there is no rendering', () => {
      expect(
        addContextChipsToPageContext({
          chips: [widget],
          isStructured: false,
          screenshot: undefined,
          snapshot: undefined,
        })
      ).toMatch(/^## Attached context\n/);
    });
  });
});
