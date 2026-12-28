import {OrganizationFixture} from 'sentry-fixture/organization';
import {PageFiltersFixture} from 'sentry-fixture/pageFilters';
import {WidgetFixture} from 'sentry-fixture/widget';

import {renderHookWithProviders, waitFor} from 'sentry-test/reactTestingLibrary';

import {PageFiltersStore} from 'sentry/components/pageFilters/store';
import {DisplayType, WidgetType} from 'sentry/views/dashboards/types';

import {useSessionsSeriesQuery, useSessionsTableQuery} from './useSessionsWidgetQuery';

jest.mock('sentry/views/dashboards/utils/widgetQueryQueue', () => ({
  useWidgetQueryQueue: () => ({queue: null}),
}));

const NOT_HELPFUL = 'classifier_rate(agent_not_helpful)';

describe('useSessionsWidgetQuery', () => {
  const organization = OrganizationFixture({features: ['sessions-v2']});
  const pageFilters = PageFiltersFixture();

  beforeEach(() => {
    MockApiClient.clearMockResponses();
    PageFiltersStore.init();
    PageFiltersStore.onInitializeUrlState(pageFilters);
  });

  it('reads session rates over time from the sessions dataset', async () => {
    const widget = WidgetFixture({
      widgetType: WidgetType.SESSIONS,
      displayType: DisplayType.LINE,
      queries: [
        {
          name: '',
          fields: ['healthy_rate()', NOT_HELPFUL],
          aggregates: ['healthy_rate()', NOT_HELPFUL],
          columns: [],
          conditions: '',
          orderby: '',
        },
      ],
    });
    const request = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events-timeseries/',
      body: {timeSeries: []},
    });

    renderHookWithProviders(() =>
      useSessionsSeriesQuery({widget, organization, pageFilters, enabled: true})
    );

    await waitFor(() => {
      expect(request).toHaveBeenCalledWith(
        '/organizations/org-slug/events-timeseries/',
        expect.objectContaining({
          query: expect.objectContaining({
            dataset: 'sessions',
            yAxis: ['healthy_rate()', NOT_HELPFUL],
          }),
        })
      );
    });
  });

  it('reads a big number from the sessions dataset', async () => {
    const widget = WidgetFixture({
      widgetType: WidgetType.SESSIONS,
      displayType: DisplayType.BIG_NUMBER,
      queries: [
        {
          name: '',
          fields: ['healthy_rate()'],
          aggregates: ['healthy_rate()'],
          columns: [],
          conditions: '',
          orderby: '',
        },
      ],
    });
    const request = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events/',
      body: {data: [{'healthy_rate()': 0.97}], meta: {fields: {}}},
    });

    renderHookWithProviders(() =>
      useSessionsTableQuery({widget, organization, pageFilters, enabled: true})
    );

    await waitFor(() => {
      expect(request).toHaveBeenCalledWith(
        '/organizations/org-slug/events/',
        expect.objectContaining({
          query: expect.objectContaining({dataset: 'sessions', field: 'healthy_rate()'}),
        })
      );
    });
  });
});
