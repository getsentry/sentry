import {useLayoutEffect} from 'react';
import {useLocation} from 'react-router';
import * as Sentry from '@sentry/react';
import MockDate from 'mockdate';
import {GroupFixture} from 'sentry-fixture/group';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {ProjectFixture} from 'sentry-fixture/project';

import {
  act,
  render,
  screen,
  userEvent,
  waitFor,
  within,
  type RouterConfig,
} from 'sentry-test/reactTestingLibrary';
import {setWindowLocation} from 'sentry-test/utils';

import {PageFiltersStore} from 'sentry/components/pageFilters/store';
import {ProjectsStore} from 'sentry/stores/projectsStore';

import {makeEAPError, makeEAPSpan, makeEAPTrace} from './traceModels/traceTreeTestUtils';
import TraceView from './index';

const originalResizeObserver = globalThis.ResizeObserver;

class MockResizeObserver {
  callback: ResizeObserverCallback;
  constructor(callback: ResizeObserverCallback) {
    this.callback = callback;
  }

  unobserve(_element: HTMLElement) {
    return;
  }

  observe(element: HTMLElement) {
    setTimeout(() => {
      this.callback(
        [
          {
            target: element,
            contentRect: new DOMRect(0, 0, 1000, 24 * 20 - 1),
            borderBoxSize: [],
            contentBoxSize: [],
            devicePixelContentBoxSize: [],
          },
        ],
        this
      );
    }, 0);
  }
  disconnect() {}
}

type ResponseType = Parameters<typeof MockApiClient.addMockResponse>[0];

function mockQueryString(queryString: `?${string}` | '') {
  setWindowLocation(
    `http://localhost/organizations/org-slug/performance/trace/trace-id/${queryString}`
  );
  expect(window.location.search).toBe(queryString);
}

function mockTraceResponse(resp?: Partial<ResponseType>) {
  MockApiClient.addMockResponse({
    url: '/organizations/org-slug/trace/trace-id/',
    method: 'GET',
    asyncDelay: 1,
    ...(resp ?? {body: {}}),
  });
}

function mockPerformanceSubscriptionDetailsResponse(resp?: Partial<ResponseType>) {
  MockApiClient.addMockResponse({
    url: '/customers/org-slug/',
    method: 'GET',
    asyncDelay: 1,
    ...(resp ?? {body: {}}),
  });
}

function mockTraceMetaResponse(resp?: Partial<ResponseType>) {
  MockApiClient.addMockResponse({
    url: '/organizations/org-slug/trace-meta/trace-id/',
    method: 'GET',
    asyncDelay: 1,
    ...(resp ?? {
      body: {
        errorsCount: 0,
        logsCount: 0,
        metricsCount: 0,
        performanceIssuesCount: 0,
        spansCount: 200,
        spansCountMap: {},
        uptimeCount: 0,
      },
    }),
  });
}

function mockTraceTagsResponse(resp?: Partial<ResponseType>) {
  MockApiClient.addMockResponse({
    url: '/organizations/org-slug/events-facets/',
    method: 'GET',
    asyncDelay: 1,
    ...(resp ?? {body: []}),
  });
}

function mockProjectDetailsResponse(resp?: Partial<ResponseType>) {
  MockApiClient.addMockResponse({
    url: '/projects/org-slug//',
    method: 'GET',
    asyncDelay: 1,
    ...resp,
  });
}

function mockTraceRootFacets(resp?: Partial<ResponseType>) {
  MockApiClient.addMockResponse({
    url: '/organizations/org-slug/events-facets/',
    method: 'GET',
    asyncDelay: 1,
    body: {},
    ...resp,
  });
}

const initialRouterConfig: RouterConfig = {
  location: {pathname: '/organizations/org-slug/performance/trace/trace-id/', query: {}},
  route: '/organizations/:orgId/performance/trace/:traceSlug/',
};

function mockEventsResponse() {
  MockApiClient.addMockResponse({
    url: '/organizations/org-slug/events/',
    method: 'GET',
    body: {data: [], queries: []},
  });
}
const VISIBLE_TRACE_ROW_SELECTOR = '.TraceRow:not(.Hidden)';
const DRAWER_TABS_TEST_ID = 'trace-drawer-tab';
const DRAWER_TABS_PIN_BUTTON_TEST_ID = 'trace-drawer-tab-pin-button';

function setupEAPTraceView() {
  const start = 1;
  const trace = makeEAPTrace([
    makeEAPSpan({
      event_id: 'root-transaction',
      description: 'root transaction',
      is_transaction: true,
      start_timestamp: start,
      end_timestamp: start + 1,
    }),
    makeEAPSpan({
      event_id: 'second-transaction',
      description: 'second transaction',
      is_transaction: true,
      start_timestamp: start + 1,
      end_timestamp: start + 2,
    }),
    makeEAPSpan({
      event_id: 'third-transaction',
      description: 'third transaction',
      is_transaction: true,
      start_timestamp: start + 2,
      end_timestamp: start + 3,
    }),
  ]);

  mockPerformanceSubscriptionDetailsResponse();
  mockProjectDetailsResponse();
  mockTraceResponse({body: trace});
  mockTraceMetaResponse({
    body: {
      errorsCount: 0,
      logsCount: 0,
      metricsCount: 0,
      performanceIssuesCount: 0,
      spansCount: 3,
      spansCountMap: {},
      uptimeCount: 0,
    },
  });
  mockTraceRootFacets();
  mockEventsResponse();
  MockApiClient.addMockResponse({url: '/organizations/org-slug/logs/', body: {data: []}});
  MockApiClient.addMockResponse({url: '/organizations/org-slug/dashboards/', body: []});

  for (const itemId of ['root-transaction', 'second-transaction', 'third-transaction']) {
    MockApiClient.addMockResponse({
      url: `/projects/org-slug/project_slug/trace-items/${itemId}/`,
      body: {
        itemId,
        links: null,
        meta: {},
        timestamp: new Date(1e3 * start).toISOString(),
        attributes: [],
      },
    });
  }
}

describe('trace view', () => {
  beforeEach(() => {
    globalThis.ResizeObserver = MockResizeObserver;
    mockQueryString('');
    MockDate.reset();

    const project = ProjectFixture({
      slug: 'project_slug',
      id: '1',
      name: 'project_name',
      isMember: true,
    });

    ProjectsStore.loadInitialData([project]);

    PageFiltersStore.init();
    PageFiltersStore.onInitializeUrlState({
      projects: [parseInt(project.id, 10)],
      environments: [],
      datetime: {period: '14d', start: null, end: null, utc: null},
    });
  });
  afterEach(() => {
    mockQueryString('');
    globalThis.ResizeObserver = originalResizeObserver;
  });

  describe('attribute pinning', () => {
    afterEach(() => {
      jest.useRealTimers();
    });

    function SyncWindowLocation({children}: {children: React.ReactNode}) {
      const location = useLocation();
      useLayoutEffect(() => {
        // The memory router does not update the browser URL, which the waterfall's
        // debounced selection and zoom callbacks read when merging query parameters.
        setWindowLocation(
          `http://localhost${location.pathname}${location.search}${location.hash}`
        );
      }, [location]);
      return children;
    }

    function setupPinnedTrace() {
      jest
        .spyOn(HTMLElement.prototype, 'getBoundingClientRect')
        .mockReturnValue(new DOMRect(0, 0, 1000, 500));
      const start = Date.now() / 1000;
      const root = makeEAPSpan({
        event_id: 'pin-root',
        event_type: 'span',
        description: 'pinnable root',
        is_transaction: true,
        start_timestamp: start,
        end_timestamp: start + 1,
        children: [
          makeEAPSpan({
            event_id: 'pin-child',
            event_type: 'span',
            description: 'pinnable child',
            start_timestamp: start,
            end_timestamp: start + 0.5,
          }),
        ],
      });
      const organization = OrganizationFixture({features: []});
      mockPerformanceSubscriptionDetailsResponse();
      mockProjectDetailsResponse();
      mockTraceRootFacets();
      mockEventsResponse();
      const traceRequest = MockApiClient.addMockResponse({
        url: '/organizations/org-slug/trace/trace-id/',
        body: [root],
      });
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/trace-meta/trace-id/',
        body: {
          errorsCount: 0,
          logsCount: 0,
          metricsCount: 0,
          performanceIssuesCount: 0,
          spansCount: 2,
          spansCountMap: {},
        },
      });
      for (const itemId of ['pin-root', 'pin-child']) {
        MockApiClient.addMockResponse({
          url: `/projects/org-slug/project_slug/trace-items/${itemId}/`,
          body: {
            itemId,
            links: null,
            meta: {},
            timestamp: new Date(start * 1000).toISOString(),
            attributes: [
              {name: 'custom.region', type: 'str', value: 'drawer-region'},
              {name: 'tags[custom.size,number]', type: 'int', value: 0},
              {name: 'tags[custom.enabled,boolean]', type: 'bool', value: false},
            ],
          },
        });
      }
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/logs/',
        body: {data: []},
      });
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/dashboards/',
        body: [],
      });
      function renderTrace(query: Record<string, string> = {}) {
        mockQueryString(
          Object.keys(query).length ? `?${new URLSearchParams(query)}` : ''
        );
        return render(<TraceView />, {
          organization,
          additionalWrapper: SyncWindowLocation,
          initialRouterConfig: {
            ...initialRouterConfig,
            location: {
              pathname: '/organizations/org-slug/performance/trace/trace-id/',
              query,
            },
          },
        });
      }
      return {root, traceRequest, renderTrace};
    }

    async function openAttributeMenu(attribute: string) {
      const key = await screen.findByTestId(`tree-key-${attribute}`);
      const row = key.closest<HTMLElement>('[data-test-id="attribute-tree-row"]')!;
      await userEvent.click(
        within(row).getByRole('button', {name: 'Attribute Actions Menu'})
      );
    }

    function pinnedCell(description: string) {
      const waterfall = within(screen.getByTestId('trace-virtualized-list'));
      const row = waterfall.getByText(description).closest<HTMLElement>('.TraceRow')!;
      return within(row.querySelector<HTMLElement>('.TracePinnedAttributeCell')!);
    }

    it('shows loaded values and missing attributes while later pages are pending', async () => {
      const {renderTrace, root} = setupPinnedTrace();
      const unloadedChild = makeEAPSpan({
        event_id: 'unloaded-child',
        event_type: 'span',
        description: 'unloaded child',
        start_timestamp: root.start_timestamp,
        end_timestamp: root.end_timestamp,
      });
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/trace/trace-id/',
        body: [{...root, children: [...root.children, unloadedChild]}],
      });
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/events/',
        match: [
          MockApiClient.matchQuery({
            field: ['span_id', 'custom.region'],
            cursor: undefined,
          }),
        ],
        body: {
          data: [
            {span_id: root.event_id, 'custom.region': 'root-region'},
            {span_id: root.children[0]!.event_id, 'custom.region': null},
          ],
        },
        headers: {
          Link: '<https://sentry.io/api/0/organizations/org-slug/events/?cursor=0:100:0>; rel="next"; results="true"; cursor="0:100:0"',
        },
      });
      const nextPage = Promise.withResolvers<void>();
      const nextRequest = MockApiClient.addMockResponse({
        url: '/organizations/org-slug/events/',
        match: [MockApiClient.matchQuery({cursor: '0:100:0'})],
        asyncDelay: nextPage.promise,
        body: {data: [{span_id: unloadedChild.event_id, 'custom.region': 0}]},
      });
      renderTrace({pinnedAttribute: 'custom.region'});

      expect(await screen.findByText('root-region')).toBeInTheDocument();
      await waitFor(() => expect(nextRequest).toHaveBeenCalled());
      expect(
        pinnedCell('pinnable root').getByRole('button', {name: 'Copy attribute value'})
      ).toBeEnabled();
      expect(pinnedCell('pinnable child').getByText('—')).toBeInTheDocument();
      expect(
        pinnedCell('pinnable child').queryByTestId('loading-indicator')
      ).not.toBeInTheDocument();
      expect(
        pinnedCell('unloaded child').getByTestId('loading-indicator')
      ).toBeInTheDocument();

      act(() => nextPage.resolve());
      expect(await pinnedCell('unloaded child').findByText('0')).toBeInTheDocument();
    });

    it('keeps pinned values loaded when navigating from an error deep link', async () => {
      const {renderTrace, root} = setupPinnedTrace();
      const errors = [
        makeEAPError({
          event_id: '11111111111141118111111111111111',
          description: 'first selectable error',
          start_timestamp: root.start_timestamp + 0.25,
        }),
        makeEAPError({
          event_id: '22222222222242228222222222222222',
          description: 'second selectable error',
          start_timestamp: root.start_timestamp + 0.5,
        }),
      ];
      const traceRequest = MockApiClient.addMockResponse({
        url: '/organizations/org-slug/trace/trace-id/',
        body: [root, ...errors],
      });
      const attributeRequest = MockApiClient.addMockResponse({
        url: '/organizations/org-slug/events/',
        match: [MockApiClient.matchQuery({field: ['span_id', 'custom.region']})],
        asyncDelay: 100,
        body: {data: [{span_id: root.event_id, 'custom.region': 'waterfall-region'}]},
      });
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/issues/1/',
        body: GroupFixture(),
      });
      const query = {pinnedAttribute: 'custom.region', eventId: errors[0]!.event_id};
      const {router} = renderTrace(query);
      expect(await screen.findByText('waterfall-region')).toBeInTheDocument();
      const waterfall = within(screen.getByTestId('trace-virtualized-list'));

      for (const item of [root, ...errors, root]) {
        const description = waterfall.getByText(item.description!);
        // Deep links animate the waterfall before enabling pointer interaction.
        await waitFor(() =>
          expect(screen.getByTestId('trace-virtualized-list')).not.toHaveStyle({
            pointerEvents: 'none',
          })
        );
        await userEvent.click(description);
        await waitFor(() =>
          expect(router.location.query.node).toBe(`${item.event_type}-${item.event_id}`)
        );
        expect(attributeRequest).toHaveBeenCalledTimes(1);
        expect(waterfall.getByText('waterfall-region')).toBeInTheDocument();
      }

      expect(traceRequest).toHaveBeenCalledTimes(1);
      expect(attributeRequest.mock.calls[0]![1].query).toMatchObject({
        dataset: 'spans',
        field: ['span_id', 'custom.region'],
        query: 'trace:trace-id',
        project: -1,
        sampling: 'HIGHEST_ACCURACY',
      });
      expect(attributeRequest.mock.calls[0]![1].query).not.toHaveProperty('errorId');
    });

    it.each(['first', 'next'])(
      'keeps the trace usable and retries a failed %s events page',
      async failedPage => {
        const {renderTrace, root, traceRequest} = setupPinnedTrace();
        const firstPage = {
          url: '/organizations/org-slug/events/',
          match: [
            MockApiClient.matchQuery({
              field: ['span_id', 'custom.region'],
              cursor: undefined,
            }),
          ],
          body: {data: [{span_id: root.event_id, 'custom.region': 'root-region'}]},
          headers: {
            Link: '<https://sentry.io/api/0/organizations/org-slug/events/?cursor=0:100:0>; rel="next"; results="true"; cursor="0:100:0"',
          },
        };
        const nextPage = {
          url: '/organizations/org-slug/events/',
          match: [MockApiClient.matchQuery({cursor: '0:100:0'})],
          body: {
            data: [
              {span_id: root.children[0]!.event_id, 'custom.region': 'child-region'},
            ],
          },
        };
        MockApiClient.addMockResponse(firstPage);
        MockApiClient.addMockResponse(nextPage);
        const failedResponse = failedPage === 'first' ? firstPage : nextPage;
        const failedRequest = MockApiClient.addMockResponse({
          ...failedResponse,
          statusCode: 500,
        });
        const {router} = renderTrace({pinnedAttribute: 'custom.region'});

        expect(await screen.findByText('Could not load attribute')).toBeInTheDocument();
        expect(failedRequest).toHaveBeenCalledTimes(1);
        expect(pinnedCell('pinnable child').getByText('—')).toBeInTheDocument();
        if (failedPage === 'next') {
          expect(screen.getByText('root-region')).toBeInTheDocument();
          expect(
            pinnedCell('pinnable root').getByRole('button', {
              name: 'Copy attribute value',
            })
          ).toBeEnabled();
        }
        await userEvent.click(screen.getByText('pinnable root'));
        await waitFor(() => expect(router.location.query.node).toBe('span-pin-root'));

        const retry = Promise.withResolvers<void>();
        MockApiClient.addMockResponse({...failedResponse, asyncDelay: retry.promise});
        await userEvent.click(
          screen.getByRole('button', {name: 'Retry loading attribute'})
        );
        if (failedPage === 'next') {
          expect(screen.getByText('root-region')).toBeInTheDocument();
          expect(
            pinnedCell('pinnable root').getByRole('button', {
              name: 'Copy attribute value',
            })
          ).toBeEnabled();
        }
        act(() => retry.resolve());

        expect(await screen.findByText('child-region')).toBeInTheDocument();
        expect(screen.getByText('root-region')).toBeInTheDocument();
        expect(screen.queryByText('Could not load attribute')).not.toBeInTheDocument();
        expect(router.location.query.node).toBe('span-pin-root');
        expect(traceRequest).toHaveBeenCalledTimes(1);
      }
    );

    it('waits for the trace to load before showing a shared pin', async () => {
      const {renderTrace, root} = setupPinnedTrace();
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/trace/trace-id/',
        asyncDelay: 500,
        body: [root],
      });
      const attributeRequest = MockApiClient.addMockResponse({
        url: '/organizations/org-slug/events/',
        match: [MockApiClient.matchQuery({field: ['span_id', 'custom.region']})],
        body: {data: [{span_id: root.event_id, 'custom.region': 'waterfall-region'}]},
      });
      const {router} = renderTrace({pinnedAttribute: 'custom.region'});

      expect(await screen.findByText(/assembling the trace/i)).toBeInTheDocument();
      expect(
        screen.queryByRole('button', {name: 'Unpin attribute'})
      ).not.toBeInTheDocument();
      expect(
        screen.queryByRole('separator', {name: 'Resize tree and attribute columns'})
      ).not.toBeInTheDocument();
      expect(attributeRequest).not.toHaveBeenCalled();
      expect(router.location.query.pinnedAttribute).toBe('custom.region');

      expect(await screen.findByText('waterfall-region')).toBeInTheDocument();
      expect(screen.getByRole('button', {name: 'Unpin attribute'})).toBeInTheDocument();
      expect(attributeRequest).toHaveBeenCalledTimes(1);
      expect(router.location.query.pinnedAttribute).toBe('custom.region');
    });

    it('preserves pinned child values, selection and zoom when expanding an EAP parent', async () => {
      jest.useFakeTimers();
      const user = userEvent.setup({advanceTimers: jest.advanceTimersByTime});
      const {renderTrace, root, traceRequest} = setupPinnedTrace();
      const attributeRequest = MockApiClient.addMockResponse({
        url: '/organizations/org-slug/events/',
        match: [MockApiClient.matchQuery({field: ['span_id', 'custom.region']})],
        body: {
          data: [
            {span_id: root.event_id, 'custom.region': 'root-region'},
            ...root.children.map(child => ({
              span_id: child.event_id,
              'custom.region': 'child-region',
            })),
          ],
        },
      });
      const query = {pinnedAttribute: 'custom.region', fov: '100,500'};
      const {router} = renderTrace(query);
      expect(await screen.findByText('child-region')).toBeInTheDocument();
      const rootDescription = screen.getByText('pinnable root');
      await user.click(rootDescription);
      await waitFor(() => expect(router.location.query.node).toBe('span-pin-root'));
      const rootRow = rootDescription.closest<HTMLElement>('.TraceRow')!;
      const expandButton = within(rootRow).getByRole('button', {name: '1'});

      await user.click(expandButton);
      expect(screen.queryByText('child-region')).not.toBeInTheDocument();
      await user.click(expandButton);

      const childRow = (await screen.findByText('pinnable child')).closest<HTMLElement>(
        '.TraceRow'
      )!;
      expect(within(childRow).getByText('child-region')).toBeInTheDocument();
      expect(within(rootRow).getByText('root-region')).toBeInTheDocument();
      // Let the debounced field-of-view URL update finish before checking selection.
      await act(() => jest.advanceTimersByTimeAsync(1000));
      expect(router.location.query.node).toBe('span-pin-root');
      expect(router.location.query.fov).toBe('100,500');
      expect(router.location.query.pinnedAttribute).toBe('custom.region');
      expect(traceRequest).toHaveBeenCalledTimes(1);
      expect(attributeRequest).toHaveBeenCalledTimes(1);
    });

    it('pins, resizes, replaces and unpins an attribute from the drawer', async () => {
      const {renderTrace, root} = setupPinnedTrace();
      const regionRequest = MockApiClient.addMockResponse({
        url: '/organizations/org-slug/events/',
        match: [MockApiClient.matchQuery({field: ['span_id', 'custom.region']})],
        body: {data: [{span_id: root.event_id, 'custom.region': 'waterfall-region'}]},
      });
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/events/',
        match: [
          MockApiClient.matchQuery({field: ['span_id', 'tags[custom.size,number]']}),
        ],
        body: {data: [{span_id: root.event_id, 'tags[custom.size,number]': 0}]},
      });
      const {router} = renderTrace();
      await userEvent.click(await screen.findByText('pinnable root'));
      await waitFor(() => expect(router.location.query.node).toBe('span-pin-root'));
      const nodeBeforePin = router.location.query.node;
      await openAttributeMenu('custom.region');
      await userEvent.click(
        await screen.findByRole('menuitemradio', {name: 'Pin to waterfall'})
      );
      expect(await screen.findByText('waterfall-region')).toBeInTheDocument();
      expect(regionRequest).toHaveBeenCalledTimes(1);
      expect(router.location.query.pinnedAttribute).toBe('custom.region');
      expect(
        within(screen.getByTestId('tree-key-custom.region')).getByRole('img', {
          name: 'Pinned attribute',
        })
      ).toBeInTheDocument();
      expect(router.location.query.node).toEqual(nodeBeforePin);
      for (const name of [
        'Resize tree and attribute columns',
        'Resize attribute and timeline columns',
      ]) {
        const divider = screen.getByRole('separator', {name});
        const previousValue = Number(divider.getAttribute('aria-valuenow'));
        divider.focus();
        await userEvent.keyboard('{ArrowRight}');
        expect(Number(divider.getAttribute('aria-valuenow'))).toBeGreaterThan(
          previousValue
        );
      }
      await openAttributeMenu('tags[custom.size,number]');
      await userEvent.click(
        await screen.findByRole('menuitemradio', {name: 'Pin to waterfall'})
      );
      await waitFor(() =>
        expect(router.location.query.pinnedAttribute).toBe('tags[custom.size,number]')
      );
      await waitFor(() =>
        expect(screen.queryByText('waterfall-region')).not.toBeInTheDocument()
      );
      expect(
        within(screen.getByTestId('tree-key-custom.region')).queryByRole('img', {
          name: 'Pinned attribute',
        })
      ).not.toBeInTheDocument();
      expect(
        within(screen.getByTestId('tree-key-tags[custom.size,number]')).getByRole('img', {
          name: 'Pinned attribute',
        })
      ).toBeInTheDocument();
      expect(
        await screen.findByRole('button', {name: 'Copy attribute value'})
      ).toBeInTheDocument();
      await openAttributeMenu('tags[custom.size,number]');
      await userEvent.click(
        await screen.findByRole('menuitemradio', {name: 'Unpin from waterfall'})
      );
      expect(router.location.query.pinnedAttribute).toBeUndefined();
      expect(
        screen.queryByRole('img', {name: 'Pinned attribute'})
      ).not.toBeInTheDocument();
      expect(
        screen.queryByRole('separator', {name: 'Resize tree and attribute columns'})
      ).not.toBeInTheDocument();
      expect(router.location.query.node).toEqual(nodeBeforePin);
    });

    it.each([
      {attribute: 'tags[custom.size,number]', value: 0},
      {attribute: 'tags[custom.enabled,boolean]', value: false},
    ])(
      'preserves the typed key for $attribute when pinning and reloading',
      async ({attribute, value}) => {
        const {renderTrace, root} = setupPinnedTrace();
        const attributeRequest = MockApiClient.addMockResponse({
          url: '/organizations/org-slug/events/',
          match: [MockApiClient.matchQuery({field: ['span_id', attribute]})],
          body: {data: [{span_id: root.event_id, [attribute]: value}]},
        });
        const {router, unmount} = renderTrace();
        await userEvent.click(await screen.findByText('pinnable root'));
        await openAttributeMenu(attribute);
        await userEvent.click(
          await screen.findByRole('menuitemradio', {name: 'Pin to waterfall'})
        );
        expect(
          await within(screen.getByTestId('trace-virtualized-list')).findByText(
            String(value)
          )
        ).toBeInTheDocument();
        expect(router.location.query.pinnedAttribute).toBe(attribute);
        expect(attributeRequest).toHaveBeenCalledTimes(1);

        const query = {pinnedAttribute: attribute};
        unmount();
        renderTrace(query);
        expect(
          await within(screen.getByTestId('trace-virtualized-list')).findByText(
            String(value)
          )
        ).toBeInTheDocument();
      }
    );

    it.each([
      {
        name: 'spans 48 hours apart',
        offset: 0.25,
        duration: 0.5,
        childOffset: 172800,
        endOffset: 172801,
      },
      {
        name: 'a subsecond trace',
        offset: 0.25,
        duration: 0.5,
        childOffset: null,
        endOffset: 1,
      },
      {
        name: 'a zero-duration trace',
        offset: 0,
        duration: 0,
        childOffset: null,
        endOffset: 1,
      },
    ])(
      'queries the complete time range for $name',
      async ({offset, duration, childOffset, endOffset}) => {
        const {renderTrace, root} = setupPinnedTrace();
        const base = Math.floor(Date.now() / 1000) - 5 * 86400;
        const start = base + offset;
        const trace = {
          ...root,
          start_timestamp: start,
          end_timestamp: start + duration,
          children:
            childOffset === null
              ? []
              : [
                  makeEAPSpan({
                    event_id: 'late-child',
                    event_type: 'span',
                    description: 'late child',
                    start_timestamp: start + childOffset,
                    end_timestamp: start + childOffset + duration,
                  }),
                ],
        };
        const traceRequest = MockApiClient.addMockResponse({
          url: '/organizations/org-slug/trace/trace-id/',
          body: [trace],
        });
        const attributeRequest = MockApiClient.addMockResponse({
          url: '/organizations/org-slug/events/',
          match: [MockApiClient.matchQuery({field: ['span_id', 'custom.region']})],
          body: {
            data: [
              {span_id: trace.event_id, 'custom.region': 'root-region'},
              ...trace.children.map(child => ({
                span_id: child.event_id,
                'custom.region': 'late-region',
              })),
            ],
          },
        });
        // The original window is centered between the spans and includes both.
        // Reanchoring it to the first span would exclude the later one.
        const query = {
          pinnedAttribute: 'custom.region',
          timestamp: String(start + (childOffset ?? 0) / 2),
        };
        renderTrace(query);
        expect(await screen.findByText('root-region')).toBeInTheDocument();
        if (childOffset !== null) {
          expect(await screen.findByText('late-region')).toBeInTheDocument();
        }
        expect(attributeRequest).toHaveBeenCalledWith(
          expect.anything(),
          expect.objectContaining({
            query: expect.objectContaining({
              start: new Date(base * 1000).toISOString(),
              end: new Date((base + endOffset) * 1000).toISOString(),
            }),
          })
        );
        expect(attributeRequest.mock.calls[0]![1].query).not.toHaveProperty('timestamp');
        expect(attributeRequest.mock.calls[0]![1].query).not.toHaveProperty(
          'statsPeriod'
        );
        expect(traceRequest).toHaveBeenCalledTimes(1);
      }
    );

    it('loads pinned values for a trace found by the wider-range fallback', async () => {
      const {renderTrace, root} = setupPinnedTrace();
      const start = Math.floor(Date.now() / 1000) - 40 * 86400;
      const trace = {
        ...root,
        start_timestamp: start,
        end_timestamp: start + 1,
        children: [],
      };
      const initialRequest = MockApiClient.addMockResponse({
        url: '/organizations/org-slug/trace/trace-id/',
        match: [MockApiClient.matchQuery({statsPeriod: '14d'})],
        body: [],
      });
      const fallbackRequest = MockApiClient.addMockResponse({
        url: '/organizations/org-slug/trace/trace-id/',
        match: [MockApiClient.matchQuery({statsPeriod: '90d'})],
        body: [trace],
      });
      const attributeRequest = MockApiClient.addMockResponse({
        url: '/organizations/org-slug/events/',
        match: [MockApiClient.matchQuery({field: ['span_id', 'custom.region']})],
        body: {data: [{span_id: trace.event_id, 'custom.region': 'older-region'}]},
      });
      const query = {pinnedAttribute: 'custom.region', statsPeriod: '14d'};
      renderTrace(query);
      expect(await screen.findByText('older-region')).toBeInTheDocument();
      expect(initialRequest).toHaveBeenCalledTimes(1);
      expect(fallbackRequest).toHaveBeenCalledTimes(1);
      expect(attributeRequest).toHaveBeenCalledWith(
        expect.anything(),
        expect.objectContaining({
          query: expect.objectContaining({
            start: new Date(start * 1000).toISOString(),
            end: new Date((start + 2) * 1000).toISOString(),
          }),
        })
      );
      expect(attributeRequest.mock.calls[0]![1].query).not.toHaveProperty('timestamp');
      expect(attributeRequest.mock.calls[0]![1].query).not.toHaveProperty('statsPeriod');
    });

    it('loads URL pins and shows controls without feature flags', async () => {
      const {renderTrace, root} = setupPinnedTrace();
      const attributeRequest = MockApiClient.addMockResponse({
        url: '/organizations/org-slug/events/',
        match: [MockApiClient.matchQuery({field: ['span_id', 'custom.region']})],
        body: {data: [{span_id: root.event_id, 'custom.region': 'waterfall-region'}]},
      });
      renderTrace({pinnedAttribute: 'custom.region'});
      expect(await screen.findByText('waterfall-region')).toBeInTheDocument();
      await userEvent.click(await screen.findByText('pinnable root'));
      expect(await screen.findByText('drawer-region')).toBeInTheDocument();
      await openAttributeMenu('custom.region');
      expect(
        await screen.findByRole('menuitemradio', {
          name: 'Copy attribute value to clipboard',
        })
      ).toBeInTheDocument();
      expect(
        screen.queryByRole('menuitemradio', {name: 'Pin to waterfall'})
      ).not.toBeInTheDocument();
      expect(
        screen.getByRole('menuitemradio', {name: 'Unpin from waterfall'})
      ).toBeInTheDocument();
      expect(screen.getByRole('button', {name: 'Unpin attribute'})).toBeInTheDocument();
      expect(attributeRequest).toHaveBeenCalledTimes(1);
      await userEvent.keyboard('{Escape}');
    });
  });

  it('compresses inactive gaps by default and allows opting out without feature flags', async () => {
    localStorage.clear();
    jest
      .spyOn(HTMLElement.prototype, 'getBoundingClientRect')
      .mockReturnValue(new DOMRect(0, 0, 1000, 500));
    setupEAPTraceView();
    mockTraceResponse({
      body: makeEAPTrace([
        makeEAPSpan({
          event_id: 'root-transaction',
          description: 'root transaction',
          is_transaction: true,
          start_timestamp: 1,
          end_timestamp: 2,
        }),
        makeEAPSpan({
          event_id: 'second-transaction',
          description: 'second transaction',
          is_transaction: true,
          start_timestamp: 10,
          end_timestamp: 11,
        }),
      ]),
    });
    render(<TraceView />, {
      organization: OrganizationFixture({features: []}),
      initialRouterConfig,
    });

    const gapLabel = await screen.findByText('6.08s');
    await userEvent.hover(gapLabel);
    expect(await screen.findByText('Skipped 6.08s inactive period')).toBeInTheDocument();
    await userEvent.unhover(gapLabel);
    await userEvent.click(screen.getByRole('button', {name: 'Trace Preferences'}));
    const option = screen.getByRole('option', {name: 'Compressed Timeline'});
    expect(option).toHaveAttribute('aria-selected', 'true');
    await userEvent.click(option);
    await waitFor(() =>
      expect(screen.getByRole('option', {name: 'Compressed Timeline'})).toHaveAttribute(
        'aria-selected',
        'false'
      )
    );
    expect(screen.queryByText('6.08s')).not.toBeInTheDocument();
    await userEvent.keyboard('{Escape}');
    localStorage.clear();
  });

  it('renders loading state', async () => {
    mockPerformanceSubscriptionDetailsResponse();
    mockProjectDetailsResponse();

    mockTraceResponse({asyncDelay: 1000, body: []});
    mockTraceMetaResponse();
    mockTraceTagsResponse();
    mockEventsResponse();

    render(<TraceView />, {initialRouterConfig});
    expect(await screen.findByText(/assembling the trace/i)).toBeInTheDocument();
    expect(screen.queryByRole('button', {name: 'Expand All'})).not.toBeInTheDocument();
  });

  it('renders error state if trace fails to load', async () => {
    mockPerformanceSubscriptionDetailsResponse();
    mockProjectDetailsResponse();

    mockTraceResponse({statusCode: 404});
    mockTraceMetaResponse({statusCode: 404});
    mockTraceTagsResponse({statusCode: 404});
    mockEventsResponse();

    render(<TraceView />, {initialRouterConfig});
    expect(
      await screen.findByText(/Woof, we failed to load your trace/i)
    ).toBeInTheDocument();
  });

  it('renders too-many-spans error state when a large trace fails to load', async () => {
    mockPerformanceSubscriptionDetailsResponse();
    mockProjectDetailsResponse();

    mockTraceResponse({statusCode: 500});
    mockTraceMetaResponse({
      body: {
        errorsCount: 0,
        logsCount: 0,
        metricsCount: 0,
        performanceIssuesCount: 0,
        spansCount: 150_000,
        spansCountMap: {},
        uptimeCount: 0,
      },
    });
    mockTraceTagsResponse();
    mockEventsResponse();

    render(<TraceView />, {initialRouterConfig});
    expect(
      await screen.findByText(
        /This trace has 150K spans, which is likely too many to load/i
      )
    ).toBeInTheDocument();
  });

  it('renders empty state for successfully ingested trace', async () => {
    // set timestamp to 12 minutes ago
    const twelveMinutesAgoInSeconds = Math.floor(
      new Date(Date.now() - 12 * 60 * 1000).getTime() / 1000
    );

    mockPerformanceSubscriptionDetailsResponse();
    mockProjectDetailsResponse();

    mockTraceResponse({body: []});
    mockTraceMetaResponse();
    mockTraceTagsResponse();
    mockEventsResponse();

    mockQueryString(`?timestamp=${twelveMinutesAgoInSeconds.toString()}`);
    render(<TraceView />, {initialRouterConfig});
    expect(
      await screen.findByText(
        /We were unable to find any spans for this trace\. If you came here from Logs or Application Metrics/i
      )
    ).toBeInTheDocument();
  });

  it('renders empty state for yet to be ingested trace', async () => {
    // set timestamp to 1 minute ago
    const oneMinuteAgoInSeconds = Math.floor(
      new Date(Date.now() - 1 * 60 * 1000).getTime() / 1000
    );

    mockPerformanceSubscriptionDetailsResponse();
    mockProjectDetailsResponse();

    mockTraceResponse({body: []});
    mockTraceMetaResponse();
    mockTraceTagsResponse();
    mockEventsResponse();

    mockQueryString(`?timestamp=${oneMinuteAgoInSeconds.toString()}`);
    render(<TraceView />, {initialRouterConfig});
    expect(
      await screen.findByText(
        /We're still processing this trace. Please try refreshing after a minute/i
      )
    ).toBeInTheDocument();
  });

  it('reveals a hidden vital pill source node on click', async () => {
    const start = Date.now() / 1e3;
    const organization = OrganizationFixture();
    const vitalSpanDescription = 'standalone LCP span';

    mockPerformanceSubscriptionDetailsResponse();
    mockProjectDetailsResponse();
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/trace/trace-id/',
      body: makeEAPTrace([
        makeEAPSpan({
          event_id: 'root-transaction',
          op: 'pageload',
          description: 'root transaction',
          start_timestamp: start,
          end_timestamp: start + 2,
          is_transaction: true,
          additional_attributes: {'tags[performance.timeOrigin,number]': start},
          children: [
            makeEAPSpan({
              event_id: 'lcp-span',
              op: 'ui.webvital.lcp',
              description: vitalSpanDescription,
              start_timestamp: start + 0.5,
              end_timestamp: start + 0.6,
              measurements: {'measurements.lcp': 500},
            }),
          ],
        }),
        makeEAPSpan({
          event_id: 'second-transaction',
          op: 'http.server',
          description: 'second transaction',
          start_timestamp: start,
          end_timestamp: start + 1,
          is_transaction: true,
          children: Array.from({length: 100}, (_, index) =>
            makeEAPSpan({
              event_id: `second-transaction-span-${index}`,
              start_timestamp: start,
              end_timestamp: start + 0.1,
            })
          ),
        }),
        makeEAPSpan({
          event_id: 'third-transaction',
          op: 'http.server',
          description: 'third transaction',
          start_timestamp: start,
          end_timestamp: start + 1,
          is_transaction: true,
        }),
      ]),
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/trace-meta/trace-id/',
      body: {
        errorsCount: 0,
        logsCount: 0,
        metricsCount: 0,
        performanceIssuesCount: 0,
        spansCount: 104,
        spansCountMap: {},
      },
    });
    for (const itemId of ['root-transaction', 'lcp-span']) {
      MockApiClient.addMockResponse({
        url: `/projects/org-slug/project_slug/trace-items/${itemId}/`,
        body: {
          itemId,
          links: null,
          meta: {},
          timestamp: new Date(start * 1e3).toISOString(),
          attributes: [],
        },
      });
    }
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/logs/',
      body: {data: []},
    });
    MockApiClient.addMockResponse({url: '/organizations/org-slug/dashboards/', body: []});
    mockTraceRootFacets();
    mockEventsResponse();

    render(<TraceView />, {initialRouterConfig, organization});

    const rootTransaction = await screen.findByText('root transaction');
    expect(screen.queryByText(vitalSpanDescription)).not.toBeInTheDocument();

    await userEvent.click(rootTransaction);
    await userEvent.click(await screen.findByRole('button', {name: 'Close Drawer'}));
    await waitFor(() => {
      expect(screen.queryByTestId('trace-drawer-title')).not.toBeInTheDocument();
    });

    const vitalPill = (await screen.findAllByText('LCP')).find(element =>
      element.classList.contains('TraceIndicatorLabel')
    );
    expect(vitalPill).toBeDefined();

    await userEvent.click(vitalPill!);

    const vitalSpanRow = (await screen.findByText(vitalSpanDescription)).closest(
      VISIBLE_TRACE_ROW_SELECTOR
    );
    expect(vitalSpanRow).toHaveAttribute('tabindex', '0');
    expect(await screen.findByTestId('trace-drawer-title')).toHaveTextContent(
      'SpanID: lcp-span'
    );
  });

  it('marks cold start segments in the span drawer', async () => {
    const start = Date.now() / 1e3;

    mockPerformanceSubscriptionDetailsResponse();
    mockProjectDetailsResponse();
    const traceRequest = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/trace/trace-id/',
      body: makeEAPTrace([
        makeEAPSpan({
          event_id: 'cold-segment',
          op: 'http.server',
          description: 'cold segment',
          start_timestamp: start,
          end_timestamp: start + 1,
          is_transaction: true,
          additional_attributes: {'tags[faas.coldstart,boolean]': true},
        }),
        makeEAPSpan({
          event_id: 'warm-segment',
          op: 'http.server',
          description: 'warm segment',
          start_timestamp: start + 1,
          end_timestamp: start + 2,
          is_transaction: true,
          additional_attributes: {'tags[faas.coldstart,boolean]': false},
        }),
      ]),
    });
    mockTraceMetaResponse();
    mockTraceTagsResponse();
    mockTraceRootFacets();
    mockEventsResponse();
    for (const itemId of ['cold-segment', 'warm-segment']) {
      MockApiClient.addMockResponse({
        url: `/projects/org-slug/project_slug/trace-items/${itemId}/`,
        body: {
          itemId,
          links: null,
          meta: {},
          timestamp: new Date(start * 1e3).toISOString(),
          attributes: [],
        },
      });
    }

    MockApiClient.addMockResponse({url: '/organizations/org-slug/dashboards/', body: []});
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/logs/',
      body: {data: []},
    });

    render(<TraceView />, {initialRouterConfig});

    // The waterfall itself stays untouched
    await screen.findByText('cold segment');
    expect(screen.queryByText('Cold start')).not.toBeInTheDocument();

    await userEvent.click(screen.getByText('warm segment'));
    expect(await screen.findByTestId('trace-drawer-title')).toHaveTextContent(
      'SpanID: warm-segment'
    );
    expect(screen.queryByText('Cold start')).not.toBeInTheDocument();

    await userEvent.click(screen.getByText('cold segment'));
    expect(await screen.findByText('Cold start')).toBeInTheDocument();
    expect(traceRequest).toHaveBeenCalledWith(
      '/organizations/org-slug/trace/trace-id/',
      expect.objectContaining({
        query: expect.objectContaining({
          additional_attributes: expect.arrayContaining(['tags[faas.coldstart,boolean]']),
        }),
      })
    );
  });

  describe('EAP waterfall navigation', () => {
    function mockTransactionSummaryTrace({nested}: {nested: boolean}) {
      const transactions = [
        makeEAPSpan({
          event_id: 'second-transaction',
          description: 'second transaction',
          is_transaction: true,
          start_timestamp: 1,
          end_timestamp: 2,
          children: Array.from({length: 100}, (_, index) =>
            makeEAPSpan({
              description: `hidden span ${index}`,
              start_timestamp: 1,
              end_timestamp: 2,
            })
          ),
        }),
        makeEAPSpan({
          event_id: 'third-transaction',
          description: 'third transaction',
          is_transaction: true,
          start_timestamp: 3,
          end_timestamp: 4,
        }),
      ];
      mockTraceResponse({
        body: makeEAPTrace([
          makeEAPSpan({
            event_id: 'root-transaction',
            description: 'root transaction',
            is_transaction: true,
            start_timestamp: 1,
            end_timestamp: 4,
            children: nested
              ? [
                  makeEAPSpan({
                    description: 'intermediate span',
                    start_timestamp: 1,
                    end_timestamp: 4,
                    children: transactions,
                  }),
                ]
              : transactions,
          }),
        ]),
      });
    }

    it('expands the initial transaction overview into all spans with one click', async () => {
      setupEAPTraceView();
      mockTransactionSummaryTrace({nested: true});

      render(<TraceView />, {initialRouterConfig});

      const waterfall = within(await screen.findByTestId('trace-virtualized-list'));
      const root = await waterfall.findByText('root transaction');
      const rootRow = root.closest<HTMLElement>(VISIBLE_TRACE_ROW_SELECTOR)!;
      const rootButton = within(rootRow).getByRole('button', {name: '1'});
      expect(rootButton.querySelector('svg')).toHaveStyle('transform: rotate(90deg)');
      expect(waterfall.queryByText('intermediate span')).not.toBeInTheDocument();
      expect(waterfall.getByText('second transaction')).toBeInTheDocument();
      expect(waterfall.getByText('third transaction')).toBeInTheDocument();
      const secondRow = waterfall
        .getByText('second transaction')
        .closest<HTMLElement>(VISIBLE_TRACE_ROW_SELECTOR)!;
      expect(
        within(secondRow).getByRole('button', {name: '100'}).querySelector('svg')
      ).toHaveStyle('transform: rotate(90deg)');

      await userEvent.click(rootButton);

      expect(rootButton.querySelector('svg')).toHaveStyle('transform: rotate(180deg)');
      expect(rootButton).toHaveTextContent('1');
      expect(waterfall.getByText('intermediate span')).toBeInTheDocument();
      expect(waterfall.getByText('second transaction')).toBeInTheDocument();
      expect(waterfall.getByText('third transaction')).toBeInTheDocument();
      expect(waterfall.queryByText('hidden span 0')).not.toBeInTheDocument();
    });

    it('collapses the initial transaction overview with the left arrow key', async () => {
      setupEAPTraceView();
      mockTransactionSummaryTrace({nested: false});

      render(<TraceView />, {initialRouterConfig});

      const waterfall = within(await screen.findByTestId('trace-virtualized-list'));
      const root = await waterfall.findByText('root transaction');
      const rootRow = root.closest<HTMLElement>(VISIBLE_TRACE_ROW_SELECTOR)!;
      const rootButton = within(rootRow).getByRole('button', {name: '2'});
      expect(waterfall.getByText('second transaction')).toBeInTheDocument();

      await userEvent.click(rootRow);
      await userEvent.keyboard('{arrowleft}');

      expect(rootButton.querySelector('svg')).toHaveStyle('transform: rotate(90deg)');
      expect(rootButton).toHaveTextContent('2');
      expect(waterfall.queryByText('second transaction')).not.toBeInTheDocument();
      expect(waterfall.queryByText('third transaction')).not.toBeInTheDocument();
    });

    function mockExpandCollapseTrace() {
      setupEAPTraceView();
      mockTraceResponse({
        body: makeEAPTrace([
          makeEAPSpan({
            event_id: 'root-transaction',
            description: 'root transaction',
            is_transaction: true,
            start_timestamp: 1,
            end_timestamp: 4,
            children: [
              makeEAPSpan({
                event_id: 'second-transaction',
                description: 'second transaction',
                is_transaction: true,
                start_timestamp: 1,
                end_timestamp: 2,
                children: Array.from({length: 100}, (_, index) =>
                  makeEAPSpan({
                    description: `hidden span ${index}`,
                    start_timestamp: 1,
                    end_timestamp: 2,
                  })
                ),
              }),
              makeEAPSpan({
                event_id: 'third-transaction',
                description: 'third transaction',
                is_transaction: true,
                start_timestamp: 3,
                end_timestamp: 4,
              }),
            ],
          }),
        ]),
      });
    }

    it('expands and collapses every row from the toolbar', async () => {
      mockExpandCollapseTrace();

      render(<TraceView />, {initialRouterConfig});

      const waterfall = within(await screen.findByTestId('trace-virtualized-list'));
      expect(await waterfall.findByText('second transaction')).toBeInTheDocument();
      expect(waterfall.queryByText('hidden span 0')).not.toBeInTheDocument();

      await userEvent.click(screen.getByRole('button', {name: 'Expand All'}));

      expect(await waterfall.findByText('hidden span 0')).toBeInTheDocument();

      await userEvent.click(screen.getByRole('button', {name: 'Collapse All'}));

      expect(waterfall.getByText('root transaction')).toBeInTheDocument();
      expect(waterfall.queryByText('second transaction')).not.toBeInTheDocument();
      expect(waterfall.queryByText('third transaction')).not.toBeInTheDocument();
      expect(waterfall.queryByText('hidden span 0')).not.toBeInTheDocument();
    });

    it('disables expand and collapse all on traces with 100K or more spans', async () => {
      mockExpandCollapseTrace();
      mockTraceMetaResponse({
        body: {
          errorsCount: 0,
          logsCount: 0,
          metricsCount: 0,
          performanceIssuesCount: 0,
          spansCount: 100_000,
          spansCountMap: {},
          uptimeCount: 0,
        },
      });

      render(<TraceView />, {initialRouterConfig});

      const waterfall = within(await screen.findByTestId('trace-virtualized-list'));
      expect(await waterfall.findByText('second transaction')).toBeInTheDocument();

      const expandAll = await screen.findByRole('button', {name: 'Expand All'});
      expect(expandAll).toHaveAttribute('aria-disabled', 'true');
      expect(screen.getByRole('button', {name: 'Collapse All'})).toHaveAttribute(
        'aria-disabled',
        'true'
      );

      await userEvent.hover(expandAll);
      expect(
        await screen.findByText(
          'This trace has too many spans to expand or collapse all at once. Expand rows one at a time instead.'
        )
      ).toBeInTheDocument();

      await userEvent.click(expandAll);
      expect(waterfall.queryByText('hidden span 0')).not.toBeInTheDocument();
    });

    it('keeps rows collapsed when collapse all runs before a pending search finishes', async () => {
      mockExpandCollapseTrace();

      render(<TraceView />, {initialRouterConfig});

      const waterfall = within(await screen.findByTestId('trace-virtualized-list'));
      expect(await waterfall.findByText('second transaction')).toBeInTheDocument();

      await userEvent.type(screen.getByPlaceholderText('Search in trace'), 'transaction');
      const iterator = screen.getByTestId('trace-search-result-iterator');
      await waitFor(() => expect(iterator).toHaveTextContent('/3'));

      // Hold animation frames so the search that Expand All starts is still
      // pending when Collapse All runs.
      const frames = new Map<number, FrameRequestCallback>();
      let nextFrame = 1;
      const requestFrame = jest
        .spyOn(window, 'requestAnimationFrame')
        .mockImplementation(callback => {
          frames.set(nextFrame, callback);
          return nextFrame++;
        });
      const cancelFrame = jest
        .spyOn(window, 'cancelAnimationFrame')
        .mockImplementation(id => frames.delete(id));

      await userEvent.click(screen.getByRole('button', {name: 'Expand All'}));
      await userEvent.click(screen.getByRole('button', {name: 'Collapse All'}));

      requestFrame.mockRestore();
      cancelFrame.mockRestore();
      act(() => frames.forEach(callback => callback(performance.now())));

      expect(waterfall.queryByText('second transaction')).not.toBeInTheDocument();
      expect(iterator).toBeEmptyDOMElement();
    });

    it('moves the roving index to the first row when collapse all hides the focused row', async () => {
      mockExpandCollapseTrace();

      render(<TraceView />, {initialRouterConfig});

      const waterfall = within(await screen.findByTestId('trace-virtualized-list'));
      const secondTransaction = await waterfall.findByText('second transaction');
      await userEvent.click(secondTransaction);
      await waitFor(() =>
        expect(secondTransaction.closest('.TraceRow')).toHaveAttribute('tabindex', '0')
      );

      await userEvent.click(screen.getByRole('button', {name: 'Collapse All'}));

      expect(waterfall.queryByText('second transaction')).not.toBeInTheDocument();
      await waitFor(() =>
        expect(document.querySelector(VISIBLE_TRACE_ROW_SELECTOR)).toHaveAttribute(
          'tabindex',
          '0'
        )
      );
    });

    it('clears the search on collapse all', async () => {
      mockExpandCollapseTrace();

      render(<TraceView />, {initialRouterConfig});

      const waterfall = within(await screen.findByTestId('trace-virtualized-list'));
      expect(await waterfall.findByText('second transaction')).toBeInTheDocument();

      const searchInput = screen.getByPlaceholderText('Search in trace');
      await userEvent.type(searchInput, 'transaction');
      const iterator = screen.getByTestId('trace-search-result-iterator');
      await waitFor(() => expect(iterator).toHaveTextContent('/3'));

      await userEvent.click(screen.getByRole('button', {name: 'Expand All'}));
      await waitFor(() => expect(iterator).toHaveTextContent('/3'));

      await userEvent.click(screen.getByRole('button', {name: 'Collapse All'}));
      await waitFor(() => expect(searchInput).toHaveValue(''));
      expect(iterator).toBeEmptyDOMElement();
      expect(waterfall.queryByText('second transaction')).not.toBeInTheDocument();
    });

    it('hides nested transactions on collapse and restores their expansion states', async () => {
      setupEAPTraceView();
      mockTraceResponse({
        body: makeEAPTrace([
          makeEAPSpan({
            event_id: 'root-transaction',
            description: 'root transaction',
            is_transaction: true,
            start_timestamp: 1,
            end_timestamp: 4,
            children: [
              makeEAPSpan({
                event_id: 'second-transaction',
                description: 'second transaction',
                is_transaction: true,
                start_timestamp: 1,
                end_timestamp: 2,
                children: [
                  makeEAPSpan({
                    description: 'expanded grandchild',
                    start_timestamp: 1,
                    end_timestamp: 2,
                  }),
                ],
              }),
              makeEAPSpan({
                event_id: 'third-transaction',
                description: 'third transaction',
                is_transaction: true,
                start_timestamp: 3,
                end_timestamp: 4,
                children: [
                  makeEAPSpan({
                    description: 'collapsed grandchild',
                    start_timestamp: 3,
                    end_timestamp: 4,
                  }),
                ],
              }),
            ],
          }),
        ]),
      });

      render(<TraceView />, {initialRouterConfig});

      const waterfall = within(await screen.findByTestId('trace-virtualized-list'));
      const root = await waterfall.findByText('root transaction');
      const rootRow = root.closest<HTMLElement>(VISIBLE_TRACE_ROW_SELECTOR)!;
      const rootButton = within(rootRow).getByRole('button', {name: '2'});
      const thirdRow = waterfall
        .getByText('third transaction')
        .closest<HTMLElement>(VISIBLE_TRACE_ROW_SELECTOR)!;
      expect(waterfall.getByText('expanded grandchild')).toBeInTheDocument();
      expect(waterfall.getByText('collapsed grandchild')).toBeInTheDocument();
      await userEvent.click(within(thirdRow).getByRole('button', {name: '1'}));
      expect(waterfall.queryByText('collapsed grandchild')).not.toBeInTheDocument();

      await userEvent.click(rootButton);

      expect(waterfall.queryByText('expanded grandchild')).not.toBeInTheDocument();

      await userEvent.click(rootButton);

      expect(waterfall.getByText('expanded grandchild')).toBeInTheDocument();
      expect(waterfall.queryByText('collapsed grandchild')).not.toBeInTheDocument();
    });

    it('focuses the node from the eventId query parameter', async () => {
      mockQueryString('?eventId=second-transaction');
      setupEAPTraceView();

      render(<TraceView />, {initialRouterConfig});

      const secondTransaction = await screen.findByText('second transaction');
      const secondTransactionRow = secondTransaction.closest(VISIBLE_TRACE_ROW_SELECTOR);
      expect(secondTransactionRow).not.toBeNull();
      await waitFor(() => expect(secondTransactionRow).toHaveFocus());
    });

    it('moves between visible EAP rows with keyboard navigation', async () => {
      setupEAPTraceView();
      render(<TraceView />, {initialRouterConfig});

      const rootTransaction = await screen.findByText('root transaction');
      const rootTransactionRow = rootTransaction.closest(VISIBLE_TRACE_ROW_SELECTOR);
      const secondTransaction = screen.getByText('second transaction');
      const secondTransactionRow = secondTransaction.closest(VISIBLE_TRACE_ROW_SELECTOR);
      await userEvent.click(rootTransactionRow!);
      expect(rootTransactionRow).toHaveFocus();

      await userEvent.keyboard('{arrowdown}');
      await waitFor(() => expect(secondTransactionRow).toHaveFocus());
      await userEvent.keyboard('{arrowup}');
      await waitFor(() => expect(rootTransactionRow).toHaveFocus());
    });

    it('reveals a span linked within the already loaded trace', async () => {
      mockQueryString('?node=span-second-transaction');
      setupEAPTraceView();
      const {router} = render(<TraceView />, {initialRouterConfig});

      expect(await screen.findByTestId('trace-drawer-title')).toHaveTextContent(
        'SpanID: second-transaction'
      );
      await userEvent.click(screen.getByRole('button', {name: 'Close Drawer'}));
      await waitFor(() =>
        expect(screen.queryByTestId('trace-drawer-title')).not.toBeInTheDocument()
      );
      act(() =>
        router.navigate(
          '/organizations/org-slug/performance/trace/trace-id/?revealNode=span-third-transaction'
        )
      );

      expect(await screen.findByTestId('trace-drawer-title')).toHaveTextContent(
        'SpanID: third-transaction'
      );
      expect(
        within(screen.getByTestId('trace-virtualized-list'))
          .getByText('third transaction')
          .closest(VISIBLE_TRACE_ROW_SELECTOR)
      ).toHaveAttribute('tabindex', '0');
      expect(router.location.query).toEqual({node: 'span-third-transaction'});
    });

    it('warns when an EAP node from the URL cannot be found', async () => {
      mockQueryString('?eventId=does-not-exist');
      setupEAPTraceView();
      const warning = jest.spyOn(Sentry.logger, 'warn');

      render(<TraceView />, {initialRouterConfig});

      await screen.findByText('root transaction');
      await waitFor(() => {
        expect(warning).toHaveBeenCalledWith('Failed to scroll to node in trace tree');
      });
      expect(
        await screen.findByText('Could not find the selected span in this trace.')
      ).toBeInTheDocument();
      warning.mockRestore();
    });

    it('explains a missing span when the trace has more spans than were loaded', async () => {
      mockQueryString('?node=span-not-loaded');
      setupEAPTraceView();
      mockTraceMetaResponse({
        body: {
          errorsCount: 0,
          logsCount: 0,
          metricsCount: 0,
          performanceIssuesCount: 0,
          spansCount: 50_000,
          spansCountMap: {},
          uptimeCount: 0,
        },
      });

      render(<TraceView />, {initialRouterConfig});

      expect(
        await screen.findByText(
          'Could not find the selected span. This trace is too large to load all of its spans.'
        )
      ).toBeInTheDocument();
    });
  });

  describe('EAP drawer tabs', () => {
    it('replaces an unpinned tab and creates a new tab after pinning', async () => {
      setupEAPTraceView();
      render(<TraceView />, {initialRouterConfig});

      const secondTransaction = await screen.findByText('second transaction');
      await userEvent.click(secondTransaction.closest(VISIBLE_TRACE_ROW_SELECTOR)!);
      await waitFor(() => {
        expect(screen.queryAllByTestId(DRAWER_TABS_TEST_ID)).toHaveLength(1);
      });
      expect(screen.getByTestId(DRAWER_TABS_TEST_ID)).toHaveTextContent(
        'second transaction'
      );

      const thirdTransaction = await screen.findByText('third transaction');
      await userEvent.click(thirdTransaction.closest(VISIBLE_TRACE_ROW_SELECTOR)!);
      await waitFor(() => {
        expect(screen.queryAllByTestId(DRAWER_TABS_TEST_ID)).toHaveLength(1);
        expect(screen.getByTestId(DRAWER_TABS_TEST_ID)).toHaveTextContent(
          'third transaction'
        );
      });

      await userEvent.click(screen.getByTestId(DRAWER_TABS_PIN_BUTTON_TEST_ID));
      const rootTransaction = await screen.findByText('root transaction');
      await userEvent.click(rootTransaction.closest(VISIBLE_TRACE_ROW_SELECTOR)!);
      await waitFor(() => {
        expect(screen.queryAllByTestId(DRAWER_TABS_TEST_ID)).toHaveLength(2);
      });
    });
  });

  describe('clock drift correction', () => {
    const organization = OrganizationFixture({
      features: ['trace-waterfall-clock-drift-correction'],
    });

    beforeEach(() => {
      // Trace preferences persist in local storage, don't let a toggled preference leak
      localStorage.clear();
    });

    function mockClockDriftTrace({
      drift = true,
      nestedQuery = false,
    }: {drift?: boolean; nestedQuery?: boolean} = {}) {
      // Without drift, the server spans are recorded inside the browser request
      const serverOffset = drift ? 0 : 2.1;
      mockPerformanceSubscriptionDetailsResponse();
      mockProjectDetailsResponse();
      mockTraceResponse({
        body: makeEAPTrace([
          makeEAPSpan({
            event_id: 'browser-request',
            op: 'http.client',
            description: 'GET /api/0/projects/',
            project_id: 1,
            sdk_name: 'sentry.javascript.react',
            start_timestamp: 10,
            end_timestamp: 10.5,
            children: [
              makeEAPSpan({
                event_id: 'server-request',
                op: 'http.server',
                description: 'server request',
                is_transaction: true,
                project_id: 2,
                sdk_name: 'sentry.python.django',
                parent_span_id: 'browser-request',
                // Recorded 2s before the browser sent the request
                start_timestamp: 8 + serverOffset,
                end_timestamp: 8.2 + serverOffset,
                children: [
                  makeEAPSpan({
                    event_id: 'server-query',
                    op: 'db',
                    description: 'SELECT * FROM projects',
                    project_id: 2,
                    sdk_name: 'sentry.python.django',
                    parent_span_id: 'server-request',
                    start_timestamp: 8.05 + serverOffset,
                    end_timestamp: 8.1 + serverOffset,
                    // A chain of db spans is grouped into a parent autogroup
                    children: nestedQuery
                      ? [
                          makeEAPSpan({
                            event_id: 'server-query-nested',
                            op: 'db',
                            description: 'SELECT * FROM teams',
                            project_id: 2,
                            sdk_name: 'sentry.python.django',
                            parent_span_id: 'server-query',
                            start_timestamp: 8.06 + serverOffset,
                            end_timestamp: 8.09 + serverOffset,
                          }),
                        ]
                      : [],
                  }),
                ],
              }),
            ],
          }),
        ]),
      });
      mockTraceMetaResponse({
        body: {
          errorsCount: 0,
          logsCount: 0,
          metricsCount: 0,
          performanceIssuesCount: 0,
          spansCount: 3,
          spansCountMap: {},
        },
      });
      mockTraceRootFacets();
      mockEventsResponse();
      MockApiClient.addMockResponse({
        url: '/projects/org-slug/project_slug/trace-items/browser-request/',
        body: {
          itemId: 'browser-request',
          links: null,
          meta: {},
          timestamp: new Date(10e3).toISOString(),
          attributes: [],
        },
      });
      MockApiClient.addMockResponse({
        url: '/projects/org-slug/project_slug/trace-items/server-request/',
        body: {
          itemId: 'server-request',
          links: null,
          meta: {},
          timestamp: new Date(8e3).toISOString(),
          attributes: [],
        },
      });
      MockApiClient.addMockResponse({
        url: '/projects/org-slug/project_slug/trace-items/server-query/',
        body: {
          itemId: 'server-query',
          links: null,
          meta: {},
          timestamp: new Date(8.1e3).toISOString(),
          attributes: [],
        },
      });
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/logs/',
        body: {data: []},
      });
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/dashboards/',
        body: [],
      });
    }

    it('is on by default and can be toggled', async () => {
      mockClockDriftTrace();

      render(<TraceView />, {initialRouterConfig, organization});

      expect(await screen.findByTestId('trace-clock-drift-icon')).toBeInTheDocument();

      await userEvent.click(screen.getByRole('button', {name: 'Trace Preferences'}));
      await userEvent.click(screen.getByRole('option', {name: /Clock Drift Correction/}));

      await waitFor(() => {
        expect(screen.queryByTestId('trace-clock-drift-icon')).not.toBeInTheDocument();
      });

      await userEvent.click(screen.getByRole('option', {name: /Clock Drift Correction/}));

      expect(await screen.findByTestId('trace-clock-drift-icon')).toBeInTheDocument();
    });

    it('ignores the preference stored while it was off by default', async () => {
      mockClockDriftTrace();
      localStorage.setItem(
        'trace-waterfall-preferences',
        JSON.stringify({
          drawer_layout: 'drawer right',
          missing_instrumentation: false,
          autogroup: {parent: true, sibling: true},
          compressed_timeline: true,
          clock_drift_correction: false,
        })
      );

      render(<TraceView />, {initialRouterConfig, organization});

      expect(await screen.findByTestId('trace-clock-drift-icon')).toBeInTheDocument();
    });

    it('marks the preferences button and the clock drift correction option as new', async () => {
      mockClockDriftTrace();

      render(<TraceView />, {initialRouterConfig, organization});

      expect(
        await screen.findByTestId('trace-preferences-new-indicator')
      ).toBeInTheDocument();

      await userEvent.click(screen.getByRole('button', {name: 'Trace Preferences'}));

      expect(screen.getByTestId('trace-preferences-new-indicator')).toBeInTheDocument();
      expect(
        within(
          screen.getByRole('option', {name: /Clock Drift Correction/})
        ).getByLabelText('new')
      ).toBeInTheDocument();
    });

    it('does not mark the preferences button as new when no span was shifted', async () => {
      mockClockDriftTrace({drift: false});

      render(<TraceView />, {initialRouterConfig, organization});

      expect(await screen.findByText('server request')).toBeInTheDocument();
      expect(screen.queryByTestId('trace-clock-drift-icon')).not.toBeInTheDocument();
      expect(
        screen.queryByTestId('trace-preferences-new-indicator')
      ).not.toBeInTheDocument();

      await userEvent.click(screen.getByRole('button', {name: 'Trace Preferences'}));

      expect(
        within(
          screen.getByRole('option', {name: /Clock Drift Correction/})
        ).getByLabelText('new')
      ).toBeInTheDocument();
    });

    it('is not available without the feature', async () => {
      mockClockDriftTrace();

      render(<TraceView />, {
        initialRouterConfig,
        organization: OrganizationFixture({features: []}),
      });

      expect(await screen.findByText('server request')).toBeInTheDocument();
      expect(screen.queryByTestId('trace-clock-drift-icon')).not.toBeInTheDocument();

      await userEvent.click(screen.getByRole('button', {name: 'Trace Preferences'}));

      expect(
        screen.queryByRole('option', {name: /Clock Drift Correction/})
      ).not.toBeInTheDocument();
      expect(
        screen.queryByTestId('trace-preferences-new-indicator')
      ).not.toBeInTheDocument();
    });

    it('explains the shift when hovering the duration label of a span that moved along with its parent', async () => {
      mockClockDriftTrace();

      render(<TraceView />, {initialRouterConfig, organization});

      // The child has no icon, its label still explains the shift
      await userEvent.hover(await screen.findByText('50.00ms'));

      expect(
        await screen.findByText('Shifted by +2.00s to correct for clock drift')
      ).toBeInTheDocument();
    });

    it('shows the recorded position only for the selected span', async () => {
      mockClockDriftTrace();

      render(<TraceView />, {initialRouterConfig, organization});

      const serverRow = await screen.findByText('server request');
      expect(screen.getByTestId('trace-clock-drift-icon')).toBeInTheDocument();
      expect(screen.queryByTestId('trace-clock-drift-ghost')).not.toBeInTheDocument();

      await userEvent.click(serverRow);

      expect(await screen.findByTestId('trace-clock-drift-ghost')).toBeInTheDocument();

      await userEvent.click(screen.getByText('GET /api/0/projects/'));

      await waitFor(() => {
        expect(screen.queryByTestId('trace-clock-drift-ghost')).not.toBeInTheDocument();
      });
    });

    it('shows the recorded position of a selected span that moved along with its parent', async () => {
      mockClockDriftTrace();

      render(<TraceView />, {initialRouterConfig, organization});

      await userEvent.click(await screen.findByText('SELECT * FROM projects'));

      expect(await screen.findByTestId('trace-clock-drift-ghost')).toBeInTheDocument();
      // Only the root of the moved subtree is marked in the duration label
      expect(screen.getAllByTestId('trace-clock-drift-icon')).toHaveLength(1);
    });

    it('shows the recorded position of a selected autogroup in a moved subtree', async () => {
      mockClockDriftTrace({nestedQuery: true});

      render(<TraceView />, {initialRouterConfig, organization});

      await userEvent.click(await screen.findByText('Autogrouped'));

      expect(await screen.findByTestId('trace-clock-drift-ghost')).toBeInTheDocument();
    });

    it('explains the shift when hovering the recorded position', async () => {
      mockClockDriftTrace();

      render(<TraceView />, {initialRouterConfig, organization});

      await userEvent.click(await screen.findByText('server request'));
      await userEvent.hover(await screen.findByTestId('trace-clock-drift-ghost'));

      expect(
        await screen.findByText('Shifted by +2.00s to correct for clock drift')
      ).toBeInTheDocument();
    });
  });

  describe('pageload', () => {
    it('expands and collapses loaded EAP children with keyboard navigation', async () => {
      mockPerformanceSubscriptionDetailsResponse();
      mockProjectDetailsResponse();
      mockTraceResponse({
        body: makeEAPTrace([
          makeEAPSpan({
            event_id: 'root-transaction',
            description: 'root transaction',
            is_transaction: true,
            start_timestamp: 1,
            end_timestamp: 3,
            children: [
              makeEAPSpan({
                event_id: 'special-span',
                description: 'special span',
                start_timestamp: 1.5,
                end_timestamp: 2,
              }),
              ...Array.from({length: 100}, (_, index) =>
                makeEAPSpan({
                  event_id: `other-span-${index}`,
                  start_timestamp: 1.5,
                  end_timestamp: 2,
                })
              ),
            ],
          }),
          makeEAPSpan({
            event_id: 'second-transaction',
            description: 'second transaction',
            is_transaction: true,
            start_timestamp: 1,
            end_timestamp: 2,
          }),
          makeEAPSpan({
            event_id: 'third-transaction',
            description: 'third transaction',
            is_transaction: true,
            start_timestamp: 1,
            end_timestamp: 2,
          }),
        ]),
      });
      mockTraceMetaResponse({
        body: {
          errorsCount: 0,
          logsCount: 0,
          metricsCount: 0,
          performanceIssuesCount: 0,
          spansCount: 103,
          spansCountMap: {},
        },
      });
      mockTraceRootFacets();
      mockEventsResponse();
      for (const itemId of ['root-transaction', 'special-span']) {
        MockApiClient.addMockResponse({
          url: `/projects/org-slug/project_slug/trace-items/${itemId}/`,
          body: {
            itemId,
            links: null,
            meta: {},
            timestamp: new Date(1e3).toISOString(),
            attributes: [],
          },
        });
      }
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/logs/',
        body: {data: []},
      });
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/dashboards/',
        body: [],
      });

      render(<TraceView />, {initialRouterConfig});

      const root = await screen.findByText('root transaction');
      expect(screen.queryByText('special span')).not.toBeInTheDocument();
      await userEvent.click(root);
      await userEvent.keyboard('{arrowright}');
      expect(await screen.findByText('special span')).toBeInTheDocument();
      await userEvent.keyboard('{arrowleft}');
      await waitFor(() => {
        expect(screen.queryByText('special span')).not.toBeInTheDocument();
      });
    });
  });
});
