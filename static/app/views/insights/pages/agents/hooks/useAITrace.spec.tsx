import {renderHookWithProviders, waitFor} from 'sentry-test/reactTestingLibrary';

import {makeEAPSpan} from 'sentry/views/performance/traceDetails/traceModels/traceTreeTestUtils';

import {useAITrace} from './useAITrace';

function mockTrace(traceSlug: string, spanId: string) {
  MockApiClient.addMockResponse({
    url: `/organizations/org-slug/trace/${traceSlug}/`,
    body: [
      makeEAPSpan({
        event_id: `${spanId}-root`,
        is_transaction: true,
        children: [
          makeEAPSpan({
            event_id: spanId,
            additional_attributes: {'gen_ai.operation.type': 'ai_client'},
          }),
        ],
      }),
    ],
  });
}

describe('useAITrace', () => {
  beforeEach(() => {
    MockApiClient.clearMockResponses();
  });

  it('returns only the AI spans of the trace', async () => {
    mockTrace('trace-a', 'span-a');

    const {result} = renderHookWithProviders(useAITrace, {initialProps: 'trace-a'});
    expect(result.current).toEqual({nodes: [], isLoading: true, error: false});

    await waitFor(() => expect(result.current.isLoading).toBe(false));
    expect(result.current.nodes.map(node => node.id)).toEqual(['span-a']);
    expect(result.current.error).toBe(false);
  });

  it('never returns the nodes of the previous trace', async () => {
    mockTrace('trace-a', 'span-a');
    mockTrace('trace-b', 'span-b');

    const renders: Array<{spanIds: string[]; traceSlug: string}> = [];
    const {result, rerender} = renderHookWithProviders(
      (traceSlug: string) => {
        const trace = useAITrace(traceSlug);
        renders.push({traceSlug, spanIds: trace.nodes.map(node => node.id)});
        return trace;
      },
      {initialProps: 'trace-a'}
    );
    await waitFor(() => expect(result.current.nodes).toHaveLength(1));

    rerender('trace-b');
    await waitFor(() => expect(result.current.nodes[0]?.id).toBe('span-b'));

    expect(renders).not.toContainEqual({traceSlug: 'trace-b', spanIds: ['span-a']});
  });

  it('reports an error when the trace fails to load', async () => {
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/trace/trace-a/',
      statusCode: 500,
    });

    const {result} = renderHookWithProviders(useAITrace, {initialProps: 'trace-a'});

    await waitFor(() => expect(result.current.error).toBe(true));
    expect(result.current).toEqual({nodes: [], isLoading: false, error: true});
  });
});
