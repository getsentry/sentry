import {OrganizationFixture} from 'sentry-fixture/organization';
import {ThemeFixture} from 'sentry-fixture/theme';

import {TraceTree} from 'sentry/views/performance/traceDetails/traceModels/traceTree';
import {
  assertEAPSpanNode,
  makeEAPError,
  makeEAPOccurrence,
  makeEAPSpan,
  makeEAPTrace,
} from 'sentry/views/performance/traceDetails/traceModels/traceTreeTestUtils';

import type {BaseNode, TraceTreeNodeExtra} from './baseNode';
import {EapSpanNode, FAAS_COLDSTART_ATTRIBUTE} from './eapSpanNode';

const createMockExtra = (
  overrides: Partial<TraceTreeNodeExtra> = {}
): TraceTreeNodeExtra => ({organization: OrganizationFixture(), ...overrides});

describe('EapSpanNode', () => {
  describe('constructor', () => {
    it('should initialize with basic properties for transaction', () => {
      const extra = createMockExtra();
      const value = makeEAPSpan({
        event_id: 'test-transaction',
        is_transaction: true,
        op: 'http.server',
        description: 'GET /api/users',
      });

      const node = new EapSpanNode(null, value, extra);

      expect(node.parent).toBeNull();
      expect(node.value).toBe(value);
      expect(node.extra).toBe(extra);
      expect(node.expanded).toBe(false); // transactions start collapsed
      expect(node.canAutogroup).toBe(false);
      expect(node.allowNoInstrumentationNodes).toBe(false);
      expect(node.opsBreakdown).toEqual([]);
      expect(node.isEAPEvent).toBe(true);
      expect(node.searchPriority).toBe(1);
    });

    it('should initialize search priority for span', () => {
      const extra = createMockExtra();
      const value1 = makeEAPSpan({event_id: 'test-span-1', is_transaction: false});
      const value2 = makeEAPSpan({event_id: 'test-span-2', is_transaction: true});

      const node1 = new EapSpanNode(null, value1, extra);
      const node2 = new EapSpanNode(null, value2, extra);

      expect(node1.searchPriority).toBe(2);
      expect(node2.searchPriority).toBe(1);
    });

    it('should initialize with basic properties for span', () => {
      const extra = createMockExtra();
      const value = makeEAPSpan({
        event_id: 'test-span',
        is_transaction: false,
        op: 'db.query',
        description: 'SELECT * FROM users',
      });

      const node = new EapSpanNode(null, value, extra);

      expect(node.parent).toBeNull();
      expect(node.value).toBe(value);
      expect(node.extra).toBe(extra);
      expect(node.expanded).toBe(true); // spans start expanded
      expect(node.canAutogroup).toBe(true);
      expect(node.allowNoInstrumentationNodes).toBe(true);
      expect(node.opsBreakdown).toEqual([]);
    });

    it('should preserve the actual parent for transaction spans', () => {
      const extra = createMockExtra();
      const rootTransactionValue = makeEAPSpan({
        event_id: 'root-transaction',
        is_transaction: true,
        op: 'http.server',
      });
      const spanValue = makeEAPSpan({
        event_id: 'span-1',
        is_transaction: false,
        op: 'middleware',
      });
      const childTransactionValue = makeEAPSpan({
        event_id: 'child-transaction',
        is_transaction: true,
        op: 'rpc.call',
      });

      const rootTransaction = new EapSpanNode(null, rootTransactionValue, extra);
      const span = new EapSpanNode(rootTransaction, spanValue, extra);

      const childTransaction = new EapSpanNode(span, childTransactionValue, extra);

      expect(childTransaction.parent).toBe(span);
      expect(span.children).toContain(childTransaction);
      expect(rootTransaction.children).toEqual([span]);
    });

    it('should add itself to parent children and sort chronologically', () => {
      const extra = createMockExtra();
      const parentValue = makeEAPSpan({
        event_id: 'parent',
        is_transaction: true,
        start_timestamp: 1000,
      });
      const child1Value = makeEAPSpan({
        event_id: 'child1',
        is_transaction: false,
        start_timestamp: 1002,
      });
      const child2Value = makeEAPSpan({
        event_id: 'child2',
        is_transaction: false,
        start_timestamp: 1001,
      });

      const parent = new EapSpanNode(null, parentValue, extra);
      const child1 = new EapSpanNode(parent, child1Value, extra);
      const child2 = new EapSpanNode(parent, child2Value, extra);

      // Children should be sorted by start timestamp
      expect(parent.children).toHaveLength(2);
      expect(parent.children[0]).toBe(child2); // Earlier timestamp
      expect(parent.children[1]).toBe(child1); // Later timestamp
    });

    it('should reparent span under closest EAP transaction', () => {
      const extra = createMockExtra();
      const transactionValue = makeEAPSpan({
        event_id: 'transaction-1',
        is_transaction: true,
        op: 'http.server',
      });
      const spanValue = makeEAPSpan({
        event_id: 'span-1',
        is_transaction: false,
        op: 'db.query',
      });

      const transaction = new EapSpanNode(null, transactionValue, extra);
      const span = new EapSpanNode(transaction, spanValue, extra);

      // The span should be reparented under the transaction
      expect(span.parent).toBe(transaction);
    });

    it('should propagate errors to closest EAP transaction', () => {
      const extra = createMockExtra();
      const transactionValue = makeEAPSpan({
        event_id: 'transaction-1',
        is_transaction: true,
        errors: [],
      });
      const spanValue = makeEAPSpan({
        event_id: 'span-1',
        is_transaction: false,
        errors: [
          makeEAPError({issue_id: 1, event_id: 'error-1'}),
          makeEAPError({issue_id: 2, event_id: 'error-2'}),
        ],
      });

      const transaction = new EapSpanNode(null, transactionValue, extra);
      const span = new EapSpanNode(transaction, spanValue, extra);

      // Errors should be propagated to transaction
      expect(transaction.errors.size).toBe(2);
      expect(span.errors.size).toBe(2);
    });

    it('should propagate occurrences to closest EAP transaction', () => {
      const extra = createMockExtra();
      const transactionValue = makeEAPSpan({
        event_id: 'transaction-1',
        is_transaction: true,
        occurrences: [],
      });
      const spanValue = makeEAPSpan({
        event_id: 'span-1',
        is_transaction: false,
        occurrences: [
          makeEAPOccurrence({issue_id: 1, event_id: 'occurrence-1'}),
          makeEAPOccurrence({issue_id: 2, event_id: 'occurrence-2'}),
        ],
      });

      const transaction = new EapSpanNode(null, transactionValue, extra);
      const span = new EapSpanNode(transaction, spanValue, extra);

      // Occurrences should be propagated to transaction
      expect(transaction.occurrences.size).toBe(2);
      expect(span.occurrences.size).toBe(2);
    });

    it('should not propagate errors/occurrences from transactions', () => {
      const extra = createMockExtra();
      const parentTransactionValue = makeEAPSpan({
        event_id: 'parent-transaction',
        is_transaction: true,
        errors: [],
        occurrences: [],
      });
      const childTransactionValue = makeEAPSpan({
        event_id: 'child-transaction',
        is_transaction: true,
        errors: [makeEAPError({issue_id: 1, event_id: 'error-1'})],
        occurrences: [makeEAPOccurrence({issue_id: 1, event_id: 'occurrence-1'})],
      });

      const parentTransaction = new EapSpanNode(null, parentTransactionValue, extra);
      const childTransaction = new EapSpanNode(
        parentTransaction,
        childTransactionValue,
        extra
      );

      // Transactions don't propagate their errors/occurrences to parent
      expect(parentTransaction.errors.size).toBe(0);
      expect(parentTransaction.occurrences.size).toBe(0);
      expect(childTransaction.errors.size).toBe(1);
      expect(childTransaction.occurrences.size).toBe(1);
    });
  });

  describe('_updateAncestorOpsBreakdown', () => {
    it('should update ops breakdown for parent nodes', () => {
      const extra = createMockExtra();
      const grandparentValue = makeEAPSpan({
        event_id: 'grandparent',
        is_transaction: true,
        op: 'http.server',
      });
      const parentValue = makeEAPSpan({
        event_id: 'parent',
        is_transaction: false,
        op: 'middleware',
      });
      const childValue = makeEAPSpan({
        event_id: 'child',
        is_transaction: false,
        op: 'db.query',
      });

      const grandparent = new EapSpanNode(null, grandparentValue, extra);
      const parent = new EapSpanNode(grandparent, parentValue, extra);
      const child = new EapSpanNode(parent, childValue, extra);

      // Check ops breakdown propagation
      expect(grandparent.opsBreakdown).toContainEqual({op: 'middleware', count: 1});
      expect(grandparent.opsBreakdown).toContainEqual({op: 'db.query', count: 1});
      expect(parent.opsBreakdown).toContainEqual({op: 'db.query', count: 1});
      expect(child.opsBreakdown).toEqual([]);
    });

    it('should increment count for duplicate operations', () => {
      const extra = createMockExtra();
      const parentValue = makeEAPSpan({
        event_id: 'parent',
        is_transaction: true,
        op: 'http.server',
      });
      const child1Value = makeEAPSpan({
        event_id: 'child1',
        is_transaction: false,
        op: 'db.query',
      });
      const child2Value = makeEAPSpan({
        event_id: 'child2',
        is_transaction: false,
        op: 'db.query',
      });

      const parent = new EapSpanNode(null, parentValue, extra);
      const child1 = new EapSpanNode(parent, child1Value, extra);
      const child2 = new EapSpanNode(parent, child2Value, extra);

      expect(child1.parent).toBe(parent);
      expect(child2.parent).toBe(parent);

      // Should have one entry with count 2
      expect(parent.opsBreakdown).toHaveLength(1);
      expect(parent.opsBreakdown[0]).toEqual({op: 'db.query', count: 2});
    });
  });

  describe('description getter', () => {
    it('should return description when OTEL-friendly UI is disabled', () => {
      const extra = createMockExtra({organization: OrganizationFixture({features: []})});
      const value = makeEAPSpan({description: 'GET /api/users', name: 'request-span'});

      const node = new EapSpanNode(null, value, extra);

      expect(node.description).toBe('GET /api/users');
    });
  });

  describe('getter methods', () => {
    it('should expose EAP span fields', () => {
      const value = makeEAPSpan({
        event_id: 'test-span-id',
        project_slug: 'test-project',
        op: 'db.query',
        description: 'SELECT * FROM users',
        start_timestamp: 1000,
        end_timestamp: 1500,
        sdk_name: 'sentry.javascript.browser',
        additional_attributes: {
          'db.system': 'postgresql',
          'server.address': 'db.example.com',
        },
      });
      const node = new EapSpanNode(null, value, createMockExtra());

      expect(node.id).toBe('test-span-id');
      expect(node.projectSlug).toBe('test-project');
      expect(node.op).toBe('db.query');
      expect(node.description).toBe('SELECT * FROM users');
      expect(node.startTimestamp).toBe(1000);
      expect(node.endTimestamp).toBe(1500);
      expect(node.sdkName).toBe('sentry.javascript.browser');
      expect(node.space).toEqual([1000 * 1e3, 500 * 1e3]);
      expect(node.attributes).toEqual({
        'db.system': 'postgresql',
        'server.address': 'db.example.com',
      });
    });

    it('should keep transaction event IDs separate from transaction span IDs', () => {
      const standaloneSpan = new EapSpanNode(
        null,
        makeEAPSpan({
          event_id: 'standalone-span-id',
          transaction_id: 'legacy-transaction-event-id',
          is_transaction: false,
          additional_attributes: {'transaction.span_id': 'standalone-transaction-id'},
        }),
        createMockExtra()
      );
      const transaction = new EapSpanNode(
        null,
        makeEAPSpan({
          event_id: 'transaction-span-id',
          transaction_id: 'transaction-id',
          is_transaction: true,
          profile_id: 'profile-id',
          profiler_id: 'profiler-id',
        }),
        createMockExtra()
      );
      const span = new EapSpanNode(
        transaction,
        makeEAPSpan({event_id: 'span-id', is_transaction: false}),
        createMockExtra()
      );

      expect(standaloneSpan.transactionId).toBeUndefined();
      expect(standaloneSpan.transactionSpanId).toBe('standalone-transaction-id');
      expect(transaction.transactionId).toBe('transaction-id');
      expect(transaction.transactionSpanId).toBe('transaction-span-id');
      expect(span.transactionId).toBe('transaction-id');
      expect(span.transactionSpanId).toBe('transaction-span-id');
      expect(span.profileId).toBe('profile-id');
      expect(span.profilerId).toBe('profiler-id');
    });

    it.each([undefined, '', 123])(
      'should not use an invalid transaction span ID (%s) or fall back to an event ID',
      transactionSpanId => {
        const node = new EapSpanNode(
          null,
          makeEAPSpan({
            transaction_id: 'transaction-event-id',
            additional_attributes:
              transactionSpanId === undefined
                ? undefined
                : {'transaction.span_id': transactionSpanId},
          }),
          createMockExtra()
        );

        expect(node.transactionSpanId).toBeUndefined();
      }
    );

    it('should return correct drawerTabsTitle', () => {
      const extra = createMockExtra();
      const valueWithDescription = makeEAPSpan({
        op: 'http.request',
        description: 'GET /api/users',
      });
      const valueWithoutDescription = makeEAPSpan({
        op: 'http.request',
        description: undefined,
      });

      const nodeWithDescription = new EapSpanNode(null, valueWithDescription, extra);
      const nodeWithoutDescription = new EapSpanNode(
        null,
        valueWithoutDescription,
        extra
      );

      expect(nodeWithDescription.drawerTabsTitle).toBe('http.request - GET /api/users');
      expect(nodeWithoutDescription.drawerTabsTitle).toBe('http.request');
    });

    it('should return correct traceHeaderTitle', () => {
      const extra = createMockExtra();
      const value = makeEAPSpan({op: 'http.server', transaction: 'GET /api/users'});

      const node = new EapSpanNode(null, value, extra);

      expect(node.traceHeaderTitle).toEqual({
        title: 'http.server',
        subtitle: 'GET /api/users',
      });
    });

    it('should return correct traceHeaderTitle with fallback', () => {
      const extra = createMockExtra();
      const value = makeEAPSpan({op: undefined, transaction: 'GET /api/users'});

      const node = new EapSpanNode(null, value, extra);

      expect(node.traceHeaderTitle).toEqual({title: 'Trace', subtitle: 'GET /api/users'});
    });

    it('should return directChildren for non-transaction spans', () => {
      const extra = createMockExtra();
      const parentValue = makeEAPSpan({event_id: 'parent', is_transaction: false});
      const childValue = makeEAPSpan({event_id: 'child', is_transaction: false});

      const parent = new EapSpanNode(null, parentValue, extra);
      const child = new EapSpanNode(parent, childValue, extra);
      parent.children = [child];

      expect(parent.directVisibleChildren).toEqual([child]);
    });

    it('should filter directChildren for collapsed EAP transactions', () => {
      const extra = createMockExtra();
      const transactionValue = makeEAPSpan({
        event_id: 'transaction',
        is_transaction: true,
      });
      const childTransactionValue = makeEAPSpan({
        event_id: 'child-transaction',
        is_transaction: true,
      });
      const childSpanValue = makeEAPSpan({event_id: 'child-span', is_transaction: false});

      const transaction = new EapSpanNode(null, transactionValue, extra);
      const childTransaction = new EapSpanNode(transaction, childTransactionValue, extra);
      const childSpan = new EapSpanNode(transaction, childSpanValue, extra);

      transaction.children = [childTransaction, childSpan];
      transaction.expanded = false;

      // Should only return child transactions when collapsed
      expect(transaction.directVisibleChildren).toEqual([childTransaction]);
    });

    it.each([false, true])(
      'caches a collapsed summary until invalidation (initially has children: %s)',
      hasChildren => {
        const extra = createMockExtra();
        const transaction = new EapSpanNode(
          null,
          makeEAPSpan({event_id: 'transaction', is_transaction: true}),
          extra
        );
        const span = new EapSpanNode(
          transaction,
          makeEAPSpan({event_id: 'span', is_transaction: false}),
          extra
        );
        const first = hasChildren
          ? new EapSpanNode(
              span,
              makeEAPSpan({event_id: 'first', is_transaction: true}),
              extra
            )
          : undefined;
        const traversal = jest.spyOn(span, 'getNextTraversalNodes');

        const summary = transaction.directVisibleChildren;
        expect(summary).toEqual(first ? [first] : []);
        expect(transaction.directVisibleChildren).toBe(summary);
        expect(traversal).toHaveBeenCalledTimes(1);

        const second = new EapSpanNode(
          span,
          makeEAPSpan({event_id: 'second', is_transaction: true}),
          extra
        );
        transaction.invalidateVisibleState();

        expect(transaction.directVisibleChildren).toEqual(
          first ? [first, second] : [second]
        );
        expect(transaction.directVisibleChildren).not.toBe(summary);
        expect(traversal).toHaveBeenCalledTimes(2);
      }
    );

    it('should surface nested transactions for collapsed EAP transactions', () => {
      const extra = createMockExtra();
      const transactionValue = makeEAPSpan({
        event_id: 'transaction',
        is_transaction: true,
      });
      const childSpanValue = makeEAPSpan({event_id: 'child-span', is_transaction: false});
      const nestedTransactionValue = makeEAPSpan({
        event_id: 'nested-transaction',
        is_transaction: true,
        parent_span_id: 'child-span',
      });

      const transaction = new EapSpanNode(null, transactionValue, extra);
      const childSpan = new EapSpanNode(transaction, childSpanValue, extra);
      const nestedTransaction = new EapSpanNode(childSpan, nestedTransactionValue, extra);

      transaction.expanded = false;

      expect(transaction.directVisibleChildren).toEqual([nestedTransaction]);
      expect(nestedTransaction.parent).toBe(childSpan);
    });

    it('should surface nested transactions beneath parent autogroups', () => {
      const extra = createMockExtra();
      const transactionValue = makeEAPSpan({
        event_id: 'transaction',
        is_transaction: true,
      });
      const groupHeadValue = makeEAPSpan({
        event_id: 'group-head',
        is_transaction: false,
        op: 'db.query',
      });
      const groupTailValue = makeEAPSpan({
        event_id: 'group-tail',
        is_transaction: false,
        op: 'db.query',
      });
      const childSpanValue = makeEAPSpan({
        event_id: 'child-span',
        is_transaction: false,
        op: 'http.client',
      });
      const nestedTransactionValue = makeEAPSpan({
        event_id: 'nested-transaction',
        is_transaction: true,
        parent_span_id: 'child-span',
        op: 'rpc.call',
      });

      const transaction = new EapSpanNode(null, transactionValue, extra);
      const groupHead = new EapSpanNode(transaction, groupHeadValue, extra);
      const groupTail = new EapSpanNode(groupHead, groupTailValue, extra);
      const childSpan = new EapSpanNode(groupTail, childSpanValue, extra);
      const nestedTransaction = new EapSpanNode(childSpan, nestedTransactionValue, extra);

      expect(TraceTree.AutogroupDirectChildrenSpanNodes(transaction)).toBe(1);

      transaction.expanded = false;

      expect(transaction.directVisibleChildren).toEqual([nestedTransaction]);
      expect(nestedTransaction.parent).toBe(childSpan);
    });

    it('should return all children for expanded EAP transactions', () => {
      const extra = createMockExtra();
      const transactionValue = makeEAPSpan({
        event_id: 'transaction',
        is_transaction: true,
      });
      const childTransactionValue = makeEAPSpan({
        event_id: 'child-transaction',
        is_transaction: true,
      });
      const childSpanValue = makeEAPSpan({event_id: 'child-span', is_transaction: false});

      const transaction = new EapSpanNode(null, transactionValue, extra);
      const childTransaction = new EapSpanNode(transaction, childTransactionValue, extra);
      const childSpan = new EapSpanNode(transaction, childSpanValue, extra);

      transaction.children = [childTransaction, childSpan];
      transaction.expanded = true;

      expect(transaction.directVisibleChildren).toEqual([childTransaction, childSpan]);
    });
  });

  describe('visibleChildren override', () => {
    it('should show children for expanded spans', () => {
      const extra = createMockExtra();
      const parentValue = makeEAPSpan({event_id: 'parent', is_transaction: false});
      const childValue = makeEAPSpan({event_id: 'child', is_transaction: false});

      const parent = new EapSpanNode(null, parentValue, extra);
      const child = new EapSpanNode(parent, childValue, extra);
      parent.children = [child];
      parent.expanded = true;

      expect(parent.visibleChildren).toContain(child);
    });

    it('should show children for EAP transactions even when collapsed', () => {
      const extra = createMockExtra();
      const transactionValue = makeEAPSpan({
        event_id: 'transaction',
        is_transaction: true,
      });
      const childValue = makeEAPSpan({event_id: 'child', is_transaction: true});

      const transaction = new EapSpanNode(null, transactionValue, extra);
      const child = new EapSpanNode(transaction, childValue, extra);
      transaction.children = [child];
      transaction.expanded = false;

      // EAP transactions show children even when collapsed
      expect(transaction.visibleChildren).toContain(child);
    });

    it('should handle nested visible children correctly', () => {
      const extra = createMockExtra();
      const rootValue = makeEAPSpan({event_id: 'root', is_transaction: true});
      const level1Value = makeEAPSpan({event_id: 'level1', is_transaction: true});
      const level2Value = makeEAPSpan({event_id: 'level2', is_transaction: false});

      const root = new EapSpanNode(null, rootValue, extra);
      const level1 = new EapSpanNode(root, level1Value, extra);
      const level2 = new EapSpanNode(level1, level2Value, extra);

      root.children = [level1];
      level1.children = [level2];
      root.expanded = false;
      level1.expanded = true;

      const visibleChildren = root.visibleChildren;
      expect(visibleChildren).toContain(level1);
      expect(visibleChildren).toContain(level2);
    });
  });

  describe('expand method', () => {
    const createMockTraceTree = () => ({list: [] as BaseNode[]});

    it('can explicitly collapse the initial transaction summary', () => {
      const tree = TraceTree.FromTrace(
        makeEAPTrace([
          makeEAPSpan({
            event_id: 'parent',
            is_transaction: true,
            children: [makeEAPSpan({event_id: 'child', is_transaction: true})],
          }),
          makeEAPSpan({event_id: 'sibling', is_transaction: true}),
        ]),
        {organization: OrganizationFixture(), replay: null}
      ).build();
      const parent = tree.root.findChild(node => node.id === 'parent');
      const child = tree.root.findChild(node => node.id === 'child');
      const sibling = tree.root.findChild(node => node.id === 'sibling');
      assertEAPSpanNode(parent);
      assertEAPSpanNode(child);
      const parentIndex = tree.list.indexOf(parent);

      expect(parent.expanded).toBe(false);
      expect(tree.list.slice(parentIndex)).toEqual([parent, child, sibling]);

      expect(parent.expand(false, tree)).toBe(true);
      expect(tree.list.slice(parentIndex)).toEqual([parent, sibling]);
      expect(parent.expand(false, tree)).toBe(false);
      expect(tree.build().list.slice(parentIndex)).toEqual([parent, sibling]);

      expect(parent.expand(true, tree)).toBe(true);
      expect(tree.list.slice(parentIndex)).toEqual([parent, child, sibling]);
    });

    it('should handle expanding transaction with reparenting', () => {
      const extra = createMockExtra();
      const transactionValue = makeEAPSpan({
        event_id: 'transaction',
        is_transaction: true,
        op: 'http.server',
      });
      const spanValue = makeEAPSpan({
        event_id: 'span-a',
        is_transaction: false,
        op: 'db.query',
        start_timestamp: 1,
      });
      const childTransactionValue = makeEAPSpan({
        event_id: 'child-transaction-a',
        is_transaction: true,
        parent_span_id: 'span-a',
        start_timestamp: 2,
      });
      const siblingSpanValue = makeEAPSpan({
        event_id: 'span-b',
        is_transaction: false,
        op: 'db.query',
        start_timestamp: 3,
      });
      const siblingTransactionValue = makeEAPSpan({
        event_id: 'child-transaction-b',
        is_transaction: true,
        parent_span_id: 'span-b',
        start_timestamp: 4,
      });

      const transaction = new EapSpanNode(null, transactionValue, extra);
      const span = new EapSpanNode(transaction, spanValue, extra);
      const childTransaction = new EapSpanNode(span, childTransactionValue, extra);
      const siblingSpan = new EapSpanNode(transaction, siblingSpanValue, extra);
      const siblingTransaction = new EapSpanNode(
        siblingSpan,
        siblingTransactionValue,
        extra
      );

      transaction.expanded = false;

      const tree = createMockTraceTree();
      tree.list = [transaction, ...transaction.visibleChildren];

      expect(transaction.directVisibleChildren).toEqual([
        childTransaction,
        siblingTransaction,
      ]);
      expect(childTransaction.parent).toBe(span);
      expect(siblingTransaction.parent).toBe(siblingSpan);

      const result = transaction.expand(true, tree as any);

      expect(result).toBe(true);
      expect(transaction.expanded).toBe(true);
      expect(childTransaction.parent).toBe(span);
      expect(siblingTransaction.parent).toBe(siblingSpan);

      // Test that tree.list is updated to include visible children after expansion
      expect(tree.list).toContain(transaction);
      for (const child of transaction.visibleChildren) {
        expect(tree.list).toContain(child);
      }
      // The expanded node should be followed by its visible children in the list
      const transactionIndex = tree.list.indexOf(transaction);
      expect(
        tree.list.slice(
          transactionIndex + 1,
          transactionIndex + 1 + transaction.visibleChildren.length
        )
      ).toEqual(transaction.visibleChildren);

      expect(tree.list).toEqual([
        transaction,
        span,
        childTransaction,
        siblingSpan,
        siblingTransaction,
      ]);

      transaction.expand(false, tree as any);
      expect(childTransaction.parent).toBe(span);
      expect(siblingTransaction.parent).toBe(siblingSpan);
      expect(tree.list).toEqual([transaction]);
    });

    it('should handle collapsing transaction with reparenting', () => {
      const extra = createMockExtra();
      const transactionValue = makeEAPSpan({
        event_id: 'transaction',
        is_transaction: true,
        op: 'http.server',
      });
      const spanValue = makeEAPSpan({
        event_id: 'span',
        is_transaction: false,
        op: 'db.query',
      });

      const transaction = new EapSpanNode(null, transactionValue, extra);
      const span = new EapSpanNode(transaction, spanValue, extra);

      transaction.children = [span];
      transaction.expanded = true;

      const tree = createMockTraceTree();
      tree.list = [transaction, span];

      const result = transaction.expand(false, tree as any);

      expect(result).toBe(true);
      expect(transaction.expanded).toBe(false);

      // Test that tree.list is updated to include visible children after collapse
      expect(tree.list).toContain(transaction);
      for (const child of transaction.visibleChildren) {
        expect(tree.list).toContain(child);
      }
      // The collapsed node should be followed by its visible children in the list
      const transactionIndex = tree.list.indexOf(transaction);
      expect(
        tree.list.slice(
          transactionIndex + 1,
          transactionIndex + 1 + transaction.visibleChildren.length
        )
      ).toEqual(transaction.visibleChildren);
    });

    it('should return false when already in target state', () => {
      const extra = createMockExtra();
      const transactionValue = makeEAPSpan({
        event_id: 'transaction',
        is_transaction: true,
      });

      const transaction = new EapSpanNode(null, transactionValue, extra);
      transaction.expanded = true;

      const tree = createMockTraceTree();
      tree.list = [transaction];

      // Try to expand already expanded node
      const result = transaction.expand(true, tree as any);

      expect(result).toBe(false);
      expect(transaction.expanded).toBe(true);

      // tree.list should remain unchanged
      expect(tree.list).toEqual([transaction]);
    });
  });

  describe('makeBarColor', () => {
    it('should return operation-specific color', () => {
      const extra = createMockExtra();
      const value = makeEAPSpan({op: 'http.request'});

      const node = new EapSpanNode(null, value, extra);
      const mockTheme = ThemeFixture();

      const color = node.makeBarColor(mockTheme);
      expect(typeof color).toBe('string');
      expect(color).toBeDefined();
    });

    it('should handle undefined operation', () => {
      const extra = createMockExtra();
      const value = makeEAPSpan({op: undefined});

      const node = new EapSpanNode(null, value, extra);
      const mockTheme = ThemeFixture();

      const color = node.makeBarColor(mockTheme);
      expect(typeof color).toBe('string');
      expect(color).toBeDefined();
    });
  });

  describe('abstract method implementations', () => {
    it('should return correct matchByPath', () => {
      const extra = createMockExtra();
      const value = makeEAPSpan({event_id: 'spanId'});
      const node = new EapSpanNode(null, value, extra);

      expect(node.matchByPath('span-spanId')).toBe(true);
    });

    it('should return correct pathToNode', () => {
      const extra = createMockExtra();
      const value = makeEAPSpan({event_id: 'test-span-id'});
      const node = new EapSpanNode(null, value, extra);

      expect(node.pathToNode()).toEqual(['span-test-span-id']);
    });

    it('should return correct analyticsName', () => {
      const extra = createMockExtra();
      const value = makeEAPSpan({});
      const node = new EapSpanNode(null, value, extra);

      expect(node.analyticsName()).toBe('eap span');
    });

    it('should return correct printNode with description', () => {
      const extra = createMockExtra();
      const value = makeEAPSpan({op: 'http.request', description: 'GET /api/users'});
      const node = new EapSpanNode(null, value, extra);

      expect(node.printNode()).toBe('http.request - GET /api/users');
    });

    it('should return correct printNode without description', () => {
      const extra = createMockExtra();
      const value = makeEAPSpan({op: 'http.request', description: undefined});
      const node = new EapSpanNode(null, value, extra);

      expect(node.printNode()).toBe('http.request - unknown description');
    });

    it('should return correct printNode for transaction', () => {
      const extra = createMockExtra();
      const value = makeEAPSpan({
        op: 'http.server',
        description: 'GET /api/users',
        is_transaction: true,
      });
      const node = new EapSpanNode(null, value, extra);

      expect(node.printNode()).toBe('http.server - GET /api/users (eap-transaction)');
    });

    it('should return correct printNode with undefined op', () => {
      const extra = createMockExtra();
      const value = makeEAPSpan({op: undefined, description: 'Some description'});
      const node = new EapSpanNode(null, value, extra);

      expect(node.printNode()).toBe('unknown span - Some description');
    });
  });

  describe('matchById', () => {
    it('should match transactions by transaction ID', () => {
      const node = new EapSpanNode(
        null,
        makeEAPSpan({
          event_id: 'event-id',
          transaction_id: 'transaction-id',
          is_transaction: true,
          additional_attributes: {'transaction.span_id': 'transaction-span-id'},
        }),
        createMockExtra()
      );

      expect(node.matchById('event-id')).toBe(true);
      expect(node.matchById('transaction-id')).toBe(true);
      expect(node.matchById('transaction-span-id')).toBe(false);
      expect(node.matchById('unrelated-id')).toBe(false);
    });

    it('should not match non-transaction spans by transaction ID', () => {
      const node = new EapSpanNode(
        null,
        makeEAPSpan({
          event_id: 'span-id',
          transaction_id: 'transaction-id',
          is_transaction: false,
        }),
        createMockExtra()
      );

      expect(node.matchById('span-id')).toBe(true);
      expect(node.matchById('transaction-id')).toBe(false);
    });
  });

  describe('matchWithFreeText', () => {
    it('should match by operation', () => {
      const extra = createMockExtra();
      const value = makeEAPSpan({
        op: 'http.request',
        description: 'GET /api/users',
        name: 'request-name',
      });
      const node = new EapSpanNode(null, value, extra);

      expect(node.matchWithFreeText('http')).toBe(true);
      expect(node.matchWithFreeText('request')).toBe(true);
      expect(node.matchWithFreeText('nonexistent')).toBe(false);
    });

    it('should match by description', () => {
      const extra = createMockExtra();
      const value = makeEAPSpan({
        op: 'db.query',
        description: 'SELECT * FROM users',
        name: 'query-name',
      });
      const node = new EapSpanNode(null, value, extra);

      expect(node.matchWithFreeText('SELECT')).toBe(true);
      expect(node.matchWithFreeText('users')).toBe(true);
      expect(node.matchWithFreeText('FROM')).toBe(true);
      expect(node.matchWithFreeText('nonexistent')).toBe(false);
    });

    it('should match by name', () => {
      const extra = createMockExtra();
      const value = makeEAPSpan({
        op: 'custom.op',
        description: 'Custom description',
        name: 'custom-span-name',
      });
      const node = new EapSpanNode(null, value, extra);

      expect(node.matchWithFreeText('custom-span')).toBe(true);
      expect(node.matchWithFreeText('span-name')).toBe(true);
      expect(node.matchWithFreeText('nonexistent')).toBe(false);
    });

    it('should match by event ID', () => {
      const extra = createMockExtra();
      const value = makeEAPSpan({event_id: 'test-event-id-123', op: 'http.request'});
      const node = new EapSpanNode(null, value, extra);

      expect(node.matchWithFreeText('test-event-id-123')).toBe(true);
      expect(node.matchWithFreeText('different-id')).toBe(false);
    });

    it('should be case sensitive', () => {
      const extra = createMockExtra();
      const value = makeEAPSpan({op: 'HTTP.REQUEST', description: 'GET /API/USERS'});
      const node = new EapSpanNode(null, value, extra);

      expect(node.matchWithFreeText('HTTP')).toBe(true);
      expect(node.matchWithFreeText('http')).toBe(false);
      expect(node.matchWithFreeText('API')).toBe(true);
      expect(node.matchWithFreeText('api')).toBe(false);
    });
  });

  describe('reparenting behavior', () => {
    it('should handle span without parent transaction', () => {
      const extra = createMockExtra();
      const spanValue = makeEAPSpan({
        event_id: 'orphan-span',
        is_transaction: false,
        op: 'db.query',
      });

      const span = new EapSpanNode(null, spanValue, extra);

      // Should not throw and should have null parent
      expect(span.parent).toBeNull();
    });

    it('should handle nested transactions correctly', () => {
      const extra = createMockExtra();
      const rootTransactionValue = makeEAPSpan({
        event_id: 'root-transaction',
        is_transaction: true,
        op: 'http.server',
      });
      const nestedTransactionValue = makeEAPSpan({
        event_id: 'nested-transaction',
        is_transaction: true,
        op: 'rpc.call',
      });
      const spanValue = makeEAPSpan({
        event_id: 'nested-span',
        is_transaction: false,
        op: 'db.query',
      });

      const rootTransaction = new EapSpanNode(null, rootTransactionValue, extra);
      const nestedTransaction = new EapSpanNode(
        rootTransaction,
        nestedTransactionValue,
        extra
      );
      const span = new EapSpanNode(nestedTransaction, spanValue, extra);

      // Span should be under the nested transaction
      expect(span.parent).toBe(nestedTransaction);
      expect(nestedTransaction.parent).toBe(rootTransaction);
    });
  });

  describe('edge cases', () => {
    it('should handle empty ops breakdown', () => {
      const extra = createMockExtra();
      const value = makeEAPSpan({event_id: 'test-span', is_transaction: true});
      const node = new EapSpanNode(null, value, extra);

      expect(node.opsBreakdown).toEqual([]);
    });

    it('should handle empty children arrays', () => {
      const extra = createMockExtra();
      const value = makeEAPSpan({
        event_id: 'test-span',
        is_transaction: true,
        children: [],
      });
      const node = new EapSpanNode(null, value, extra);

      expect(node.children).toEqual([]);
      expect(node.directVisibleChildren).toEqual([]);
      expect(node.visibleChildren).toEqual([]);
    });
  });

  describe('resolveValueFromSearchKey', () => {
    it('should resolve duration aliases to span duration', () => {
      const extra = createMockExtra();
      const value = makeEAPSpan({
        event_id: 'test-span',
        is_transaction: false,
        start_timestamp: 1000,
        end_timestamp: 1500,
      });
      const node = new EapSpanNode(null, value, extra);

      expect(node.resolveValueFromSearchKey('duration')).toBe(500 * 1e3);
      expect(node.resolveValueFromSearchKey('span.duration')).toBe(500 * 1e3);
      expect(node.resolveValueFromSearchKey('span.total_time')).toBe(500 * 1e3);
    });

    it('should resolve span-prefixed keys to value properties', () => {
      const extra = createMockExtra();
      const value = makeEAPSpan({
        event_id: 'test-span',
        is_transaction: false,
        op: 'db.query',
        description: 'SELECT * FROM users',
      });
      const node = new EapSpanNode(null, value, extra);

      expect(node.resolveValueFromSearchKey('span.op')).toBe('db.query');
      expect(node.resolveValueFromSearchKey('span.description')).toBe(
        'SELECT * FROM users'
      );
    });

    it('should return null for unrecognized keys', () => {
      const extra = createMockExtra();
      const value = makeEAPSpan({event_id: 'test-span', is_transaction: false});
      const node = new EapSpanNode(null, value, extra);

      expect(node.resolveValueFromSearchKey('unknown.key')).toBeNull();
      expect(node.resolveValueFromSearchKey('transaction.duration')).toBeNull();
    });
  });

  describe('isColdStart', () => {
    it('is false when the attribute is missing', () => {
      const node = new EapSpanNode(
        null,
        makeEAPSpan({event_id: 'test'}),
        createMockExtra()
      );
      expect(node.isColdStart).toBe(false);
    });

    it.each([true, 'true', 1])('is true when faas.coldstart is %p', value => {
      const node = new EapSpanNode(
        null,
        makeEAPSpan({
          event_id: 'test',
          additional_attributes: {[FAAS_COLDSTART_ATTRIBUTE]: value},
        }),
        createMockExtra()
      );
      expect(node.isColdStart).toBe(true);
    });

    it('is false when faas.coldstart is false', () => {
      const node = new EapSpanNode(
        null,
        makeEAPSpan({
          event_id: 'test',
          additional_attributes: {[FAAS_COLDSTART_ATTRIBUTE]: false},
        }),
        createMockExtra()
      );
      expect(node.isColdStart).toBe(false);
    });
  });

  describe('hasHttpError', () => {
    it('should return false when additional_attributes is undefined', () => {
      const value = makeEAPSpan({event_id: 'test'});
      const node = new EapSpanNode(null, value, createMockExtra());
      expect(node.hasHttpError).toBe(false);
    });

    it('should return true when span.status is an error string', () => {
      const value = makeEAPSpan({
        event_id: 'test',
        additional_attributes: {'span.status': 'internal_error'},
      });
      const node = new EapSpanNode(null, value, createMockExtra());
      expect(node.hasHttpError).toBe(true);
    });

    it('should return false when span.status is a non-error string', () => {
      const value = makeEAPSpan({
        event_id: 'test',
        additional_attributes: {'span.status': 'ok'},
      });
      const node = new EapSpanNode(null, value, createMockExtra());
      expect(node.hasHttpError).toBe(false);
    });

    it('should return true when http.response.status_code >= 400', () => {
      const value = makeEAPSpan({
        event_id: 'test',
        additional_attributes: {'http.response.status_code': 503},
      });
      const node = new EapSpanNode(null, value, createMockExtra());
      expect(node.hasHttpError).toBe(true);
    });

    it('should return true when http.response.status_code is a string >= 400', () => {
      const value = makeEAPSpan({
        event_id: 'test',
        additional_attributes: {'http.response.status_code': '502'},
      });
      const node = new EapSpanNode(null, value, createMockExtra());
      expect(node.hasHttpError).toBe(true);
    });

    it('should return false when http.response.status_code is 0 and no span.status', () => {
      const value = makeEAPSpan({
        event_id: 'test',
        additional_attributes: {'http.response.status_code': 0},
      });
      const node = new EapSpanNode(null, value, createMockExtra());
      expect(node.hasHttpError).toBe(false);
    });

    it('should return true when http.response.status_code is 0 but span.status is an error', () => {
      const value = makeEAPSpan({
        event_id: 'test',
        additional_attributes: {
          'http.response.status_code': 0,
          'span.status': 'internal_error',
        },
      });
      const node = new EapSpanNode(null, value, createMockExtra());
      expect(node.hasHttpError).toBe(true);
    });
  });
});
