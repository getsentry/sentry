import {OrganizationFixture} from 'sentry-fixture/organization';

import {TraceTree} from './traceTree';
import {makeEAPSpan, makeEAPTrace} from './traceTreeTestUtils';

const organization = OrganizationFixture();
const start = new Date('2024-02-29T00:00:00Z').getTime() / 1e3;
const traceMetadata = {replay: null, organization};
const ssrEAPTrace = makeEAPTrace([
  makeEAPSpan({
    event_id: '000',
    op: 'http.server',
    start_timestamp: start,
    end_timestamp: start + 2,
    is_transaction: true,
    children: [
      makeEAPSpan({
        event_id: '001',
        op: 'pageload',
        start_timestamp: start,
        end_timestamp: start + 2,
        is_transaction: true,
        parent_span_id: '000',
        children: [
          makeEAPSpan({
            op: 'tls.connect',
            start_timestamp: start,
            end_timestamp: start + 2,
          }),
          makeEAPSpan({
            op: 'browser.request',
            description: 'browser',
            start_timestamp: start,
            end_timestamp: start + 2,
          }),
        ],
      }),
    ],
  }),
]);

function makeServerHandler(id: string, pageloadId: string) {
  return makeEAPSpan({
    event_id: id,
    op: 'http.server',
    start_timestamp: start + 2,
    end_timestamp: start + 3,
    is_transaction: true,
    parent_span_id: 'middleware',
    children: [
      makeEAPSpan({
        event_id: pageloadId,
        op: 'pageload',
        start_timestamp: start,
        end_timestamp: start + 4,
        is_transaction: true,
        parent_span_id: id,
        children: [
          makeEAPSpan({
            event_id: `${pageloadId}-request`,
            op: 'browser.request',
            description: 'browser',
            start_timestamp: start,
            end_timestamp: start + 3,
          }),
        ],
      }),
    ],
  });
}

function makeMiddlewareTrace(serverHandlers: TraceTree.EAPSpan[]) {
  return makeEAPTrace([
    makeEAPSpan({
      event_id: 'middleware',
      op: 'middleware',
      start_timestamp: start + 1,
      end_timestamp: start + 2,
      is_transaction: true,
      parent_span_id: null,
      children: [
        makeEAPSpan({
          event_id: 'middleware-execute',
          op: 'middleware',
          description: 'execute',
          start_timestamp: start + 1,
          end_timestamp: start + 2,
          parent_span_id: 'middleware',
        }),
        ...serverHandlers,
      ],
    }),
  ]);
}

describe('server side rendering', () => {
  describe('eap traces', () => {
    it('reparents pageload transaction as parent of server handler', () => {
      const tree = TraceTree.FromTrace(ssrEAPTrace, traceMetadata);

      const pageload = tree.root.children[0]!.children[0]!;
      const serverHandler = pageload.children[0]!;

      expect(serverHandler.parent).toBe(pageload);
      expect(pageload.parent).toBe(tree.root.children[0]);
      expect(tree.build().serialize()).toMatchSnapshot();
    });

    it('reparents server handler under browser request span', () => {
      const tree = TraceTree.FromTrace(ssrEAPTrace, traceMetadata);

      const pageload = tree.root.children[0]!.children[0]!;
      pageload.expand(true, tree);

      expect(tree.build().serialize()).toMatchSnapshot();
    });

    it('reparents server handler under browser request span on expand all', () => {
      const tree = TraceTree.FromTrace(ssrEAPTrace, traceMetadata).build();

      const pageload = tree.root.children[0]!.children[0]!;
      const serverHandler = pageload.children.find(c => c.op === 'http.server')!;
      TraceTree.ExpandAll(tree);

      expect(serverHandler.parent?.op).toBe('browser.request');
    });

    it('does not reparent server handler on collapse all', () => {
      const tree = TraceTree.FromTrace(ssrEAPTrace, traceMetadata).build();

      const pageload = tree.root.children[0]!.children[0]!;
      const serverHandler = pageload.children.find(c => c.op === 'http.server')!;
      TraceTree.CollapseAll(tree);

      expect(serverHandler.parent).toBe(pageload);
    });
  });

  describe('with a middleware', () => {
    const trace = makeMiddlewareTrace([makeServerHandler('server', 'pageload')]);

    it('moves the pageload above the middleware', () => {
      const tree = TraceTree.FromTrace(trace, traceMetadata);

      expect(tree.build().serialize()).toMatchInlineSnapshot(`
        "
        eap trace root
          pageload - span.description (eap-transaction)
            middleware - span.description (eap-transaction)
              http.server - span.description (eap-transaction)
        "
      `);
    });

    it.each([
      [
        'expanding the pageload',
        (tree: TraceTree) => tree.root.children[0]!.children[0]!.expand(true, tree),
      ],
      ['expand all', (tree: TraceTree) => TraceTree.ExpandAll(tree)],
    ])('moves the middleware under the browser request on %s', (_, expand) => {
      const tree = TraceTree.FromTrace(trace, traceMetadata).build();
      const find = (id: string) => tree.root.findChild(n => n.id === id)!;
      expand(tree);

      expect(find('middleware').parent).toBe(find('pageload-request'));
      expect(find('server').parent).toBe(find('middleware'));
      expect(tree.list).toContain(find('server'));
      expect(new Set(tree.list).size).toBe(tree.list.length);
    });

    it('marks the server handler, so the pageload details can link to it', () => {
      const tree = TraceTree.FromTrace(trace, traceMetadata);

      expect(tree.root.findChild(n => n.id === 'server')!.reparent_reason).toBe(
        'pageload server handler'
      );
    });

    it('uses the pageload for the trace title', () => {
      const tree = TraceTree.FromTrace(trace, traceMetadata).build();

      expect(tree.findRepresentativeTraceNode({logs: undefined})?.event).toBe(
        tree.root.findChild(n => n.op === 'pageload')
      );
    });

    it('keeps the middleware on top when it has several pageloads', () => {
      const tree = TraceTree.FromTrace(
        makeMiddlewareTrace([
          makeServerHandler('server-1', 'pageload-1'),
          makeServerHandler('server-2', 'pageload-2'),
        ]),
        traceMetadata
      );

      expect(tree.build().serialize()).toMatchInlineSnapshot(`
        "
        eap trace root
          middleware - span.description (eap-transaction)
            pageload - span.description (eap-transaction)
              http.server - span.description (eap-transaction)
            pageload - span.description (eap-transaction)
              http.server - span.description (eap-transaction)
        "
      `);
    });
  });
});
