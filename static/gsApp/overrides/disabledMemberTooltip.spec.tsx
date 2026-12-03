import {OrganizationFixture} from 'sentry-fixture/organization';

import {SubscriptionFixture} from 'getsentry-test/fixtures/subscription';
import {render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';

import {DisabledMemberTooltip} from 'getsentry/overrides/disabledMemberTooltip';
import {SubscriptionStore} from 'getsentry/stores/subscriptionStore';

describe('MemberListHeader', () => {
  const organization = OrganizationFixture();

  const sub = SubscriptionFixture({organization, canTrial: false, plan: 'am1_f'});
  SubscriptionStore.set(organization.slug, sub);

  it('render basic', async () => {
    render(<DisabledMemberTooltip>Inner text</DisabledMemberTooltip>);

    // Activate the tooltip, check its contents.
    await userEvent.hover(screen.getByText('Inner text'));
    expect(await screen.findByText(/Only 1 member allowed/i)).toBeInTheDocument();
  });

  it('renders its children when the subscription fails to load', async () => {
    const unloadedOrganization = OrganizationFixture({slug: 'unloaded-org'});
    const request = MockApiClient.addMockResponse({
      url: `/customers/${unloadedOrganization.slug}/`,
      statusCode: 500,
      body: {},
    });

    render(<DisabledMemberTooltip>Inner text</DisabledMemberTooltip>, {
      organization: unloadedOrganization,
    });

    await waitFor(() => expect(request).toHaveBeenCalled());
    expect(screen.getByText('Inner text')).toBeInTheDocument();
    expect(screen.queryByTestId('loading-indicator')).not.toBeInTheDocument();
  });
});
