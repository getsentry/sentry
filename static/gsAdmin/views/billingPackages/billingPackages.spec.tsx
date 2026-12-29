import {
  render,
  screen,
  userEvent,
  waitFor,
  within,
} from 'sentry-test/reactTestingLibrary';

import {ConfigStore} from 'sentry/stores/configStore';

import {BillingPackages} from 'admin/views/billingPackages/billingPackages';
import {BillingPackagesFixture} from 'admin/views/billingPackages/fixtures/billingPackages';

const US_URL = 'https://us.example.com/api/0/';
const DE_URL = 'https://de.example.com/api/0/';
const US_PACKAGES_URL = '/_admin/cells/us/billing-packages/';
const DE_PACKAGES_URL = '/_admin/cells/de/billing-packages/';

const initialRouterConfig = {
  location: {pathname: '/_admin/billing-plans/'},
  route: '/_admin/billing-plans/',
};

const allPackagesRouterConfig = {
  ...initialRouterConfig,
  location: {...initialRouterConfig.location, query: {scope: 'all'}},
};

function packageHeadings() {
  return screen.getAllByRole('heading', {level: 3}).map(heading => heading.textContent);
}

function groupHeadings() {
  return screen.getAllByRole('heading', {level: 2}).map(heading => heading.textContent);
}

function rowTexts(table: HTMLElement) {
  return within(table)
    .getAllByRole('row')
    .map(row =>
      [
        ...within(row).queryAllByRole('columnheader'),
        ...within(row).queryAllByRole('cell'),
      ].map(cell => cell.textContent)
    );
}

describe('BillingPackages', () => {
  beforeEach(() => {
    MockApiClient.clearMockResponses();
    ConfigStore.set('cells', [
      {name: 'us', locality_url: US_URL},
      {name: 'de', locality_url: DE_URL},
    ]);
  });

  afterEach(() => {
    jest.restoreAllMocks();
  });

  it('shows the packages for sale now by default, cheapest first', async () => {
    MockApiClient.addMockResponse({url: US_PACKAGES_URL, body: BillingPackagesFixture()});

    render(<BillingPackages />, {initialRouterConfig});

    expect(await screen.findByRole('heading', {name: 'AM3 Team'})).toBeInTheDocument();
    expect(screen.getByRole('radio', {name: 'For sale now'})).toBeChecked();
    expect(groupHeadings()).toEqual(['For sale to new organizations']);
    // The API sends AM3 Team, AM3 Developer, AM3 Business
    expect(packageHeadings()).toEqual(['AM3 Developer', 'AM3 Team', 'AM3 Business']);
  });

  it('orders packages with the same base price by admin title', async () => {
    const body = BillingPackagesFixture();
    body.packages = body.packages.map(pkg =>
      pkg.adminTitle === 'AM3 Business'
        ? {...pkg, basePriceCents: {'1': 2900, '12': 31200}}
        : pkg
    );
    MockApiClient.addMockResponse({url: US_PACKAGES_URL, body});

    render(<BillingPackages />, {initialRouterConfig});

    expect(await screen.findByRole('heading', {name: 'AM3 Team'})).toBeInTheDocument();
    expect(packageHeadings()).toEqual(['AM3 Developer', 'AM3 Business', 'AM3 Team']);
  });

  it('shows every package grouped by availability, counted, with group links', async () => {
    MockApiClient.addMockResponse({url: US_PACKAGES_URL, body: BillingPackagesFixture()});
    const scrollIntoView = jest.fn();
    Element.prototype.scrollIntoView = scrollIntoView;

    const {router} = render(<BillingPackages />, {initialRouterConfig});

    // The groups after the first start screens below the scope control, so the
    // count is what shows near it that the scope changed.
    expect(
      await screen.findByText('Showing 3 of 3 packages for sale now')
    ).toBeInTheDocument();
    // One group, so no group links
    expect(
      screen.queryByRole('button', {name: 'For sale to new organizations (3)'})
    ).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole('radio', {name: 'All packages'}));

    expect(groupHeadings()).toEqual([
      'For sale to new organizations',
      'For sale to existing customers on older plans',
      'Sponsored',
      'Enterprise',
      'Not for sale: existing customers only',
    ]);
    expect(packageHeadings()).toEqual([
      'AM3 Developer',
      'AM3 Team',
      'AM3 Business',
      'AM2 Team',
      'AM3 Sponsored Team',
      'AM3 Enterprise (Business)',
      'AM3 Team, Legacy Seer',
    ]);
    expect(router.location.query.scope).toBe('all');
    expect(screen.getByText('Showing 7 of 7 packages')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', {name: 'Sponsored (1)'}));
    expect(scrollIntoView).toHaveBeenCalledTimes(1);
  });

  it('searches by admin title or uid', async () => {
    MockApiClient.addMockResponse({url: US_PACKAGES_URL, body: BillingPackagesFixture()});

    render(<BillingPackages />, {initialRouterConfig: allPackagesRouterConfig});

    const search = await screen.findByRole('textbox', {name: 'Search packages'});
    await userEvent.type(search, 'legacy');
    expect(packageHeadings()).toEqual(['AM3 Team, Legacy Seer']);

    await userEvent.clear(search);
    await userEvent.type(search, '0e0c2621');
    expect(packageHeadings()).toEqual(['AM3 Developer']);

    await userEvent.clear(search);
    await userEvent.type(search, 'nothing like this');
    expect(screen.queryAllByRole('heading', {level: 3})).toHaveLength(0);
    expect(
      screen.getByText('No packages match “nothing like this”.')
    ).toBeInTheDocument();
  });

  it('counts the packages of the scope, so a scope change shows with a search', async () => {
    MockApiClient.addMockResponse({url: US_PACKAGES_URL, body: BillingPackagesFixture()});

    render(<BillingPackages />, {initialRouterConfig});

    // AM3 Developer is for sale, so it shows in both scopes.
    await userEvent.type(
      await screen.findByRole('textbox', {name: 'Search packages'}),
      '0e0c2621'
    );
    expect(screen.getByText('Showing 1 of 3 packages for sale now')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('radio', {name: 'All packages'}));
    expect(screen.getByText('Showing 1 of 7 packages')).toBeInTheDocument();
  });

  it('says when the packages a search matches are not for sale', async () => {
    MockApiClient.addMockResponse({url: US_PACKAGES_URL, body: BillingPackagesFixture()});

    render(<BillingPackages />, {initialRouterConfig});

    // AM2 Team's uid: for sale only to existing AM2 customers.
    await userEvent.type(
      await screen.findByRole('textbox', {name: 'Search packages'}),
      '0718dd82'
    );
    expect(
      screen.getByText(
        'No packages for sale now match “0718dd82”. 1 package matches in all packages.'
      )
    ).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', {name: 'Show all packages'}));
    expect(packageHeadings()).toEqual(['AM2 Team']);
  });

  it('says why a linked package is hidden, and shows it on request', async () => {
    MockApiClient.addMockResponse({url: US_PACKAGES_URL, body: BillingPackagesFixture()});

    const {router} = render(<BillingPackages />, {initialRouterConfig});
    // The scope the user chose wins over the link's.
    router.navigate(
      '/_admin/billing-plans/?scope=on_sale#b16b34b8-e5e6-4af5-8054-2b3c05944d9c'
    );

    expect(
      await screen.findByText(
        'The linked package AM3 Team, Legacy Seer is hidden by the scope or search.'
      )
    ).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', {name: 'Show it'}));
    expect(
      await screen.findByRole('region', {name: 'AM3 Team, Legacy Seer'})
    ).toBeInTheDocument();
  });

  it('says so when no region is available', () => {
    ConfigStore.set('cells', []);

    render(<BillingPackages />, {initialRouterConfig});

    expect(
      screen.getByText('No region is available to load billing packages from.')
    ).toBeInTheDocument();
  });

  it('queries the region named in the URL on its host', async () => {
    const usMock = MockApiClient.addMockResponse({
      url: US_PACKAGES_URL,
      body: BillingPackagesFixture(),
    });
    const deMock = MockApiClient.addMockResponse({
      url: DE_PACKAGES_URL,
      body: BillingPackagesFixture(),
    });

    render(<BillingPackages />, {
      initialRouterConfig: {
        ...initialRouterConfig,
        location: {...initialRouterConfig.location, query: {region: 'de'}},
      },
    });

    expect(await screen.findByRole('heading', {name: 'AM3 Team'})).toBeInTheDocument();
    expect(deMock).toHaveBeenCalledWith(
      DE_PACKAGES_URL,
      expect.objectContaining({host: DE_URL})
    );
    expect(usMock).not.toHaveBeenCalled();
    expect(screen.getByRole('button', {name: /Region/})).toHaveTextContent('de');
  });

  it('switches the region, its path, its host and its Seer credits alert', async () => {
    const usMock = MockApiClient.addMockResponse({
      url: US_PACKAGES_URL,
      body: BillingPackagesFixture(),
    });
    const deMock = MockApiClient.addMockResponse({
      url: DE_PACKAGES_URL,
      body: {...BillingPackagesFixture(), seerCreditsEnabled: true},
    });

    const {router} = render(<BillingPackages />, {initialRouterConfig});

    expect(await screen.findByRole('heading', {name: 'AM3 Team'})).toBeInTheDocument();
    expect(usMock).toHaveBeenCalledWith(
      US_PACKAGES_URL,
      expect.objectContaining({host: US_URL})
    );
    expect(screen.queryByText(/bills Seer on credits/)).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', {name: /Region/}));
    await userEvent.click(screen.getByRole('option', {name: 'de'}));

    expect(
      await screen.findByText(
        'Checkout in de bills Seer on credits: the option billing.platform.package.seer_credits.enabled is on in this region.'
      )
    ).toBeInTheDocument();
    expect(deMock).toHaveBeenCalledWith(
      DE_PACKAGES_URL,
      expect.objectContaining({host: DE_URL})
    );
    expect(router.location.query.region).toBe('de');
  });

  it('shows a loading indicator and no CSV until the packages arrive', async () => {
    MockApiClient.addMockResponse({
      url: US_PACKAGES_URL,
      body: BillingPackagesFixture(),
      asyncDelay: 50,
    });

    render(<BillingPackages />, {initialRouterConfig});

    expect(screen.getByTestId('loading-indicator')).toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'Download CSV'})).toBeDisabled();

    expect(await screen.findByRole('heading', {name: 'AM3 Team'})).toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'Download CSV'})).toBeEnabled();
  });

  it.each([
    [500, 'Could not load the billing packages of us.'],
    // A region whose backend does not have the endpoint yet
    [
      404,
      'us does not serve billing packages yet. Its backend may not have this endpoint deployed.',
    ],
  ])(
    'shows an error with a retry when the request fails with %s',
    async (statusCode, message) => {
      MockApiClient.addMockResponse({
        url: US_PACKAGES_URL,
        statusCode,
        body: {detail: 'Error'},
      });

      render(<BillingPackages />, {initialRouterConfig});

      expect(await screen.findByText(message)).toBeInTheDocument();
      expect(screen.getByRole('button', {name: 'Download CSV'})).toBeDisabled();
      expect(screen.queryByRole('heading', {level: 3})).not.toBeInTheDocument();

      MockApiClient.addMockResponse({
        url: US_PACKAGES_URL,
        body: BillingPackagesFixture(),
      });
      await userEvent.click(screen.getByRole('button', {name: 'Retry'}));

      expect(await screen.findByRole('heading', {name: 'AM3 Team'})).toBeInTheDocument();
      expect(screen.queryByText(message)).not.toBeInTheDocument();
    }
  );

  it('shows the uid with a copy button', async () => {
    const writeText = jest.fn().mockResolvedValue(undefined);
    Object.assign(navigator, {clipboard: {writeText}});
    MockApiClient.addMockResponse({url: US_PACKAGES_URL, body: BillingPackagesFixture()});

    render(<BillingPackages />, {initialRouterConfig});

    const team = await screen.findByRole('region', {name: 'AM3 Team'});
    expect(team).toHaveAttribute('id', '211bb879-697e-497b-be56-5963706c2dcf');
    expect(
      within(team).getByText('211bb879-697e-497b-be56-5963706c2dcf')
    ).toBeInTheDocument();

    await userEvent.click(
      within(team).getByRole('button', {name: 'Copy UID of AM3 Team'})
    );

    await waitFor(() =>
      expect(writeText).toHaveBeenCalledWith('211bb879-697e-497b-be56-5963706c2dcf')
    );
  });

  it('shows tags for availability, Seer billing, Vercel and sponsorships', async () => {
    MockApiClient.addMockResponse({url: US_PACKAGES_URL, body: BillingPackagesFixture()});

    render(<BillingPackages />, {initialRouterConfig: allPackagesRouterConfig});

    const team = await screen.findByRole('region', {name: 'AM3 Team'});
    expect(within(team).getByText('On sale')).toBeInTheDocument();
    expect(within(team).getByText('Seer seats')).toBeInTheDocument();
    expect(within(team).getByText('Vercel: am3_team')).toBeInTheDocument();

    const business = screen.getByRole('region', {name: 'AM3 Business'});
    expect(within(business).getByText('Default trial')).toBeInTheDocument();

    const sponsored = screen.getByRole('region', {name: 'AM3 Sponsored Team'});
    expect(within(sponsored).getByText('Sponsored')).toBeInTheDocument();
    expect(within(sponsored).getByText('Sponsorship: education')).toBeInTheDocument();

    const legacy = screen.getByRole('region', {name: 'AM3 Team, Legacy Seer'});
    expect(within(legacy).getByText('Existing customers only')).toBeInTheDocument();
    expect(within(legacy).getByText('Legacy Seer budget')).toBeInTheDocument();
  });

  it('shows base prices per interval and a dash for an interval not sold', async () => {
    MockApiClient.addMockResponse({url: US_PACKAGES_URL, body: BillingPackagesFixture()});

    render(<BillingPackages />, {initialRouterConfig: allPackagesRouterConfig});

    const team = await screen.findByRole('region', {name: 'AM3 Team'});
    expect(rowTexts(within(team).getByRole('table', {name: 'Base price'}))).toEqual([
      ['Monthly', 'Annual (paid upfront)'],
      ['$29.00', '$312.00'],
    ]);

    // Monthly only
    const developer = screen.getByRole('region', {name: 'AM3 Developer'});
    expect(rowTexts(within(developer).getByRole('table', {name: 'Base price'}))).toEqual([
      ['Monthly', 'Annual (paid upfront)'],
      ['$0.00', '–'],
    ]);

    // Annual only
    const sponsored = screen.getByRole('region', {name: 'AM3 Sponsored Team'});
    expect(rowTexts(within(sponsored).getByRole('table', {name: 'Base price'}))).toEqual([
      ['Monthly', 'Annual (paid upfront)'],
      ['–', '$0.00'],
    ]);

    await userEvent.click(within(sponsored).getByRole('button', {name: 'Errors'}));
    expect(
      rowTexts(within(sponsored).getByRole('table', {name: 'Errors reserved tiers'}))
    ).toEqual([
      [
        'Reserved volume',
        'Monthly',
        'Annual (paid upfront)',
        'Price per added unit (per month)',
      ],
      ['50,000', '–', '$0.00', '–'],
    ]);
  });

  it('summarizes line items with the lowest PAYG or uncapped price', async () => {
    MockApiClient.addMockResponse({url: US_PACKAGES_URL, body: BillingPackagesFixture()});

    render(<BillingPackages />, {initialRouterConfig});

    const team = await screen.findByRole('region', {name: 'AM3 Team'});
    expect(rowTexts(within(team).getByRole('table', {name: 'Line items'}))).toEqual([
      ['Line item', 'Included', 'Billing type', 'Lowest price per unit'],
      ['Errors', '50,000', 'Invoice cycle', '$0.0002188 PAYG'],
      ['UI Profile Hours', '0 hours', 'Invoice cycle', '$0.24999984 PAYG'],
      ['Seer Users', '0', 'Invoice cycle, optional add-on', '$40.00 uncapped'],
      ['Size Analysis Builds', '100', 'Reserved only', '–'],
    ]);
  });

  it('lists reserved and PAYG tiers of a line item when expanded', async () => {
    MockApiClient.addMockResponse({url: US_PACKAGES_URL, body: BillingPackagesFixture()});

    render(<BillingPackages />, {initialRouterConfig});

    const team = await screen.findByRole('region', {name: 'AM3 Team'});
    // The noun agrees with the total number of tiers
    expect(within(team).getByText('3 reserved, 3 PAYG tiers')).toBeInTheDocument();
    expect(within(team).getByText('1 PAYG tier')).toBeInTheDocument();
    expect(within(team).getByText('1 uncapped tier')).toBeInTheDocument();
    const errors = within(team).getByRole('button', {name: 'Errors'});
    expect(errors).toHaveAttribute('aria-expanded', 'false');
    expect(
      within(team).queryByRole('table', {name: 'Errors reserved tiers'})
    ).not.toBeInTheDocument();

    await userEvent.click(errors);

    expect(
      rowTexts(within(team).getByRole('table', {name: 'Errors reserved tiers'}))
    ).toEqual([
      [
        'Reserved volume',
        'Monthly',
        'Annual (paid upfront)',
        'Price per added unit (per month)',
      ],
      ['50,000', '$0.00', '$0.00', '–'],
      ['100,000', '$15.00', '$162.00', '$0.0003'],
      ['300,000', '$51.00', '$551.00', '$0.00018'],
    ]);
    expect(
      rowTexts(within(team).getByRole('table', {name: 'Errors PAYG tiers'}))
    ).toEqual([
      ['PAYG from', 'Price per unit'],
      ['50,000', '$0.0003625'],
      ['100,000', '$0.0002188'],
      ['300,000', '$0.0002188'],
    ]);

    await userEvent.click(within(team).getByRole('button', {name: 'Seer Users'}));
    expect(
      rowTexts(within(team).getByRole('table', {name: 'Seer Users uncapped tiers'}))
    ).toEqual([
      ['Uncapped from', 'Price per unit'],
      ['0', '$40.00'],
    ]);

    expect(screen.queryByText(/PPE/)).not.toBeInTheDocument();
  });

  it('shows shared pools and the drawdown price of their members', async () => {
    MockApiClient.addMockResponse({url: US_PACKAGES_URL, body: BillingPackagesFixture()});

    render(<BillingPackages />, {initialRouterConfig: allPackagesRouterConfig});

    const legacy = await screen.findByRole('region', {name: 'AM3 Team, Legacy Seer'});
    expect(
      within(legacy).getByText(
        'Seer: $20.00/month ($216.00/year) buys a $25.00 budget shared by Issue Fixes, Issue Scans'
      )
    ).toBeInTheDocument();

    expect(within(legacy).getByText('1 PAYG, 1 drawdown tiers')).toBeInTheDocument();
    expect(within(legacy).getByText('2 PAYG, 1 drawdown tiers')).toBeInTheDocument();

    await userEvent.click(within(legacy).getByRole('button', {name: 'Issue Scans'}));

    expect(
      rowTexts(within(legacy).getByRole('table', {name: 'Issue Scans drawdown tiers'}))
    ).toEqual([
      ['Drawdown from', 'Price per unit'],
      ['0', '$0.003'],
    ]);
    // The pricer counts a pool member's PAYG starts from the first unit after the
    // budget is spent, so "10,000" is the 10,000th unit past the budget, not the
    // 10,000th scan.
    expect(
      within(legacy).getByText(
        "Counted from the first unit used after the Seer pool's budget is spent, not from total usage."
      )
    ).toBeInTheDocument();
    expect(
      rowTexts(within(legacy).getByRole('table', {name: 'Issue Scans PAYG tiers'}))
    ).toEqual([
      ['PAYG units after the Seer budget, from', 'Price per unit'],
      ['0', '$0.003'],
      ['10,000', '$0.0027'],
    ]);
    expect(
      within(legacy).queryByRole('table', {name: 'Issue Scans reserved tiers'})
    ).not.toBeInTheDocument();
  });

  it('opens a package linked by its uid even when it is not for sale', async () => {
    const scrollIntoView = jest.fn();
    Element.prototype.scrollIntoView = scrollIntoView;
    MockApiClient.addMockResponse({url: US_PACKAGES_URL, body: BillingPackagesFixture()});

    const {router} = render(<BillingPackages />, {initialRouterConfig});
    router.navigate('/_admin/billing-plans/#b16b34b8-e5e6-4af5-8054-2b3c05944d9c');

    const legacy = await screen.findByRole('region', {name: 'AM3 Team, Legacy Seer'});
    expect(screen.getByRole('radio', {name: 'All packages'})).toBeChecked();
    await waitFor(() => expect(scrollIntoView).toHaveBeenCalled());
    expect(scrollIntoView.mock.contexts[0]).toBe(legacy);
  });

  it('downloads every package as a CSV named after the region', async () => {
    const blobs: Blob[] = [];
    window.URL.createObjectURL = jest.fn((blob: Blob) => {
      blobs.push(blob);
      return 'blob:billing-packages';
    });
    window.URL.revokeObjectURL = jest.fn();
    const downloads: string[] = [];
    jest.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (
      this: HTMLAnchorElement
    ) {
      downloads.push(this.download);
    });
    MockApiClient.addMockResponse({url: US_PACKAGES_URL, body: BillingPackagesFixture()});

    render(<BillingPackages />, {initialRouterConfig});

    await screen.findByRole('heading', {name: 'AM3 Team'});
    await userEvent.click(screen.getByRole('button', {name: 'Download CSV'}));

    expect(downloads).toEqual([expect.stringMatching(/^Billing_Packages_us_.+\.csv$/)]);
    const csv = await blobs[0]!.text();
    // Every package, not only the ones on screen
    expect(csv).toContain('"AM3 Team, Legacy Seer",existing_customers_only');
    expect(csv).toContain(',payg,monthly,0,,,24.999984');
  });
});
