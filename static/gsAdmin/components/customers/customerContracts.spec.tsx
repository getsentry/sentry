import {render, screen, userEvent} from 'sentry-test/reactTestingLibrary';

import {CustomerContracts} from 'admin/components/customers/customerContracts';

describe('CustomerContracts', () => {
  beforeEach(() => {
    MockApiClient.clearMockResponses();
  });

  it('renders each contract with its overrides and package', async () => {
    MockApiClient.addMockResponse({
      url: '/_admin/customers/acme/contracts/',
      body: [
        {
          contract: {
            metadata: {id: '42', packageUid: 'am3_team'},
            billingConfig: {monthInterval: 1, creditCard: {}},
            pricingConfig: {
              ondemandPeriodStartDate: {year: 2026, month: 10, day: 1},
              ondemandPeriodEndDate: {year: 2026, month: 11, day: 1},
              userConfig: [
                {
                  specificItems: {uids: ['errors']},
                  reservation: {numReservedUnits: '100000', reservedPriceCents: '2900'},
                },
                {allItems: {}, paygBudget: {budgetCents: '5000'}},
              ],
            },
            retentionConfig: {organizationDays: 90, overrides: []},
          },
          package: {
            uid: 'am3_team',
            adminTitle: 'AM3 Team',
            flexibleBasePriceCents: {base: '2600'},
            lineItemConfigs: [
              {
                lineItem: {uid: 'errors', customerFacingName: 'Errors'},
                numReservedUnits: '50000',
              },
            ],
          },
        },
      ],
    });

    render(<CustomerContracts orgId="acme" />);

    expect(await screen.findByText('42')).toBeInTheDocument();
    expect(screen.getByText('Credit Card, Monthly')).toBeInTheDocument();
    expect(screen.getByText('Errors: Reserved 100,000 for $29.00')).toBeInTheDocument();
    expect(screen.getByText('All line items: PAYG budget $50.00')).toBeInTheDocument();
    expect(screen.getByText('Organization retention: 90 days')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', {name: 'AM3 Team ($26.00)'}));
    expect(screen.getByText('Errors: 50,000 included')).toBeInTheDocument();
  });

  it('prices overrides from the sales config', async () => {
    MockApiClient.addMockResponse({
      url: '/_admin/customers/acme/contracts/',
      body: [
        {
          contract: {
            metadata: {id: '43', packageUid: 'am3_business_ent'},
            billingConfig: {monthInterval: 12, invoiced: {}},
            pricingConfig: {
              userConfig: [
                {
                  specificItems: {uids: ['errors']},
                  reservation: {numReservedUnits: '500000'},
                },
                {
                  specificItems: {uids: ['spans']},
                  reservation: {numReservedUnits: '10000000'},
                },
              ],
            },
            salesConfig: {
              pricing: [
                {lineItemUid: 'errors', reservedPriceCents: '1200000'},
                {
                  lineItemUid: 'attachments',
                  paygRate: {tiers: [{start: '0', price: {base: '2500'}}]},
                },
                {lineItemUid: 'seer', reservedPriceCents: '600000'},
              ],
              softCaps: [{lineItemUid: 'errors', type: 'SOFT_CAP_TYPE_TRUE_FORWARD'}],
              featurePricing: [{title: 'Custom Price PCSS', priceCents: '500000'}],
            },
          },
          package: {
            uid: 'am3_business_ent',
            title: 'Enterprise (Business)',
            lineItemConfigs: [
              {lineItem: {uid: 'errors', customerFacingName: 'Error'}},
              {lineItem: {uid: 'spans', customerFacingName: 'Span'}},
              {
                lineItem: {
                  uid: 'attachments',
                  customerFacingName: 'Attachment',
                  units: {name: 'GB', multiplier: 1e9},
                },
              },
            ],
            sharedLineItemPools: [
              {sharedLineItem: {uid: 'seer', customerFacingName: 'Seer'}},
            ],
          },
        },
      ],
    });

    render(<CustomerContracts orgId="acme" />);

    expect(
      await screen.findByText('Error: Reserved 500,000 for $12,000.00')
    ).toBeInTheDocument();
    expect(screen.getByText('Span: Reserved 10,000,000')).toBeInTheDocument();
    expect(screen.getByText('Attachment: PAYG rate $0.25 per GB')).toBeInTheDocument();
    expect(screen.getByText('Seer: Reserved for $6,000.00')).toBeInTheDocument();
    expect(screen.getByText('Error: Soft cap: True Forward')).toBeInTheDocument();
    expect(screen.getByText('Custom Price PCSS: $5,000.00')).toBeInTheDocument();
  });

  it('flags a contract whose package is unknown', async () => {
    MockApiClient.addMockResponse({
      url: '/_admin/customers/acme/contracts/',
      body: [{contract: {metadata: {id: '7', packageUid: 'gone'}}, package: null}],
    });

    render(<CustomerContracts orgId="acme" />);

    expect(await screen.findByText('Unknown package gone')).toBeInTheDocument();
  });
});
