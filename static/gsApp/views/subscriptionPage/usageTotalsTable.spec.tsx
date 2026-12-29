import {OrganizationFixture} from 'sentry-fixture/organization';

import {SubscriptionFixture} from 'getsentry-test/fixtures/subscription';
import {UsageTotalFixture} from 'getsentry-test/fixtures/usageTotal';
import {render, screen} from 'sentry-test/reactTestingLibrary';

import {DataCategory} from 'sentry/types/core';

import {UsageTotalsTable} from 'getsentry/views/subscriptionPage/usageTotalsTable';

describe('UsageTotalsTable', () => {
  const organization = OrganizationFixture();
  const subscription = SubscriptionFixture({organization, plan: 'am3_team'});
  const totals = UsageTotalFixture({
    accepted: 50,
    dropped: 10,
    droppedOverQuota: 5,
    droppedSpikeProtection: 2,
    droppedOther: 3,
  });

  it('shows the spike protection bar segment and row for a category with spike protection', () => {
    render(
      <UsageTotalsTable
        category={DataCategory.ERRORS}
        totals={totals}
        subscription={subscription}
      />
    );

    expect(screen.getByTestId('ingestion-bar-accepted')).toBeInTheDocument();
    expect(screen.getByTestId('ingestion-bar-droppedOverQuota')).toBeInTheDocument();
    expect(
      screen.getByTestId('ingestion-bar-droppedSpikeProtection')
    ).toBeInTheDocument();
    expect(screen.getByTestId('ingestion-bar-droppedOther')).toBeInTheDocument();
    expect(screen.getByRole('row', {name: 'Spike Protection 2 3%'})).toBeInTheDocument();
  });

  it('hides the spike protection bar segment and row for a category without spike protection', () => {
    render(
      <UsageTotalsTable
        category={DataCategory.REPLAYS}
        totals={totals}
        subscription={subscription}
      />
    );

    expect(screen.getByTestId('ingestion-bar-accepted')).toBeInTheDocument();
    expect(screen.getByTestId('ingestion-bar-droppedOverQuota')).toBeInTheDocument();
    expect(
      screen.queryByTestId('ingestion-bar-droppedSpikeProtection')
    ).not.toBeInTheDocument();
    expect(screen.getByTestId('ingestion-bar-droppedOther')).toBeInTheDocument();
    expect(screen.queryByRole('row', {name: /Spike Protection/})).not.toBeInTheDocument();
  });

  it.each([DataCategory.PROFILE_DURATION, DataCategory.PROFILE_DURATION_UI])(
    'shows only accepted usage for %s',
    category => {
      render(
        <UsageTotalsTable
          category={category}
          totals={UsageTotalFixture({accepted: 3_600_000})}
          subscription={subscription}
        />
      );

      expect(screen.getByRole('row', {name: 'Accepted 1 100%'})).toBeInTheDocument();
      expect(screen.queryByRole('row', {name: /Dropped/})).not.toBeInTheDocument();
      expect(screen.queryByRole('row', {name: /Over Quota/})).not.toBeInTheDocument();
      expect(screen.queryByRole('row', {name: /Other/})).not.toBeInTheDocument();
    }
  );
});
