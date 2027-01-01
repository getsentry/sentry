import {ConfigFixture} from 'sentry-fixture/config';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {UserFixture} from 'sentry-fixture/user';

import {render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';

import {DateTimeProvider} from '@sentry/scraps/dateTime';

import {ConfigStore} from 'sentry/stores/configStore';
import {DataCategoryExact} from 'sentry/types/core';

import {CustomerStatsFilters} from 'admin/components/customers/customerStatsFilters';

afterEach(() => {
  ConfigStore.loadInitialData(ConfigFixture());
});

it('preserves on-demand calendar dates when the viewer is west of UTC', () => {
  render(
    <DateTimeProvider value={{timezone: 'America/New_York'}}>
      <CustomerStatsFilters
        dataType={DataCategoryExact.ERROR}
        onChange={() => {}}
        organization={OrganizationFixture()}
        onDemandPeriodStart="2018-09-25"
        onDemandPeriodEnd="2018-10-25"
      />
    </DateTimeProvider>
  );
  expect(screen.getByText(/Sep 25, 2018/)).toBeInTheDocument();
  expect(screen.getByText(/Oct 25, 2018/)).toBeInTheDocument();
  expect(screen.queryByText(/Invalid date/)).not.toBeInTheDocument();
});

it('starts absolute billing periods at local midnight', async () => {
  const user = UserFixture();
  ConfigStore.loadInitialData(
    ConfigFixture({
      user: {...user, options: {...user.options, timezone: 'America/New_York'}},
    })
  );
  render(
    <CustomerStatsFilters
      dataType={DataCategoryExact.ERROR}
      onChange={() => {}}
      organization={OrganizationFixture()}
      onDemandPeriodStart="2018-09-25"
      onDemandPeriodEnd="2018-10-25"
    />
  );
  await userEvent.click(screen.getByRole('button', {name: /On-Demand/}));
  await userEvent.click(screen.getByRole('option', {name: 'Absolute date'}));
  expect(
    await screen.findByRole('group', {name: 'Start time'})
  ).toHaveAccessibleDescription('Selected Time: 12:00 AM');
  expect(screen.getByRole('group', {name: 'End time'})).toHaveAccessibleDescription(
    'Selected Time: 12:00 AM'
  );
});

it('keeps other filters when changing the period and restores the previous period on Back', async () => {
  const {router} = render(
    <CustomerStatsFilters
      dataType={DataCategoryExact.ERROR}
      onChange={() => {}}
      organization={OrganizationFixture()}
    />,
    {
      initialRouterConfig: {
        location: {
          pathname: '/customers/org/',
          query: {statsPeriod: '30d', project: ['1', '2']},
        },
      },
    }
  );

  await userEvent.click(screen.getByRole('button', {name: /30D/}));
  await userEvent.click(screen.getByRole('option', {name: 'Last 7 days'}));
  await waitFor(() =>
    expect(router.location.query).toEqual({statsPeriod: '7d', project: ['1', '2']})
  );
  router.navigate(-1);
  expect(router.location.query.statsPeriod).toBe('30d');
});
