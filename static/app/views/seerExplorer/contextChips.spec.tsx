import {
  getContextChipKey,
  getContextChipLabel,
  getContextChipNodeData,
  getContextChipNodeId,
  groupContextChips,
  toContextChipData,
  type ContextChip,
} from './contextChips';

const widget: ContextChip = {
  type: 'widget',
  id: '7',
  title: 'p95 latency',
  data: {title: 'p95 latency'},
};

describe('context chips', () => {
  it('keys a chip and its node by its type and id', () => {
    expect(getContextChipKey(widget)).toBe('widget:7');
    expect(getContextChipKey({...widget, type: 'investigation'})).toBe('investigation:7');
    expect(getContextChipNodeId(widget)).toBe('attached-context:widget:7');
  });

  it('labels a chip with how many items it stands for', () => {
    expect(getContextChipLabel('widget', 1)).toBe('1 widget');
    expect(getContextChipLabel('widget', 3)).toBe('3 widgets');
    expect(getContextChipLabel('hypothesis', 4)).toBe('4 hypotheses');
    expect(getContextChipLabel('investigation-block', 1)).toBe('1 block');
    expect(getContextChipLabel('autofix-step', 2)).toBe('2 autofix steps');
  });

  it('groups items by type, in the order each type was first attached', () => {
    const block: ContextChip = {...widget, type: 'investigation-block', id: '1'};
    const otherWidget: ContextChip = {...widget, id: '8'};
    expect(groupContextChips([widget, block, otherWidget])).toEqual([
      {type: 'widget', items: [widget, otherWidget]},
      {type: 'investigation-block', items: [block]},
    ]);
  });

  it('copies data as plain JSON and drops what cannot be serialized', () => {
    const data = {when: new Date('2024-01-01T00:00:00Z'), skip: undefined};
    expect(toContextChipData(data)).toEqual({when: '2024-01-01T00:00:00.000Z'});

    const circular: Record<string, unknown> = {};
    circular.self = circular;
    expect(toContextChipData(circular)).toBeUndefined();
  });

  it("gives the chip's node what Seer needs, without the parent's id", () => {
    expect(getContextChipNodeData({...widget, parentNodeId: 'r1'})).toEqual({
      contextHint: expect.stringContaining('attached this widget'),
      itemType: 'widget',
      title: 'p95 latency',
      data: {title: 'p95 latency'},
    });
  });
});
