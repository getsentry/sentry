import {LocationFixture} from 'sentry-fixture/locationFixture';
import {OrganizationFixture} from 'sentry-fixture/organization';

import {act, render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';

import type {PageFilters} from 'sentry/types/core';

import {ProjectBaseEventsChart} from './projectBaseEventsChart';

describe('ProjectBaseEventsChart', () => {
  let eventsMetaMock: jest.Mock;
  let eventsStatsMock: jest.Mock;
  const organization = OrganizationFixture();
  const api = new MockApiClient();
  const location = LocationFixture();

  const baseSelection: PageFilters = {
    projects: [1, 2],
    environments: ['prod'],
    datetime: {period: '14d', start: null, end: null, utc: null},
  };

  const absoluteSelection: PageFilters = {
    projects: [1, 2],
    environments: ['prod'],
    datetime: {
      period: null,
      start: new Date(2021, 0, 28, 12, 13, 14),
      end: new Date(2021, 0, 28, 23, 59, 59),
      utc: false,
    },
  };

  beforeEach(() => {
    MockApiClient.clearMockResponses();
    eventsMetaMock = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events-meta/`,
      body: {count: 100},
    });
    eventsStatsMock = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events-stats/`,
      body: {data: []},
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/releases/stats/`,
      body: [],
    });
  });

  it('renders the title and help tooltip', async () => {
    render(
      <ProjectBaseEventsChart
        api={api}
        organization={organization}
        location={location}
        selection={baseSelection}
        title="Daily Errors"
        help="Errors per day"
        yAxis="count()"
        query=""
        onTotalValuesChange={jest.fn()}
      />,
      {organization}
    );

    expect(await screen.findByText('Daily Errors')).toBeInTheDocument();
    await userEvent.hover(screen.getByRole('img', {name: 'More information'}));
    expect(await screen.findByText('Errors per day')).toBeInTheDocument();
    await waitFor(() => expect(eventsMetaMock).toHaveBeenCalledTimes(1));
  });

  it('does not render a help tooltip without help text', async () => {
    render(
      <ProjectBaseEventsChart
        api={api}
        organization={organization}
        location={location}
        selection={baseSelection}
        title="Daily Errors"
        yAxis="count()"
        query=""
        onTotalValuesChange={jest.fn()}
      />,
      {organization}
    );

    expect(await screen.findByText('Daily Errors')).toBeInTheDocument();
    expect(screen.queryByRole('img', {name: 'More information'})).not.toBeInTheDocument();
    await waitFor(() => expect(eventsMetaMock).toHaveBeenCalledTimes(1));
  });

  it('fetches the total count on mount with the selection and query', async () => {
    const onTotalValuesChange = jest.fn();
    render(
      <ProjectBaseEventsChart
        api={api}
        organization={organization}
        location={location}
        selection={{
          projects: [3],
          environments: ['dev', 'staging'],
          datetime: {period: '7d', start: null, end: null, utc: false},
        }}
        title="Test Chart"
        yAxis="count()"
        query="transaction.duration:>100"
        onTotalValuesChange={onTotalValuesChange}
      />,
      {organization}
    );

    await waitFor(() => expect(onTotalValuesChange).toHaveBeenCalledWith(100));
    expect(eventsMetaMock).toHaveBeenCalledTimes(1);
    expect(eventsMetaMock).toHaveBeenCalledWith(
      `/organizations/${organization.slug}/events-meta/`,
      expect.objectContaining({
        query: expect.objectContaining({
          project: ['3'],
          environment: ['dev', 'staging'],
          query: 'transaction.duration:>100',
          statsPeriod: '7d',
          dataset: 'spans',
        }),
      })
    );
  });

  it('calls onTotalValuesChange with null when the request fails', async () => {
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events-meta/`,
      statusCode: 500,
    });
    const onTotalValuesChange = jest.fn();

    render(
      <ProjectBaseEventsChart
        api={api}
        organization={organization}
        location={location}
        selection={baseSelection}
        title="Test Chart"
        yAxis="count()"
        query=""
        onTotalValuesChange={onTotalValuesChange}
      />,
      {organization}
    );

    await waitFor(() => expect(onTotalValuesChange).toHaveBeenCalledWith(null));
  });

  it.each([
    {
      name: 'projects',
      initialSelection: baseSelection,
      changedSelection: {...baseSelection, projects: [1]},
    },
    {
      name: 'environments',
      initialSelection: baseSelection,
      changedSelection: {...baseSelection, environments: ['staging']},
    },
    {
      name: 'period',
      initialSelection: baseSelection,
      changedSelection: {
        ...baseSelection,
        datetime: {...baseSelection.datetime, period: '7d'},
      },
    },
    {
      name: 'start',
      initialSelection: absoluteSelection,
      changedSelection: {
        ...absoluteSelection,
        datetime: {
          ...absoluteSelection.datetime,
          start: new Date(2021, 0, 27, 12, 13, 14),
        },
      },
    },
    {
      name: 'end',
      initialSelection: absoluteSelection,
      changedSelection: {
        ...absoluteSelection,
        datetime: {...absoluteSelection.datetime, end: new Date(2021, 0, 29, 23, 59, 59)},
      },
    },
    {
      name: 'utc of an absolute range',
      initialSelection: absoluteSelection,
      changedSelection: {
        ...absoluteSelection,
        datetime: {...absoluteSelection.datetime, utc: true},
      },
    },
  ])(
    're-fetches once when $name changes',
    async ({initialSelection, changedSelection}) => {
      const onTotalValuesChange = jest.fn();
      const {rerender} = render(
        <ProjectBaseEventsChart
          api={api}
          organization={organization}
          location={location}
          selection={initialSelection}
          title="Test Chart"
          yAxis="count()"
          query=""
          onTotalValuesChange={onTotalValuesChange}
        />,
        {organization}
      );
      await waitFor(() => expect(onTotalValuesChange).toHaveBeenCalledTimes(1));

      rerender(
        <ProjectBaseEventsChart
          api={api}
          organization={organization}
          location={location}
          selection={changedSelection}
          title="Test Chart"
          yAxis="count()"
          query=""
          onTotalValuesChange={onTotalValuesChange}
        />
      );

      await waitFor(() => expect(onTotalValuesChange).toHaveBeenCalledTimes(2));
      expect(eventsMetaMock).toHaveBeenCalledTimes(2);
    }
  );

  it('re-fetches when the query changes', async () => {
    const onTotalValuesChange = jest.fn();
    const {rerender} = render(
      <ProjectBaseEventsChart
        api={api}
        organization={organization}
        location={location}
        selection={baseSelection}
        title="Test Chart"
        yAxis="count()"
        query=""
        onTotalValuesChange={onTotalValuesChange}
      />,
      {organization}
    );
    await waitFor(() => expect(onTotalValuesChange).toHaveBeenCalledTimes(1));

    rerender(
      <ProjectBaseEventsChart
        api={api}
        organization={organization}
        location={location}
        selection={baseSelection}
        title="Test Chart"
        yAxis="count()"
        query="level:error"
        onTotalValuesChange={onTotalValuesChange}
      />
    );

    await waitFor(() => expect(onTotalValuesChange).toHaveBeenCalledTimes(2));
    expect(eventsMetaMock).toHaveBeenLastCalledWith(
      `/organizations/${organization.slug}/events-meta/`,
      expect.objectContaining({query: expect.objectContaining({query: 'level:error'})})
    );
  });

  it('does not re-fetch when date identity or display props change', async () => {
    const onTotalValuesChange = jest.fn();
    const {rerender} = render(
      <ProjectBaseEventsChart
        api={api}
        organization={organization}
        location={location}
        selection={absoluteSelection}
        title="Test Chart"
        yAxis="count()"
        query=""
        onTotalValuesChange={onTotalValuesChange}
      />,
      {organization}
    );
    await waitFor(() => expect(onTotalValuesChange).toHaveBeenCalledTimes(1));

    // A new selection object with equal values
    rerender(
      <ProjectBaseEventsChart
        api={api}
        organization={organization}
        location={location}
        selection={{
          projects: [1, 2],
          environments: ['prod'],
          datetime: {
            period: null,
            start: new Date(2021, 0, 28, 12, 13, 14),
            end: new Date(2021, 0, 28, 23, 59, 59),
            utc: false,
          },
        }}
        title="Changed title"
        help="Changed help"
        yAxis="count_unique(user)"
        query=""
        onTotalValuesChange={jest.fn()}
      />
    );

    // The chart re-requests its series for the new yAxis
    await waitFor(() => expect(eventsStatsMock).toHaveBeenCalledTimes(2));
    expect(eventsMetaMock).toHaveBeenCalledTimes(1);
    expect(onTotalValuesChange).toHaveBeenCalledTimes(1);
  });

  it('does not re-fetch when dates or utc change while a period is set', async () => {
    const onTotalValuesChange = jest.fn();
    const {rerender} = render(
      <ProjectBaseEventsChart
        api={api}
        organization={organization}
        location={location}
        selection={baseSelection}
        title="Test Chart"
        yAxis="count()"
        query=""
        onTotalValuesChange={onTotalValuesChange}
      />,
      {organization}
    );
    await waitFor(() => expect(onTotalValuesChange).toHaveBeenCalledTimes(1));

    // The request only sends statsPeriod when a period is set
    rerender(
      <ProjectBaseEventsChart
        api={api}
        organization={organization}
        location={location}
        selection={{
          projects: [1, 2],
          environments: ['prod'],
          datetime: {
            period: '14d',
            start: new Date(2021, 0, 28, 12, 13, 14),
            end: new Date(2021, 0, 28, 23, 59, 59),
            utc: true,
          },
        }}
        title="Test Chart"
        yAxis="count()"
        query=""
        onTotalValuesChange={onTotalValuesChange}
      />
    );

    await waitFor(() => expect(eventsStatsMock).toHaveBeenCalledTimes(2));
    expect(eventsMetaMock).toHaveBeenCalledTimes(1);
  });

  it('reports a re-fetched total to the latest onTotalValuesChange', async () => {
    const firstCallback = jest.fn();
    const secondCallback = jest.fn();
    const {rerender} = render(
      <ProjectBaseEventsChart
        api={api}
        organization={organization}
        location={location}
        selection={baseSelection}
        title="Test Chart"
        yAxis="count()"
        query=""
        onTotalValuesChange={firstCallback}
      />,
      {organization}
    );
    await waitFor(() => expect(firstCallback).toHaveBeenCalledWith(100));

    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events-meta/`,
      body: {count: 7},
    });
    rerender(
      <ProjectBaseEventsChart
        api={api}
        organization={organization}
        location={location}
        selection={{...baseSelection, projects: [3]}}
        title="Test Chart"
        yAxis="count()"
        query=""
        onTotalValuesChange={secondCallback}
      />
    );

    await waitFor(() => expect(secondCallback).toHaveBeenCalledWith(7));
    expect(firstCallback).toHaveBeenCalledTimes(1);
  });

  it('ignores the response for a selection that has since changed', async () => {
    let resolveSlowRequest!: () => void;
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events-meta/`,
      body: {count: 100},
      match: [MockApiClient.matchQuery({project: ['1', '2']})],
      asyncDelay: new Promise<void>(resolve => {
        resolveSlowRequest = resolve;
      }),
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/events-meta/`,
      body: {count: 5},
      match: [MockApiClient.matchQuery({project: ['3']})],
    });
    const onTotalValuesChange = jest.fn();

    const {rerender} = render(
      <ProjectBaseEventsChart
        api={api}
        organization={organization}
        location={location}
        selection={baseSelection}
        title="Test Chart"
        yAxis="count()"
        query=""
        onTotalValuesChange={onTotalValuesChange}
      />,
      {organization}
    );
    rerender(
      <ProjectBaseEventsChart
        api={api}
        organization={organization}
        location={location}
        selection={{...baseSelection, projects: [3]}}
        title="Test Chart"
        yAxis="count()"
        query=""
        onTotalValuesChange={onTotalValuesChange}
      />
    );
    await waitFor(() => expect(onTotalValuesChange).toHaveBeenCalledWith(5));

    await act(async () => {
      resolveSlowRequest();
      // Let the delayed response and its promise chain settle
      await new Promise(resolve => setTimeout(resolve, 0));
    });

    expect(onTotalValuesChange).toHaveBeenCalledTimes(1);
  });
});
