import {initializeOrg} from 'sentry-test/initializeOrg';
import {
  render,
  screen,
  userEvent,
  waitFor,
  within,
} from 'sentry-test/reactTestingLibrary';
import {renderGlobalModal} from 'sentry-test/renderGlobalModal';

import {PageFiltersStore} from 'sentry/components/pageFilters/store';
import {ProjectsStore} from 'sentry/stores/projectsStore';
import {LogsAnalyticsPageSource} from 'sentry/utils/analytics/logsAnalyticsEvent';
import {
  LOGS_AGGREGATE_FN_KEY,
  LOGS_AGGREGATE_PARAM_KEY,
  LOGS_FIELDS_KEY,
  LOGS_GROUP_BY_KEY,
  LOGS_QUERY_KEY,
} from 'sentry/views/explore/contexts/logs/logsPageParams';
import {LOGS_AGGREGATE_SORT_BYS_KEY} from 'sentry/views/explore/contexts/logs/sortBys';
import {LogsQueryParamsProvider} from 'sentry/views/explore/logs/logsQueryParamsProvider';
import type {OurLogsAggregateResponseItem} from 'sentry/views/explore/logs/types';
import {
  LOGS_AGGREGATES_TIMESTAMP_FIELD,
  LOGS_AGGREGATES_TRACE_FIELD,
} from 'sentry/views/explore/logs/useLogsAggregatesTable';

import {LogsAggregateExportModalButton} from './logsAggregateExportModalButton';

const mockDownloadFromHref = jest.fn();
jest.mock('sentry/utils/downloadFromHref', () => ({
  downloadFromHref: (...args: unknown[]) => mockDownloadFromHref(...args),
}));

const aggregateRow = (template: string, value: number) =>
  ({
    'message.template': template,
    'p99(severity_number)': value,
  }) as OurLogsAggregateResponseItem;

describe('LogsAggregateExportModalButton', () => {
  const {organization, project} = initializeOrg({
    organization: {features: ['ourlogs-enabled']},
  });

  const tableData = [aggregateRow('one', 17), aggregateRow('two', 13)];

  const nextPageLink =
    '<https://sentry.io/api/0/?cursor=0:100:0>; rel="next"; results="true"; cursor="0:100:0"';

  const lastPageLinks =
    '<https://sentry.io/api/0/?cursor=0:0:1>; rel="previous"; results="true"; cursor="0:0:1", ' +
    '<https://sentry.io/api/0/?cursor=0:200:0>; rel="next"; results="false"; cursor="0:200:0"';

  ProjectsStore.loadInitialData([project]);
  PageFiltersStore.init();
  PageFiltersStore.onInitializeUrlState({
    projects: [parseInt(project.id, 10)],
    environments: [],
    datetime: {period: '14d', start: null, end: null, utc: null},
  });

  const initialRouterConfig = {
    location: {
      pathname: `/organizations/${organization.slug}/explore/logs/`,
      query: {
        project: project.id,
        [LOGS_AGGREGATE_SORT_BYS_KEY]: '-p99(severity_number)',
        [LOGS_QUERY_KEY]: '',
        [LOGS_GROUP_BY_KEY]: 'message.template',
        [LOGS_AGGREGATE_FN_KEY]: 'p99',
        [LOGS_AGGREGATE_PARAM_KEY]: 'severity_number',
        [LOGS_FIELDS_KEY]: ['timestamp', 'message'],
      },
    },
    route: '/organizations/:orgId/explore/logs/',
  };

  beforeEach(() => {
    MockApiClient.clearMockResponses();
    jest.clearAllMocks();
  });

  function renderButton(pageLinks?: string) {
    render(
      <LogsQueryParamsProvider
        analyticsPageSource={LogsAnalyticsPageSource.EXPLORE_LOGS}
        source="location"
      >
        <LogsAggregateExportModalButton
          error={null}
          isLoading={false}
          pageLinks={pageLinks}
          tableData={tableData}
        />
      </LogsQueryParamsProvider>,
      {initialRouterConfig}
    );
    renderGlobalModal();
  }

  it('downloads locally without a server export when all rows are loaded', async () => {
    const exportRequest = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/data-export/`,
      method: 'POST',
      body: {},
    });

    renderButton();
    await userEvent.click(screen.getByRole('button', {name: 'Export'}));
    await userEvent.click(
      within(await screen.findByRole('dialog')).getByRole('button', {name: 'Export'})
    );

    await waitFor(() => {
      expect(mockDownloadFromHref).toHaveBeenCalled();
    });
    expect(exportRequest).not.toHaveBeenCalled();
  });

  it('omits sample trace fields from a local JSONL download', async () => {
    const rowWithSampleFields = {
      ...aggregateRow('one', 17),
      [LOGS_AGGREGATES_TRACE_FIELD]: 'trace-123',
      [LOGS_AGGREGATES_TIMESTAMP_FIELD]: 1712002518,
    } as OurLogsAggregateResponseItem;

    render(
      <LogsQueryParamsProvider
        analyticsPageSource={LogsAnalyticsPageSource.EXPLORE_LOGS}
        source="location"
      >
        <LogsAggregateExportModalButton
          error={null}
          isLoading={false}
          tableData={[rowWithSampleFields]}
        />
      </LogsQueryParamsProvider>,
      {initialRouterConfig}
    );
    renderGlobalModal();

    await userEvent.click(screen.getByRole('button', {name: 'Export'}));
    const dialog = await screen.findByRole('dialog');
    await userEvent.click(within(dialog).getByRole('radio', {name: 'JSONL'}));
    await userEvent.click(within(dialog).getByRole('button', {name: 'Export'}));

    await waitFor(() => {
      expect(mockDownloadFromHref).toHaveBeenCalled();
    });
    const encoded = String(mockDownloadFromHref.mock.calls[0]?.[1]);
    const downloaded = decodeURIComponent(encoded);
    expect(downloaded).toContain('"message.template":"one"');
    expect(downloaded).not.toContain(LOGS_AGGREGATES_TRACE_FIELD);
    expect(downloaded).not.toContain(LOGS_AGGREGATES_TIMESTAMP_FIELD);
  });

  it('routes through the server export when more rows remain on the next page', async () => {
    const exportRequest = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/data-export/`,
      method: 'POST',
      body: {},
    });

    renderButton(nextPageLink);
    await userEvent.click(screen.getByRole('button', {name: 'Export'}));
    await userEvent.click(
      within(await screen.findByRole('dialog')).getByRole('button', {name: 'Export'})
    );

    await waitFor(() => {
      expect(exportRequest).toHaveBeenCalledWith(
        `/organizations/${organization.slug}/data-export/`,
        expect.objectContaining({
          data: expect.objectContaining({
            query_info: expect.objectContaining({sampling: 'HIGHEST_ACCURACY'}),
          }),
        })
      );
    });
  });

  it('routes through the server export on the last page of a paginated result', async () => {
    const exportRequest = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/data-export/`,
      method: 'POST',
      body: {},
    });

    renderButton(lastPageLinks);
    await userEvent.click(screen.getByRole('button', {name: 'Export'}));
    await userEvent.click(
      within(await screen.findByRole('dialog')).getByRole('button', {name: 'Export'})
    );

    await waitFor(() => {
      expect(exportRequest).toHaveBeenCalled();
    });
  });
});
