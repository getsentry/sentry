import {OrganizationFixture} from 'sentry-fixture/organization';
import {ProjectFixture} from 'sentry-fixture/project';

import {BillingConfigFixture} from 'getsentry-test/fixtures/billingConfig';
import {InvoiceFixture} from 'getsentry-test/fixtures/invoice';
import {SubscriptionFixture} from 'getsentry-test/fixtures/subscription';
import {PlanTier} from 'getsentry-test/planTier';
import {render, screen, userEvent, within} from 'sentry-test/reactTestingLibrary';

import {ProjectsStore} from 'sentry/stores/projectsStore';

import {SubscriptionStore} from 'getsentry/stores/subscriptionStore';
import type {InvoiceUsage} from 'getsentry/types';
import PaymentHistory from 'getsentry/views/subscriptionPage/paymentHistory';

describe('Subscription > PaymentHistory', () => {
  beforeEach(() => {
    MockApiClient.clearMockResponses();
    MockApiClient.addMockResponse({
      url: '/customers/dogz-rule/billing-config/',
      method: 'GET',
      body: BillingConfigFixture(PlanTier.AM1),
    });
    MockApiClient.addMockResponse({
      url: '/customers/dogz-rule/recurring-credits/',
      method: 'GET',
      body: [],
    });
    MockApiClient.addMockResponse({
      url: '/organizations/dogz-rule/prompts-activity/',
      body: {},
    });
  });

  it('renders no receipts found', async () => {
    const organization = OrganizationFixture({
      slug: 'dogz-rule',
      access: ['org:billing'],
    });
    const subscription = SubscriptionFixture({organization});
    SubscriptionStore.set(organization.slug, subscription);
    MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/invoices/`,
      method: 'GET',
      body: [],
    });

    render(<PaymentHistory />, {organization});

    expect(await screen.findByText('No receipts found')).toBeInTheDocument();
  });

  it('renders an error for non-billing users', async () => {
    const organization = OrganizationFixture({slug: 'dogz-rule', access: []});
    const subscription = SubscriptionFixture({organization});
    SubscriptionStore.set(organization.slug, subscription);

    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/members/`,
      method: 'GET',
      body: [],
    });
    const invoicesRequest = MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/invoices/`,
      method: 'GET',
      statusCode: 403,
      body: {},
    });

    render(<PaymentHistory />, {organization});

    expect(await screen.findByTestId('permission-denied')).toBeInTheDocument();
    expect(screen.queryByTestId('payment-list')).not.toBeInTheDocument();
    expect(invoicesRequest).not.toHaveBeenCalled();
  });

  it('renders unpaid invoice', async () => {
    const organization = OrganizationFixture({
      slug: 'dogz-rule',
      access: ['org:billing'],
    });
    const subscription = SubscriptionFixture({organization});
    SubscriptionStore.set(organization.slug, subscription);

    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/members/`,
      method: 'GET',
      body: [],
    });
    MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/invoices/`,
      method: 'GET',
      body: [InvoiceFixture({isClosed: true, isPaid: false})],
    });

    render(<PaymentHistory />, {organization});

    expect(await screen.findByText('Closed')).toBeInTheDocument();
  });

  it('renders awaiting payment invoice', async () => {
    const organization = OrganizationFixture({
      slug: 'dogz-rule',
      access: ['org:billing'],
    });
    const subscription = SubscriptionFixture({organization});
    SubscriptionStore.set(organization.slug, subscription);

    MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/invoices/`,
      method: 'GET',
      body: [InvoiceFixture({isClosed: false, isPaid: false})],
    });

    render(<PaymentHistory />, {organization});

    expect(await screen.findByText('Awaiting payment')).toBeInTheDocument();
  });

  it('renders paid invoice', async () => {
    const organization = OrganizationFixture({
      slug: 'dogz-rule',
      access: ['org:billing'],
    });
    const subscription = SubscriptionFixture({organization});
    SubscriptionStore.set(organization.slug, subscription);

    MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/invoices/`,
      method: 'GET',
      body: [InvoiceFixture({isClosed: true, isPaid: true})],
    });
    render(<PaymentHistory />, {organization});

    expect(await screen.findByText('Paid')).toBeInTheDocument();
  });

  it('renders receipts as table rows', async () => {
    const organization = OrganizationFixture({
      slug: 'dogz-rule',
      access: ['org:billing'],
      features: ['token-billed-seer-enabled'],
    });
    const subscription = SubscriptionFixture({organization});
    SubscriptionStore.set(organization.slug, subscription);

    MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/invoices/`,
      method: 'GET',
      body: [
        InvoiceFixture({
          amountBilled: 12000,
          amountRefunded: 2000,
          receipt: {url: 'https://example.com/receipt.pdf'},
          receiptType: 'seer_token',
        }),
      ],
    });

    render(<PaymentHistory />, {organization});

    const table = await screen.findByRole('table', {name: 'Receipts'});
    const row = await within(table).findByRole('row', {name: /^Jun 25, 2018/});

    expect(
      within(table)
        .getAllByRole('columnheader')
        .map(header => header.textContent)
    ).toEqual(['Date', 'Type', 'Amount', 'Status', 'Receipt ID', '']);
    expect(
      within(row)
        .getAllByRole('cell')
        .map(cell => cell.textContent)
    ).toEqual([
      'Jun 25, 2018',
      'Seer auto-reload',
      '$120$20 refunded',
      'Refunded',
      '1a2c3b4d5e6f',
      '',
    ]);
    expect(within(row).getByRole('link', {name: 'Jun 25, 2018'})).toHaveAttribute(
      'href',
      '/settings/dogz-rule/billing/receipts/1a2c3b4d5e6f/'
    );
    expect(within(row).getByRole('button', {name: 'Download PDF'})).toHaveAttribute(
      'href',
      'https://example.com/receipt.pdf'
    );
  });

  it('labels pay-as-you-go receipts', async () => {
    const organization = OrganizationFixture({
      slug: 'dogz-rule',
      access: ['org:billing'],
      features: ['token-billed-seer-enabled'],
    });
    const subscription = SubscriptionFixture({organization, plan: 'am3_team'});
    SubscriptionStore.set(organization.slug, subscription);

    MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/invoices/`,
      method: 'GET',
      body: [InvoiceFixture({receiptType: 'payg'})],
    });

    render(<PaymentHistory />, {organization});

    const paygRow = await screen.findByRole('row', {name: /^Jun 25, 2018/});
    expect(within(paygRow).getByText('Pay-as-you-go')).toBeInTheDocument();
  });

  it('leaves out the receipt type without token-billed Seer', async () => {
    const organization = OrganizationFixture({
      slug: 'dogz-rule',
      access: ['org:billing'],
    });
    const subscription = SubscriptionFixture({organization});
    SubscriptionStore.set(organization.slug, subscription);

    MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/invoices/`,
      method: 'GET',
      body: [InvoiceFixture({receiptType: 'seer_token'})],
    });

    render(<PaymentHistory />, {organization});

    const table = await screen.findByRole('table', {name: 'Receipts'});
    await within(table).findByRole('row', {name: /^Jun 25, 2018/});
    expect(
      within(table).queryByRole('columnheader', {name: 'Type'})
    ).not.toBeInTheDocument();
    expect(within(table).queryByText('Seer auto-reload')).not.toBeInTheDocument();
  });

  it('retries loading receipts when the request fails', async () => {
    const organization = OrganizationFixture({
      slug: 'dogz-rule',
      access: ['org:billing'],
    });
    const subscription = SubscriptionFixture({organization});
    SubscriptionStore.set(organization.slug, subscription);

    const invoicesRequest = MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/invoices/`,
      method: 'GET',
      statusCode: 500,
      body: {},
    });

    render(<PaymentHistory />, {organization});
    await userEvent.click(await screen.findByRole('button', {name: 'Retry'}));

    expect(invoicesRequest).toHaveBeenCalledTimes(2);
  });

  it('renders usage CSV downloads for platform contract receipts', async () => {
    window.open = jest.fn();
    const organization = OrganizationFixture({
      slug: 'dogz-rule',
      access: ['org:billing'],
      features: ['invoice-usage-downloads'],
    });
    const subscription = SubscriptionFixture({organization});
    SubscriptionStore.set(organization.slug, subscription);
    ProjectsStore.loadInitialData([ProjectFixture({slug: 'my-project'})]);

    const csv = 'https://sentry.io/organizations/dogz-rule/billing/contracts/1/export/';
    MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/invoices/`,
      method: 'GET',
      body: [
        InvoiceFixture({
          isClosed: true,
          isPaid: true,
          usageCsvLinks: {csv, csvPerProject: `${csv}per-project/`},
        }),
      ],
    });

    render(<PaymentHistory />, {organization});

    expect(
      await screen.findByRole('button', {name: 'Download Usage CSV'})
    ).toHaveAttribute('href', csv);

    await userEvent.click(
      screen.getByRole('button', {name: 'Download Project Usage CSV'})
    );
    await userEvent.click(screen.getByRole('option', {name: 'my-project'}));
    expect(window.open).toHaveBeenCalledWith(`${csv}per-project/my-project/`, '_blank');
  });

  describe('the usage of a receipt', () => {
    const organization = OrganizationFixture({
      slug: 'dogz-rule',
      access: ['org:billing'],
      features: ['invoice-usage-downloads'],
    });
    const csv = 'https://sentry.io/organizations/dogz-rule/billing/contracts/1/export/';
    const invoice = InvoiceFixture({
      isClosed: true,
      isPaid: true,
      usageCsvLinks: {csv, csvPerProject: `${csv}per-project/`},
    });
    const usageUrl = `/customers/${organization.slug}/invoices/${invoice.id}/usage/`;
    const usage: InvoiceUsage = {
      periodStart: '2026-10-01',
      periodEnd: '2026-10-31',
      categories: [
        {category: 'errors', label: 'Errors', usage: 30_000},
        {category: 'attachments', label: 'Attachments', usage: 1_500_000_000},
        {category: 'logBytes', label: 'Log', usage: 2_500_000_000},
        {category: 'profileDuration', label: 'Continuous Profile Hour', usage: 7_200_000},
        // A line item without a category has its uid.
        {category: 'a1b2c3', label: 'Other', usage: 1_234},
      ],
    };

    beforeEach(() => {
      SubscriptionStore.set(organization.slug, SubscriptionFixture({organization}));
      MockApiClient.addMockResponse({
        url: `/customers/${organization.slug}/invoices/`,
        method: 'GET',
        body: [invoice],
      });
    });

    it('shows the usage of the period when a receipt row is expanded', async () => {
      const usageRequest = MockApiClient.addMockResponse({
        url: usageUrl,
        method: 'GET',
        body: usage,
      });

      render(<PaymentHistory />, {organization});

      const usageButton = await screen.findByRole('button', {
        name: 'Usage for the Jun 25, 2018 receipt',
      });
      // The expand button has the first column.
      expect(
        within(screen.getByRole('table', {name: 'Receipts'}))
          .getAllByRole('columnheader')
          .map(header => header.textContent)
      ).toEqual(['', 'Date', 'Amount', 'Status', 'Receipt ID', '']);
      expect(screen.getAllByRole('cell')[0]).toContainElement(usageButton);
      expect(usageButton).toHaveAttribute('aria-expanded', 'false');
      expect(usageButton).not.toHaveAttribute('aria-controls');
      expect(usageRequest).not.toHaveBeenCalled();

      await userEvent.click(usageButton);

      const usageTable = await screen.findByRole('table', {name: 'Usage'});
      expect(usageButton).toHaveAttribute('aria-expanded', 'true');
      const usageRow = screen.getByRole('row', {name: /^Oct 1, 2026 - Oct 31, 2026/});
      expect(usageRow).toHaveAttribute('id', usageButton.getAttribute('aria-controls'));
      expect(
        within(usageTable)
          .getAllByRole('columnheader')
          .map(header => header.textContent)
      ).toEqual(['Category', 'Accepted']);
      // The response's order, with the units of each category.
      expect(
        within(usageTable)
          .getAllByRole('cell')
          .map(cell => cell.textContent)
      ).toEqual([
        'Errors',
        '30,000',
        'Attachments',
        '1.5 GB',
        'Log',
        '2.5 GB',
        'Continuous Profile Hour',
        '2',
        'Other',
        '1,234',
      ]);
      expect(usageRequest).toHaveBeenCalledTimes(1);

      await userEvent.click(usageButton);
      expect(usageButton).toHaveAttribute('aria-expanded', 'false');
      expect(screen.queryByRole('table', {name: 'Usage'})).not.toBeInTheDocument();

      // A billed period does not change, so expanding again reads the cache.
      await userEvent.click(usageButton);
      expect(await screen.findByRole('table', {name: 'Usage'})).toBeInTheDocument();
      expect(usageRequest).toHaveBeenCalledTimes(1);
    });

    it('says when a receipt has no usage details', async () => {
      MockApiClient.addMockResponse({
        url: usageUrl,
        method: 'GET',
        statusCode: 404,
        body: {detail: 'The requested resource does not exist'},
      });

      render(<PaymentHistory />, {organization});
      await userEvent.click(
        await screen.findByRole('button', {name: 'Usage for the Jun 25, 2018 receipt'})
      );

      expect(
        await screen.findByText('Usage details are not available for this receipt.')
      ).toBeInTheDocument();
      expect(screen.queryByRole('button', {name: 'Retry'})).not.toBeInTheDocument();
    });

    it('retries loading the usage of a receipt when the request fails', async () => {
      const usageRequest = MockApiClient.addMockResponse({
        url: usageUrl,
        method: 'GET',
        statusCode: 500,
        body: {},
      });

      render(<PaymentHistory />, {organization});
      await userEvent.click(
        await screen.findByRole('button', {name: 'Usage for the Jun 25, 2018 receipt'})
      );
      const retry = await screen.findByRole('button', {name: 'Retry'});
      MockApiClient.addMockResponse({url: usageUrl, method: 'GET', body: usage});
      await userEvent.click(retry);

      expect(await screen.findByRole('table', {name: 'Usage'})).toBeInTheDocument();
      expect(usageRequest).toHaveBeenCalledTimes(1);
    });
  });

  it('does not render usage CSV downloads without the feature flag', async () => {
    const organization = OrganizationFixture({
      slug: 'dogz-rule',
      access: ['org:billing'],
    });
    const subscription = SubscriptionFixture({organization});
    SubscriptionStore.set(organization.slug, subscription);

    const csv = 'https://sentry.io/organizations/dogz-rule/billing/contracts/1/export/';
    MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/invoices/`,
      method: 'GET',
      body: [
        InvoiceFixture({
          isClosed: true,
          isPaid: true,
          usageCsvLinks: {csv, csvPerProject: `${csv}per-project/`},
        }),
      ],
    });

    render(<PaymentHistory />, {organization});

    expect(await screen.findByText('Paid')).toBeInTheDocument();
    expect(
      screen.queryByRole('button', {name: 'Download Usage CSV'})
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole('button', {name: 'Usage for the Jun 25, 2018 receipt'})
    ).not.toBeInTheDocument();
  });

  it('does not render usage CSV downloads for other receipts', async () => {
    const organization = OrganizationFixture({
      slug: 'dogz-rule',
      access: ['org:billing'],
      features: ['invoice-usage-downloads'],
    });
    const subscription = SubscriptionFixture({organization});
    SubscriptionStore.set(organization.slug, subscription);

    MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/invoices/`,
      method: 'GET',
      body: [InvoiceFixture({isClosed: true, isPaid: true})],
    });

    render(<PaymentHistory />, {organization});

    expect(await screen.findByText('Paid')).toBeInTheDocument();
    expect(
      screen.queryByRole('button', {name: 'Download Usage CSV'})
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole('button', {name: 'Usage for the Jun 25, 2018 receipt'})
    ).not.toBeInTheDocument();
  });
});
