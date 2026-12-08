import {QueryClient, QueryClientProvider} from '@tanstack/react-query';
import {OrganizationFixture} from 'sentry-fixture/organization';

import {BillingDetailsFixture} from 'getsentry-test/fixtures/billingDetails';
import {InvoiceFixture} from 'getsentry-test/fixtures/invoice';
import {SubscriptionFixture} from 'getsentry-test/fixtures/subscription';
import {initializeOrg} from 'sentry-test/initializeOrg';
import {makeTestQueryClient} from 'sentry-test/queryClient';
import {
  act,
  cleanup,
  render,
  renderGlobalModal,
  screen,
  userEvent,
  waitFor,
  within,
} from 'sentry-test/reactTestingLibrary';

import {DateTimeProvider} from '@sentry/scraps/dateTime';

import {DEFAULT_QUERY_CLIENT_CONFIG} from 'sentry/utils/queryClientConfig';

import {PlanFixture} from 'getsentry/__fixtures__/plan';
import {SubscriptionStore} from 'getsentry/stores/subscriptionStore';
import InvoiceDetails from 'getsentry/views/invoiceDetails';

describe('InvoiceDetails', () => {
  const {organization} = initializeOrg();
  const basicInvoice = InvoiceFixture(
    {
      dateCreated: '2021-09-20T22:33:38.042Z',
      items: [
        {
          type: 'subscription',
          description: 'Subscription to Business',
          amount: 8900,
          periodEnd: '2021-10-21',
          periodStart: '2021-09-21',
          data: {},
        },
      ],
    },
    organization
  );
  const creditInvoice = InvoiceFixture(
    {
      amount: 8900,
      amountBilled: 8400,
      creditApplied: 500,
      items: [
        {
          type: 'subscription',
          description: 'Subscription to Business',
          amount: 8900,
          periodEnd: '2021-10-21',
          periodStart: '2021-09-21',
          data: {},
        },
        {
          type: 'credit_applied',
          description: 'Credit applied',
          amount: 500,
          periodEnd: '2021-10-21',
          periodStart: '2021-09-21',
          data: {},
        },
      ],
    },
    organization
  );
  const params = {invoiceGuid: basicInvoice.id};

  beforeEach(() => {
    MockApiClient.clearMockResponses();
    SubscriptionStore.set(organization.slug, SubscriptionFixture({organization}));

    MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/billing-details/`,
      method: 'GET',
      body: {},
    });
    MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/invoices/`,
      method: 'GET',
      body: [],
    });
  });

  it('renders basic invoice details', async () => {
    const mockapi = MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/invoices/${basicInvoice.id}/`,
      method: 'GET',
      body: basicInvoice,
    });
    render(
      <DateTimeProvider value={{timezone: 'America/New_York'}}>
        <InvoiceDetails />
      </DateTimeProvider>,
      {
        initialRouterConfig: {
          location: {
            pathname: `/organizations/${organization.slug}/invoices/${params.invoiceGuid}/`,
          },
          route: '/organizations/:orgId/invoices/:invoiceGuid/',
        },
      }
    );
    await waitFor(() => expect(mockapi).toHaveBeenCalled());

    expect(await screen.findByText('Sentry')).toBeInTheDocument();
    expect(screen.getByText(/Subscription to Business/)).toBeInTheDocument();
    expect(screen.getByText('Sep 21, 2021')).toBeInTheDocument();
    expect(screen.getByText('Oct 21, 2021')).toBeInTheDocument();
    expect(screen.getByText('Sep 20, 2021')).toBeInTheDocument();
    expect(screen.getByText('$89.00 USD')).toBeInTheDocument();
    expect(
      screen.getByText(
        /Your subscription will automatically renew on or about the same day each month and your credit card on file will be charged the recurring subscription fees set forth above. In addition to recurring subscription fees, you may also be charged for monthly on-demand fees. You may cancel your subscription at any time /
      )
    ).toBeInTheDocument();
  });

  it('renders disclaimer with annual billing', async () => {
    const annualInvoice = InvoiceFixture(
      {
        customer: SubscriptionFixture({
          organization,
          billingInterval: 'annual',
          planDetails: PlanFixture({budgetTerm: 'pay-as-you-go'}),
        }),
      },
      organization
    );
    const mockapi = MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/invoices/${annualInvoice.id}/`,
      method: 'GET',
      body: annualInvoice,
    });
    render(<InvoiceDetails />, {
      initialRouterConfig: {
        location: {
          pathname: `/organizations/${organization.slug}/invoices/${params.invoiceGuid}/`,
        },
        route: '/organizations/:orgId/invoices/:invoiceGuid/',
      },
    });
    await waitFor(() => expect(mockapi).toHaveBeenCalled());

    expect(
      await screen.findByText(
        /Your subscription will automatically renew on or about the same day each year and your credit card on file will be charged the recurring subscription fees set forth above. In addition to recurring subscription fees, you may also be charged for monthly pay-as-you-go fees. You may cancel your subscription at any time /
      )
    ).toBeInTheDocument();
  });

  it('renders credit applied', async () => {
    const mockapi = MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/invoices/${creditInvoice.id}/`,
      method: 'GET',
      body: creditInvoice,
    });
    const creditParams = {invoiceGuid: creditInvoice.id};
    render(<InvoiceDetails />, {
      initialRouterConfig: {
        location: {
          pathname: `/organizations/${organization.slug}/invoices/${creditParams.invoiceGuid}/`,
        },
        route: '/organizations/:orgId/invoices/:invoiceGuid/',
      },
    });
    await waitFor(() => expect(mockapi).toHaveBeenCalled());

    expect(await screen.findByText('Sentry')).toBeInTheDocument();
    expect(screen.getByText(/Subscription to Business/)).toBeInTheDocument();
    expect(screen.getByText('$89.00 USD')).toBeInTheDocument();
  });

  it('renders an error', async () => {
    const mockapi = MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/invoices/${basicInvoice.id}/`,
      method: 'GET',
      statusCode: 404,
      body: {},
    });
    render(<InvoiceDetails />, {
      initialRouterConfig: {
        location: {
          pathname: `/organizations/${organization.slug}/invoices/${params.invoiceGuid}/`,
        },
        route: '/organizations/:orgId/invoices/:invoiceGuid/',
      },
    });
    await waitFor(() => expect(mockapi).toHaveBeenCalled());

    expect(
      await screen.findByText('There was an error loading data.')
    ).toBeInTheDocument();
  });

  it('renders without pay now for self serve partner', async () => {
    const pastDueInvoice = InvoiceFixture(
      {
        amount: 8900,
        isClosed: false,
        isPaid: false,
        items: [
          {
            type: 'subscription',
            description: 'Subscription to Business',
            amount: 8900,
            periodEnd: '2021-10-21',
            periodStart: '2021-09-21',
            data: {},
          },
        ],
      },
      organization
    );

    pastDueInvoice.customer = SubscriptionFixture({
      organization,
      isSelfServePartner: true,
    });

    const pastDueParams = {invoiceGuid: pastDueInvoice.id};
    const mockapiInvoice = MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/invoices/${pastDueInvoice.id}/`,
      method: 'GET',
      body: pastDueInvoice,
    });

    render(<InvoiceDetails />, {
      initialRouterConfig: {
        location: {
          pathname: `/organizations/${organization.slug}/invoices/${pastDueParams.invoiceGuid}/`,
          query: {referrer: 'billing-failure'},
        },
        route: '/organizations/:orgId/invoices/:invoiceGuid/',
      },
    });

    await waitFor(() => expect(mockapiInvoice).toHaveBeenCalled());

    expect(await screen.findByText(/AWAITING PAYMENT/)).toBeInTheDocument();
    expect(screen.queryByText(/Pay Now/)).not.toBeInTheDocument();
  });

  it('sends a request to email the invoice', async () => {
    const mockget = MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/invoices/${basicInvoice.id}/`,
      method: 'GET',
      statusCode: 200,
      body: basicInvoice,
    });
    const mockpost = MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/invoices/${basicInvoice.id}/`,
      method: 'POST',
    });
    render(<InvoiceDetails />, {
      initialRouterConfig: {
        location: {
          pathname: `/organizations/${organization.slug}/invoices/${params.invoiceGuid}/`,
        },
        route: '/organizations/:orgId/invoices/:invoiceGuid/',
      },
    });
    await waitFor(() => expect(mockget).toHaveBeenCalled());

    const input = await screen.findByPlaceholderText('you@example.com');
    await userEvent.type(input, 'user@example.com');
    const button = screen.getByText('Email Receipt');
    await userEvent.click(button);

    await waitFor(() => expect(mockpost).toHaveBeenCalled());

    expect(mockpost).toHaveBeenCalledWith(
      `/customers/${organization.slug}/invoices/${basicInvoice.id}/`,
      expect.objectContaining({data: {op: 'send_receipt', email: 'user@example.com'}})
    );
    // Form should be reset.
    expect(screen.queryByText('user@example.com')).not.toBeInTheDocument();
  });

  it('renders with open pay now with billing failure referrer', async () => {
    const pastDueInvoice = InvoiceFixture(
      {
        amount: 8900,
        isClosed: false,
        isPaid: false,
        items: [
          {
            type: 'subscription',
            description: 'Subscription to Business',
            amount: 8900,
            periodEnd: '2021-10-21',
            periodStart: '2021-09-21',
            data: {},
          },
        ],
      },
      organization
    );
    const pastDueParams = {invoiceGuid: pastDueInvoice.id};
    const mockapiInvoice = MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/invoices/${pastDueInvoice.id}/`,
      method: 'GET',
      body: pastDueInvoice,
    });
    const mockapiPayments = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/payments/${pastDueInvoice.id}/new/`,
      method: 'GET',
      body: {},
    });

    renderGlobalModal();
    render(<InvoiceDetails />, {
      initialRouterConfig: {
        location: {
          pathname: `/organizations/${organization.slug}/invoices/${pastDueParams.invoiceGuid}/`,
          query: {referrer: 'billing-failure'},
        },
        route: '/organizations/:orgId/invoices/:invoiceGuid/',
      },
    });

    await waitFor(() => expect(mockapiInvoice).toHaveBeenCalled());
    await waitFor(() => expect(mockapiPayments).toHaveBeenCalled());

    await waitFor(() => expect(screen.getAllByText(/Pay Now/)).toHaveLength(2));
    expect(screen.getByText(/Pay Bill/)).toBeInTheDocument();
    expect(screen.getByTestId('modal-backdrop')).toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'Cancel'})).toBeInTheDocument();
  });

  describe('Invoice Details Attributes', () => {
    const billingDetails = BillingDetailsFixture({taxNumber: '123456789'});
    SubscriptionFixture({organization});

    beforeEach(() => {
      MockApiClient.clearMockResponses();
      SubscriptionStore.set(organization.slug, SubscriptionFixture({organization}));

      MockApiClient.addMockResponse({
        url: `/customers/${organization.slug}/billing-details/`,
        method: 'GET',
        body: billingDetails,
      });
      MockApiClient.addMockResponse({
        url: `/customers/${organization.slug}/invoices/`,
        method: 'GET',
        body: [],
      });
    });

    it('renders with billing address', async () => {
      const mockInvoice = MockApiClient.addMockResponse({
        url: `/customers/${organization.slug}/invoices/${basicInvoice.id}/`,
        method: 'GET',
        body: basicInvoice,
      });
      render(<InvoiceDetails />, {
        initialRouterConfig: {
          location: {
            pathname: `/organizations/${organization.slug}/invoices/${params.invoiceGuid}/`,
          },
          route: '/organizations/:orgId/invoices/:invoiceGuid/',
        },
      });

      await waitFor(() => expect(mockInvoice).toHaveBeenCalled());

      expect(
        await screen.findByText(`${billingDetails.companyName}`)
      ).toBeInTheDocument();
      expect(screen.getByText('Details:')).toBeInTheDocument();
      expect(screen.getByText(`${billingDetails.displayAddress}`)).toBeInTheDocument();
      expect(screen.getByText(`${billingDetails.billingEmail}`)).toBeInTheDocument();
      expect(screen.queryByText('Tax Number:')).not.toBeInTheDocument();
      expect(screen.queryByText(`${billingDetails.taxNumber}`)).not.toBeInTheDocument();
      expect(screen.queryByText('Country Id: 1234')).not.toBeInTheDocument();
      expect(screen.queryByText('Regional Tax Id: 5678')).not.toBeInTheDocument();
    });

    it('renders sentry tax ids', async () => {
      const basicInvoiceWithSentryTaxIds = InvoiceFixture(
        {
          sentryTaxIds: {
            taxId: '1234',
            taxIdName: 'Country Id',
            region: {code: 'AA', taxId: '5678', taxIdName: 'Regional Tax Id'},
          },
        },
        organization
      );

      const mockInvoice = MockApiClient.addMockResponse({
        url: `/customers/${organization.slug}/invoices/${basicInvoiceWithSentryTaxIds.id}/`,
        method: 'GET',
        body: basicInvoiceWithSentryTaxIds,
      });
      render(<InvoiceDetails />, {
        initialRouterConfig: {
          location: {
            pathname: `/organizations/${organization.slug}/invoices/${params.invoiceGuid}/`,
          },
          route: '/organizations/:orgId/invoices/:invoiceGuid/',
        },
      });

      await waitFor(() => expect(mockInvoice).toHaveBeenCalled());
      expect(await screen.findByText('Country Id: 1234')).toBeInTheDocument();
      expect(screen.getByText('Regional Tax Id: 5678')).toBeInTheDocument();
    });

    it('renders reverse charge row', async () => {
      const basicInvoiceReverseCharge = InvoiceFixture(
        {isReverseCharge: true, defaultTaxName: 'VAT'},
        organization
      );

      const mockInvoice = MockApiClient.addMockResponse({
        url: `/customers/${organization.slug}/invoices/${basicInvoiceReverseCharge.id}/`,
        method: 'GET',
        body: basicInvoiceReverseCharge,
      });
      render(<InvoiceDetails />, {
        initialRouterConfig: {
          location: {
            pathname: `/organizations/${organization.slug}/invoices/${params.invoiceGuid}/`,
          },
          route: '/organizations/:orgId/invoices/:invoiceGuid/',
        },
      });

      await waitFor(() => expect(mockInvoice).toHaveBeenCalled());
      expect(await screen.findByText('VAT')).toBeInTheDocument();
      expect(screen.getByText('Reverse Charge')).toBeInTheDocument();
    });
  });

  describe('Usage in this period', () => {
    const usageOrganization = OrganizationFixture({
      features: ['invoice-usage-downloads'],
    });
    const invoiceUrl = `/customers/${organization.slug}/invoices/${basicInvoice.id}/`;
    const initialRouterConfig = {
      location: {
        pathname: `/organizations/${organization.slug}/invoices/${params.invoiceGuid}/`,
      },
      route: '/organizations/:orgId/invoices/:invoiceGuid/',
    };
    const section = {name: 'Usage in this period'};
    const notAvailable = 'Usage details are not available for this receipt.';
    const usagePeriod = {
      periodStart: '2018-01-01',
      periodEnd: '2018-01-31',
      categories: [{category: 'errors', label: 'Errors', usage: 0}],
    };

    function mockUsage(
      response: Parameters<typeof MockApiClient.addMockResponse>[0],
      invoiceId = basicInvoice.id
    ) {
      return MockApiClient.addMockResponse({
        ...response,
        url: `/customers/${organization.slug}/invoices/${invoiceId}/usage/`,
      });
    }

    // Lets the page render a response before a check that the section shows nothing.
    function settle() {
      return act(() => new Promise(resolve => setTimeout(resolve, 0)));
    }

    beforeEach(() => {
      MockApiClient.addMockResponse({url: invoiceUrl, body: basicInvoice});
    });

    it('shows the period and the accepted usage once the receipt loads', async () => {
      const receiptResponse = Promise.withResolvers<void>();
      MockApiClient.addMockResponse({
        url: invoiceUrl,
        body: basicInvoice,
        asyncDelay: receiptResponse.promise,
      });
      const usageRequest = mockUsage({
        body: {
          periodStart: '2021-08-21',
          periodEnd: '2021-09-20',
          categories: [
            {category: 'errors', label: 'Errors', usage: 62_000, free: 2_000},
            {
              category: 'attachments',
              label: 'Attachments',
              usage: 620_000_000,
              free: 120_000_000,
            },
            {category: 'logBytes', label: 'Logs', usage: 500_000_000, free: 0},
            {
              category: 'profileDuration',
              label: 'Profile Hours',
              usage: 7_200_000,
              free: 3_600_000,
            },
            // An API from before free units.
            {category: '6a1e2b5c-seer-credits', label: 'Seer Credits', usage: 1_234},
          ],
        },
      });
      render(<InvoiceDetails />, {organization: usageOrganization, initialRouterConfig});

      // The receipt response is held, so the usage request must not wait for it.
      await waitFor(() => expect(usageRequest).toHaveBeenCalled());
      await settle();
      expect(screen.queryByRole('region', section)).not.toBeInTheDocument();

      receiptResponse.resolve();
      const usage = await screen.findByRole('region', section);
      expect(within(usage).getByText('Aug 21, 2021 - Sep 20, 2021')).toBeInTheDocument();
      expect(
        within(usage)
          .getAllByRole('row')
          .map(row => row.textContent)
      ).toEqual([
        'CategoryAcceptedFree',
        'Errors62,0002,000',
        'Attachments620 MB120 MB',
        'Logs0.5 GB0 GB',
        'Profile Hours21',
        'Seer Credits1,234\u2014',
      ]);
    });

    it('shows nothing when the first request gets a 404', async () => {
      const usageRequest = mockUsage({statusCode: 404, body: {}});
      render(<InvoiceDetails />, {organization: usageOrganization, initialRouterConfig});

      await waitFor(() => expect(usageRequest).toHaveBeenCalled());
      await settle();
      expect(screen.getByText(/Subscription to Business/)).toBeInTheDocument();
      expect(screen.queryByRole('region', section)).not.toBeInTheDocument();
    });

    it('does not request the usage without the feature', async () => {
      const usageRequest = mockUsage({body: {}});
      render(<InvoiceDetails />, {initialRouterConfig});

      expect(await screen.findByText(/Subscription to Business/)).toBeInTheDocument();
      expect(usageRequest).not.toHaveBeenCalled();
    });

    it('offers no retry when the usage is forbidden', async () => {
      mockUsage({statusCode: 403, body: {}});
      render(<InvoiceDetails />, {organization: usageOrganization, initialRouterConfig});

      const usage = await screen.findByRole('region', section);
      expect(
        within(usage).getByText('There was an error loading data.')
      ).toBeInTheDocument();
      expect(
        within(usage).queryByRole('button', {name: 'Retry'})
      ).not.toBeInTheDocument();
    });

    it('shows a spinner while Retry runs', async () => {
      mockUsage({statusCode: 500, body: {}});
      render(<InvoiceDetails />, {organization: usageOrganization, initialRouterConfig});
      const usage = await screen.findByRole('region', section);

      // The mock API answers an error at once, so the held answer is a 200.
      const retryResponse = Promise.withResolvers<void>();
      mockUsage({body: usagePeriod, asyncDelay: retryResponse.promise});
      await userEvent.click(within(usage).getByRole('button', {name: 'Retry'}));
      expect(await within(usage).findByTestId('loading-indicator')).toBeInTheDocument();
      retryResponse.resolve();
      expect(await screen.findByText('Jan 1, 2018 - Jan 31, 2018')).toBeInTheDocument();
    });

    it('says that usage details are not available after Retry, for one receipt only', async () => {
      const otherInvoice = InvoiceFixture({id: 'other-receipt'}, organization);
      MockApiClient.addMockResponse({
        url: `/customers/${organization.slug}/invoices/${otherInvoice.id}/`,
        body: otherInvoice,
      });
      const otherUsageRequest = mockUsage({statusCode: 404, body: {}}, otherInvoice.id);
      mockUsage({statusCode: 500, body: {}});
      const {router} = render(<InvoiceDetails />, {
        organization: usageOrganization,
        initialRouterConfig,
      });
      const usage = await screen.findByRole('region', section);

      const usageRequest = mockUsage({statusCode: 404, body: {}});
      await userEvent.click(within(usage).getByRole('button', {name: 'Retry'}));
      expect(await screen.findByText(notAvailable)).toBeInTheDocument();

      // The next receipt's first answer is a 404, with no failure before it.
      router.navigate(`/organizations/${organization.slug}/invoices/${otherInvoice.id}/`);
      await waitFor(() => expect(otherUsageRequest).toHaveBeenCalled());
      await settle();
      expect(screen.queryByRole('region', section)).not.toBeInTheDocument();

      // The query cache keeps the first receipt's 404. The page requests the
      // usage again, and shows no spinner for that first request.
      router.navigate(`/organizations/${organization.slug}/invoices/${basicInvoice.id}/`);
      expect(screen.queryByRole('region', section)).not.toBeInTheDocument();
      await waitFor(() => expect(usageRequest).toHaveBeenCalledTimes(2));
      await settle();
      expect(screen.queryByRole('region', section)).not.toBeInTheDocument();
    });

    it('keeps the usage when the app refetches every query', async () => {
      mockUsage({body: usagePeriod});
      const queryClient = makeTestQueryClient();
      render(
        <QueryClientProvider client={queryClient}>
          <InvoiceDetails />
        </QueryClientProvider>,
        {organization: usageOrganization, initialRouterConfig}
      );
      const usage = await screen.findByRole('region', section);
      expect(within(usage).getByText('Jan 1, 2018 - Jan 31, 2018')).toBeInTheDocument();

      // Seer Explorer invalidates every query after a write that it cannot map
      // to query keys (useRefreshPageOnSeerWrite).
      const usageRequest = mockUsage({statusCode: 500, body: {}});
      await act(() => queryClient.invalidateQueries());
      await settle();
      expect(usageRequest).not.toHaveBeenCalled();
      expect(within(usage).getByText('Jan 1, 2018 - Jan 31, 2018')).toBeInTheDocument();
    });

    describe('with the app query client', () => {
      beforeEach(() => {
        jest.useFakeTimers();
      });

      afterEach(async () => {
        try {
          cleanup();
          await act(() => jest.runOnlyPendingTimersAsync());
        } finally {
          jest.useRealTimers();
        }
      });

      it('says that usage details are not available when a retry gets a 404', async () => {
        mockUsage({statusCode: 500, body: {}});
        render(
          <QueryClientProvider client={new QueryClient(DEFAULT_QUERY_CLIENT_CONFIG)}>
            <InvoiceDetails />
          </QueryClientProvider>,
          {organization: usageOrganization, initialRouterConfig}
        );
        const usage = await screen.findByRole('region', section);
        expect(within(usage).getByTestId('loading-indicator')).toBeInTheDocument();
        const usageNotFound = mockUsage({statusCode: 404, body: {}});

        // The automatic retry after 1 s gets the 404.
        await act(() => jest.advanceTimersByTimeAsync(1_000));
        expect(usageNotFound).toHaveBeenCalledTimes(1);
        expect(screen.getByRole('region', section)).toHaveTextContent(notAvailable);
      });
    });
  });
});
