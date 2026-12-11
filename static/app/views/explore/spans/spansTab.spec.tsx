import type {ReactNode} from 'react';
import {AutofixSetupFixture} from 'sentry-fixture/autofixSetupFixture';
import {ProjectFixture} from 'sentry-fixture/project';

import {initializeOrg} from 'sentry-test/initializeOrg';
import {
  act,
  render,
  renderGlobalModal,
  renderHookWithProviders,
  screen,
  userEvent,
  waitFor,
  within,
} from 'sentry-test/reactTestingLibrary';

import {ALL_ACCESS_PROJECTS} from 'sentry/components/pageFilters/constants';
import type {DatePageFilterProps} from 'sentry/components/pageFilters/date/datePageFilter';
import {PageFiltersStore} from 'sentry/components/pageFilters/store';
import {AiQueryProvider} from 'sentry/components/searchQueryBuilder/askSeerCombobox/aiQueryContext';
import {ConfigStore} from 'sentry/stores/configStore';
import {ProjectsStore} from 'sentry/stores/projectsStore';
import type {Project} from 'sentry/types/project';
import {trackAnalytics} from 'sentry/utils/analytics';
import {Mode} from 'sentry/views/explore/contexts/pageParamsContext/mode';
import {
  useQueryParamsAggregateFields,
  useQueryParamsAggregateSortBys,
  useQueryParamsFields,
  useQueryParamsGroupBys,
} from 'sentry/views/explore/queryParams/context';
import type {EventValidationData} from 'sentry/views/explore/utils/validateEventParamsOptions';
import {useLLMContext} from 'sentry/views/seerExplorer/contexts/llmContext';
import type {LLMContextSnapshot} from 'sentry/views/seerExplorer/contexts/llmContextTypes';
import {usePageContextCapture} from 'sentry/views/seerExplorer/hooks/usePageContextCapture';

import {SpansQueryParamsProvider} from './spansQueryParamsProvider';
import {SpansTabContent} from './spansTab';

function Wrapper({children}: {children: ReactNode}) {
  return (
    <AiQueryProvider strategy="Traces">
      <SpansQueryParamsProvider>{children}</SpansQueryParamsProvider>
    </AiQueryProvider>
  );
}

function PageContextWrapper({children}: {children: ReactNode}) {
  return (
    <Wrapper>
      <SpansTabContent datePageFilterProps={datePageFilterProps} />
      {children}
    </Wrapper>
  );
}

jest.mock('sentry/utils/analytics');

const datePageFilterProps: DatePageFilterProps = {
  defaultPeriod: '7d' as const,
  maxPickableDays: 7,
  relativeOptions: ({arbitraryOptions}) => ({
    ...arbitraryOptions,
    '1h': 'Last hour',
    '24h': 'Last 24 hours',
    '7d': 'Last 7 days',
  }),
};

const invalidAttributeValidationBody: EventValidationData = {
  dataset: [],
  environment: [],
  field: [
    {attrType: null, error: 'unknown attribute', name: 'invalid.attribute', valid: false},
  ],
  orderby: [],
  projects: [],
  query: {error: null, fields: [], valid: true},
  valid: false,
};

describe('SpansTabContent', () => {
  const {organization, project} = initializeOrg();

  function setProjects(projects: Project[], selectedProjectIds?: number[]) {
    ProjectsStore.loadInitialData(projects);
    PageFiltersStore.onInitializeUrlState({
      projects: selectedProjectIds ?? projects.map(p => parseInt(p.id, 10)),
      environments: [],
      datetime: {period: '7d', start: null, end: null, utc: null},
    });
  }

  function makeProject(params: Partial<Project>) {
    return ProjectFixture({
      organization: {id: organization.id, slug: organization.slug},
      ...params,
    });
  }

  beforeEach(() => {
    MockApiClient.clearMockResponses();
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/trace-items/attributes/',
      body: [],
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events/validate/',
      body: {
        dataset: [],
        environment: [],
        field: [],
        orderby: [],
        projects: [],
        query: {error: null, fields: [], valid: true},
        valid: true,
      },
    });

    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/stats_v2/',
      body: {groups: []},
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/trace-items/stats/',
      body: {data: []},
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/recent-searches/',
      method: 'POST',
      body: {},
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/search-agent/start/',
      method: 'POST',
      body: {run_id: 1},
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/search-agent/state/1/',
      body: {status: 'completed', results: []},
    });
    PageFiltersStore.init();
    setProjects([project]);
    MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/`,
      method: 'GET',
      body: {},
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/recent-searches/`,
      method: 'GET',
      body: [],
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events/`,
      method: 'GET',
      body: {},
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events-timeseries/`,
      method: 'GET',
      body: {timeSeries: []},
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/traces/`,
      method: 'GET',
      body: {},
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/seer/setup-check/`,
      body: AutofixSetupFixture({}),
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/trace-items/attributes/`,
      method: 'GET',
      body: [],
      match: [MockApiClient.matchQuery({attributeType: 'number'})],
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/trace-items/attributes/`,
      method: 'GET',
      body: [{key: 'project', name: 'project', attributeSource: {source_type: 'sentry'}}],
      match: [MockApiClient.matchQuery({attributeType: 'string'})],
    });
  });

  it('keeps Save beside the search controls when the sidebar is collapsed', async () => {
    render(<SpansTabContent datePageFilterProps={datePageFilterProps} />, {
      organization,
      additionalWrapper: Wrapper,
    });

    const save = await screen.findByRole('button', {name: 'Save as'});
    expect(screen.getByTestId('explore-span-toolbar')).not.toContainElement(save);
    expect(screen.queryByRole('link', {name: /Compare/})).not.toBeInTheDocument();
    expect(screen.queryByRole('button', {name: 'Compare'})).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', {name: 'Collapse sidebar'}));

    expect(screen.queryByTestId('explore-span-toolbar')).not.toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'Save as'})).toBeVisible();
    await userEvent.click(screen.getByRole('button', {name: 'Save as'}));
    expect(screen.getByRole('menuitemradio', {name: 'New Query'})).toBeInTheDocument();
    localStorage.removeItem('explore-spans-toolbar');
  });

  it('allows query saves when a hidden sibling has transformations', async () => {
    renderGlobalModal({organization, additionalWrapper: Wrapper});
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events/`,
      body: {data: [], meta: {fields: {}, units: {}, dataScanned: 'full'}},
    });
    const {router} = render(
      <SpansTabContent datePageFilterProps={datePageFilterProps} />,
      {
        organization,
        additionalWrapper: Wrapper,
        initialRouterConfig: {
          location: {
            pathname: '/organizations/org-slug/explore/traces/',
            query: {
              aggregateField: [
                JSON.stringify({yAxes: ['count(span.duration)']}),
                JSON.stringify({
                  yAxes: ['avg(span.duration)'],
                  transformations: ['fill(locf)', 'smooth(sma,5)'],
                  visible: false,
                }),
              ],
            },
          },
        },
      }
    );

    expect(await screen.findByRole('button', {name: 'Save as'})).toBeEnabled();
    await userEvent.click(screen.getByRole('button', {name: 'Chart actions'}));
    expect(
      screen.getByRole('menuitemradio', {name: 'Add to Dashboard'})
    ).not.toHaveAttribute('aria-disabled', 'true');
    expect(screen.getByRole('menuitemradio', {name: 'Create a Monitor'})).toHaveAttribute(
      'aria-disabled',
      'true'
    );
    await userEvent.keyboard('{Escape}');
    await userEvent.click(screen.getByRole('button', {name: 'Save as'}));
    expect(screen.getByRole('menuitemradio', {name: 'New Query'})).not.toHaveAttribute(
      'aria-disabled',
      'true'
    );
    expect(screen.getByRole('menuitem', {name: 'Dashboard widget'})).not.toHaveAttribute(
      'aria-disabled',
      'true'
    );
    expect(screen.getByRole('menuitemradio', {name: 'Monitor for'})).toHaveAttribute(
      'aria-disabled',
      'true'
    );
    await userEvent.click(screen.getByRole('menuitemradio', {name: 'New Query'}));
    expect(
      await screen.findByPlaceholderText('Enter a name for your new query')
    ).toBeVisible();
    await userEvent.click(screen.getByRole('button', {name: 'Cancel'}));

    act(() => {
      router.navigate('/organizations/org-slug/explore/traces/');
    });
    await waitFor(() =>
      expect(screen.getByRole('button', {name: 'Save as'})).toBeEnabled()
    );
    expect(screen.getByRole('button', {name: 'Chart actions'})).toBeEnabled();
    expect(await screen.findByText(/No spans found/)).toBeInTheDocument();
  });

  it('shows the spans table timeout message', async () => {
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events/`,
      method: 'GET',
      statusCode: 400,
      body: {
        detail:
          'Query timeout. Please try again. If the problem persists try a smaller date range or fewer projects.',
      },
    });

    render(<SpansTabContent datePageFilterProps={datePageFilterProps} />, {
      organization,
      additionalWrapper: Wrapper,
    });

    expect(
      await screen.findByText(
        'Query timeout. Please try again. If the problem persists try a smaller date range or fewer projects.'
      )
    ).toBeInTheDocument();
    expect(
      screen.queryByText('There was an error loading data.')
    ).not.toBeInTheDocument();
  });

  it('should fire analytics once per change', async () => {
    const {router} = render(
      <SpansTabContent datePageFilterProps={datePageFilterProps} />,
      {organization, additionalWrapper: Wrapper}
    );

    await screen.findByText(/No spans found/);
    expect(trackAnalytics).toHaveBeenCalledTimes(1);
    expect(trackAnalytics).toHaveBeenCalledWith(
      'trace.explorer.metadata',
      expect.objectContaining({result_mode: 'span samples'})
    );

    const tableResponse = Promise.withResolvers<void>();
    const tableRequest = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events/`,
      method: 'GET',
      match: [
        MockApiClient.matchQuery({query: 'span.op:http'}),
        (_url, options) => options.query?.field?.includes('id'),
      ],
      asyncDelay: tableResponse.promise,
      body: {
        data: [{id: 'aaaaaaaaaaaaaaaa', timestamp: '2024-01-01T00:00:00+00:00'}],
        meta: {dataScanned: 'full', fields: {id: 'string'}},
      },
    });

    jest.mocked(trackAnalytics).mockClear();
    router.navigate(
      `/organizations/${organization.slug}/explore/traces/?query=span.op%3Ahttp`
    );
    await waitFor(() => expect(tableRequest).toHaveBeenCalledTimes(1));
    const getMetadataCalls = () =>
      jest
        .mocked(trackAnalytics)
        .mock.calls.filter(([eventKey]) => eventKey === 'trace.explorer.metadata');
    expect(getMetadataCalls()).toHaveLength(0);

    tableResponse.resolve();
    await waitFor(() => expect(getMetadataCalls()).toHaveLength(1));
    expect(trackAnalytics).toHaveBeenCalledWith(
      'trace.explorer.metadata',
      expect.objectContaining({
        dataScanned: 'full',
        result_length: 1,
        result_mode: 'span samples',
      })
    );

    jest.mocked(trackAnalytics).mockClear();
    await userEvent.click(await screen.findByText('Trace Samples'));

    await screen.findByText(/No trace results found/);
    expect(trackAnalytics).toHaveBeenCalledTimes(2);
    expect(trackAnalytics).toHaveBeenCalledWith(
      'trace.explorer.table_tab_changed',
      expect.objectContaining({tab: 'trace'})
    );
    expect(trackAnalytics).toHaveBeenCalledWith(
      'trace.explorer.metadata',
      expect.objectContaining({result_mode: 'trace samples'})
    );

    jest.mocked(trackAnalytics).mockClear();
    await userEvent.click(await screen.findByRole('tab', {name: 'Aggregates'}));

    await screen.findByText(/No spans found/);
    expect(trackAnalytics).toHaveBeenCalledTimes(2);
    expect(trackAnalytics).toHaveBeenCalledWith(
      'trace.explorer.table_tab_changed',
      expect.objectContaining({tab: 'aggregate'})
    );
    expect(trackAnalytics).toHaveBeenCalledWith(
      'trace.explorer.metadata',
      expect.objectContaining({result_mode: 'aggregates'})
    );
  });

  it('captures per-axis transformations and the selected chart interval', async () => {
    const visualizes = [
      {yAxes: ['avg(span.duration)'], transformations: ['fill(zero)', 'smooth(sma,5)']},
      {yAxes: ['avg(span.duration)'], transformations: ['fill(locf)']},
      {yAxes: ['avg(span.duration)']},
    ];
    const {result} = renderHookWithProviders(usePageContextCapture, {
      organization,
      additionalWrapper: PageContextWrapper,
      initialRouterConfig: {
        location: {
          pathname: '/organizations/org-slug/explore/traces/',
          query: {
            query: 'span.op:http.client',
            aggregateField: [
              JSON.stringify({groupBy: 'span.op'}),
              ...visualizes.map(visualize => JSON.stringify(visualize)),
            ],
            interval: '3h',
          },
        },
      },
    });

    await waitFor(() => {
      const captured = result.current({route: '/explore/traces/', allowStructured: true});
      expect(captured.isStructured).toBe(true);
      const snapshot: LLMContextSnapshot = JSON.parse(captured.screenshot!);
      expect(
        snapshot.nodes.find(node => node.nodeType === 'traces-explorer')?.data
      ).toEqual(
        expect.objectContaining({
          visualizes,
          interval: '3h',
          searchQuery: 'span.op:http.client',
          groupBys: ['span.op'],
          projectIds: [project.id],
          projectSlugs: [project.slug],
          projectSelectionMode: 'explicit',
          currentSelectedDateRange: {period: '7d', start: null, end: null, utc: null},
        })
      );
    });
  });

  it('publishes the aggregate sort to the LLM context in aggregate mode', async () => {
    let getLLMContext: ReturnType<typeof useLLMContext>['getLLMContext'] | undefined;
    function Component() {
      // oxlint-disable-next-line react/globals -- Test captures the hook result in an outer variable to assert on it.
      ({getLLMContext} = useLLMContext());
      return <SpansTabContent datePageFilterProps={datePageFilterProps} />;
    }

    render(<Component />, {organization, additionalWrapper: Wrapper});

    await userEvent.click(await screen.findByRole('tab', {name: 'Aggregates'}));
    await screen.findByText(/No spans found/);

    await waitFor(() => {
      const node = getLLMContext!().nodes.find(n => n.nodeType === 'traces-explorer');
      const data = node?.data as Record<string, unknown>;
      expect(data.activeTab).toBe('aggregate');
      expect(data.sortBys).toEqual(['-count(span.duration)']);
      expect(data.projectIds).toEqual(expect.any(Array));
      expect(data.projectSlugs).toEqual(expect.any(Array));
      expect(data.isAllProjects).toEqual(expect.any(Boolean));
      expect(data.projectSelectionMode).toEqual(expect.any(String));
      expect(data.projectSelectionInstruction).toEqual(expect.any(String));
    });
  });

  it('removes invalid selected columns and sorts after validation', async () => {
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events/validate/`,
      method: 'GET',
      body: invalidAttributeValidationBody,
    });

    const {router} = render(
      <SpansTabContent datePageFilterProps={datePageFilterProps} />,
      {
        organization,
        additionalWrapper: Wrapper,
        initialRouterConfig: {
          location: {
            pathname: '/organizations/org-slug/explore/traces/',
            query: {field: ['span.name', 'invalid.attribute'], sort: 'invalid.attribute'},
          },
        },
      }
    );

    await waitFor(() => {
      expect(router.location.query.field).toBe('span.name');
      expect(router.location.query.sort).toBeUndefined();
    });
  });

  it('removes invalid aggregate columns and sorts after validation', async () => {
    let aggregateFields: ReturnType<typeof useQueryParamsAggregateFields> = [];
    let aggregateSortBys: ReturnType<typeof useQueryParamsAggregateSortBys> = [];
    function Component() {
      // oxlint-disable-next-line react/globals -- Test captures the hook result in an outer variable to assert on it.
      aggregateFields = useQueryParamsAggregateFields();
      // oxlint-disable-next-line react/globals -- Test captures the hook result in an outer variable to assert on it.
      aggregateSortBys = useQueryParamsAggregateSortBys();
      return <SpansTabContent datePageFilterProps={datePageFilterProps} />;
    }

    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events/validate/`,
      method: 'GET',
      body: invalidAttributeValidationBody,
    });

    render(<Component />, {
      organization,
      additionalWrapper: Wrapper,
      initialRouterConfig: {
        location: {
          pathname: '/organizations/org-slug/explore/traces/',
          query: {
            mode: Mode.AGGREGATE,
            aggregateField: [
              JSON.stringify({groupBy: 'invalid.attribute'}),
              JSON.stringify({groupBy: 'span.op'}),
              JSON.stringify({yAxes: ['count(span.duration)']}),
            ],
            aggregateSort: 'invalid.attribute',
          },
        },
      },
    });

    await waitFor(() => {
      expect(aggregateFields).not.toContainEqual({groupBy: 'invalid.attribute'});
      expect(aggregateSortBys).toEqual([{field: 'count(span.duration)', kind: 'desc'}]);
    });
  });

  it('inserts group bys from aggregate mode as fields in samples mode', async () => {
    let fields: readonly string[] = [];
    let groupBys: readonly string[] = [];
    function Component() {
      // oxlint-disable-next-line react/globals -- Test captures the hook result in an outer variable to assert on it.
      fields = useQueryParamsFields();
      // oxlint-disable-next-line react/globals -- Test captures the hook result in an outer variable to assert on it.
      groupBys = useQueryParamsGroupBys();
      return <SpansTabContent datePageFilterProps={datePageFilterProps} />;
    }

    render(<Component />, {organization, additionalWrapper: Wrapper});

    const samples = screen.getByRole('tab', {name: 'Span Samples'});
    const aggregates = screen.getByRole('tab', {name: 'Aggregates'});
    const groupBy = screen.getByTestId('section-group-by');

    expect(fields).toEqual([
      'id',
      'span.name',
      'span.description',
      'span.duration',
      'transaction',
      'timestamp',
    ]); // default
    expect(groupBys).toEqual(['']);

    // Add a group by, and leave one unselected
    await userEvent.click(aggregates);

    const editorColumn = screen.getAllByTestId('editor-column')[0]!;

    await userEvent.click(within(editorColumn).getByRole('button', {name: '\u2014'}));
    await userEvent.click(within(groupBy).getByRole('option', {name: 'project'}));

    expect(groupBys).toEqual(['project']);
    await userEvent.click(within(groupBy).getByRole('button', {name: 'Add Group'}));
    expect(groupBys).toEqual(['project', '']);

    await userEvent.click(samples);
    expect(fields).toEqual([
      'id',
      'span.name',
      'span.description',
      'span.duration',
      'transaction',
      'timestamp',
      'project',
    ]);
  }, 20_000);

  it('opens toolbar when switching to aggregates tab', async () => {
    render(<SpansTabContent datePageFilterProps={datePageFilterProps} />, {
      organization,
      additionalWrapper: Wrapper,
    });

    // by default the toolbar should be visible
    expect(screen.getByTestId('explore-span-toolbar')).toBeInTheDocument();
    expect(screen.getByLabelText('Collapse sidebar')).toBeInTheDocument();
    expect(screen.queryByLabelText('Expand sidebar')).not.toBeInTheDocument();

    // collapse the toolbar
    await userEvent.click(screen.getByLabelText('Collapse sidebar'));
    expect(screen.queryByTestId('explore-span-toolbar')).not.toBeInTheDocument();
    expect(screen.queryByLabelText('Collapse sidebar')).not.toBeInTheDocument();
    expect(screen.getByLabelText('Expand sidebar')).toBeInTheDocument();

    // switching to the aggregates tab should expand the toolbar
    await userEvent.click(await screen.findByRole('tab', {name: 'Aggregates'}));
    expect(screen.getByTestId('explore-span-toolbar')).toBeInTheDocument();
    expect(screen.getByLabelText('Collapse sidebar')).toBeInTheDocument();
    expect(screen.queryByLabelText('Expand sidebar')).not.toBeInTheDocument();

    // collapse the toolbar
    await userEvent.click(screen.getByLabelText('Collapse sidebar'));
    expect(screen.queryByTestId('explore-span-toolbar')).not.toBeInTheDocument();
    expect(screen.queryByLabelText('Collapse sidebar')).not.toBeInTheDocument();
    expect(screen.getByLabelText('Expand sidebar')).toBeInTheDocument();

    // switching to the span samples tab should NOT expand the toolbar
    await userEvent.click(await screen.findByRole('tab', {name: 'Span Samples'}));
    expect(screen.queryByTestId('explore-span-toolbar')).not.toBeInTheDocument();
    expect(screen.queryByLabelText('Collapse sidebar')).not.toBeInTheDocument();
    expect(screen.getByLabelText('Expand sidebar')).toBeInTheDocument();
  });

  describe('case sensitivity', () => {
    it('renders the case sensitivity toggle', async () => {
      render(<SpansTabContent datePageFilterProps={datePageFilterProps} />, {
        organization,
        additionalWrapper: Wrapper,
      });

      const caseSensitivityToggle = await screen.findByRole('button', {
        name: 'Ignore case',
      });
      expect(caseSensitivityToggle).toBeInTheDocument();
    });

    it('toggles case sensitivity', async () => {
      const {router} = render(
        <SpansTabContent datePageFilterProps={datePageFilterProps} />,
        {organization, additionalWrapper: Wrapper}
      );

      const caseSensitivityToggle = screen.getByRole('button', {name: 'Ignore case'});
      expect(caseSensitivityToggle).toBeInTheDocument();
      await userEvent.click(caseSensitivityToggle);

      expect(caseSensitivityToggle).toHaveAttribute('aria-pressed', 'true');
      expect(router.location.query.caseInsensitive).toBe('1');
    });

    it('appends case sensitive to the query', async () => {
      const eventsMock = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/events/`,
        method: 'GET',
        body: {},
      });
      const eventsTimeSeriesMock = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/events-timeseries/`,
        method: 'GET',
        body: {timeSeries: []},
      });

      render(<SpansTabContent datePageFilterProps={datePageFilterProps} />, {
        organization,
        additionalWrapper: Wrapper,
      });

      const caseSensitivityToggle = screen.getByRole('button', {name: 'Ignore case'});
      expect(caseSensitivityToggle).toBeInTheDocument();
      await userEvent.click(caseSensitivityToggle);

      await waitFor(() =>
        expect(eventsMock).toHaveBeenCalledWith(
          `/organizations/${organization.slug}/events/`,
          expect.objectContaining({
            query: expect.objectContaining({caseInsensitive: '1'}),
          })
        )
      );

      await waitFor(() =>
        expect(eventsTimeSeriesMock).toHaveBeenCalledWith(
          `/organizations/${organization.slug}/events-timeseries/`,
          expect.objectContaining({query: expect.objectContaining({caseInsensitive: 1})})
        )
      );
    });
  });

  describe('search key intersection', () => {
    const initialRouterConfig = {
      location: {
        pathname: `/organizations/${organization.slug}/explore/traces/`,
        query: {query: 'span.op:db'},
      },
    };
    const intersectionOrganization = {
      ...organization,
      features: [...organization.features, 'explore-search-attribute-intersection'],
    };

    function getSpansSearchInput() {
      return screen
        .getAllByTestId('query-builder-input')
        .find(input => !input.closest('[data-test-id="explore-span-toolbar"]'))!;
    }

    function mockAttributes() {
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/trace-items/attributes/',
        body: [
          {
            attributeType: 'string',
            key: 'http.method',
            name: 'http.method',
            attributeSource: {source_type: 'user'},
          },
        ],
      });
      return MockApiClient.addMockResponse({
        url: '/organizations/org-slug/trace-items/attributes/',
        match: [MockApiClient.matchQuery({query: 'span.op:db'})],
        body: [
          {
            attributeType: 'string',
            key: 'db.system',
            name: 'db.system',
            attributeSource: {source_type: 'user'},
          },
        ],
      });
    }

    it('only suggests keys on spans matching the search query', async () => {
      mockAttributes();

      render(<SpansTabContent datePageFilterProps={datePageFilterProps} />, {
        organization: intersectionOrganization,
        additionalWrapper: Wrapper,
        initialRouterConfig,
      });

      await userEvent.click(getSpansSearchInput());

      expect(await screen.findByRole('option', {name: 'db.system'})).toBeInTheDocument();
      expect(screen.queryByRole('option', {name: 'http.method'})).not.toBeInTheDocument();
    });

    it('suggests every key when the search query is invalid', async () => {
      mockAttributes();
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/events/validate/',
        body: {
          dataset: [],
          environment: [],
          field: [],
          orderby: [],
          projects: [],
          query: {error: 'Invalid query', fields: [], valid: false},
          valid: false,
        },
      });

      render(<SpansTabContent datePageFilterProps={datePageFilterProps} />, {
        organization: intersectionOrganization,
        additionalWrapper: Wrapper,
        initialRouterConfig,
      });

      await userEvent.click(getSpansSearchInput());

      expect(
        await screen.findByRole('option', {name: 'http.method'})
      ).toBeInTheDocument();
      expect(screen.queryByRole('option', {name: 'db.system'})).not.toBeInTheDocument();
    });

    it('suggests every key without the feature flag', async () => {
      const matchingAttributesMock = mockAttributes();

      render(<SpansTabContent datePageFilterProps={datePageFilterProps} />, {
        organization,
        additionalWrapper: Wrapper,
        initialRouterConfig,
      });

      await userEvent.click(getSpansSearchInput());

      expect(
        await screen.findByRole('option', {name: 'http.method'})
      ).toBeInTheDocument();
      expect(matchingAttributesMock).not.toHaveBeenCalled();
    });

    it('suggests every key while the search query is validating', async () => {
      const matchingAttributesMock = mockAttributes();
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/events/validate/',
        body: {},
        asyncDelay: new Promise(() => {}),
      });

      render(<SpansTabContent datePageFilterProps={datePageFilterProps} />, {
        organization: intersectionOrganization,
        additionalWrapper: Wrapper,
        initialRouterConfig,
      });

      await userEvent.click(getSpansSearchInput());

      expect(
        await screen.findByRole('option', {name: 'http.method'})
      ).toBeInTheDocument();
      expect(matchingAttributesMock).not.toHaveBeenCalled();
    });
  });

  describe('Ask Seer', () => {
    it.each(['supported', 'feature disabled', 'conflicting intervals'])(
      'handles a transformed Code Mode suggestion (%s)',
      async scenario => {
        const response = {
          responses: [
            {
              query: 'span.op:db',
              sort: '',
              group_by: [],
              stats_period: '24h',
              start: null,
              end: null,
              mode: 'aggregates',
              visualization: [
                {
                  chart_type: 0,
                  y_axes: ['avg(span.duration)'],
                  interval: '1h',
                  transformations: ['fill(locf)', 'smooth(sma,5)'],
                },
                {
                  chart_type: 0,
                  y_axes: ['avg(span.duration)'],
                  interval: scenario === 'conflicting intervals' ? '5m' : '1h',
                  transformations: ['smooth(ema,3)'],
                },
              ],
            },
          ],
          unsupported_reason: null,
        };
        const runId = '6f259598-c947-4539-9d36-7f5196f23353';
        const startRequest = MockApiClient.addMockResponse({
          url: '/organizations/org-slug/search-agent/start/',
          method: 'POST',
          body: {run_id: 1, sentry_run_id: runId},
        });
        MockApiClient.addMockResponse({
          url: `/organizations/org-slug/search-agent/state/${runId}/`,
          body: {session: {status: 'completed', final_response: response}},
        });
        const request = MockApiClient.addMockResponse({
          url: '/organizations/org-slug/events-timeseries/',
          body: {timeSeries: []},
        });
        const {router} = render(
          <SpansTabContent datePageFilterProps={datePageFilterProps} />,
          {
            organization: {
              ...organization,
              features: [
                ...organization.features,
                'seer-assisted-query-codemode',
                ...(scenario === 'feature disabled'
                  ? []
                  : ['explore-interpolation-and-smoothing']),
              ],
            },
            additionalWrapper: Wrapper,
            initialRouterConfig: {
              location: {pathname: '/organizations/org-slug/explore/traces/'},
              route: '/organizations/:orgId/explore/traces/',
            },
          }
        );
        await userEvent.click(
          screen.getByPlaceholderText('Search for spans, users, tags, and more')
        );
        await userEvent.click(await screen.findByText(/Ask AI to build your query/));
        await userEvent.type(
          screen.getByRole('combobox', {name: 'Ask Seer with Natural Language'}),
          'smooth duration{Enter}'
        );
        expect(startRequest).toHaveBeenCalledWith(
          '/organizations/org-slug/search-agent/start/',
          expect.objectContaining({
            data: expect.objectContaining({
              options: expect.objectContaining({code_mode: true}),
            }),
          })
        );
        if (scenario === 'feature disabled' || scenario === 'conflicting intervals') {
          expect(
            await screen.findByText(
              scenario === 'feature disabled'
                ? 'Chart transformations are not available for this search.'
                : 'This suggestion uses different chart intervals. Ask Seer to use one interval for all charts.'
            )
          ).toBeInTheDocument();
          expect(screen.queryByRole('option')).not.toBeInTheDocument();
          expect(router.location.query.visualize).toBeUndefined();
          expect(request).toHaveBeenLastCalledWith(
            expect.anything(),
            expect.objectContaining({
              query: expect.objectContaining({yAxis: ['count(span.duration)']}),
            })
          );
          expect(request.mock.lastCall?.[1]?.query).not.toHaveProperty([
            'transformations[0]',
          ]);
          return;
        }
        const option = await screen.findByRole('option', {
          name: /avg\(span.duration\) with fill\(locf\), then smooth\(sma,5\).*avg\(span.duration\) with smooth\(ema,3\)/,
        });
        expect(option).toHaveTextContent(
          'avg(span.duration) with fill(locf), then smooth(sma,5)'
        );
        await userEvent.keyboard('{ArrowDown}{Enter}');
        await waitFor(() =>
          expect(request).toHaveBeenLastCalledWith(
            expect.anything(),
            expect.objectContaining({
              query: expect.objectContaining({
                interval: '1h',
                yAxis: [
                  'avg(span.duration)',
                  'avg(span.duration)',
                  'count(span.duration)',
                ],
                'transformations[0]': ['fill(locf)', 'smooth(sma,5)'],
                'transformations[1]': ['smooth(ema,3)'],
              }),
            })
          )
        );
        expect(router.location.query.visualize).toEqual([
          JSON.stringify({
            chartType: 0,
            yAxes: ['avg(span.duration)'],
            transformations: ['fill(locf)', 'smooth(sma,5)'],
          }),
          JSON.stringify({
            chartType: 0,
            yAxes: ['avg(span.duration)'],
            transformations: ['smooth(ema,3)'],
          }),
        ]);
      }
    );

    it('applies a synchronous suggestion when the search agent fails to start', async () => {
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/search-agent/start/',
        method: 'POST',
        statusCode: 500,
      });
      const translate = MockApiClient.addMockResponse({
        url: '/organizations/org-slug/search-agent/translate/',
        method: 'POST',
        body: {
          responses: [
            {
              query: 'span.op:db',
              sort: '',
              group_by: [],
              stats_period: '24h',
              start: null,
              end: null,
              mode: 'aggregates',
              visualization: [{chart_type: 0, y_axes: ['avg(span.duration)']}],
            },
          ],
          unsupported_reason: null,
        },
      });
      const timeseries = MockApiClient.addMockResponse({
        url: '/organizations/org-slug/events-timeseries/',
        body: {timeSeries: []},
      });
      render(<SpansTabContent datePageFilterProps={datePageFilterProps} />, {
        organization: {
          ...organization,
          features: [...organization.features, 'seer-assisted-query-codemode'],
        },
        additionalWrapper: Wrapper,
        initialRouterConfig: {
          location: {pathname: '/organizations/org-slug/explore/traces/'},
          route: '/organizations/:orgId/explore/traces/',
        },
      });

      await userEvent.click(
        screen.getByPlaceholderText('Search for spans, users, tags, and more')
      );
      await userEvent.click(await screen.findByText(/Ask AI to build your query/));
      await userEvent.type(
        screen.getByRole('combobox', {name: 'Ask Seer with Natural Language'}),
        'average database span duration{Enter}'
      );
      await screen.findByText("Describe what you're looking for.");
      await userEvent.type(
        screen.getByRole('combobox', {name: 'Ask Seer with Natural Language'}),
        'average database span duration{Enter}'
      );

      await userEvent.click(
        await screen.findByRole('option', {name: /avg\(span.duration\)/})
      );
      expect(translate).toHaveBeenCalledWith(
        '/organizations/org-slug/search-agent/translate/',
        expect.objectContaining({
          data: expect.objectContaining({
            natural_language_query: 'average database span duration',
          }),
        })
      );
      await waitFor(() =>
        expect(timeseries).toHaveBeenLastCalledWith(
          '/organizations/org-slug/events-timeseries/',
          expect.objectContaining({
            query: expect.objectContaining({
              yAxis: ['avg(span.duration)', 'count(span.duration)'],
            }),
          })
        )
      );
    });

    describe('when the AI features are disabled', () => {
      afterEach(() => {
        ConfigStore.set('isSelfHosted', false);
      });

      it('does not display the Ask Seer combobox', async () => {
        ConfigStore.set('isSelfHosted', true);
        render(<SpansTabContent datePageFilterProps={datePageFilterProps} />, {
          organization,
          additionalWrapper: Wrapper,
        });

        const input = screen.getByRole('combobox');
        await userEvent.click(input);

        expect(screen.queryByText(/Ask AI to build your query/)).not.toBeInTheDocument();
      });
    });

    it('brings along the query', async () => {
      render(<SpansTabContent datePageFilterProps={datePageFilterProps} />, {
        organization,
        additionalWrapper: Wrapper,
      });

      const input = screen.getByRole('combobox');
      await userEvent.click(input);
      await userEvent.type(input, 'span.duration:>10ms{enter}');

      // re-open the combobox
      await userEvent.click(input);
      const askSeer = await screen.findByText(/Ask AI to build your query/);
      await userEvent.click(askSeer);

      const askSeerInput = screen.getByRole('combobox', {
        name: 'Ask Seer with Natural Language',
      });

      await waitFor(() => {
        expect(askSeerInput).toHaveValue('span.duration is greater than 10ms ');
      });
    });

    it('brings along the user input', async () => {
      render(<SpansTabContent datePageFilterProps={datePageFilterProps} />, {
        organization,
        additionalWrapper: Wrapper,
      });

      const input = screen.getByRole('combobox');
      await userEvent.click(input);
      await userEvent.type(input, ' random');

      const askSeer = await screen.findByText(/Ask AI to build your query/);
      await userEvent.click(askSeer);

      const askSeerInput = screen.getByRole('combobox', {
        name: 'Ask Seer with Natural Language',
      });

      await waitFor(() => {
        expect(askSeerInput).toHaveValue('random ');
      });
    });

    it('brings along only the query and the user input', async () => {
      render(<SpansTabContent datePageFilterProps={datePageFilterProps} />, {
        organization,
        additionalWrapper: Wrapper,
      });

      const input = screen.getByRole('combobox');
      await userEvent.click(input);
      await userEvent.paste('span.duration:>10ms');
      await userEvent.keyboard('{Enter}');

      await userEvent.click(input);
      await userEvent.paste(' random');

      const askSeer = await screen.findByText(/Ask AI to build your query/);
      await userEvent.click(askSeer);

      const askSeerInput = screen.getByRole('combobox', {
        name: 'Ask Seer with Natural Language',
      });

      await waitFor(() => {
        expect(askSeerInput).toHaveValue('span.duration is greater than 10ms random ');
      });
    });
  });

  describe('cross events', () => {
    it('displays only spans when the selected project has no cross-event data', async () => {
      render(<SpansTabContent datePageFilterProps={datePageFilterProps} />, {
        organization,
        additionalWrapper: Wrapper,
      });

      expect(
        screen.getByRole('button', {name: 'Add a cross event query'})
      ).toBeInTheDocument();

      await userEvent.click(
        screen.getByRole('button', {name: 'Add a cross event query'})
      );

      expect(screen.getByRole('menuitemradio', {name: 'Spans'})).toBeInTheDocument();
      expect(screen.queryByRole('menuitemradio', {name: 'Logs'})).not.toBeInTheDocument();
      expect(
        screen.queryByRole('menuitemradio', {name: 'Application Metrics'})
      ).not.toBeInTheDocument();
    });

    it('displays logs in the add dropdown and row selector when the selected project has logs', async () => {
      const logsProject = makeProject({id: '3', slug: 'logs-project', hasLogs: true});
      setProjects([logsProject]);

      render(<SpansTabContent datePageFilterProps={datePageFilterProps} />, {
        organization,
        additionalWrapper: Wrapper,
        initialRouterConfig: {
          location: {
            pathname: '/organizations/org-slug/explore/traces/',
            query: {crossEvents: JSON.stringify([{query: '', type: 'spans'}])},
          },
        },
      });

      await userEvent.click(
        screen.getByRole('button', {name: 'Add a cross event query'})
      );

      expect(screen.getByRole('menuitemradio', {name: 'Logs'})).toBeInTheDocument();

      await userEvent.keyboard('{Escape}');
      await userEvent.click(screen.getByRole('button', {name: /Spans/}));

      expect(screen.getByRole('option', {name: 'Logs'})).toBeInTheDocument();
    });

    it('hides the metrics option when tracemetrics is enabled but the selected project has no trace metrics', async () => {
      render(<SpansTabContent datePageFilterProps={datePageFilterProps} />, {
        organization: {
          ...organization,
          features: [...organization.features, 'tracemetrics-enabled'],
        },
        additionalWrapper: Wrapper,
      });

      await userEvent.click(
        screen.getByRole('button', {name: 'Add a cross event query'})
      );

      expect(
        screen.queryByRole('menuitemradio', {name: 'Application Metrics'})
      ).not.toBeInTheDocument();
    });

    it('displays the metrics option when tracemetrics is enabled and the selected project has trace metrics', async () => {
      const metricsProject = makeProject({
        id: '3',
        slug: 'metrics-project',
        hasTraceMetrics: true,
      });
      setProjects([metricsProject]);

      render(<SpansTabContent datePageFilterProps={datePageFilterProps} />, {
        organization: {
          ...organization,
          features: [...organization.features, 'tracemetrics-enabled'],
        },
        additionalWrapper: Wrapper,
      });

      await userEvent.click(
        screen.getByRole('button', {name: 'Add a cross event query'})
      );

      expect(
        screen.getByRole('menuitemradio', {name: 'Application Metrics'})
      ).toBeInTheDocument();
    });

    it('displays a dataset option when any selected project has that data type', async () => {
      const spansOnlyProject = makeProject({
        id: '3',
        slug: 'spans-only-project',
        hasLogs: false,
      });
      const logsProject = makeProject({id: '4', slug: 'logs-project', hasLogs: true});
      setProjects([spansOnlyProject, logsProject]);

      render(<SpansTabContent datePageFilterProps={datePageFilterProps} />, {
        organization,
        additionalWrapper: Wrapper,
      });

      await userEvent.click(
        screen.getByRole('button', {name: 'Add a cross event query'})
      );

      expect(screen.getByRole('menuitemradio', {name: 'Logs'})).toBeInTheDocument();
    });

    it('hides dataset options for unselected projects', async () => {
      const spansOnlyProject = makeProject({
        id: '3',
        slug: 'spans-only-project',
        hasLogs: false,
      });
      const logsProject = makeProject({id: '4', slug: 'logs-project', hasLogs: true});
      setProjects([spansOnlyProject, logsProject], [parseInt(spansOnlyProject.id, 10)]);

      render(<SpansTabContent datePageFilterProps={datePageFilterProps} />, {
        organization,
        additionalWrapper: Wrapper,
      });

      await userEvent.click(
        screen.getByRole('button', {name: 'Add a cross event query'})
      );

      expect(screen.queryByRole('menuitemradio', {name: 'Logs'})).not.toBeInTheDocument();
    });

    it('displays dataset options for all projects', async () => {
      const spansOnlyProject = makeProject({
        id: '3',
        slug: 'spans-only-project',
        hasLogs: false,
      });
      const logsProject = makeProject({id: '4', slug: 'logs-project', hasLogs: true});
      setProjects([spansOnlyProject, logsProject], [ALL_ACCESS_PROJECTS]);

      render(<SpansTabContent datePageFilterProps={datePageFilterProps} />, {
        organization,
        additionalWrapper: Wrapper,
      });

      await userEvent.click(
        screen.getByRole('button', {name: 'Add a cross event query'})
      );

      expect(screen.getByRole('menuitemradio', {name: 'Logs'})).toBeInTheDocument();
    });

    it('hides dataset options from non-member projects when My Projects is selected', async () => {
      const spansOnlyProject = makeProject({
        id: '3',
        slug: 'spans-only-project',
        hasLogs: false,
        hasTraceMetrics: false,
        isMember: true,
      });
      const logsAndMetricsProject = makeProject({
        id: '4',
        slug: 'logs-and-metrics-project',
        hasLogs: true,
        hasTraceMetrics: true,
        isMember: false,
      });
      setProjects([spansOnlyProject, logsAndMetricsProject], []);

      render(<SpansTabContent datePageFilterProps={datePageFilterProps} />, {
        organization: {
          ...organization,
          features: [...organization.features, 'tracemetrics-enabled'],
        },
        additionalWrapper: Wrapper,
      });

      await userEvent.click(
        screen.getByRole('button', {name: 'Add a cross event query'})
      );

      expect(screen.queryByRole('menuitemradio', {name: 'Logs'})).not.toBeInTheDocument();
      expect(
        screen.queryByRole('menuitemradio', {name: 'Application Metrics'})
      ).not.toBeInTheDocument();
    });

    it('adds a cross event query', async () => {
      const {router} = render(
        <SpansTabContent datePageFilterProps={datePageFilterProps} />,
        {organization, additionalWrapper: Wrapper}
      );

      await userEvent.click(
        screen.getByRole('button', {name: 'Add a cross event query'})
      );

      expect(screen.getByRole('menuitemradio', {name: 'Spans'})).toBeInTheDocument();
      await userEvent.click(screen.getByRole('menuitemradio', {name: 'Spans'}));

      await waitFor(() =>
        expect(router.location.query.crossEvents).toEqual(
          JSON.stringify([{query: '', type: 'spans'}])
        )
      );

      expect(trackAnalytics).toHaveBeenCalledWith(
        'trace.explorer.cross_event_added',
        expect.objectContaining({type: 'spans'})
      );
    });

    it('disables dropdown when there are 2 cross events', async () => {
      const logsProject = makeProject({id: '3', slug: 'logs-project', hasLogs: true});
      setProjects([logsProject]);

      render(<SpansTabContent datePageFilterProps={datePageFilterProps} />, {
        organization,
        additionalWrapper: Wrapper,
        initialRouterConfig: {
          location: {
            pathname: '/organizations/org-slug/explore/traces/',
            query: {
              crossEvents: JSON.stringify([
                {query: '', type: 'spans'},
                {query: '', type: 'logs'},
              ]),
            },
          },
        },
      });

      expect(
        await screen.findByRole('button', {name: 'Add a cross event query'})
      ).toBeInTheDocument();
      expect(
        screen.getByRole('button', {name: 'Add a cross event query'})
      ).toHaveAttribute('aria-disabled', 'true');
    });

    it('adds and removes an empty cross event search bar without refetching results', async () => {
      const logsProject = makeProject({id: '3', slug: 'logs-project', hasLogs: true});
      setProjects([logsProject]);

      const tableRequest = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/events/`,
        body: {},
      });
      const timeseriesRequest = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/events-timeseries/`,
        body: {timeSeries: []},
      });

      render(<SpansTabContent datePageFilterProps={datePageFilterProps} />, {
        organization,
        additionalWrapper: Wrapper,
      });

      await screen.findByText(/No spans found/);
      await waitFor(() => expect(timeseriesRequest).toHaveBeenCalled());
      const tableRequestCount = tableRequest.mock.calls.length;
      const timeseriesRequestCount = timeseriesRequest.mock.calls.length;

      await userEvent.click(
        screen.getByRole('button', {name: 'Add a cross event query'})
      );

      expect(screen.getByRole('menuitemradio', {name: 'Logs'})).toBeInTheDocument();
      await userEvent.click(screen.getByRole('menuitemradio', {name: 'Logs'}));

      expect(
        screen.getByPlaceholderText('Search for logs, users, tags, and more')
      ).toBeInTheDocument();

      expect(tableRequest).toHaveBeenCalledTimes(tableRequestCount);
      expect(timeseriesRequest).toHaveBeenCalledTimes(timeseriesRequestCount);

      await userEvent.click(screen.getByLabelText('Remove cross event search for logs'));

      expect(
        screen.queryByPlaceholderText('Search for logs, users, tags, and more')
      ).not.toBeInTheDocument();
      expect(tableRequest).toHaveBeenCalledTimes(tableRequestCount);
      expect(timeseriesRequest).toHaveBeenCalledTimes(timeseriesRequestCount);
    });

    it('can remove a cross event query', async () => {
      const logsProject = makeProject({id: '3', slug: 'logs-project', hasLogs: true});
      setProjects([logsProject]);

      render(<SpansTabContent datePageFilterProps={datePageFilterProps} />, {
        organization,
        additionalWrapper: Wrapper,
        initialRouterConfig: {
          location: {
            pathname: '/organizations/org-slug/explore/traces/',
            query: {crossEvents: JSON.stringify([{query: '', type: 'logs'}])},
          },
        },
      });

      expect(
        await screen.findByPlaceholderText('Search for logs, users, tags, and more')
      ).toBeInTheDocument();

      await userEvent.click(screen.getByLabelText('Remove cross event search for logs'));

      expect(
        screen.queryByPlaceholderText('Search for logs, users, tags, and more')
      ).not.toBeInTheDocument();

      expect(trackAnalytics).toHaveBeenCalledWith(
        'trace.explorer.cross_event_removed',
        expect.objectContaining({type: 'logs'})
      );
    });

    it('changes the cross event search bar when dataset changed', async () => {
      const logsProject = makeProject({id: '3', slug: 'logs-project', hasLogs: true});
      setProjects([logsProject]);

      render(<SpansTabContent datePageFilterProps={datePageFilterProps} />, {
        organization,
        additionalWrapper: Wrapper,
        initialRouterConfig: {
          location: {
            pathname: '/organizations/org-slug/explore/traces/',
            query: {crossEvents: JSON.stringify([{query: '', type: 'spans'}])},
          },
        },
      });

      await userEvent.click(screen.getByRole('button', {name: /Spans/}));
      await userEvent.click(screen.getByRole('option', {name: 'Logs'}));

      expect(
        screen.getByPlaceholderText('Search for logs, users, tags, and more')
      ).toBeInTheDocument();

      expect(trackAnalytics).toHaveBeenCalledWith(
        'trace.explorer.cross_event_changed',
        expect.objectContaining({new_type: 'logs', old_type: 'spans'})
      );
    });

    it('renders disabled cross event search bar when the limit is reached', async () => {
      const logsProject = makeProject({id: '3', slug: 'logs-project', hasLogs: true});
      setProjects([logsProject]);

      render(<SpansTabContent datePageFilterProps={datePageFilterProps} />, {
        organization,
        additionalWrapper: Wrapper,
        initialRouterConfig: {
          location: {
            pathname: '/organizations/org-slug/explore/traces/',
            query: {
              crossEvents: JSON.stringify([
                {query: '', type: 'spans'},
                {query: '', type: 'logs'},
                {query: '', type: 'logs'},
              ]),
            },
          },
        },
      });

      expect(
        (await screen.findAllByTestId('search-query-builder')).pop()
      ).toHaveAttribute('aria-disabled', 'true');
    });

    it('disables Attribute Breakdowns tab when cross events are present', async () => {
      const logsProject = makeProject({id: '3', slug: 'logs-project', hasLogs: true});
      setProjects([logsProject]);

      render(<SpansTabContent datePageFilterProps={datePageFilterProps} />, {
        organization: {...organization, features: [...organization.features]},
        additionalWrapper: Wrapper,
        initialRouterConfig: {
          location: {
            pathname: '/organizations/org-slug/explore/traces/',
            query: {crossEvents: JSON.stringify([{query: '', type: 'logs'}])},
          },
        },
      });

      const attributeBreakdownsTab = await screen.findByRole('tab', {
        name: /Attribute Breakdowns/,
      });
      expect(attributeBreakdownsTab).toHaveAttribute('aria-disabled', 'true');
    });

    it('disables Trace Samples tab when cross events are present', async () => {
      const logsProject = makeProject({id: '3', slug: 'logs-project', hasLogs: true});
      setProjects([logsProject]);

      render(<SpansTabContent datePageFilterProps={datePageFilterProps} />, {
        organization: {...organization, features: [...organization.features]},
        additionalWrapper: Wrapper,
        initialRouterConfig: {
          location: {
            pathname: '/organizations/org-slug/explore/traces/',
            query: {
              crossEvents: JSON.stringify([{query: '', type: 'logs'}]),
              table: 'trace',
            },
          },
        },
      });

      const traceSamplesTab = screen.getByRole('tab', {name: 'Trace Samples'});
      expect(traceSamplesTab).toHaveAttribute('aria-disabled', 'true');
      expect(traceSamplesTab).toBeVisible();

      await userEvent.hover(traceSamplesTab);
      expect(
        await screen.findByText(
          'Trace samples do not yet work with Cross-Event queries. Use the Spans tab instead.'
        )
      ).toBeInTheDocument();

      await waitFor(() => {
        expect(screen.getByRole('tab', {name: 'Span Samples'})).toHaveAttribute(
          'aria-selected',
          'true'
        );
      });
    });

    it('switches from Attribute Breakdowns to Span tab when cross event is added', async () => {
      render(<SpansTabContent datePageFilterProps={datePageFilterProps} />, {
        organization: {...organization, features: [...organization.features]},
        additionalWrapper: Wrapper,
        initialRouterConfig: {
          location: {
            pathname: '/organizations/org-slug/explore/traces/',
            query: {table: 'attribute_breakdowns'},
          },
        },
      });

      // Initially on Attribute Breakdowns tab
      expect(screen.getByRole('tab', {name: /Attribute Breakdowns/})).toHaveAttribute(
        'aria-selected',
        'true'
      );

      // Add a cross event
      await userEvent.click(
        screen.getByRole('button', {name: 'Add a cross event query'})
      );
      await userEvent.click(screen.getByRole('menuitemradio', {name: 'Spans'}));

      // Should switch to Span tab
      await waitFor(() => {
        expect(screen.getByRole('tab', {name: 'Span Samples'})).toHaveAttribute(
          'aria-selected',
          'true'
        );
      });
    });

    it('switches from Trace Samples to Span tab when cross event is added', async () => {
      render(<SpansTabContent datePageFilterProps={datePageFilterProps} />, {
        organization: {...organization, features: [...organization.features]},
        additionalWrapper: Wrapper,
        initialRouterConfig: {
          location: {
            pathname: '/organizations/org-slug/explore/traces/',
            query: {table: 'trace'},
          },
        },
      });

      expect(screen.getByRole('tab', {name: 'Trace Samples'})).toHaveAttribute(
        'aria-selected',
        'true'
      );

      await userEvent.click(
        screen.getByRole('button', {name: 'Add a cross event query'})
      );
      await userEvent.click(screen.getByRole('menuitemradio', {name: 'Spans'}));

      await waitFor(() => {
        expect(screen.getByRole('tab', {name: 'Span Samples'})).toHaveAttribute(
          'aria-selected',
          'true'
        );
      });
    });
  });
});
