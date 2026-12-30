import {OrganizationFixture} from 'sentry-fixture/organization';

import {SubscriptionFixture} from 'getsentry-test/fixtures/subscription';
import {render, screen} from 'sentry-test/reactTestingLibrary';

import {ExpiringAccountCredits} from 'getsentry/components/expiringAccountCredits';

describe('ExpiringAccountCredits', () => {
  const subscription = {
    ...SubscriptionFixture({organization: OrganizationFixture()}),
    onDemandPeriodEnd: '2027-01-29',
  };
  const laterCredits = [
    {amountCents: 37950, expiresAt: '2027-03-01'},
    {amountCents: 2000, expiresAt: null},
  ];

  it.each([
    ['2027-01-15', 'Jan 15, 2027'],
    // The first day of the next period.
    ['2027-01-30', 'Jan 30, 2027'],
  ])('lists only the credit that expires on %s', (expiresAt, date) => {
    render(
      <ExpiringAccountCredits
        subscription={{
          ...subscription,
          accountCredits: [{amountCents: 5000, expiresAt}, ...laterCredits],
        }}
      />
    );

    expect(screen.getAllByRole('listitem').map(item => item.textContent)).toEqual([
      `$50 expires ${date}`,
    ]);
  });

  it.each([
    ['all credit outlasts the period', laterCredits],
    [
      'credit expires during the next period',
      [{amountCents: 5000, expiresAt: '2027-01-31'}],
    ],
    ['there are no credits', undefined],
  ])('renders nothing when %s', (_, accountCredits) => {
    const {container} = render(
      <ExpiringAccountCredits subscription={{...subscription, accountCredits}} />
    );
    expect(container).toBeEmptyDOMElement();
  });
});
