import {OrganizationFixture} from 'sentry-fixture/organization';

import {waitFor} from 'sentry-test/reactTestingLibrary';

import {TraceTree} from 'sentry/views/performance/traceDetails/traceModels/traceTree';
import {makeEAPSpan} from 'sentry/views/performance/traceDetails/traceModels/traceTreeTestUtils';

import {searchInTraceTreeTokens} from './traceSearchEvaluator';
import {parseTraceSearch} from './traceTokenConverter';

const search = (query: string, tree: TraceTree, cb: any) => {
  searchInTraceTreeTokens(tree, parseTraceSearch(query) as any, null, cb);
};
const organization = OrganizationFixture();

describe('TraceSearchEvaluator', () => {
  describe('eap span', () => {
    afterEach(() => {
      jest.restoreAllMocks();
    });

    it('text filter', async () => {
      const tree = TraceTree.FromTrace(
        [makeEAPSpan({op: 'db'}), makeEAPSpan({op: 'http'})],
        {replay: null, organization}
      );

      const cb = jest.fn();
      search('op:db', tree, cb);
      await waitFor(() => expect(cb).toHaveBeenCalled());
      expect(cb.mock.calls[0][0][1].size).toBe(1);
      expect(cb.mock.calls[0][0][0]).toEqual([{index: 1, value: tree.list[1]}]);
      expect(cb.mock.calls[0][0][2]).toBeNull();
    });

    it('text filter with prefix', async () => {
      const tree = TraceTree.FromTrace(
        [makeEAPSpan({op: 'db'}), makeEAPSpan({op: 'http'})],
        {replay: null, organization}
      );

      const cb = jest.fn();
      search('span.op:db', tree, cb);
      await waitFor(() => expect(cb).toHaveBeenCalled());
      expect(cb.mock.calls[0][0][1].size).toBe(1);
      expect(cb.mock.calls[0][0][0]).toEqual([{index: 1, value: tree.list[1]}]);
      expect(cb.mock.calls[0][0][2]).toBeNull();
    });

    it('span.duration (milliseconds)', async () => {
      const tree = TraceTree.FromTrace(
        [
          makeEAPSpan({start_timestamp: 0, end_timestamp: 1}),
          makeEAPSpan({start_timestamp: 0, end_timestamp: 0.5}),
        ],
        {replay: null, organization}
      );

      const cb = jest.fn();
      search('span.duration:>500ms', tree, cb);
      await waitFor(() => expect(cb).toHaveBeenCalled());
      expect(cb.mock.calls[0][0][1].size).toBe(1);
      expect(cb.mock.calls[0][0][0]).toEqual([{index: 1, value: tree.list[1]}]);
      expect(cb.mock.calls[0][0][2]).toBeNull();
    });

    it('span.duration (seconds)', async () => {
      const tree = TraceTree.FromTrace(
        [
          makeEAPSpan({start_timestamp: 0, end_timestamp: 1}),
          makeEAPSpan({start_timestamp: 0, end_timestamp: 0.5}),
        ],
        {replay: null, organization}
      );

      const cb = jest.fn();
      search('span.duration:>0.5s', tree, cb);
      await waitFor(() => expect(cb).toHaveBeenCalled());
      expect(cb.mock.calls[0][0][1].size).toBe(1);
      expect(cb.mock.calls[0][0][0]).toEqual([{index: 1, value: tree.list[1]}]);
      expect(cb.mock.calls[0][0][2]).toBeNull();
    });

    it('span.total_time', async () => {
      const tree = TraceTree.FromTrace(
        [
          makeEAPSpan({start_timestamp: 0, end_timestamp: 1}),
          makeEAPSpan({start_timestamp: 0, end_timestamp: 0.5}),
        ],
        {replay: null, organization}
      );

      const cb = jest.fn();
      search('span.total_time:>0.5s', tree, cb);
      await waitFor(() => expect(cb).toHaveBeenCalled());
      expect(cb.mock.calls[0][0][1].size).toBe(1);
      expect(cb.mock.calls[0][0][0]).toEqual([{index: 1, value: tree.list[1]}]);
      expect(cb.mock.calls[0][0][2]).toBeNull();
    });

    it('name filter', async () => {
      const tree = TraceTree.FromTrace(
        [makeEAPSpan({name: 'authentication'}), makeEAPSpan({name: 'database'})],
        {replay: null, organization}
      );

      const cb = jest.fn();
      search('name:authentication', tree, cb);
      await waitFor(() => expect(cb).toHaveBeenCalled());
      expect(cb.mock.calls[0][0][1].size).toBe(1);
      expect(cb.mock.calls[0][0][0]).toEqual([{index: 1, value: tree.list[1]}]);
      expect(cb.mock.calls[0][0][2]).toBeNull();
    });

    it('name filter with prefix', async () => {
      const tree = TraceTree.FromTrace(
        [makeEAPSpan({name: 'authentication'}), makeEAPSpan({name: 'database'})],
        {replay: null, organization}
      );

      const cb = jest.fn();
      search('span.name:authentication', tree, cb);
      await waitFor(() => expect(cb).toHaveBeenCalled());
      expect(cb.mock.calls[0][0][1].size).toBe(1);
      expect(cb.mock.calls[0][0][0]).toEqual([{index: 1, value: tree.list[1]}]);
      expect(cb.mock.calls[0][0][2]).toBeNull();
    });

    it('name free text search', async () => {
      const tree = TraceTree.FromTrace(
        [
          makeEAPSpan({name: 'user_authentication_service', op: 'http'}),
          makeEAPSpan({name: 'database_query', op: 'db'}),
        ],
        {replay: null, organization}
      );

      const cb = jest.fn();
      search('authentication', tree, cb);
      await waitFor(() => expect(cb).toHaveBeenCalled());
      expect(cb.mock.calls[0][0][1].size).toBe(1);
      expect(cb.mock.calls[0][0][0]).toEqual([{index: 1, value: tree.list[1]}]);
      expect(cb.mock.calls[0][0][2]).toBeNull();
    });

    it('AND query', async () => {
      const tree = TraceTree.FromTrace(
        [
          makeEAPSpan({op: 'db', name: 'query'}),
          makeEAPSpan({op: 'db', name: 'insert'}),
          makeEAPSpan({op: 'http', name: 'query'}),
        ],
        {replay: null, organization}
      );

      tree.build();
      const cb = jest.fn();
      search('op:db AND name:query', tree, cb);
      await waitFor(() => expect(cb).toHaveBeenCalled());

      expect(cb.mock.calls[0][0][0]).toEqual([{index: 1, value: tree.list[1]}]);
    });

    it('OR query', async () => {
      const tree = TraceTree.FromTrace(
        [makeEAPSpan({op: 'db'}), makeEAPSpan({op: 'http'}), makeEAPSpan({op: 'cache'})],
        {replay: null, organization}
      );

      tree.build();
      const cb = jest.fn();
      search('op:db OR op:http', tree, cb);
      await waitFor(() => expect(cb).toHaveBeenCalled());

      expect(cb.mock.calls[0][0][0]).toEqual([
        {index: 1, value: tree.list[1]},
        {index: 2, value: tree.list[2]},
      ]);
    });

    it('OR with AND respects precedence', async () => {
      const tree = TraceTree.FromTrace(
        [
          makeEAPSpan({op: 'db', name: 'query'}),
          makeEAPSpan({op: 'db', name: 'insert'}),
          makeEAPSpan({op: 'http', name: 'request'}),
        ],
        {replay: null, organization}
      );

      tree.build();
      const cb = jest.fn();
      search('op:db AND name:query OR op:http', tree, cb);
      await waitFor(() => expect(cb).toHaveBeenCalled());

      expect(cb.mock.calls[0][0][0]).toEqual([
        {index: 1, value: tree.list[1]},
        {index: 3, value: tree.list[3]},
      ]);
    });

    it('AND query on collapsed spans', async () => {
      const tree = TraceTree.FromTrace(
        [
          makeEAPSpan({
            is_transaction: true,
            op: 'http.server',
            children: [
              makeEAPSpan({op: 'db', name: 'insert'}),
              makeEAPSpan({op: 'db', name: 'query'}),
            ],
          }),
        ],
        {replay: null, organization}
      );

      tree.build();
      const cb = jest.fn();
      search('op:db AND name:query', tree, cb);
      await waitFor(() => expect(cb).toHaveBeenCalled());

      expect(tree.list).toHaveLength(4);
      expect(cb.mock.calls[0][0][0]).toEqual([{index: 3, value: tree.list[3]}]);
    });

    it('AND query when revealing matches takes longer than a frame', async () => {
      let now = 0;
      jest.spyOn(performance, 'now').mockImplementation(() => now);
      const enforceVisibility = TraceTree.EnforceVisibility;
      jest.spyOn(TraceTree, 'EnforceVisibility').mockImplementation((tree, node) => {
        now += 20;
        return enforceVisibility(tree, node);
      });

      const tree = TraceTree.FromTrace(
        [
          makeEAPSpan({op: 'db', name: 'query'}),
          makeEAPSpan({op: 'db', name: 'insert'}),
          makeEAPSpan({op: 'http', name: 'query'}),
        ],
        {replay: null, organization}
      );

      tree.build();
      const cb = jest.fn();
      search('op:db AND name:query', tree, cb);
      await waitFor(() => expect(cb).toHaveBeenCalled());

      expect(cb.mock.calls[0][0][0]).toEqual([{index: 1, value: tree.list[1]}]);
    });

    it.each(['', 'invalid_query:', 'OR', 'op:db AND'])(
      'invalid query %s',
      async query => {
        const tree = TraceTree.FromTrace([makeEAPSpan({op: 'db'})], {
          replay: null,
          organization,
        });
        const cb = jest.fn();

        search(query, tree, cb);
        await waitFor(() => expect(cb).toHaveBeenCalled());

        expect(cb.mock.calls[0][0][0]).toEqual([]);
        expect(cb.mock.calls[0][0][1].size).toBe(0);
        expect(cb.mock.calls[0][0][2]).toBeNull();
      }
    );
  });
});
