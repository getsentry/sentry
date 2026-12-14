import {OrganizationFixture} from 'sentry-fixture/organization';

import {isHiddenSpansNode} from 'sentry/views/performance/traceDetails/traceGuards';
import {IssuesTraceTree} from 'sentry/views/performance/traceDetails/traceModels/issuesTraceTree';
import {TraceTree} from 'sentry/views/performance/traceDetails/traceModels/traceTree';
import {
  assertEAPSpanNode,
  makeEAPSpan,
  makeEAPTrace,
} from 'sentry/views/performance/traceDetails/traceModels/traceTreeTestUtils';
const organization = OrganizationFixture({features: ['trace-waterfall-hidden-spans']});

function makeTrace() {
  return makeEAPTrace([
    makeEAPSpan({
      event_id: 'transaction',
      is_transaction: true,
      start_timestamp: 1,
      end_timestamp: 10,
      children: [
        makeEAPSpan({
          event_id: 'span-a',
          start_timestamp: 2,
          end_timestamp: 4,
          children: [
            makeEAPSpan({
              event_id: 'nested-transaction',
              is_transaction: true,
              start_timestamp: 3,
              end_timestamp: 9,
              children: [
                makeEAPSpan({
                  event_id: 'nested-span',
                  start_timestamp: 5,
                  end_timestamp: 9,
                }),
              ],
            }),
          ],
        }),
        makeEAPSpan({event_id: 'span-b', start_timestamp: 3, end_timestamp: 6}),
      ],
    }),
  ]);
}

function findNode(tree: TraceTree, id: string) {
  const node = tree.root.findChild(n => n.id === id);
  assertEAPSpanNode(node);
  return node;
}

function getHiddenSpansRows(tree: TraceTree) {
  return tree.list.filter(isHiddenSpansNode);
}

function getListIds(tree: TraceTree) {
  return tree.list.map(node => (isHiddenSpansNode(node) ? 'hidden' : node.id));
}

describe('HiddenSpansNode', () => {
  it('lists a hidden spans row under a collapsed transaction when it shows nothing else', () => {
    const tree = TraceTree.FromTrace(makeTrace(), {organization, replay: null}).build();
    const nestedTransaction = findNode(tree, 'nested-transaction');

    const hiddenRows = getHiddenSpansRows(tree);

    expect(getListIds(tree).slice(1)).toEqual([
      'transaction',
      'nested-transaction',
      'hidden',
    ]);
    expect(hiddenRows).toHaveLength(1);
    expect(hiddenRows[0]!.parent).toBe(nestedTransaction);
    expect(hiddenRows[0]!.measure().count).toBe(1);
    expect(hiddenRows[0]!.measure().space).toEqual([5000, 4000]);
  });

  it('counts every descendant span when a transaction summary is collapsed', () => {
    const tree = TraceTree.FromTrace(makeTrace(), {organization, replay: null}).build();
    const transaction = findNode(tree, 'transaction');

    transaction.expand(false, tree);
    const [hidden] = getHiddenSpansRows(tree);

    expect(getListIds(tree).slice(1)).toEqual(['transaction', 'hidden']);
    expect(hidden!.parent).toBe(transaction);
    expect(hidden!.measure().count).toBe(4);
    expect(hidden!.measure().space).toEqual([2000, 7000]);
  });

  it('expands its transaction and keeps the list in sync when expanded', () => {
    const tree = TraceTree.FromTrace(makeTrace(), {organization, replay: null}).build();
    const transaction = findNode(tree, 'transaction');
    transaction.expand(false, tree);
    const [hidden] = getHiddenSpansRows(tree);

    const changed = hidden!.expand(true, tree);

    expect(changed).toBe(true);
    expect(transaction.expanded).toBe(true);
    expect(getListIds(tree).slice(1)).toEqual([
      'transaction',
      'span-a',
      'nested-transaction',
      'hidden',
      'span-b',
    ]);
    expect(tree.list).toEqual(tree.root.visibleChildren);
  });

  it('lists a hidden spans row under a span when the span is collapsed', () => {
    const tree = TraceTree.FromTrace(makeTrace(), {organization, replay: null}).build();
    const transaction = findNode(tree, 'transaction');
    const spanA = findNode(tree, 'span-a');
    transaction.expand(true, tree);

    spanA.expand(false, tree);
    const [hidden] = getHiddenSpansRows(tree);

    expect(getListIds(tree).slice(1)).toEqual([
      'transaction',
      'span-a',
      'hidden',
      'span-b',
    ]);
    expect(hidden!.parent).toBe(spanA);
    expect(hidden!.measure().count).toBe(2);
    expect(tree.list).toEqual(tree.root.visibleChildren);
  });

  it('leaves its transaction collapsed when asked to collapse', () => {
    const tree = TraceTree.FromTrace(makeTrace(), {organization, replay: null}).build();
    const nestedTransaction = findNode(tree, 'nested-transaction');
    const [hidden] = getHiddenSpansRows(tree);

    const changed = hidden!.expand(false, tree);

    expect(changed).toBe(false);
    expect(hidden!.parent).toBe(nestedTransaction);
    expect(nestedTransaction.expanded).toBe(false);
  });

  it('counts spans inside autogroups when the subtree is autogrouped', () => {
    const tree = TraceTree.FromTrace(
      makeEAPTrace([
        makeEAPSpan({
          event_id: 'transaction',
          is_transaction: true,
          children: [
            makeEAPSpan({
              event_id: 'head',
              op: 'db',
              children: [makeEAPSpan({event_id: 'tail', op: 'db'})],
            }),
          ],
        }),
      ]),
      {organization, replay: null}
    );

    TraceTree.AutogroupDirectChildrenSpanNodes(tree.root);
    tree.build();

    expect(getHiddenSpansRows(tree).map(node => node.measure().count)).toEqual([2]);
  });

  it('is not listed when a collapsed transaction has no spans under it', () => {
    const tree = TraceTree.FromTrace(
      makeEAPTrace([
        makeEAPSpan({
          event_id: 'transaction',
          is_transaction: true,
          children: [makeEAPSpan({event_id: 'child-transaction', is_transaction: true})],
        }),
      ]),
      {organization, replay: null}
    ).build();

    expect(getHiddenSpansRows(tree)).toEqual([]);
  });

  it('is not listed when the feature is off', () => {
    const tree = TraceTree.FromTrace(makeTrace(), {
      organization: OrganizationFixture(),
      replay: null,
    }).build();

    expect(getHiddenSpansRows(tree)).toEqual([]);
  });

  it('is not listed when the tree is an issue details trace preview', () => {
    const tree = IssuesTraceTree.FromTrace(makeTrace(), {
      organization,
      replay: null,
    }).build();

    expect(getHiddenSpansRows(tree)).toEqual([]);
  });

  it('does not match when searched by text or id', () => {
    const tree = TraceTree.FromTrace(makeTrace(), {organization, replay: null}).build();
    const [hidden] = getHiddenSpansRows(tree);

    expect(hidden!.matchWithFreeText('hidden')).toBe(false);
    expect(hidden!.matchById(hidden!.id)).toBe(false);
  });
});
