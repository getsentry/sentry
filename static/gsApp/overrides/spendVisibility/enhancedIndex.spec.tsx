import {LocationFixture} from 'sentry-fixture/locationFixture';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {PageFiltersFixture} from 'sentry-fixture/pageFilters';
import {ProjectFixture} from 'sentry-fixture/project';
import {UserFixture} from 'sentry-fixture/user';

import {SubscriptionFixture} from 'getsentry-test/fixtures/subscription';
import {render, screen, userEvent} from 'sentry-test/reactTestingLibrary';

import {PageFiltersStore} from 'sentry/components/pageFilters/store';
import {DEFAULT_STATS_PERIOD} from 'sentry/constants';
import {ConfigStore} from 'sentry/stores/configStore';
import {ProjectsStore} from 'sentry/stores/projectsStore';
import type {Organization} from 'sentry/types/organization';

import {SubscriptionStore} from 'getsentry/stores/subscriptionStore';

import {EnhancedOrganizationStats} from './enhancedIndex';

const location = LocationFixture();
const selection = PageFiltersFixture({
  datetime: {start: null, end: null, period: DEFAULT_STATS_PERIOD, utc: false},
});

function ExampleEnhancedOrganizationStats({organization}: {organization: Organization}) {
  return (
    <EnhancedOrganizationStats
      location={location}
      navigate={jest.fn()}
      organization={organization}
      selection={selection}
    />
  );
}

describe('EnhancedOrganizationStats', () => {
  beforeEach(() => {
    MockApiClient.clearMockResponses();
    PageFiltersStore.init();
    PageFiltersStore.onInitializeUrlState(selection);
    ProjectsStore.loadInitialData([ProjectFixture()]);
    ConfigStore.init();
    ConfigStore.set('user', UserFixture());
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/stats_v2/',
      body: {start: '', end: '', intervals: [], groups: []},
    });
  });

  it('shows Transactions when the plan bills for transactions', async () => {
    // AM3-tier orgs have spans-usage-tracking, even when their plan still bills
    // for transactions.
    const organization = OrganizationFixture({features: ['spans-usage-tracking']});
    SubscriptionStore.set(
      organization.slug,
      SubscriptionFixture({organization, plan: 'am1_business'})
    );

    render(<ExampleEnhancedOrganizationStats organization={organization} />, {
      organization,
    });
    await userEvent.click(await screen.findByText('Category'));

    expect(screen.getByRole('option', {name: 'Transactions'})).toBeInTheDocument();
  });

  it('hides Transactions when the plan does not bill for transactions', async () => {
    const organization = OrganizationFixture();
    SubscriptionStore.set(
      organization.slug,
      SubscriptionFixture({organization, plan: 'am3_business'})
    );

    render(<ExampleEnhancedOrganizationStats organization={organization} />, {
      organization,
    });
    await userEvent.click(await screen.findByText('Category'));

    expect(screen.queryByRole('option', {name: 'Transactions'})).not.toBeInTheDocument();
  });
});
