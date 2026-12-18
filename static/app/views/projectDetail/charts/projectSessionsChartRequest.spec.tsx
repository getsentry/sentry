import {OrganizationFixture} from 'sentry-fixture/organization';
import {PageFiltersFixture} from 'sentry-fixture/pageFilters';
import {
  SessionsFieldFixture,
  SessionUserCountByStatusFixture,
} from 'sentry-fixture/sessions';

import {render, waitFor} from 'sentry-test/reactTestingLibrary';

import {toast} from '@sentry/scraps/toast';

import {DisplayModes} from 'sentry/views/projectDetail/displayModes';

import {ProjectSessionsChartRequest} from './projectSessionsChartRequest';

describe('ProjectSessionsChartRequest', () => {
  const organization = OrganizationFixture();
  const selection = PageFiltersFixture({
    datetime: {start: null, end: null, period: '14d', utc: null},
    projects: [2],
  });

  beforeEach(() => {
    MockApiClient.clearMockResponses();
    jest.spyOn(toast, 'error');
  });

  afterEach(() => {
    jest.restoreAllMocks();
  });

  it('renders session counts and reports their total when showing sessions', async () => {
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/sessions/',
      body: SessionUserCountByStatusFixture(),
    });
    const children = jest.fn(() => null);
    const onTotalValuesChange = jest.fn();

    render(
      <ProjectSessionsChartRequest
        disablePrevious
        displayMode={DisplayModes.SESSIONS}
        onTotalValuesChange={onTotalValuesChange}
        organization={organization}
        selection={selection}
      >
        {children}
      </ProjectSessionsChartRequest>
    );

    await waitFor(() => expect(onTotalValuesChange).toHaveBeenCalledWith(9851));
    expect(children).toHaveBeenLastCalledWith(
      expect.objectContaining({
        errored: false,
        loading: false,
        previousTimeseriesData: null,
        reloading: false,
        timeseriesData: [
          expect.objectContaining({seriesName: 'Healthy'}),
          expect.objectContaining({seriesName: 'Errored'}),
          expect.objectContaining({seriesName: 'Unhandled'}),
          expect.objectContaining({seriesName: 'Abnormal'}),
          expect.objectContaining({seriesName: 'Crashed'}),
        ],
        totalSessions: 9851,
      })
    );
  });

  it('requests the total separately when showing crash free users', async () => {
    const ratesRequest = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/sessions/',
      body: SessionsFieldFixture('crash_free_rate(user)'),
      match: [MockApiClient.matchQuery({field: 'crash_free_rate(user)'})],
    });
    const totalRequest = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/sessions/',
      body: SessionsFieldFixture('count_unique(user)'),
      match: [MockApiClient.matchQuery({field: 'count_unique(user)'})],
    });
    const children = jest.fn(() => null);
    const onTotalValuesChange = jest.fn();

    render(
      <ProjectSessionsChartRequest
        displayMode={DisplayModes.STABILITY_USERS}
        onTotalValuesChange={onTotalValuesChange}
        organization={organization}
        selection={selection}
      >
        {children}
      </ProjectSessionsChartRequest>
    );

    await waitFor(() => expect(onTotalValuesChange).toHaveBeenCalledWith(492));
    expect(ratesRequest).toHaveBeenCalledWith(
      '/organizations/org-slug/sessions/',
      expect.objectContaining({
        query: expect.objectContaining({statsPeriod: '28d', project: 2}),
      })
    );
    expect(totalRequest).toHaveBeenCalledWith(
      '/organizations/org-slug/sessions/',
      expect.objectContaining({
        query: expect.objectContaining({statsPeriod: '14d', project: 2}),
      })
    );
    expect(children).toHaveBeenLastCalledWith(
      expect.objectContaining({
        errored: false,
        loading: false,
        previousTimeseriesData: expect.objectContaining({seriesName: 'Previous Period'}),
        timeseriesData: [expect.objectContaining({seriesName: 'This Period'})],
        totalSessions: 492,
      })
    );
  });

  it('requests the absolute range again when only UTC changes', async () => {
    const sessionsRequest = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/sessions/',
      body: SessionUserCountByStatusFixture(),
    });
    const absoluteSelection = PageFiltersFixture({
      datetime: {
        start: '2026-11-01T00:00:00',
        end: '2026-11-08T00:00:00',
        period: null,
        utc: false,
      },
      projects: [2],
    });
    const children = jest.fn(() => null);
    const onTotalValuesChange = jest.fn();
    const {rerender} = render(
      <ProjectSessionsChartRequest
        displayMode={DisplayModes.SESSIONS}
        onTotalValuesChange={onTotalValuesChange}
        organization={organization}
        selection={absoluteSelection}
      >
        {children}
      </ProjectSessionsChartRequest>
    );
    await waitFor(() => expect(onTotalValuesChange).toHaveBeenCalledTimes(1));

    rerender(
      <ProjectSessionsChartRequest
        displayMode={DisplayModes.SESSIONS}
        onTotalValuesChange={onTotalValuesChange}
        organization={organization}
        selection={{
          ...absoluteSelection,
          datetime: {...absoluteSelection.datetime, utc: true},
        }}
      >
        {children}
      </ProjectSessionsChartRequest>
    );

    await waitFor(() => expect(onTotalValuesChange).toHaveBeenCalledTimes(2));
    expect(sessionsRequest).toHaveBeenNthCalledWith(
      1,
      '/organizations/org-slug/sessions/',
      expect.objectContaining({
        query: expect.objectContaining({
          start: '2026-11-01T00:00:00.000',
          end: '2026-11-08T00:00:00.000',
          utc: 'false',
        }),
      })
    );
    expect(sessionsRequest).toHaveBeenNthCalledWith(
      2,
      '/organizations/org-slug/sessions/',
      expect.objectContaining({
        query: expect.objectContaining({
          start: '2026-11-01T00:00:00.000',
          end: '2026-11-08T00:00:00.000',
          utc: 'true',
        }),
      })
    );
    expect(sessionsRequest).toHaveBeenCalledTimes(2);
    expect(children).toHaveBeenLastCalledWith(
      expect.objectContaining({loading: false, reloading: false})
    );
  });

  it('renders an error and shows a toast when the sessions request fails', async () => {
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/sessions/',
      statusCode: 500,
      body: {},
    });
    const children = jest.fn(() => null);
    const onTotalValuesChange = jest.fn();

    render(
      <ProjectSessionsChartRequest
        disablePrevious
        displayMode={DisplayModes.SESSIONS}
        onTotalValuesChange={onTotalValuesChange}
        organization={organization}
        selection={selection}
      >
        {children}
      </ProjectSessionsChartRequest>
    );

    await waitFor(() =>
      expect(children).toHaveBeenLastCalledWith(expect.objectContaining({errored: true}))
    );
    expect(toast.error).toHaveBeenCalledTimes(1);
    expect(toast.error).toHaveBeenCalledWith('Error loading chart data');
    expect(onTotalValuesChange).not.toHaveBeenCalled();
  });

  it('renders an error when the total response has no groups', async () => {
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/sessions/',
      body: SessionsFieldFixture('crash_free_rate(session)'),
      match: [MockApiClient.matchQuery({field: 'crash_free_rate(session)'})],
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/sessions/',
      body: {...SessionsFieldFixture('sum(session)'), groups: []},
      match: [MockApiClient.matchQuery({field: 'sum(session)'})],
    });
    const children = jest.fn(() => null);

    render(
      <ProjectSessionsChartRequest
        displayMode={DisplayModes.STABILITY}
        onTotalValuesChange={jest.fn()}
        organization={organization}
        selection={selection}
      >
        {children}
      </ProjectSessionsChartRequest>
    );

    await waitFor(() =>
      expect(children).toHaveBeenLastCalledWith(expect.objectContaining({errored: true}))
    );
    expect(toast.error).toHaveBeenCalledTimes(1);
    expect(toast.error).toHaveBeenCalledWith('Error loading chart data');
  });

  it('renders an error and shows a toast when the total request fails', async () => {
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/sessions/',
      body: SessionsFieldFixture('crash_free_rate(session)'),
      match: [MockApiClient.matchQuery({field: 'crash_free_rate(session)'})],
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/sessions/',
      statusCode: 500,
      body: {},
      match: [MockApiClient.matchQuery({field: 'sum(session)'})],
    });
    const children = jest.fn(() => null);

    render(
      <ProjectSessionsChartRequest
        displayMode={DisplayModes.STABILITY}
        onTotalValuesChange={jest.fn()}
        organization={organization}
        selection={selection}
      >
        {children}
      </ProjectSessionsChartRequest>
    );

    await waitFor(() =>
      expect(children).toHaveBeenLastCalledWith(expect.objectContaining({errored: true}))
    );
    expect(toast.error).toHaveBeenCalledTimes(1);
  });

  it('reports each result and each failure once when rerendered with the same props', async () => {
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/sessions/',
      body: SessionUserCountByStatusFixture(),
      match: [MockApiClient.matchQuery({statsPeriod: '14d'})],
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/sessions/',
      statusCode: 500,
      body: {},
      match: [MockApiClient.matchQuery({statsPeriod: '7d'})],
    });
    const sevenDaySelection = {
      ...selection,
      datetime: {...selection.datetime, period: '7d'},
    };
    const children = jest.fn(() => null);
    const onTotalValuesChange = jest.fn();
    const {rerender} = render(
      <ProjectSessionsChartRequest
        disablePrevious
        displayMode={DisplayModes.SESSIONS}
        onTotalValuesChange={onTotalValuesChange}
        organization={organization}
        selection={selection}
      >
        {children}
      </ProjectSessionsChartRequest>
    );
    await waitFor(() => expect(onTotalValuesChange).toHaveBeenCalledTimes(1));
    rerender(
      <ProjectSessionsChartRequest
        disablePrevious
        displayMode={DisplayModes.SESSIONS}
        onTotalValuesChange={onTotalValuesChange}
        organization={organization}
        selection={selection}
      >
        {children}
      </ProjectSessionsChartRequest>
    );
    rerender(
      <ProjectSessionsChartRequest
        disablePrevious
        displayMode={DisplayModes.SESSIONS}
        onTotalValuesChange={onTotalValuesChange}
        organization={organization}
        selection={sevenDaySelection}
      >
        {children}
      </ProjectSessionsChartRequest>
    );
    await waitFor(() =>
      expect(children).toHaveBeenLastCalledWith(expect.objectContaining({errored: true}))
    );

    rerender(
      <ProjectSessionsChartRequest
        disablePrevious
        displayMode={DisplayModes.SESSIONS}
        onTotalValuesChange={onTotalValuesChange}
        organization={organization}
        selection={sevenDaySelection}
      >
        {children}
      </ProjectSessionsChartRequest>
    );

    expect(onTotalValuesChange).toHaveBeenCalledTimes(1);
    expect(toast.error).toHaveBeenCalledTimes(1);
  });

  it('keeps the previous chart while reloading when the page filters change', async () => {
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/sessions/',
      body: SessionUserCountByStatusFixture(),
      match: [MockApiClient.matchQuery({statsPeriod: '14d'})],
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/sessions/',
      body: SessionsFieldFixture('sum(session)'),
      match: [MockApiClient.matchQuery({statsPeriod: '7d'})],
      asyncDelay: new Promise(() => {}),
    });
    const children = jest.fn(() => null);
    const onTotalValuesChange = jest.fn();
    const {rerender} = render(
      <ProjectSessionsChartRequest
        disablePrevious
        displayMode={DisplayModes.SESSIONS}
        onTotalValuesChange={onTotalValuesChange}
        organization={organization}
        selection={selection}
      >
        {children}
      </ProjectSessionsChartRequest>
    );
    await waitFor(() => expect(onTotalValuesChange).toHaveBeenCalledTimes(1));

    rerender(
      <ProjectSessionsChartRequest
        disablePrevious
        displayMode={DisplayModes.SESSIONS}
        onTotalValuesChange={onTotalValuesChange}
        organization={organization}
        selection={{...selection, datetime: {...selection.datetime, period: '7d'}}}
      >
        {children}
      </ProjectSessionsChartRequest>
    );

    expect(children).toHaveBeenLastCalledWith(
      expect.objectContaining({
        errored: false,
        loading: false,
        reloading: true,
        timeseriesData: expect.arrayContaining([
          expect.objectContaining({seriesName: 'Healthy'}),
        ]),
        totalSessions: 9851,
      })
    );
    expect(onTotalValuesChange).toHaveBeenCalledTimes(1);
  });

  it('shows loading instead of an older chart when the page filters change after an error', async () => {
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/sessions/',
      body: SessionUserCountByStatusFixture(),
      match: [MockApiClient.matchQuery({statsPeriod: '14d'})],
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/sessions/',
      statusCode: 500,
      body: {},
      match: [MockApiClient.matchQuery({statsPeriod: '7d'})],
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/sessions/',
      body: SessionsFieldFixture('sum(session)'),
      match: [MockApiClient.matchQuery({statsPeriod: '30d'})],
      asyncDelay: new Promise(() => {}),
    });
    const children = jest.fn(() => null);
    const onTotalValuesChange = jest.fn();
    const {rerender} = render(
      <ProjectSessionsChartRequest
        disablePrevious
        displayMode={DisplayModes.SESSIONS}
        onTotalValuesChange={onTotalValuesChange}
        organization={organization}
        selection={selection}
      >
        {children}
      </ProjectSessionsChartRequest>
    );
    await waitFor(() => expect(onTotalValuesChange).toHaveBeenCalledTimes(1));
    rerender(
      <ProjectSessionsChartRequest
        disablePrevious
        displayMode={DisplayModes.SESSIONS}
        onTotalValuesChange={onTotalValuesChange}
        organization={organization}
        selection={{...selection, datetime: {...selection.datetime, period: '7d'}}}
      >
        {children}
      </ProjectSessionsChartRequest>
    );
    await waitFor(() =>
      expect(children).toHaveBeenLastCalledWith(expect.objectContaining({errored: true}))
    );

    rerender(
      <ProjectSessionsChartRequest
        disablePrevious
        displayMode={DisplayModes.SESSIONS}
        onTotalValuesChange={onTotalValuesChange}
        organization={organization}
        selection={{...selection, datetime: {...selection.datetime, period: '30d'}}}
      >
        {children}
      </ProjectSessionsChartRequest>
    );

    expect(children).toHaveBeenLastCalledWith(
      expect.objectContaining({
        errored: false,
        loading: true,
        reloading: false,
        timeseriesData: [],
        totalSessions: null,
      })
    );
  });
});
