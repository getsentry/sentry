import {LogFixture, LogFixtureMeta} from 'sentry-fixture/log';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {ProjectFixture} from 'sentry-fixture/project';
import {ReleaseFixture} from 'sentry-fixture/release';
import {UserFixture} from 'sentry-fixture/user';

import {
  act,
  render,
  renderGlobalModal,
  screen,
  userEvent,
  waitFor,
  within,
} from 'sentry-test/reactTestingLibrary';

import {PageFiltersStore} from 'sentry/components/pageFilters/store';
import {ConfigStore} from 'sentry/stores/configStore';
import {ProjectsStore} from 'sentry/stores/projectsStore';
import * as analytics from 'sentry/utils/analytics';
import {LogsAnalyticsPageSource} from 'sentry/utils/analytics/logsAnalyticsEvent';
import * as qs from 'sentry/utils/url/qs';
import {LOGS_CURSOR_KEY} from 'sentry/views/explore/contexts/logs/constants';
import {LOGS_AUTO_REFRESH_KEY} from 'sentry/views/explore/contexts/logs/logsAutoRefreshContext';
import {
  LOGS_ANCHOR_TIMESTAMP_KEY,
  LOGS_FIELDS_KEY,
  LOGS_GROUP_BY_KEY,
  LOGS_QUERY_KEY,
  LOGS_ROW_ID_KEY,
} from 'sentry/views/explore/contexts/logs/logsPageParams';
import {LOGS_SORT_BYS_KEY} from 'sentry/views/explore/contexts/logs/sortBys';
import {type TraceItemResponseAttribute} from 'sentry/views/explore/hooks/useTraceItemDetails';
import {DEFAULT_TRACE_ITEM_HOVER_TIMEOUT} from 'sentry/views/explore/logs/constants';
import {LogsQueryParamsProvider} from 'sentry/views/explore/logs/logsQueryParamsProvider';
import {LogsSidebarProvider} from 'sentry/views/explore/logs/logsSidebarContext';
import {LOGS_PINNED_KEY} from 'sentry/views/explore/logs/pinning/useLogsPinning';
import {OurLogKnownFieldKey} from 'sentry/views/explore/logs/types';
import {ID_KEY, TITLE_KEY} from 'sentry/views/explore/queryParams/savedQuery';
import {MAX_FILTER_NAME_LENGTH} from 'sentry/views/settings/project/projectFilters/customFilterModal';

import {LogRowContent} from './logsTableRow';

function ProviderWrapper({children}: {children?: React.ReactNode}) {
  return (
    <LogsQueryParamsProvider
      analyticsPageSource={LogsAnalyticsPageSource.EXPLORE_LOGS}
      source="location"
    >
      <table>
        <tbody>{children}</tbody>
      </table>
    </LogsQueryParamsProvider>
  );
}

function FrozenProviderWrapper({children}: {children?: React.ReactNode}) {
  return (
    <LogsQueryParamsProvider
      analyticsPageSource={LogsAnalyticsPageSource.TRACE_DETAILS}
      source="state"
      freeze={{traceId: '7b91699f'}}
    >
      <table>
        <tbody>{children}</tbody>
      </table>
    </LogsQueryParamsProvider>
  );
}

describe('logsTableRow', () => {
  let stacktraceLinkMock: jest.Mock;
  let releaseMock: jest.Mock;
  let rowDetailsMock: jest.Mock;
  const organization = OrganizationFixture({features: ['ourlogs-enabled']});
  const project = ProjectFixture();
  const projects = [project];
  const release = ReleaseFixture({authors: [UserFixture()]});
  ProjectsStore.loadInitialData(projects);

  // These are the values in the actual row - e.g., the ones loaded before you click the row
  const rowData = LogFixture({
    [OurLogKnownFieldKey.ID]: '1',
    [OurLogKnownFieldKey.PROJECT_ID]: project.id,
    [OurLogKnownFieldKey.ORGANIZATION_ID]: Number(organization.id),
    [OurLogKnownFieldKey.TRACE_ID]: '7b91699f',
    [OurLogKnownFieldKey.SEVERITY]: 'info',
  });
  const rowDataTimestamp =
    Number(rowData[OurLogKnownFieldKey.TIMESTAMP_PRECISE]) / 1_000_000_000;

  // These are the detailed attributes of the row - only displayed when you click the row.
  const rowDetails = [
    ...Object.entries(rowData),
    ...Object.entries({
      [OurLogKnownFieldKey.SPAN_ID]: 'faded0',
      [OurLogKnownFieldKey.CODE_FUNCTION_NAME]: 'derp',
      [OurLogKnownFieldKey.CODE_LINE_NUMBER]: '10',
      [OurLogKnownFieldKey.CODE_FILE_PATH]: 'herp/merp/derp.py',
      [OurLogKnownFieldKey.RELEASE]: release.version, // Needed otherwise stacktrace link will also not load
      [OurLogKnownFieldKey.SDK_NAME]: 'sentry.python',
      [OurLogKnownFieldKey.SDK_VERSION]: '2.27.0',
    }),
  ].map(
    ([k, v]) =>
      ({
        name: k,
        value: v,
        type: typeof v === 'string' ? 'str' : 'float',
      }) as TraceItemResponseAttribute
  );

  const rowDataWithCodeFilePath = LogFixture({
    [OurLogKnownFieldKey.ID]: '2',
    [OurLogKnownFieldKey.PROJECT_ID]: project.id,
    [OurLogKnownFieldKey.ORGANIZATION_ID]: Number(organization.id),
    // Code file path fields
    [OurLogKnownFieldKey.CODE_FUNCTION_NAME]: 'derp',
    [OurLogKnownFieldKey.CODE_LINE_NUMBER]: '10',
    [OurLogKnownFieldKey.CODE_FILE_PATH]: 'herp/merp/derp.py',
    [OurLogKnownFieldKey.RELEASE]: release.version, // Needed otherwise stacktrace link will also not load
  });

  const truncatedMessage = `${'a'.repeat(128)}...`;
  const fullMessage = 'a'.repeat(300);

  const rowDataWithTruncatedMessage = LogFixture({
    [OurLogKnownFieldKey.ID]: '9',
    [OurLogKnownFieldKey.PROJECT_ID]: project.id,
    [OurLogKnownFieldKey.ORGANIZATION_ID]: Number(organization.id),
    [OurLogKnownFieldKey.MESSAGE]: truncatedMessage,
  });

  const rowDataWithScrubbedFields = LogFixture({
    [OurLogKnownFieldKey.ID]: '3',
    [OurLogKnownFieldKey.PROJECT_ID]: project.id,
    [OurLogKnownFieldKey.ORGANIZATION_ID]: Number(organization.id),
    password: '[Filtered]',
    not_zzz_not_exact_match: 'redacted2',
  });

  const initialRouterConfig = {
    location: {
      pathname: `/organizations/${organization.slug}/explore/logs/`,
      query: {
        [LOGS_FIELDS_KEY]: ['timestamp', 'message'],
        [LOGS_SORT_BYS_KEY]: '-timestamp',
      },
    },
    route: '/organizations/:orgId/explore/logs/',
  };

  const initialRouterConfigWithCodeFilePath = {
    ...initialRouterConfig,
    location: {
      ...initialRouterConfig.location,
      query: {
        [LOGS_FIELDS_KEY]: ['timestamp', 'message', OurLogKnownFieldKey.CODE_FILE_PATH],
        [LOGS_SORT_BYS_KEY]: '-timestamp',
      },
    },
  };

  const initialRouterConfigWithScrubbedFields = {
    ...initialRouterConfig,
    location: {
      ...initialRouterConfig.location,
      query: {
        [LOGS_FIELDS_KEY]: [
          'timestamp',
          'message',
          'password',
          'not_zzz_not_exact_match',
        ],
        [LOGS_SORT_BYS_KEY]: '-timestamp',
      },
    },
  };

  beforeEach(() => {
    jest.restoreAllMocks();
    MockApiClient.clearMockResponses();

    ProjectsStore.loadInitialData([project]);

    PageFiltersStore.init();
    PageFiltersStore.onInitializeUrlState({
      projects: [parseInt(project.id, 10)],
      environments: [],
      datetime: {period: '14d', start: null, end: null, utc: null},
    });

    stacktraceLinkMock = MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/${projects[0]!.slug}/stacktrace-link/`,
      method: 'GET',
      body: {
        sourceUrl: 'https://github.com/example/repo/blob/main/file.py',
        integrations: [],
      },
    });

    releaseMock = MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/${project.slug}/releases/${encodeURIComponent(release.version)}/`,
      body: [release],
    });

    rowDetailsMock = MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/${project.slug}/trace-items/${rowData[OurLogKnownFieldKey.ID]}/`,
      method: 'GET',
      body: {
        itemId: rowData[OurLogKnownFieldKey.ID],
        links: null,
        meta: {},
        timestamp: rowData[OurLogKnownFieldKey.TIMESTAMP],
        attributes: rowDetails,
      },
    });

    // Mock for rowDataWithCodeFilePath
    MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/${project.slug}/trace-items/${rowDataWithCodeFilePath[OurLogKnownFieldKey.ID]}/`,
      method: 'GET',
      body: {
        itemId: rowDataWithCodeFilePath[OurLogKnownFieldKey.ID],
        links: null,
        meta: {},
        timestamp: rowDataWithCodeFilePath[OurLogKnownFieldKey.TIMESTAMP],
        attributes: Object.entries(rowDataWithCodeFilePath).map(
          ([k, v]) =>
            ({
              name: k,
              value: v,
              type: typeof v === 'string' ? 'str' : 'float',
            }) as TraceItemResponseAttribute
        ),
      },
    });

    MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/${project.slug}/trace-items/${rowDataWithTruncatedMessage[OurLogKnownFieldKey.ID]}/`,
      method: 'GET',
      body: {
        itemId: rowDataWithTruncatedMessage[OurLogKnownFieldKey.ID],
        links: null,
        meta: {},
        timestamp: rowDataWithTruncatedMessage[OurLogKnownFieldKey.TIMESTAMP],
        attributes: Object.entries({
          ...rowDataWithTruncatedMessage,
          [OurLogKnownFieldKey.MESSAGE]: fullMessage,
        }).map(
          ([k, v]) =>
            ({
              name: k,
              value: v,
              type: typeof v === 'string' ? 'str' : 'float',
            }) as TraceItemResponseAttribute
        ),
      },
    });

    // Mock for project details needed by AnnotatedAttributeTooltip (pii config)
    MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/${project.slug}/`,
      method: 'GET',
      body: {
        ...project,
        relayPiiConfig: JSON.stringify({
          rules: {0: {type: 'mac', redaction: {method: 'replace', text: 'ITS_GONE'}}},
          applications: {not_zzz_not_exact_match: ['0']},
        }),
      },
    });
  });

  afterEach(() => {
    jest.useRealTimers();
  });

  it('uses the row hint for expanded details and the debug API link', async () => {
    const previousUser = ConfigStore.get('user');
    try {
      render(
        <LogRowContent
          dataRow={rowData}
          highlightTerms={[]}
          meta={{...LogFixtureMeta(rowData), routingHint: 'unrelated-table-hint'}}
          routingHint=" opaque+/== "
          isExpanded
          sharedHoverTimeoutRef={{current: null}}
        />,
        {organization, initialRouterConfig, additionalWrapper: ProviderWrapper}
      );

      act(() => ConfigStore.set('user', UserFixture({isSuperuser: true})));
      const link = await screen.findByRole('button', {name: 'Debug JSON'});
      expect(
        new URL(link.getAttribute('href')!, 'https://sentry.io').searchParams.get(
          'routing_hint'
        )
      ).toBe(' opaque+/== ');
      expect(rowDetailsMock.mock.calls[0]![1].query.routing_hint).toBe(' opaque+/== ');
    } finally {
      act(() => ConfigStore.set('user', previousUser));
    }
  });

  it('links to the JSON of the log', async () => {
    render(
      <LogRowContent
        dataRow={rowData}
        highlightTerms={[]}
        meta={LogFixtureMeta(rowData)}
        routingHint=" opaque+/== "
        isExpanded
        sharedHoverTimeoutRef={{current: null}}
      />,
      {organization, initialRouterConfig, additionalWrapper: ProviderWrapper}
    );

    const link = await screen.findByRole('button', {name: 'JSON'});
    const url = new URL(link.getAttribute('href')!, 'https://sentry.io');
    expect(url.pathname).toBe(
      `/api/0/projects/${organization.slug}/${project.slug}/trace-items/${rowData[OurLogKnownFieldKey.ID]}/`
    );
    expect(Object.fromEntries(url.searchParams)).toEqual({
      item_type: 'logs',
      trace_id: rowData[OurLogKnownFieldKey.TRACE_ID],
      timestamp: String(Math.trunc(rowDataTimestamp)),
      routing_hint: ' opaque+/== ',
    });
    expect(screen.queryByRole('button', {name: 'Debug JSON'})).not.toBeInTheDocument();
  });

  it('hovering the row causes prefetching of the row details', async () => {
    jest.useFakeTimers();
    expect(rowDetailsMock).toHaveBeenCalledTimes(0);
    render(
      <LogRowContent
        dataRow={rowData}
        routingHint="row-hint"
        highlightTerms={[]}
        meta={LogFixtureMeta(rowData)}
        sharedHoverTimeoutRef={{current: null}}
      />,
      {organization, initialRouterConfig, additionalWrapper: ProviderWrapper}
    );

    expect(screen.queryByLabelText('Toggle trace details')).not.toBeInTheDocument(); // Fake button
    const row = screen.getByTestId('log-table-row');
    await userEvent.hover(row, {delay: null});

    expect(rowDetailsMock).toHaveBeenCalledTimes(0);
    expect(screen.getByLabelText('Toggle trace details')).toBeInTheDocument(); // Real button immediately rendered

    // Wrap timer advancement in act to avoid warnings
    act(() => {
      jest.advanceTimersByTime(DEFAULT_TRACE_ITEM_HOVER_TIMEOUT + 1);
    });

    await waitFor(() => {
      // Prefetching is triggered after the hover timeout
      expect(rowDetailsMock).toHaveBeenCalledTimes(1);
    });
    // Flush the .then() callback that reads cached data after prefetch
    await act(async () => {});
    expect(rowDetailsMock.mock.calls[0]![1].query).toMatchObject({
      timestamp: Math.trunc(rowDataTimestamp),
      routing_hint: 'row-hint',
    });
    expect(rowDetailsMock.mock.calls[0]![1].query).not.toHaveProperty('statsPeriod');
  });

  it('hovering an embedded row causes prefetching of the row details', async () => {
    jest.useFakeTimers();
    expect(rowDetailsMock).toHaveBeenCalledTimes(0);
    render(
      <LogRowContent
        dataRow={rowData}
        highlightTerms={[]}
        meta={LogFixtureMeta(rowData)}
        sharedHoverTimeoutRef={{current: null}}
        embedded
        blockRowExpanding
        onEmbeddedRowClick={jest.fn()}
      />,
      {organization, initialRouterConfig, additionalWrapper: ProviderWrapper}
    );

    const row = screen.getByTestId('log-table-row');
    await userEvent.hover(row, {delay: null});

    act(() => {
      jest.advanceTimersByTime(DEFAULT_TRACE_ITEM_HOVER_TIMEOUT + 1);
    });

    await waitFor(() => {
      expect(rowDetailsMock).toHaveBeenCalledTimes(1);
    });
    // Flush the .then() callback that reads cached data after prefetch
    await act(async () => {});
  });

  it('renders row details', async () => {
    render(
      <LogRowContent
        dataRow={rowData}
        highlightTerms={[]}
        meta={LogFixtureMeta(rowData)}
        sharedHoverTimeoutRef={{current: null}}
      />,
      {organization, initialRouterConfig, additionalWrapper: ProviderWrapper}
    );

    // Check that the log body and timestamp are rendered
    expect(screen.getByText('test log body')).toBeInTheDocument();
    expect(screen.getByText('Apr 10, 2025 7:21:10.049 PM')).toBeInTheDocument(); // This is using precise timestamp on log fixture, which overrides passed regular timestamp.

    // Expand the row to show the attributes
    const logTableRow = await screen.findByTestId('log-table-row');
    expect(logTableRow).toBeInTheDocument();

    // At this point, useStacktraceLink should not have been called with enabled: true
    expect(stacktraceLinkMock).not.toHaveBeenCalledWith(
      expect.anything(),
      expect.objectContaining({enabled: true})
    );
    expect(releaseMock).not.toHaveBeenCalledWith(
      expect.anything(),
      expect.objectContaining({enabled: true})
    );

    expect(rowDetailsMock).toHaveBeenCalledTimes(0);
    expect(stacktraceLinkMock).toHaveBeenCalledTimes(0);
    expect(releaseMock).toHaveBeenCalledTimes(0);

    await userEvent.click(logTableRow);

    // Check that there is nothing overflowing in the table row
    function hasNoWrapRecursive(element: HTMLElement) {
      const children = element.children;
      for (const child of children) {
        if (getComputedStyle(child).whiteSpace === 'nowrap') {
          return true;
        }
        if (child instanceof HTMLElement && hasNoWrapRecursive(child)) {
          return true;
        }
      }
      return false;
    }
    expect(hasNoWrapRecursive(logTableRow)).toBe(false);

    await waitFor(() => {
      expect(rowDetailsMock).toHaveBeenCalledTimes(1);
    });
    expect(rowDetailsMock.mock.calls[0]![1].query).toMatchObject({
      timestamp: Math.trunc(rowDataTimestamp),
    });
    expect(rowDetailsMock.mock.calls[0]![1].query).not.toHaveProperty('statsPeriod');

    // Even after clicking, useStacktraceLink should be called with enabled: true since the details have disableLazyLoad: true
    expect(stacktraceLinkMock).toHaveBeenCalledWith(
      `/projects/${organization.slug}/${project.slug}/stacktrace-link/`,
      expect.objectContaining({
        query: expect.objectContaining({
          lineNo: 10,
          file: 'herp/merp/derp.py',
          sdkName: 'sentry.python',
        }),
      })
    );

    // Check that the span ID is rendered in the expanded details
    expect(screen.getByTestId('tree-key-span_id')).toBeInTheDocument();

    // Check that the attribute values are rendered
    expect(screen.queryByText(projects[0]!.id)).not.toBeInTheDocument();
    expect(screen.getAllByText('info')).toHaveLength(2); // Severity circle and text
    expect(screen.getByText('7b91699f')).toBeInTheDocument();

    // Check that the attributes keys are rendered
    expect(screen.getByTestId('tree-key-severity')).toBeInTheDocument();
    expect(screen.getByTestId('tree-key-severity')).toHaveTextContent('severity');

    // Check that the custom renderer works
    expect(screen.getByTestId('tree-key-trace')).toHaveTextContent('trace');
    const traceLink = screen.getByRole('link', {name: '7b91699f'});
    expect(traceLink).toHaveAttribute(
      'href',
      '/organizations/org-slug/explore/logs/trace/7b91699f/?logsSortBys=-timestamp&source=logs&timestamp=1743695410'
    );

    // The code file path should be rendered but not as a link until hover
    expect(screen.getByText('herp/merp/derp.py')).toBeInTheDocument();

    // Verify that useStacktraceLink was not called with enabled: true
    expect(stacktraceLinkMock).not.toHaveBeenCalledWith(
      expect.anything(),
      expect.objectContaining({enabled: true})
    );
  });

  it('renders a received time in the details timestamp tooltip when the observed timestamp uses its internal name', async () => {
    const {
      [OurLogKnownFieldKey.OBSERVED_TIMESTAMP_PRECISE]: observedTimestamp,
      ...rowDataWithInternalObservedTimestamp
    } = LogFixture({
      [OurLogKnownFieldKey.ID]: '4',
      [OurLogKnownFieldKey.PROJECT_ID]: project.id,
      [OurLogKnownFieldKey.ORGANIZATION_ID]: Number(organization.id),
    });

    MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/${project.slug}/trace-items/4/`,
      method: 'GET',
      body: {
        itemId: '4',
        links: null,
        meta: {},
        timestamp: rowDataWithInternalObservedTimestamp[OurLogKnownFieldKey.TIMESTAMP],
        attributes: [
          ...Object.entries(rowDataWithInternalObservedTimestamp).map(
            ([k, v]) =>
              ({
                name: k,
                value: v,
                type: typeof v === 'string' ? 'str' : 'float',
              }) as TraceItemResponseAttribute
          ),
          {
            name: OurLogKnownFieldKey.OBSERVED_TIMESTAMP_NANOS,
            value: String(observedTimestamp),
            type: 'str',
          },
        ],
      },
    });

    render(
      <LogRowContent
        dataRow={rowDataWithInternalObservedTimestamp}
        highlightTerms={[]}
        meta={LogFixtureMeta(rowDataWithInternalObservedTimestamp)}
        sharedHoverTimeoutRef={{current: null}}
      />,
      {organization, initialRouterConfig, additionalWrapper: ProviderWrapper}
    );

    await userEvent.click(await screen.findByTestId('log-table-row'));

    const attributesTree = await screen.findByTestId('fields-tree');
    const [treeTimestamp] = within(attributesTree).getAllByText(
      'Apr 10, 2025 7:21:10.049 PM'
    );
    await userEvent.hover(treeTimestamp!);

    expect(await screen.findByText('Received')).toBeInTheDocument();
    expect(screen.getByText('Apr 10, 2025 7:21:10 PM UTC')).toBeInTheDocument();
  });

  it('adds a connected spans action to the log message dropdown', async () => {
    const rowDataWithQuotedMessage = {
      ...rowData,
      [OurLogKnownFieldKey.MESSAGE]: 'test "quoted" log body',
    };
    MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/${project.slug}/trace-items/${rowDataWithQuotedMessage[OurLogKnownFieldKey.ID]}/`,
      method: 'GET',
      body: {
        itemId: rowDataWithQuotedMessage[OurLogKnownFieldKey.ID],
        links: null,
        meta: {},
        timestamp: rowDataWithQuotedMessage[OurLogKnownFieldKey.TIMESTAMP],
        attributes: Object.entries(rowDataWithQuotedMessage).map(
          ([k, v]) =>
            ({
              name: k,
              value: v,
              type: typeof v === 'string' ? 'str' : 'float',
            }) as TraceItemResponseAttribute
        ),
      },
    });

    render(
      <LogRowContent
        dataRow={rowDataWithQuotedMessage}
        highlightTerms={[]}
        meta={LogFixtureMeta(rowDataWithQuotedMessage)}
        sharedHoverTimeoutRef={{current: null}}
        showExploreConnectedSpansLink
      />,
      {organization, initialRouterConfig, additionalWrapper: ProviderWrapper}
    );

    const logTableRow = await screen.findByTestId('log-table-row');
    await userEvent.hover(logTableRow);
    const messageCell = await screen.findByTestId('log-table-cell-message');
    await userEvent.click(within(messageCell).getByRole('button', {name: 'Actions'}));

    const link = await waitFor(() => {
      const anchor = screen.getByText('Explore connected spans').closest('a');
      expect(anchor).not.toBeNull();
      return anchor!;
    });
    for (const label of ['Copy to clipboard', 'Add to filter', 'Exclude from filter']) {
      const menuItem = await screen.findByText(label);
      expect(menuItem.compareDocumentPosition(link)).toBe(
        Node.DOCUMENT_POSITION_FOLLOWING
      );
    }

    const href = link.getAttribute('href')!;
    expect(href.startsWith(`/organizations/${organization.slug}/explore/traces/?`)).toBe(
      true
    );

    const parsedQuery = qs.parse(href.split('?')[1]!);
    expect(parsedQuery).toEqual(
      expect.objectContaining({
        mode: 'samples',
        project: project.id,
        referrer: 'trace-logs-table-similar-spans',
        statsPeriod: '24h',
      })
    );
    expect(JSON.parse(parsedQuery.crossEvents as string)).toEqual([
      {type: 'logs', query: 'message:"test \\"quoted\\" log body"'},
    ]);
  });

  it('uses the untruncated message for the connected spans link when the table value was truncated', async () => {
    render(
      <LogRowContent
        dataRow={rowDataWithTruncatedMessage}
        highlightTerms={[]}
        meta={LogFixtureMeta(rowDataWithTruncatedMessage)}
        sharedHoverTimeoutRef={{current: null}}
        showExploreConnectedSpansLink
      />,
      {organization, initialRouterConfig, additionalWrapper: ProviderWrapper}
    );

    const logTableRow = await screen.findByTestId('log-table-row');
    await userEvent.hover(logTableRow);
    const messageCell = await screen.findByTestId('log-table-cell-message');
    await userEvent.click(within(messageCell).getByRole('button', {name: 'Actions'}));

    await waitFor(() => {
      const href = screen
        .getByText('Explore connected spans')
        .closest('a')!
        .getAttribute('href')!;
      expect(JSON.parse(qs.parse(href.split('?')[1]!).crossEvents as string)).toEqual([
        {type: 'logs', query: `message:"${fullMessage}"`},
      ]);
    });
  });

  it('resolves the untruncated message when connected spans is clicked before the details load', async () => {
    // Hold the details response open so the item is still unresolved when clicked,
    // rather than racing the hover prefetch for that window.
    let releaseDetails = () => {};
    const detailsHeld = new Promise<void>(resolve => {
      releaseDetails = resolve;
    });
    MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/${project.slug}/trace-items/${rowDataWithTruncatedMessage[OurLogKnownFieldKey.ID]}/`,
      method: 'GET',
      asyncDelay: detailsHeld,
      body: {
        itemId: rowDataWithTruncatedMessage[OurLogKnownFieldKey.ID],
        links: null,
        meta: {},
        timestamp: rowDataWithTruncatedMessage[OurLogKnownFieldKey.TIMESTAMP],
        attributes: Object.entries({
          ...rowDataWithTruncatedMessage,
          [OurLogKnownFieldKey.MESSAGE]: fullMessage,
        }).map(
          ([k, v]) =>
            ({
              name: k,
              value: v,
              type: typeof v === 'string' ? 'str' : 'float',
            }) as TraceItemResponseAttribute
        ),
      },
    });

    const {router} = render(
      <LogRowContent
        dataRow={rowDataWithTruncatedMessage}
        highlightTerms={[]}
        meta={LogFixtureMeta(rowDataWithTruncatedMessage)}
        sharedHoverTimeoutRef={{current: null}}
        showExploreConnectedSpansLink
      />,
      {organization, initialRouterConfig, additionalWrapper: ProviderWrapper}
    );

    const logTableRow = await screen.findByTestId('log-table-row');
    await userEvent.hover(logTableRow, {delay: null});
    const messageCell = await screen.findByTestId('log-table-cell-message');
    await userEvent.click(within(messageCell).getByRole('button', {name: 'Actions'}));
    await userEvent.click(await screen.findByText('Explore connected spans'));

    releaseDetails();

    await waitFor(() => {
      expect(JSON.parse(router.location.query.crossEvents as string)).toEqual([
        {type: 'logs', query: `message:"${fullMessage}"`},
      ]);
    });
  });

  it('navigates with the truncated message when connected spans cannot load the details', async () => {
    const onExpand = jest.fn();
    MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/${project.slug}/trace-items/${rowDataWithTruncatedMessage[OurLogKnownFieldKey.ID]}/`,
      method: 'GET',
      statusCode: 500,
    });

    const {router} = render(
      <LogRowContent
        dataRow={rowDataWithTruncatedMessage}
        highlightTerms={[]}
        meta={LogFixtureMeta(rowDataWithTruncatedMessage)}
        onExpand={onExpand}
        sharedHoverTimeoutRef={{current: null}}
        showExploreConnectedSpansLink
      />,
      {organization, initialRouterConfig, additionalWrapper: ProviderWrapper}
    );

    const logTableRow = await screen.findByTestId('log-table-row');
    await userEvent.hover(logTableRow, {delay: null});
    const messageCell = await screen.findByTestId('log-table-cell-message');
    await userEvent.click(within(messageCell).getByRole('button', {name: 'Actions'}));
    await userEvent.click(await screen.findByText('Explore connected spans'));

    await waitFor(() => {
      expect(JSON.parse(router.location.query.crossEvents as string)).toEqual([
        {type: 'logs', query: `message:"${truncatedMessage}"`},
      ]);
    });
    expect(onExpand).not.toHaveBeenCalled();
  });

  it('does not show string filter actions for numeric fields', async () => {
    const numericField = 'custom.duration';
    const numericRowData = LogFixture({...rowData, [numericField]: 123});
    const numericFieldRouterConfig = structuredClone(initialRouterConfig);
    numericFieldRouterConfig.location.query[LOGS_FIELDS_KEY] = [numericField];

    render(
      <LogRowContent
        dataRow={numericRowData}
        highlightTerms={[]}
        meta={LogFixtureMeta(numericRowData)}
        sharedHoverTimeoutRef={{current: null}}
      />,
      {
        organization,
        initialRouterConfig: numericFieldRouterConfig,
        additionalWrapper: ProviderWrapper,
      }
    );

    await userEvent.hover(await screen.findByTestId('log-table-row'));
    const numericCell = await screen.findByTestId(`log-table-cell-${numericField}`);
    await userEvent.click(within(numericCell).getByRole('button', {name: 'Actions'}));

    expect(
      await screen.findByRole('menuitemradio', {name: 'Copy to clipboard'})
    ).toBeInTheDocument();
    expect(
      screen.queryByRole('menuitemradio', {name: 'Add to filter'})
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole('menuitemradio', {name: 'Exclude from filter'})
    ).not.toBeInTheDocument();
  });

  it('uses the message template for the message cell action filter when available', async () => {
    const rowDataWithTemplate = LogFixture({
      [OurLogKnownFieldKey.ID]: '1',
      [OurLogKnownFieldKey.PROJECT_ID]: project.id,
      [OurLogKnownFieldKey.ORGANIZATION_ID]: Number(organization.id),
      [OurLogKnownFieldKey.MESSAGE]: 'User 123 logged in',
      [OurLogKnownFieldKey.TEMPLATE]: 'User {id} logged in',
    });

    const {router} = render(
      <LogRowContent
        dataRow={rowDataWithTemplate}
        highlightTerms={[]}
        meta={LogFixtureMeta(rowDataWithTemplate)}
        sharedHoverTimeoutRef={{current: null}}
      />,
      {organization, initialRouterConfig, additionalWrapper: ProviderWrapper}
    );

    const logTableRow = await screen.findByTestId('log-table-row');
    await userEvent.hover(logTableRow);
    const messageCell = await screen.findByTestId('log-table-cell-message');
    await userEvent.click(within(messageCell).getByRole('button', {name: 'Actions'}));
    await userEvent.click(
      await screen.findByRole('menuitemradio', {name: 'Add to filter'})
    );

    await waitFor(() => {
      expect(router.location.query[LOGS_QUERY_KEY]).toBe(
        'message.template:"User {id} logged in"'
      );
    });
  });

  it('uses the message value for the message cell action filter when no template is available', async () => {
    const {router} = render(
      <LogRowContent
        dataRow={rowData}
        highlightTerms={[]}
        meta={LogFixtureMeta(rowData)}
        sharedHoverTimeoutRef={{current: null}}
      />,
      {organization, initialRouterConfig, additionalWrapper: ProviderWrapper}
    );

    const logTableRow = await screen.findByTestId('log-table-row');
    await userEvent.hover(logTableRow);
    const messageCell = await screen.findByTestId('log-table-cell-message');
    await userEvent.click(within(messageCell).getByRole('button', {name: 'Actions'}));
    await userEvent.click(
      await screen.findByRole('menuitemradio', {name: 'Add to filter'})
    );

    await waitFor(() => {
      expect(router.location.query[LOGS_QUERY_KEY]).toBe('message:"test log body"');
    });
  });

  it('filters on the untruncated value when the table value was truncated', async () => {
    const {router} = render(
      <LogRowContent
        dataRow={rowDataWithTruncatedMessage}
        highlightTerms={[]}
        meta={LogFixtureMeta(rowDataWithTruncatedMessage)}
        sharedHoverTimeoutRef={{current: null}}
      />,
      {organization, initialRouterConfig, additionalWrapper: ProviderWrapper}
    );

    const logTableRow = await screen.findByTestId('log-table-row');
    await userEvent.hover(logTableRow, {delay: null});
    const messageCell = await screen.findByTestId('log-table-cell-message');
    await userEvent.click(within(messageCell).getByRole('button', {name: 'Actions'}));
    await userEvent.click(
      await screen.findByRole('menuitemradio', {name: 'Add to filter'})
    );

    await waitFor(() => {
      expect(router.location.query[LOGS_QUERY_KEY]).toBe(`message:${fullMessage}`);
    });
  });

  it('shows a link when hovering over code file path in the table', async () => {
    render(
      <LogRowContent
        dataRow={rowDataWithCodeFilePath}
        highlightTerms={[]}
        meta={LogFixtureMeta(rowDataWithCodeFilePath)}
        sharedHoverTimeoutRef={{current: null}}
      />,
      {
        organization,
        initialRouterConfig: initialRouterConfigWithCodeFilePath,
        additionalWrapper: ProviderWrapper,
      }
    );

    // Expand the row to show the attributes
    const logTableRow = await screen.findByTestId('log-table-row');
    expect(logTableRow).toBeInTheDocument();
    await userEvent.hover(logTableRow);

    // At this point, useStacktraceLink should not have been called with enabled: true
    expect(stacktraceLinkMock).not.toHaveBeenCalledWith(
      expect.anything(),
      expect.objectContaining({enabled: true})
    );
    expect(releaseMock).not.toHaveBeenCalledWith(
      expect.anything(),
      expect.objectContaining({enabled: true})
    );

    // Find the hoverable code path element
    const codePathElement = await screen.findByTestId('hoverable-code-path');
    expect(codePathElement).toBeInTheDocument();

    // Verify the file path is displayed
    const filePath = 'herp/merp/derp.py';
    expect(screen.getByText(filePath)).toBeInTheDocument();

    // Initially, useStacktraceLink should not have been called with enabled: true
    expect(stacktraceLinkMock).not.toHaveBeenCalledWith(
      expect.anything(),
      expect.objectContaining({enabled: true})
    );

    // Hover over the code path
    await userEvent.hover(codePathElement);

    await waitFor(() => {
      expect(stacktraceLinkMock).toHaveBeenCalledWith(
        `/projects/${organization.slug}/${project.slug}/stacktrace-link/`,
        expect.objectContaining({
          query: expect.objectContaining({lineNo: 10, file: 'herp/merp/derp.py'}),
        })
      );
    });

    const link = await screen.findByTestId('hoverable-code-path-link');
    expect(link).toBeInTheDocument();
    expect(link).toHaveAttribute(
      'href',
      'https://github.com/example/repo/blob/main/file.py'
    );
  });

  it.each([
    {features: ['ourlogs-enabled'], expectedKey: 'custom'},
    {
      features: ['ourlogs-enabled', 'trace-item-details-raw-attribute-names'],
      expectedKey: 'sentry.custom',
    },
  ])(
    'displays and copies log attribute names as $expectedKey',
    async ({features, expectedKey}) => {
      const mockWriteText = jest.fn().mockResolvedValue(undefined);
      Object.defineProperty(window.navigator, 'clipboard', {
        value: {writeText: mockWriteText},
        writable: true,
      });
      MockApiClient.addMockResponse({
        url: `/projects/${organization.slug}/${project.slug}/trace-items/${rowData[OurLogKnownFieldKey.ID]}/`,
        body: {
          itemId: rowData[OurLogKnownFieldKey.ID],
          timestamp: rowData[OurLogKnownFieldKey.TIMESTAMP],
          meta: {},
          attributes: [
            ...rowDetails,
            {
              name: 'sentry.custom',
              rawName: 'sentry.custom',
              type: 'str',
              value: 'custom value',
            },
            {
              name: 'tags[aaa.custom,string]',
              rawName: 'aaa.custom',
              type: 'str',
              value: 'first raw value',
            },
            {name: 'middle', type: 'str', value: 'fallback value'},
          ],
        },
      });

      render(
        <LogRowContent
          dataRow={rowData}
          highlightTerms={[]}
          meta={LogFixtureMeta(rowData)}
          sharedHoverTimeoutRef={{current: null}}
        />,
        {
          organization: OrganizationFixture({features}),
          initialRouterConfig,
          additionalWrapper: ProviderWrapper,
        }
      );

      await userEvent.click(await screen.findByTestId('log-table-row'));
      expect(await screen.findByText('custom value')).toBeInTheDocument();
      expect(
        screen
          .getAllByText(/^(custom value|first raw value|fallback value)$/)
          .map(element => element.textContent)
      ).toEqual(
        features.includes('trace-item-details-raw-attribute-names')
          ? ['first raw value', 'fallback value', 'custom value']
          : ['custom value', 'first raw value', 'fallback value']
      );
      const attributeLabel = within(
        screen.getByTestId('tree-key-sentry.custom')
      ).getByText('custom');
      await userEvent.hover(attributeLabel);
      await waitFor(() =>
        expect(attributeLabel).toHaveAccessibleDescription(
          expect.stringContaining(expectedKey)
        )
      );

      await userEvent.click(screen.getByRole('button', {name: 'Copy as JSON'}));
      expect(mockWriteText).toHaveBeenCalledWith(
        expect.stringContaining(`"${expectedKey}": "custom value"`)
      );
    }
  );

  it('copies log as JSON when Copy as JSON button is clicked', async () => {
    const mockWriteText = jest.fn().mockResolvedValue(undefined);
    Object.defineProperty(window.navigator, 'clipboard', {
      value: {writeText: mockWriteText},
      writable: true,
    });

    render(
      <LogRowContent
        dataRow={rowData}
        highlightTerms={[]}
        meta={LogFixtureMeta(rowData)}
        sharedHoverTimeoutRef={{current: null}}
      />,
      {organization, initialRouterConfig, additionalWrapper: ProviderWrapper}
    );

    // Expand the row to show the action buttons
    const logTableRow = await screen.findByTestId('log-table-row');
    await userEvent.click(logTableRow);

    await waitFor(() => {
      expect(rowDetailsMock).toHaveBeenCalledTimes(1);
    });

    // Find and click the Copy as JSON button
    const copyButton = await screen.findByRole('button', {name: 'Copy as JSON'});
    expect(copyButton).toBeInTheDocument();

    await userEvent.click(copyButton);

    // Verify clipboard was called with JSON representation of the log
    await waitFor(() => {
      expect(mockWriteText).toHaveBeenCalledTimes(1);
    });

    const callArgs = mockWriteText.mock.calls[0];
    expect(callArgs).toBeDefined();
    expect(callArgs).toHaveLength(1);

    const copiedText = callArgs![0];
    expect(typeof copiedText).toBe('string');

    // Verify it's valid JSON
    expect(() => JSON.parse(copiedText)).not.toThrow();

    // Verify it contains expected log data
    const parsedData = JSON.parse(copiedText);
    expect(parsedData).toMatchObject({
      message: 'test log body',
      trace: '7b91699f',
      severity: 'info',
      [OurLogKnownFieldKey.ID]: '1',
    });

    // Verify the JSON structure matches what ourlogToJson produces
    expect(parsedData).toHaveProperty(OurLogKnownFieldKey.ID, '1');
    expect(parsedData[OurLogKnownFieldKey.TIMESTAMP_PRECISE]).toBeDefined();
    expect(parsedData).not.toHaveProperty('sentry.item_id');
  });

  it('copies link to log when Copy link menu item is clicked', async () => {
    const mockWriteText = jest.fn().mockResolvedValue(undefined);
    Object.defineProperty(window.navigator, 'clipboard', {
      value: {writeText: mockWriteText},
      writable: true,
    });

    render(
      <LogRowContent
        dataRow={rowData}
        highlightTerms={[]}
        meta={LogFixtureMeta(rowData)}
        sharedHoverTimeoutRef={{current: null}}
      />,
      {organization, initialRouterConfig, additionalWrapper: ProviderWrapper}
    );

    const logTableRow = await screen.findByTestId('log-table-row');
    await userEvent.hover(logTableRow);

    const actionsButton = screen.getAllByRole('button', {name: 'Actions'})[0]!;
    await userEvent.click(actionsButton);

    const copyLinkItem = await screen.findByRole('menuitemradio', {name: 'Copy link'});
    await userEvent.click(copyLinkItem);

    await waitFor(() => {
      expect(mockWriteText).toHaveBeenCalledTimes(1);
    });

    const copiedUrl = mockWriteText.mock.calls[0]![0];
    expect(copiedUrl).toContain('logsQuery=id%3A1');
  });

  it('clears a stale logsRowId when copying a non-frozen link', async () => {
    const mockWriteText = jest.fn().mockResolvedValue(undefined);
    Object.defineProperty(window.navigator, 'clipboard', {
      value: {writeText: mockWriteText},
      writable: true,
    });

    render(
      <LogRowContent
        dataRow={rowData}
        highlightTerms={[]}
        meta={LogFixtureMeta(rowData)}
        sharedHoverTimeoutRef={{current: null}}
      />,
      {
        organization,
        initialRouterConfig: {
          ...initialRouterConfig,
          location: {
            ...initialRouterConfig.location,
            query: {...initialRouterConfig.location.query, logsRowId: '999'},
          },
        },
        additionalWrapper: ProviderWrapper,
      }
    );

    const logTableRow = await screen.findByTestId('log-table-row');
    await userEvent.hover(logTableRow);

    const actionsButton = screen.getAllByRole('button', {name: 'Actions'})[0]!;
    await userEvent.click(actionsButton);

    const copyLinkItem = await screen.findByRole('menuitemradio', {name: 'Copy link'});
    await userEvent.click(copyLinkItem);

    await waitFor(() => {
      expect(mockWriteText).toHaveBeenCalledTimes(1);
    });

    const copiedUrl = mockWriteText.mock.calls[0]![0];
    expect(copiedUrl).toContain('logsQuery=id%3A1');
    expect(copiedUrl).not.toContain('logsRowId');
  });

  it('copies a row link with logsRowId in a frozen view', async () => {
    const mockWriteText = jest.fn().mockResolvedValue(undefined);
    Object.defineProperty(window.navigator, 'clipboard', {
      value: {writeText: mockWriteText},
      writable: true,
    });

    render(
      <LogRowContent
        dataRow={rowData}
        highlightTerms={[]}
        meta={LogFixtureMeta(rowData)}
        sharedHoverTimeoutRef={{current: null}}
      />,
      {organization, initialRouterConfig, additionalWrapper: FrozenProviderWrapper}
    );

    const logTableRow = await screen.findByTestId('log-table-row');
    await userEvent.hover(logTableRow);

    const actionsButton = screen.getAllByRole('button', {name: 'Actions'})[0]!;
    await userEvent.click(actionsButton);

    const copyLinkItem = await screen.findByRole('menuitemradio', {name: 'Copy link'});
    await userEvent.click(copyLinkItem);

    await waitFor(() => {
      expect(mockWriteText).toHaveBeenCalledTimes(1);
    });

    const copiedUrl = mockWriteText.mock.calls[0]![0];
    expect(copiedUrl).toContain('logsRowId=1');
    expect(copiedUrl).not.toContain('logsQuery=id');
  });

  it('links to the log among unfiltered logs when the search has filters', async () => {
    render(
      <LogRowContent
        dataRow={rowData}
        highlightTerms={[]}
        meta={LogFixtureMeta(rowData)}
        sharedHoverTimeoutRef={{current: null}}
      />,
      {
        organization,
        initialRouterConfig: {
          ...initialRouterConfig,
          location: {
            ...initialRouterConfig.location,
            query: {
              ...initialRouterConfig.location.query,
              [LOGS_AUTO_REFRESH_KEY]: 'paused',
              [LOGS_CURSOR_KEY]: '0:100:0',
              [LOGS_QUERY_KEY]: 'severity:info',
              [ID_KEY]: '123',
              [TITLE_KEY]: 'Saved query',
              [LOGS_PINNED_KEY]: 'abc,def',
            },
          },
        },
        additionalWrapper: ProviderWrapper,
      }
    );

    await userEvent.hover(await screen.findByTestId('log-table-row'));
    await userEvent.click(screen.getAllByRole('button', {name: 'Actions'})[0]!);
    const link = (await screen.findByText('View in time context')).closest('a')!;

    const url = new URL(link.getAttribute('href')!, 'https://sentry.io');
    expect(link).toHaveAttribute('target', '_blank');
    expect(url.pathname).toBe(`/organizations/${organization.slug}/explore/logs/`);
    expect(Array.from(url.searchParams).sort()).toEqual([
      [LOGS_ANCHOR_TIMESTAMP_KEY, String(rowData[OurLogKnownFieldKey.TIMESTAMP_PRECISE])],
      [LOGS_FIELDS_KEY, 'message'],
      [LOGS_FIELDS_KEY, 'timestamp'],
      [LOGS_PINNED_KEY, 'abc,def,1'],
      [LOGS_ROW_ID_KEY, '1'],
      [LOGS_SORT_BYS_KEY, '-timestamp'],
      ['project', project.id],
      ['statsPeriod', '14d'],
    ]);
  });

  it('links to the log sorted by timestamp when the table is not sorted by time', async () => {
    render(
      <LogRowContent
        dataRow={rowData}
        highlightTerms={[]}
        meta={LogFixtureMeta(rowData)}
        sharedHoverTimeoutRef={{current: null}}
      />,
      {
        organization,
        initialRouterConfig: {
          ...initialRouterConfig,
          location: {
            ...initialRouterConfig.location,
            query: {
              ...initialRouterConfig.location.query,
              [LOGS_QUERY_KEY]: 'severity:info',
              [LOGS_SORT_BYS_KEY]: 'message',
            },
          },
        },
        additionalWrapper: ProviderWrapper,
      }
    );

    await userEvent.hover(await screen.findByTestId('log-table-row'));
    await userEvent.click(screen.getAllByRole('button', {name: 'Actions'})[0]!);
    const link = (await screen.findByText('View in time context')).closest('a')!;

    expect(
      new URL(link.getAttribute('href')!, 'https://sentry.io').searchParams.get(
        LOGS_SORT_BYS_KEY
      )
    ).toBe('-timestamp');
  });

  it('links to the log with a timestamp column when the table is not sorted by time and hides the timestamp', async () => {
    render(
      <LogRowContent
        dataRow={rowData}
        highlightTerms={[]}
        meta={LogFixtureMeta(rowData)}
        sharedHoverTimeoutRef={{current: null}}
      />,
      {
        organization,
        initialRouterConfig: {
          ...initialRouterConfig,
          location: {
            ...initialRouterConfig.location,
            query: {
              [LOGS_FIELDS_KEY]: ['message', 'severity'],
              [LOGS_QUERY_KEY]: 'severity:info',
              [LOGS_SORT_BYS_KEY]: 'message',
            },
          },
        },
        additionalWrapper: ProviderWrapper,
      }
    );

    await userEvent.hover(await screen.findByTestId('log-table-row'));
    await userEvent.click(screen.getAllByRole('button', {name: 'Actions'})[0]!);
    const link = (await screen.findByText('View in time context')).closest('a')!;

    const url = new URL(link.getAttribute('href')!, 'https://sentry.io');
    expect(url.searchParams.getAll(LOGS_FIELDS_KEY)).toEqual([
      'timestamp',
      'message',
      'severity',
    ]);
    expect(url.searchParams.get(LOGS_SORT_BYS_KEY)).toBe('-timestamp');
  });

  it('offers only the trace context when the search has no filters', async () => {
    render(
      <LogRowContent
        dataRow={rowData}
        highlightTerms={[]}
        meta={LogFixtureMeta(rowData)}
        sharedHoverTimeoutRef={{current: null}}
      />,
      {organization, initialRouterConfig, additionalWrapper: ProviderWrapper}
    );

    await userEvent.hover(await screen.findByTestId('log-table-row'));
    await userEvent.click(screen.getAllByRole('button', {name: 'Actions'})[0]!);
    await screen.findByText('Copy link');

    expect(screen.getByText('View in trace context')).toBeInTheDocument();
    expect(screen.queryByText('View in time context')).not.toBeInTheDocument();
  });

  it('links to the log among its trace logs when viewing it in trace context', async () => {
    render(
      <LogRowContent
        dataRow={rowData}
        highlightTerms={[]}
        meta={LogFixtureMeta(rowData)}
        sharedHoverTimeoutRef={{current: null}}
      />,
      {
        organization,
        initialRouterConfig: {
          ...initialRouterConfig,
          location: {
            ...initialRouterConfig.location,
            query: {
              ...initialRouterConfig.location.query,
              [LOGS_QUERY_KEY]: 'severity:info',
              [LOGS_PINNED_KEY]: 'abc',
            },
          },
        },
        additionalWrapper: ProviderWrapper,
      }
    );

    await userEvent.hover(await screen.findByTestId('log-table-row'));
    await userEvent.click(screen.getAllByRole('button', {name: 'Actions'})[0]!);
    const link = (await screen.findByText('View in trace context')).closest('a')!;

    const url = new URL(link.getAttribute('href')!, 'https://sentry.io');
    expect(Array.from(url.searchParams).sort()).toEqual([
      [LOGS_ANCHOR_TIMESTAMP_KEY, String(rowData[OurLogKnownFieldKey.TIMESTAMP_PRECISE])],
      [LOGS_FIELDS_KEY, 'message'],
      [LOGS_FIELDS_KEY, 'timestamp'],
      [LOGS_PINNED_KEY, 'abc,1'],
      [LOGS_QUERY_KEY, 'trace:7b91699f'],
      [LOGS_ROW_ID_KEY, '1'],
      [LOGS_SORT_BYS_KEY, '-timestamp'],
      ['project', project.id],
      ['statsPeriod', '14d'],
    ]);
  });

  it('does not offer the trace context when the search is already the log trace', async () => {
    render(
      <LogRowContent
        dataRow={rowData}
        highlightTerms={[]}
        meta={LogFixtureMeta(rowData)}
        sharedHoverTimeoutRef={{current: null}}
      />,
      {
        organization,
        initialRouterConfig: {
          ...initialRouterConfig,
          location: {
            ...initialRouterConfig.location,
            query: {
              ...initialRouterConfig.location.query,
              [LOGS_QUERY_KEY]: 'trace:7b91699f',
            },
          },
        },
        additionalWrapper: ProviderWrapper,
      }
    );

    await userEvent.hover(await screen.findByTestId('log-table-row'));
    await userEvent.click(screen.getAllByRole('button', {name: 'Actions'})[0]!);
    await screen.findByText('View in time context');

    expect(screen.queryByText('View in trace context')).not.toBeInTheDocument();
  });

  it('adds a grouping and opens the sidebar when the attributes menu group by is clicked', async () => {
    const setSidebarOpen = jest.fn();

    function SidebarWrapper({children}: {children?: React.ReactNode}) {
      return (
        <LogsSidebarProvider value={setSidebarOpen}>
          <LogsQueryParamsProvider
            analyticsPageSource={LogsAnalyticsPageSource.EXPLORE_LOGS}
            source="location"
          >
            <table>
              <tbody>{children}</tbody>
            </table>
          </LogsQueryParamsProvider>
        </LogsSidebarProvider>
      );
    }

    const {router} = render(
      <LogRowContent
        dataRow={rowData}
        highlightTerms={[]}
        meta={LogFixtureMeta(rowData)}
        sharedHoverTimeoutRef={{current: null}}
      />,
      {organization, initialRouterConfig, additionalWrapper: SidebarWrapper}
    );

    const logTableRow = await screen.findByTestId('log-table-row');
    await userEvent.click(logTableRow);

    await waitFor(() => {
      expect(rowDetailsMock).toHaveBeenCalledTimes(1);
    });

    const severityRow = await screen.findByTestId('tree-key-severity');
    const attributeTreeRow = severityRow.closest('[data-test-id="attribute-tree-row"]')!;
    await userEvent.hover(attributeTreeRow);
    await userEvent.click(
      within(attributeTreeRow as HTMLElement).getByRole('button', {
        name: 'Attribute Actions Menu',
      })
    );
    await userEvent.click(
      await screen.findByRole('menuitemradio', {name: 'Group by attribute'})
    );

    expect(router.location.query).toEqual(
      expect.objectContaining({
        mode: 'aggregate',
        aggregateField: expect.arrayContaining(['{"groupBy":"severity"}']),
      })
    );
    expect(setSidebarOpen).toHaveBeenCalledWith(true);
  });

  it('disables the group by menu item when the attribute is already grouped by', async () => {
    render(
      <LogRowContent
        dataRow={rowData}
        highlightTerms={[]}
        meta={LogFixtureMeta(rowData)}
        sharedHoverTimeoutRef={{current: null}}
      />,
      {
        organization,
        initialRouterConfig: {
          ...initialRouterConfig,
          location: {
            ...initialRouterConfig.location,
            query: {
              ...initialRouterConfig.location.query,
              mode: 'aggregate',
              [LOGS_GROUP_BY_KEY]: 'severity',
            },
          },
        },
        additionalWrapper: ProviderWrapper,
      }
    );

    const logTableRow = await screen.findByTestId('log-table-row');
    await userEvent.click(logTableRow);

    await waitFor(() => {
      expect(rowDetailsMock).toHaveBeenCalledTimes(1);
    });

    const severityRow = await screen.findByTestId('tree-key-severity');
    const attributeTreeRow = severityRow.closest('[data-test-id="attribute-tree-row"]')!;
    await userEvent.hover(attributeTreeRow);
    await userEvent.click(
      within(attributeTreeRow as HTMLElement).getByRole('button', {
        name: 'Attribute Actions Menu',
      })
    );

    const groupByItem = await screen.findByRole('menuitemradio', {
      name: 'Group by attribute',
    });
    expect(groupByItem).toHaveAttribute('aria-disabled', 'true');
  });

  it('does not toggle row when clicking cell action menu items', async () => {
    const mockWriteText = jest.fn().mockResolvedValue(undefined);
    Object.defineProperty(window.navigator, 'clipboard', {
      value: {writeText: mockWriteText},
      writable: true,
    });

    render(
      <LogRowContent
        dataRow={rowData}
        highlightTerms={[]}
        meta={LogFixtureMeta(rowData)}
        sharedHoverTimeoutRef={{current: null}}
      />,
      {organization, initialRouterConfig, additionalWrapper: ProviderWrapper}
    );

    const logTableRow = await screen.findByTestId('log-table-row');
    await userEvent.click(logTableRow);

    await waitFor(() => {
      expect(rowDetailsMock).toHaveBeenCalledTimes(1);
    });

    // Row is expanded - verify details are visible
    expect(await screen.findByRole('button', {name: 'Copy as JSON'})).toBeInTheDocument();

    // Open the ellipsis context menu on a cell
    const actionsButton = screen.getAllByRole('button', {name: 'Actions'})[0]!;
    await userEvent.click(actionsButton);

    // Click "Copy to clipboard" in the dropdown menu
    const copyItem = await screen.findByRole('menuitemradio', {
      name: 'Copy to clipboard',
    });
    await userEvent.click(copyItem);

    // Row should still be expanded - the cell action should not toggle visibility
    expect(screen.getByRole('button', {name: 'Copy as JSON'})).toBeInTheDocument();
  });

  it('copies the truncated value when the details request fails', async () => {
    MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/${project.slug}/trace-items/${rowDataWithTruncatedMessage[OurLogKnownFieldKey.ID]}/`,
      method: 'GET',
      statusCode: 500,
    });
    const mockWriteText = jest.fn().mockResolvedValue(undefined);
    Object.defineProperty(window.navigator, 'clipboard', {
      value: {writeText: mockWriteText},
      writable: true,
    });

    render(
      <LogRowContent
        dataRow={rowDataWithTruncatedMessage}
        highlightTerms={[]}
        meta={LogFixtureMeta(rowDataWithTruncatedMessage)}
        sharedHoverTimeoutRef={{current: null}}
      />,
      {organization, initialRouterConfig, additionalWrapper: ProviderWrapper}
    );

    const logTableRow = await screen.findByTestId('log-table-row');
    await userEvent.hover(logTableRow, {delay: null});

    await userEvent.click(
      within(screen.getByTestId('log-table-cell-message')).getByRole('button', {
        name: 'Actions',
      })
    );
    await userEvent.click(
      await screen.findByRole('menuitemradio', {name: 'Copy to clipboard'})
    );

    await waitFor(() => {
      expect(mockWriteText).toHaveBeenCalledWith(truncatedMessage);
    });
  });

  it('copies the untruncated value when the table value was truncated', async () => {
    const mockWriteText = jest.fn().mockResolvedValue(undefined);
    Object.defineProperty(window.navigator, 'clipboard', {
      value: {writeText: mockWriteText},
      writable: true,
    });

    render(
      <LogRowContent
        dataRow={rowDataWithTruncatedMessage}
        highlightTerms={[]}
        meta={LogFixtureMeta(rowDataWithTruncatedMessage)}
        sharedHoverTimeoutRef={{current: null}}
      />,
      {organization, initialRouterConfig, additionalWrapper: ProviderWrapper}
    );

    const logTableRow = await screen.findByTestId('log-table-row');
    await userEvent.hover(logTableRow, {delay: null});

    await userEvent.click(
      within(screen.getByTestId('log-table-cell-message')).getByRole('button', {
        name: 'Actions',
      })
    );
    await userEvent.click(
      await screen.findByRole('menuitemradio', {name: 'Copy to clipboard'})
    );

    await waitFor(() => {
      expect(mockWriteText).toHaveBeenCalledWith(fullMessage);
    });
  });

  it('renders fields with data scrubbing meta information', async () => {
    const traceItemMock = MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/${project.slug}/trace-items/${rowDataWithScrubbedFields[OurLogKnownFieldKey.ID]}/`,
      method: 'GET',
      body: {
        itemId: rowDataWithScrubbedFields[OurLogKnownFieldKey.ID],
        links: null,
        timestamp: rowDataWithScrubbedFields[OurLogKnownFieldKey.TIMESTAMP],
        attributes: Object.entries(rowDataWithScrubbedFields).map(
          ([k, v]) =>
            ({
              name: k,
              value: v,
              type: typeof v === 'string' ? 'str' : 'float',
            }) as TraceItemResponseAttribute
        ),
        meta: {
          password: {
            meta: {value: {'': {rem: [['@password:filter', 's', 0, 10]], len: 9}}},
          },
          not_zzz_not_exact_match: {
            meta: {value: {'': {rem: [['project:0', 's', 0, 10]], len: 15}}},
          },
        },
      },
    });

    render(
      <LogRowContent
        dataRow={rowDataWithScrubbedFields}
        highlightTerms={[]}
        meta={LogFixtureMeta(rowDataWithScrubbedFields)}
        sharedHoverTimeoutRef={{current: null}}
      />,
      {
        organization,
        initialRouterConfig: initialRouterConfigWithScrubbedFields,
        additionalWrapper: ProviderWrapper,
      }
    );

    const logTableRow = await screen.findByTestId('log-table-row');
    expect(logTableRow).toBeInTheDocument();

    const passwordCell = screen.getByTestId('log-table-cell-password');
    const customRuleCell = screen.getByTestId('log-table-cell-not_zzz_not_exact_match');

    expect(passwordCell).toHaveTextContent('[Filtered]');
    expect(customRuleCell).toHaveTextContent('redacted2');

    expect(traceItemMock).toHaveBeenCalledTimes(0);
    await userEvent.hover(logTableRow);

    await waitFor(() => {
      expect(traceItemMock).toHaveBeenCalledTimes(1);
    });

    const filteredText = screen.getByText(/Filtered/);
    await userEvent.hover(filteredText);

    expect(
      await screen.findByText(
        /because of a data scrubbing rule in the settings of the project/
      )
    ).toBeInTheDocument();

    await userEvent.unhover(filteredText);

    const redactedText = screen.getByText(/redacted2/);
    await userEvent.hover(redactedText);

    expect(
      await screen.findByText(
        /\[Replace\] \[MAC addresses\] with \[ITS_GONE\] from \[not_zzz_not_exact_match\]/
      )
    ).toBeInTheDocument();
  });

  describe('add inbound filter', () => {
    const inboundFilterOrganization = OrganizationFixture({
      features: [
        'ourlogs-enabled',
        'ourlogs-ingestion',
        'inbound-filters-v2',
        'inbound-filters-v2-ui',
        'inbound-filters-in-product-flows',
      ],
      access: [...OrganizationFixture().access, 'project:write'],
    });
    const inboundFilterProject = ProjectFixture({
      id: project.id,
      slug: project.slug,
      features: ['custom-inbound-filters'],
    });

    async function openMessageCellMenu() {
      const logTableRow = await screen.findByTestId('log-table-row');
      await userEvent.hover(logTableRow, {delay: null});
      await userEvent.click(
        within(screen.getByTestId('log-table-cell-message')).getByRole('button', {
          name: 'Actions',
        })
      );
    }

    beforeEach(() => {
      ProjectsStore.loadInitialData([inboundFilterProject]);
    });

    it('opens the filter modal on the untruncated message of the log', async () => {
      const trackAnalyticsSpy = jest.spyOn(analytics, 'trackAnalytics');
      renderGlobalModal({organization: inboundFilterOrganization});
      render(
        <LogRowContent
          dataRow={rowDataWithTruncatedMessage}
          highlightTerms={[]}
          meta={LogFixtureMeta(rowDataWithTruncatedMessage)}
          sharedHoverTimeoutRef={{current: null}}
        />,
        {
          organization: inboundFilterOrganization,
          initialRouterConfig,
          additionalWrapper: ProviderWrapper,
        }
      );

      await openMessageCellMenu();
      await userEvent.click(
        await screen.findByRole('menuitemradio', {name: 'Add Inbound Filter'})
      );

      expect(
        await screen.findByText(
          /The condition below matches the message of the log you were looking at/
        )
      ).toBeInTheDocument();
      expect(screen.getByRole('textbox', {name: 'Name'})).toHaveValue(
        fullMessage.slice(0, MAX_FILTER_NAME_LENGTH)
      );
      expect(
        screen.getByRole('row', {name: `log_message:${fullMessage}`})
      ).toBeInTheDocument();
      expect(trackAnalyticsSpy).toHaveBeenCalledWith(
        'logs.table.add_inbound_filter_clicked',
        expect.objectContaining({
          log_id: rowDataWithTruncatedMessage[OurLogKnownFieldKey.ID],
        })
      );
    });

    it('opens the filter modal on the table message when the details request fails', async () => {
      MockApiClient.addMockResponse({
        url: `/projects/${organization.slug}/${project.slug}/trace-items/${rowDataWithTruncatedMessage[OurLogKnownFieldKey.ID]}/`,
        method: 'GET',
        statusCode: 500,
      });
      renderGlobalModal({organization: inboundFilterOrganization});
      render(
        <LogRowContent
          dataRow={rowDataWithTruncatedMessage}
          highlightTerms={[]}
          meta={LogFixtureMeta(rowDataWithTruncatedMessage)}
          sharedHoverTimeoutRef={{current: null}}
        />,
        {
          organization: inboundFilterOrganization,
          initialRouterConfig,
          additionalWrapper: ProviderWrapper,
        }
      );

      await openMessageCellMenu();
      await userEvent.click(
        await screen.findByRole('menuitemradio', {name: 'Add Inbound Filter'})
      );

      expect(
        await screen.findByRole('row', {name: `log_message:${truncatedMessage}`})
      ).toBeInTheDocument();
    });

    it('is hidden when the log message is empty', async () => {
      const rowDataWithEmptyMessage = LogFixture({
        [OurLogKnownFieldKey.ID]: '10',
        [OurLogKnownFieldKey.PROJECT_ID]: project.id,
        [OurLogKnownFieldKey.ORGANIZATION_ID]: Number(organization.id),
        [OurLogKnownFieldKey.MESSAGE]: '',
      });
      MockApiClient.addMockResponse({
        url: `/projects/${organization.slug}/${project.slug}/trace-items/${rowDataWithEmptyMessage[OurLogKnownFieldKey.ID]}/`,
        method: 'GET',
        body: {
          itemId: rowDataWithEmptyMessage[OurLogKnownFieldKey.ID],
          links: null,
          meta: {},
          timestamp: rowDataWithEmptyMessage[OurLogKnownFieldKey.TIMESTAMP],
          attributes: [
            {name: OurLogKnownFieldKey.MESSAGE, value: '', type: 'str'},
          ] as TraceItemResponseAttribute[],
        },
      });
      render(
        <LogRowContent
          dataRow={rowDataWithEmptyMessage}
          highlightTerms={[]}
          meta={LogFixtureMeta(rowDataWithEmptyMessage)}
          sharedHoverTimeoutRef={{current: null}}
        />,
        {
          organization: inboundFilterOrganization,
          initialRouterConfig,
          additionalWrapper: ProviderWrapper,
        }
      );

      await openMessageCellMenu();

      expect(
        await screen.findByRole('menuitemradio', {name: 'Add to filter'})
      ).toBeInTheDocument();
      expect(
        screen.queryByRole('menuitemradio', {name: 'Add Inbound Filter'})
      ).not.toBeInTheDocument();
    });

    it('is only offered on the message cell', async () => {
      render(
        <LogRowContent
          dataRow={rowData}
          highlightTerms={[]}
          meta={LogFixtureMeta(rowData)}
          sharedHoverTimeoutRef={{current: null}}
        />,
        {
          organization: inboundFilterOrganization,
          initialRouterConfig,
          additionalWrapper: ProviderWrapper,
        }
      );

      const logTableRow = await screen.findByTestId('log-table-row');
      await userEvent.hover(logTableRow, {delay: null});
      await userEvent.click(
        within(screen.getByTestId('log-table-cell-timestamp')).getByRole('button', {
          name: 'Actions',
        })
      );

      expect(
        await screen.findByRole('menuitemradio', {name: 'Copy to clipboard'})
      ).toBeInTheDocument();
      expect(
        screen.queryByRole('menuitemradio', {name: 'Add Inbound Filter'})
      ).not.toBeInTheDocument();
    });

    it.each([
      'inbound-filters-v2',
      'inbound-filters-v2-ui',
      'inbound-filters-in-product-flows',
      'ourlogs-ingestion',
    ])('is hidden without the %s feature', async feature => {
      const orgWithoutFeature = OrganizationFixture({
        ...inboundFilterOrganization,
        features: inboundFilterOrganization.features.filter(f => f !== feature),
      });
      render(
        <LogRowContent
          dataRow={rowData}
          highlightTerms={[]}
          meta={LogFixtureMeta(rowData)}
          sharedHoverTimeoutRef={{current: null}}
        />,
        {
          organization: orgWithoutFeature,
          initialRouterConfig,
          additionalWrapper: ProviderWrapper,
        }
      );

      await openMessageCellMenu();

      expect(
        await screen.findByRole('menuitemradio', {name: 'Copy to clipboard'})
      ).toBeInTheDocument();
      expect(
        screen.queryByRole('menuitemradio', {name: 'Add Inbound Filter'})
      ).not.toBeInTheDocument();
    });

    it('is hidden when the plan does not include custom inbound filters', async () => {
      ProjectsStore.loadInitialData([{...inboundFilterProject, features: []}]);
      render(
        <LogRowContent
          dataRow={rowData}
          highlightTerms={[]}
          meta={LogFixtureMeta(rowData)}
          sharedHoverTimeoutRef={{current: null}}
        />,
        {
          organization: inboundFilterOrganization,
          initialRouterConfig,
          additionalWrapper: ProviderWrapper,
        }
      );

      await openMessageCellMenu();

      expect(
        await screen.findByRole('menuitemradio', {name: 'Copy to clipboard'})
      ).toBeInTheDocument();
      expect(
        screen.queryByRole('menuitemradio', {name: 'Add Inbound Filter'})
      ).not.toBeInTheDocument();
    });

    it('is hidden without project write access', async () => {
      render(
        <LogRowContent
          dataRow={rowData}
          highlightTerms={[]}
          meta={LogFixtureMeta(rowData)}
          sharedHoverTimeoutRef={{current: null}}
        />,
        {
          organization: OrganizationFixture({
            ...inboundFilterOrganization,
            access: inboundFilterOrganization.access.filter(
              scope => scope !== 'project:write'
            ),
          }),
          initialRouterConfig,
          additionalWrapper: ProviderWrapper,
        }
      );

      await openMessageCellMenu();

      expect(
        await screen.findByRole('menuitemradio', {name: 'Copy to clipboard'})
      ).toBeInTheDocument();
      expect(
        screen.queryByRole('menuitemradio', {name: 'Add Inbound Filter'})
      ).not.toBeInTheDocument();
    });
  });
});
