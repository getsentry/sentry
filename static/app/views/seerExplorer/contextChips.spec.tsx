import {
  getContextChipKey,
  getContextChipLabel,
  getContextChipNodeData,
  getContextChipNodeId,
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
    expect(getContextChipLabel(widget)).toBe('1 widget');
    expect(getContextChipLabel({...widget, type: 'hypothesis', count: 4})).toBe(
      '4 hypotheses'
    );
    expect(getContextChipLabel({...widget, type: 'investigation-block'})).toBe('1 block');
    expect(
      getContextChipLabel({...widget, type: 'autofix-step', step: 'root_cause'})
    ).toBe('1 autofix step');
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
      count: undefined,
      data: {title: 'p95 latency'},
    });
  });
});
