import {OrganizationFixture} from 'sentry-fixture/organization';

import {render, screen} from 'sentry-test/reactTestingLibrary';

import {CustomerSeatUsage} from 'admin/components/customers/customerSeatUsage';

describe('CustomerSeatUsage', () => {
  const organization = OrganizationFixture();
  const url = `/_admin/customers/${organization.slug}/seat-usage/`;

  function mockSeatUsage() {
    return MockApiClient.addMockResponse({
      url,
      body: {
        start: '2021-04-01',
        end: '2021-05-01',
        intervals: ['2021-04-01', '2021-04-02'],
        groups: [
          {by: {category: 'monitorSeats'}, series: {seats: [2, 1]}, totals: {seats: 3}},
          {
            by: {category: 'seerUsers'},
            series: {seats: [0, 1200]},
            totals: {seats: 1200},
          },
        ],
      },
    });
  }

  it('shows the total of each seat category', async () => {
    mockSeatUsage();

    render(<CustomerSeatUsage orgSlug={organization.slug} />);

    expect(await screen.findByText('Cron Monitors')).toBeInTheDocument();
    expect(screen.getByText('3')).toBeInTheDocument();
    expect(screen.getByText('Active Contributors')).toBeInTheDocument();
    expect(screen.getByText('1,200')).toBeInTheDocument();
  });

  it('includes the last day of the on-demand period', async () => {
    const seatUsageMock = mockSeatUsage();

    render(
      <CustomerSeatUsage
        orgSlug={organization.slug}
        onDemandPeriodStart="2021-04-01"
        onDemandPeriodEnd="2021-04-30"
      />
    );

    expect(await screen.findByText('Cron Monitors')).toBeInTheDocument();
    expect(seatUsageMock).toHaveBeenCalledWith(
      url,
      expect.objectContaining({
        query: expect.objectContaining({start: '2021-04-01', end: '2021-05-01'}),
      })
    );
  });

  it('follows the date range in the URL', async () => {
    const seatUsageMock = mockSeatUsage();

    render(
      <CustomerSeatUsage
        orgSlug={organization.slug}
        onDemandPeriodStart="2021-04-01"
        onDemandPeriodEnd="2021-04-30"
      />,
      {
        initialRouterConfig: {
          location: {pathname: '/customers/org/', query: {statsPeriod: '30d'}},
        },
      }
    );

    expect(await screen.findByText('Cron Monitors')).toBeInTheDocument();
    expect(seatUsageMock).toHaveBeenCalledWith(
      url,
      expect.objectContaining({query: expect.objectContaining({statsPeriod: '30d'})})
    );
  });
});
