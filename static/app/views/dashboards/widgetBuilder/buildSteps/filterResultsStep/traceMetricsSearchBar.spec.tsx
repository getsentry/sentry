import {PageFiltersFixture} from 'sentry-fixture/pageFilters';

import {render, screen} from 'sentry-test/reactTestingLibrary';

import {PageFiltersStore} from 'sentry/components/pageFilters/store';
import {DisplayType, WidgetType, type WidgetQuery} from 'sentry/views/dashboards/types';
import {WidgetBuilderProvider} from 'sentry/views/dashboards/widgetBuilder/contexts/widgetBuilderContext';
import {createTraceMetricFilter} from 'sentry/views/explore/metrics/utils';

import {TraceMetricsSearchBar} from './traceMetricsSearchBar';

jest.mock('sentry/views/explore/components/traceItemSearchQueryBuilder', () => ({
  ...jest.requireActual('sentry/views/explore/components/traceItemSearchQueryBuilder'),
  TraceItemSearchQueryBuilder: jest.fn(props => (
    <div
      data-test-id="trace-item-search-query-builder"
      data-namespace={props.namespace ?? ''}
      data-attribute-query={props.attributeQuery ?? ''}
      data-disable-recent-searches={String(props.disableRecentSearches ?? false)}
    />
  )),
}));

const DASHBOARD_WIDGET_BUILDER_PATHNAME =
  '/organizations/org-slug/dashboards/new/widget/new/';

describe('TraceMetricsSearchBar', () => {
  beforeEach(() => {
    PageFiltersStore.init();
    PageFiltersStore.onInitializeUrlState(PageFiltersFixture({projects: [1]}));
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/trace-items/attributes/',
      body: [],
    });
  });

  afterEach(() => {
    MockApiClient.clearMockResponses();
  });

  const defaultWidgetQuery: WidgetQuery = {
    name: '',
    fields: [],
    columns: [],
    fieldAliases: [],
    aggregates: [],
    conditions: '',
    orderby: '',
  };

  const defaultSearchBarProps = {
    widgetQuery: defaultWidgetQuery,
    onSearch: jest.fn(),
    portalTarget: null,
    onClose: jest.fn(),
    getFilterWarning: undefined,
    pageFilters: PageFiltersFixture(),
  };

  it('disables recent searches and clears namespace when multiple metrics are selected', async () => {
    render(
      <WidgetBuilderProvider>
        <TraceMetricsSearchBar {...defaultSearchBarProps} />
      </WidgetBuilderProvider>,
      {
        initialRouterConfig: {
          location: {
            pathname: DASHBOARD_WIDGET_BUILDER_PATHNAME,
            query: {
              yAxis: [
                'avg(value,metric_a,counter,none)',
                'avg(value,metric_b,gauge,none)',
              ],
              dataset: WidgetType.TRACEMETRICS,
              displayType: DisplayType.LINE,
            },
          },
        },
      }
    );

    const searchBar = await screen.findByTestId('trace-item-search-query-builder');
    expect(searchBar).toHaveAttribute('data-disable-recent-searches', 'true');
    expect(searchBar).toHaveAttribute('data-namespace', '');
    expect(searchBar).toHaveAttribute('data-attribute-query', '');
  });

  it('sets namespace to metric name and enables recent searches for single metric', async () => {
    render(
      <WidgetBuilderProvider>
        <TraceMetricsSearchBar {...defaultSearchBarProps} />
      </WidgetBuilderProvider>,
      {
        initialRouterConfig: {
          location: {
            pathname: DASHBOARD_WIDGET_BUILDER_PATHNAME,
            query: {
              yAxis: ['avg(value,my_metric,counter,none)'],
              dataset: WidgetType.TRACEMETRICS,
              displayType: DisplayType.LINE,
            },
          },
        },
      }
    );

    const searchBar = await screen.findByTestId('trace-item-search-query-builder');
    expect(searchBar).toHaveAttribute('data-disable-recent-searches', 'false');
    expect(searchBar).toHaveAttribute('data-namespace', 'my_metric');
  });

  it('does not treat duplicate metrics as multiple metrics', async () => {
    render(
      <WidgetBuilderProvider>
        <TraceMetricsSearchBar {...defaultSearchBarProps} />
      </WidgetBuilderProvider>,
      {
        initialRouterConfig: {
          location: {
            pathname: DASHBOARD_WIDGET_BUILDER_PATHNAME,
            query: {
              yAxis: [
                'avg(value,same_metric,counter,none)',
                'p50(value,same_metric,counter,none)',
              ],
              dataset: WidgetType.TRACEMETRICS,
              displayType: DisplayType.LINE,
            },
          },
        },
      }
    );

    const searchBar = await screen.findByTestId('trace-item-search-query-builder');
    expect(searchBar).toHaveAttribute('data-disable-recent-searches', 'false');
    expect(searchBar).toHaveAttribute('data-namespace', 'same_metric');
  });

  it('scopes attribute suggestions to the source metric of a web vital score', async () => {
    render(
      <WidgetBuilderProvider>
        <TraceMetricsSearchBar {...defaultSearchBarProps} />
      </WidgetBuilderProvider>,
      {
        initialRouterConfig: {
          location: {
            pathname: DASHBOARD_WIDGET_BUILDER_PATHNAME,
            query: {
              yAxis: [
                'avg(tags[score.ratio.lcp,percentage],browser.web_vital.lcp,distribution,millisecond)',
              ],
              dataset: WidgetType.TRACEMETRICS,
              displayType: DisplayType.LINE,
            },
          },
        },
      }
    );

    expect(await screen.findByTestId('trace-item-search-query-builder')).toHaveAttribute(
      'data-attribute-query',
      createTraceMetricFilter({name: 'browser.web_vital.lcp', type: 'distribution'})
    );
  });
});
