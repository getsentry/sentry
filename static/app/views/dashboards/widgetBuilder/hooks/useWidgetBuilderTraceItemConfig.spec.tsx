import {OrganizationFixture} from 'sentry-fixture/organization';

import {renderHookWithProviders} from 'sentry-test/reactTestingLibrary';

import {WidgetType} from 'sentry/views/dashboards/types';
import {WidgetBuilderProvider} from 'sentry/views/dashboards/widgetBuilder/contexts/widgetBuilderContext';
import {createTraceMetricFilter} from 'sentry/views/explore/metrics/utils';
import {TraceItemDataset} from 'sentry/views/explore/types';

import {useWidgetBuilderTraceItemConfig} from './useWidgetBuilderTraceItemConfig';

describe('useWidgetBuilderTraceItemConfig', () => {
  afterEach(() => {
    jest.clearAllMocks();
  });

  it('returns undefined query when multiple metrics are selected', () => {
    const organization = OrganizationFixture({features: ['visibility-explore-view']});

    const {result} = renderHookWithProviders(() => useWidgetBuilderTraceItemConfig(), {
      organization,
      additionalWrapper: WidgetBuilderProvider,
      initialRouterConfig: {
        location: {
          pathname: '/mock-pathname/',
          query: {
            dataset: WidgetType.TRACEMETRICS,
            displayType: 'line',
            yAxis: [
              'avg(value,metric_one,gauge,none)',
              'sum(value,metric_two,counter,none)',
            ],
          },
        },
      },
    });

    expect(result.current.traceItemType).toBe(TraceItemDataset.TRACEMETRICS);
    expect(result.current.enabled).toBe(true);
    expect(result.current.query).toBeUndefined();
  });

  it('returns a query when a single metric is selected', () => {
    const organization = OrganizationFixture({features: ['visibility-explore-view']});

    const {result} = renderHookWithProviders(() => useWidgetBuilderTraceItemConfig(), {
      organization,
      additionalWrapper: WidgetBuilderProvider,
      initialRouterConfig: {
        location: {
          pathname: '/mock-pathname/',
          query: {
            dataset: WidgetType.TRACEMETRICS,
            displayType: 'line',
            yAxis: [
              'avg(value,metric_one,gauge,none)',
              'max(value,metric_one,gauge,none)',
            ],
          },
        },
      },
    });

    expect(result.current.traceItemType).toBe(TraceItemDataset.TRACEMETRICS);
    expect(result.current.enabled).toBe(true);
    expect(result.current.query).toBeDefined();
    expect(result.current.query).toContain('metric_one');
  });

  it('scopes the query to the source metric of a web vital score', () => {
    const organization = OrganizationFixture({features: ['visibility-explore-view']});

    const {result} = renderHookWithProviders(() => useWidgetBuilderTraceItemConfig(), {
      organization,
      additionalWrapper: WidgetBuilderProvider,
      initialRouterConfig: {
        location: {
          pathname: '/mock-pathname/',
          query: {
            dataset: WidgetType.TRACEMETRICS,
            displayType: 'line',
            yAxis: [
              'avg(tags[score.ratio.lcp,percentage],browser.web_vital.lcp,distribution,millisecond)',
              'p75(value,browser.web_vital.lcp,distribution,millisecond)',
            ],
          },
        },
      },
    });

    expect(result.current.enabled).toBe(true);
    expect(result.current.query).toBe(
      createTraceMetricFilter({name: 'browser.web_vital.lcp', type: 'distribution'})
    );
  });
});
