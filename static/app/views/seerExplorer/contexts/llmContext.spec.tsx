import type {ReactNode} from 'react';

import {render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';

import {LLMContextProvider, useLLMContext, useLLMContextRegistry} from './llmContext';
import type {LLMContextSnapshot} from './llmContextTypes';
import {registerLLMContext, useRegisterLLMContext} from './registerLLMContext';

/**
 * Test helper: ContextCapture
 *
 * Renders nothing but stores a reference to the getSnapshot function.
 * Since the context value is memoized (stable), this component only renders
 * once. However, getSnapshot() always reads stateRef.current (fresh), so
 * calling capturedRef.current() in waitFor gives live data.
 */
function makeContextCapture() {
  const ref: {current: ((componentOnly?: boolean) => LLMContextSnapshot) | null} = {
    current: null,
  };

  function ContextCapture() {
    const {getLLMContext} = useLLMContext();
    // oxlint-disable-next-line react/immutability
    ref.current = getLLMContext;
    return null;
  }

  function getSnapshot(componentOnly?: boolean): LLMContextSnapshot {
    if (!ref.current) {
      throw new Error('ContextCapture not mounted');
    }
    return ref.current(componentOnly);
  }

  return {ContextCapture, getSnapshot};
}

// Test fixtures

function DummyChart({label}: {label?: string}) {
  useLLMContext({label: label ?? 'chart'});
  return <div>{label ?? 'chart'}</div>;
}

function DummyWidget({title, children}: {children?: ReactNode; title?: string}) {
  useLLMContext({title: title ?? 'widget', type: 'timeseries', unit: 'ms'});
  return (
    <div>
      {title ?? 'widget'}
      {children}
    </div>
  );
}

function DummyDashboard({name, children}: {children?: ReactNode; name?: string}) {
  useLLMContext({name: name ?? 'dashboard'});
  return (
    <div>
      {name ?? 'dashboard'}
      {children}
    </div>
  );
}

const ContextChart = registerLLMContext('chart', DummyChart);
const ContextWidget = registerLLMContext('widget', DummyWidget);
const ContextDashboard = registerLLMContext('dashboard', DummyDashboard);

describe('LLMContextProvider — empty state', () => {
  it('returns an empty snapshot when no nodes are registered', async () => {
    const {ContextCapture, getSnapshot} = makeContextCapture();

    render(
      <LLMContextProvider>
        <ContextCapture />
      </LLMContextProvider>
    );

    await waitFor(() => {
      expect(getSnapshot().nodes).toEqual([]);
    });
  });
});

describe('LLMContextProvider — location', () => {
  it('reports route params even with no nodes registered', async () => {
    const {ContextCapture, getSnapshot} = makeContextCapture();

    render(
      <LLMContextProvider>
        <ContextCapture />
      </LLMContextProvider>,
      {
        initialRouterConfig: {
          route: '/issues/:groupId/',
          location: {pathname: '/issues/123/'},
        },
      }
    );

    // A snapshot with no registered nodes still carries location — that is the
    // point, since most routes register nothing.
    await waitFor(() => {
      expect(getSnapshot().nodes).toEqual([]);
      expect(getSnapshot().location?.params).toEqual({groupId: '123'});
    });
    expect(getSnapshot().location?.url).toBe(window.location.href);
  });

  it('reads the query string off window.location at snapshot time', async () => {
    const {ContextCapture, getSnapshot} = makeContextCapture();
    const {search} = window.location;
    window.history.replaceState(
      {},
      '',
      '/issues/123/?query=is%3Aunresolved&project=1&project=2'
    );

    try {
      render(
        <LLMContextProvider>
          <ContextCapture />
        </LLMContextProvider>
      );

      await waitFor(() => {
        expect(getSnapshot().location?.query).toEqual({
          query: 'is:unresolved',
          project: ['1', '2'],
        });
      });
    } finally {
      window.history.replaceState({}, '', search || '/');
    }
  });

  it('includes location on a component-scoped snapshot too', async () => {
    const {ContextCapture, getSnapshot} = makeContextCapture();

    render(
      <LLMContextProvider>
        <ContextWidget title="Error Rate">
          <ContextCapture />
        </ContextWidget>
      </LLMContextProvider>,
      {
        initialRouterConfig: {
          route: '/issues/:groupId/',
          location: {pathname: '/issues/456/'},
        },
      }
    );

    await waitFor(() => {
      expect(getSnapshot(true).location?.params).toEqual({groupId: '456'});
    });
  });

  it('does not re-render the provider when the route changes', async () => {
    let providerRenders = 0;
    function CountingChild() {
      providerRenders += 1;
      return null;
    }

    const {router} = render(
      <LLMContextProvider>
        <CountingChild />
      </LLMContextProvider>,
      {
        initialRouterConfig: {
          route: '/issues/:groupId/',
          location: {pathname: '/issues/1/'},
        },
      }
    );

    await waitFor(() => {
      expect(providerRenders).toBe(1);
    });

    router.navigate('/issues/2/');

    // The watcher re-renders, but it renders null and the provider's children
    // are untouched — so nothing below the provider re-renders.
    await waitFor(() => {
      expect(providerRenders).toBe(1);
    });
  });
});

describe('registerLLMContext — nesting', () => {
  it('nests Chart inside Widget inside Dashboard in the snapshot', async () => {
    const {ContextCapture, getSnapshot} = makeContextCapture();

    render(
      <LLMContextProvider>
        <ContextDashboard name="Backend Health">
          <ContextWidget title="Error Rate">
            <ContextChart label="p99" />
          </ContextWidget>
        </ContextDashboard>
        <ContextCapture />
      </LLMContextProvider>
    );

    // Wait for the cascade of registration effects to settle, then assert the
    // entire nested shape in one pass so the failure message shows the full tree.
    await waitFor(() => {
      expect(getSnapshot()).toEqual({
        version: expect.any(Number),
        location: expect.any(Object),
        nodes: [
          {
            nodeType: 'dashboard',
            priority: 0,
            data: {name: 'Backend Health'},
            children: [
              {
                nodeType: 'widget',
                priority: 0,
                data: {title: 'Error Rate', type: 'timeseries', unit: 'ms'},
                children: [
                  {nodeType: 'chart', priority: 0, data: {label: 'p99'}, children: []},
                ],
              },
            ],
          },
        ],
      });
    });
  });
});

describe('registerLLMContext — unmount cleanup', () => {
  it('removes the node from the tree when the component unmounts', async () => {
    const {ContextCapture, getSnapshot} = makeContextCapture();

    const {rerender} = render(
      <LLMContextProvider>
        <ContextWidget title="Removable" />
        <ContextCapture />
      </LLMContextProvider>
    );

    // Node should be present after mount
    await waitFor(() => {
      expect(getSnapshot().nodes).toHaveLength(1);
    });

    // Unmount the widget
    rerender(
      <LLMContextProvider>
        <ContextCapture />
      </LLMContextProvider>
    );

    // Node should be gone
    await waitFor(() => {
      expect(getSnapshot().nodes).toHaveLength(0);
    });
  });
});

describe('useLLMContext — data updates', () => {
  it('writes data into the node and updates it on re-render', async () => {
    const {ContextCapture, getSnapshot} = makeContextCapture();

    function Gauge({value}: {value: number}) {
      useLLMContext({value});
      return <div>{value}</div>;
    }
    const ContextGauge = registerLLMContext('widget', Gauge);

    const {rerender} = render(
      <LLMContextProvider>
        <ContextGauge value={1} />
        <ContextCapture />
      </LLMContextProvider>
    );

    // Initial data written after HOC registers and inner component re-renders
    await waitFor(() => {
      expect(getSnapshot().nodes[0]?.data).toEqual({value: 1});
    });

    // Update the prop
    rerender(
      <LLMContextProvider>
        <ContextGauge value={2} />
        <ContextCapture />
      </LLMContextProvider>
    );

    await waitFor(() => {
      expect(getSnapshot().nodes[0]?.data).toEqual({value: 2});
    });
  });

  it('handles non-object data types', async () => {
    const {ContextCapture, getSnapshot} = makeContextCapture();

    function Label({text}: {text: string}) {
      useLLMContext(text);
      return <div>{text}</div>;
    }
    const ContextLabel = registerLLMContext('widget', Label);

    render(
      <LLMContextProvider>
        <ContextLabel text="hello" />
        <ContextCapture />
      </LLMContextProvider>
    );

    await waitFor(() => {
      expect(getSnapshot().nodes[0]?.data).toBe('hello');
    });
  });

  it('handles array data', async () => {
    const {ContextCapture, getSnapshot} = makeContextCapture();

    function Tags({items}: {items: string[]}) {
      useLLMContext(items);
      return <div>{items.join(',')}</div>;
    }
    const ContextTags = registerLLMContext('widget', Tags);

    render(
      <LLMContextProvider>
        <ContextTags items={['a', 'b', 'c']} />
        <ContextCapture />
      </LLMContextProvider>
    );

    await waitFor(() => {
      expect(getSnapshot().nodes[0]?.data).toEqual(['a', 'b', 'c']);
    });
  });

  it('handles numeric data', async () => {
    const {ContextCapture, getSnapshot} = makeContextCapture();

    function Score({value}: {value: number}) {
      useLLMContext(value);
      return <div>{value}</div>;
    }
    const ContextScore = registerLLMContext('widget', Score);

    render(
      <LLMContextProvider>
        <ContextScore value={42} />
        <ContextCapture />
      </LLMContextProvider>
    );

    await waitFor(() => {
      expect(getSnapshot().nodes[0]?.data).toBe(42);
    });
  });
});

describe('registerLLMContext — trace node type', () => {
  it('registers a trace node and includes trace metadata in snapshot', async () => {
    const {ContextCapture, getSnapshot} = makeContextCapture();

    function DummyTrace() {
      useLLMContext({
        contextHint: 'Sentry trace detail page.',
        traceId: 'abc123',
        traceType: 'trace',
        activeTab: 'waterfall',
        shape: 'one_root',
        durationMs: 1500,
        nodeCount: 42,
        errors: 2,
        spanCount: 40,
        webVitals: [
          {type: 'lcp', label: 'LCP', value: 2500, unit: 'millisecond', poor: true},
        ],
        topLevelNodes: [
          {
            op: 'http.server',
            description: 'GET /api/users',
            durationMs: 1200,
            projectSlug: 'backend',
          },
        ],
      });
      return <div>trace</div>;
    }
    const ContextTrace = registerLLMContext('trace', DummyTrace);

    render(
      <LLMContextProvider>
        <ContextTrace />
        <ContextCapture />
      </LLMContextProvider>
    );

    await waitFor(() => {
      const snapshot = getSnapshot();
      expect(snapshot.nodes).toHaveLength(1);
      expect(snapshot.nodes[0]?.nodeType).toBe('trace');
      const data = snapshot.nodes[0]?.data as Record<string, unknown>;
      expect(data.traceId).toBe('abc123');
      expect(data.traceType).toBe('trace');
      expect(data.activeTab).toBe('waterfall');
      expect(data.shape).toBe('one_root');
      expect(data.durationMs).toBe(1500);
      expect(data.errors).toBe(2);
      expect(data.webVitals).toHaveLength(1);
      expect(data.topLevelNodes).toHaveLength(1);
    });
  });
});

describe('registerLLMContext — traces-explorer node type', () => {
  it('registers a traces-explorer node with search and tab metadata', async () => {
    const {ContextCapture, getSnapshot} = makeContextCapture();

    function DummyTracesExplorer() {
      useLLMContext({
        contextHint: 'Sentry traces explorer page.',
        searchQuery: 'span.description is /api/users',
        activeTab: 'span',
        visualizes: ['count(spans)'],
        groupBys: ['span.op'],
        sortBys: ['-timestamp'],
      });
      return <div>traces explorer</div>;
    }
    const ContextTracesExplorer = registerLLMContext(
      'traces-explorer',
      DummyTracesExplorer
    );

    render(
      <LLMContextProvider>
        <ContextTracesExplorer />
        <ContextCapture />
      </LLMContextProvider>
    );

    await waitFor(() => {
      const snapshot = getSnapshot();
      expect(snapshot.nodes).toHaveLength(1);
      expect(snapshot.nodes[0]?.nodeType).toBe('traces-explorer');
      const data = snapshot.nodes[0]?.data as Record<string, unknown>;
      expect(data.searchQuery).toBe('span.description is /api/users');
      expect(data.activeTab).toBe('span');
      expect(data.visualizes).toEqual(['count(spans)']);
      expect(data.groupBys).toEqual(['span.op']);
      expect(data.sortBys).toEqual(['-timestamp']);
    });
  });
});

describe('getLLMContext — full tree vs componentOnly', () => {
  it('getLLMContext() returns full tree including sibling branches', async () => {
    const {ContextCapture, getSnapshot} = makeContextCapture();

    function Widget1() {
      useLLMContext({id: 'w1'});
      return <div>w1</div>;
    }
    function Widget2() {
      useLLMContext({id: 'w2'});
      return <div>w2</div>;
    }
    const CW1 = registerLLMContext('widget', Widget1);
    const CW2 = registerLLMContext('widget', Widget2);

    render(
      <LLMContextProvider>
        <CW1 />
        <CW2 />
        <ContextCapture />
      </LLMContextProvider>
    );

    await waitFor(() => {
      const snapshot = getSnapshot();
      expect(snapshot.nodes).toHaveLength(2);
      const types = snapshot.nodes.map(n => n.nodeType);
      expect(types).toEqual(['widget', 'widget']);
    });
  });

  it('getLLMContext(true) returns only the current component subtree', async () => {
    // We need a capture inside the dashboard to test componentOnly
    const innerRef: {current: ((c?: boolean) => LLMContextSnapshot) | null} = {
      current: null,
    };

    function DashboardWithCapture({name}: {name: string}) {
      useLLMContext({name});
      const {getLLMContext} = useLLMContext();
      // oxlint-disable-next-line react/immutability
      innerRef.current = getLLMContext;
      return (
        <div>
          <ContextWidget title="inner-widget" />
        </div>
      );
    }
    const ContextDashboardWithCapture = registerLLMContext(
      'dashboard',
      DashboardWithCapture
    );

    function SiblingDashboard() {
      useLLMContext({name: 'sibling'});
      return <div>sibling</div>;
    }
    const ContextSiblingDashboard = registerLLMContext('dashboard', SiblingDashboard);

    render(
      <LLMContextProvider>
        <ContextDashboardWithCapture name="main" />
        <ContextSiblingDashboard />
      </LLMContextProvider>
    );

    // componentOnly snapshot should contain only the dashboard + its inner widget,
    // not the sibling dashboard
    await waitFor(() => {
      if (!innerRef.current) {
        throw new Error('not mounted');
      }
      const snapshot = innerRef.current(true); // componentOnly
      expect(snapshot.nodes).toHaveLength(1);
      expect(snapshot.nodes[0]?.nodeType).toBe('dashboard');
      expect(snapshot.nodes[0]?.children).toHaveLength(1);
      expect(snapshot.nodes[0]?.children[0]?.nodeType).toBe('widget');
    });
  });
});

describe('useRegisterLLMContext and setNodeExcluded', () => {
  function Selection({count}: {count: number}) {
    const {setNodeExcluded} = useLLMContextRegistry();
    const nodeId = useRegisterLLMContext('selection', count ? {count} : undefined);
    return nodeId ? (
      <button onClick={() => setNodeExcluded(nodeId, true)}>exclude</button>
    ) : null;
  }

  it('registers under the nearest node only while it has data, and leaves an excluded node out', async () => {
    const {ContextCapture, getSnapshot} = makeContextCapture();
    const {rerender} = render(
      <LLMContextProvider>
        <ContextDashboard>
          <Selection count={0} />
        </ContextDashboard>
        <ContextCapture />
      </LLMContextProvider>
    );
    await waitFor(() => expect(getSnapshot().nodes).toHaveLength(1));
    expect(getSnapshot().nodes[0]?.children).toEqual([]);

    rerender(
      <LLMContextProvider>
        <ContextDashboard>
          <Selection count={2} />
        </ContextDashboard>
        <ContextCapture />
      </LLMContextProvider>
    );
    await waitFor(() =>
      expect(getSnapshot().nodes[0]?.children).toEqual([
        expect.objectContaining({nodeType: 'selection', data: {count: 2}}),
      ])
    );

    await userEvent.click(screen.getByRole('button', {name: 'exclude'}));
    expect(getSnapshot().nodes[0]?.children).toEqual([]);
  });
});
