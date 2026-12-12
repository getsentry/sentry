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
    expect(
      await screen.findByText('Only 1 member allowed with Developer Plan')
    ).toBeInTheDocument();
  });

  it('explains the limit without the plan name when the subscription fails to load', async () => {
    const unloadedOrganization = OrganizationFixture({slug: 'unloaded-org'});
    MockApiClient.addMockResponse({
      url: `/customers/${unloadedOrganization.slug}/`,
      statusCode: 500,
      body: {},
    });

    render(<DisabledMemberTooltip>Inner text</DisabledMemberTooltip>, {
      organization: unloadedOrganization,
    });

    await waitFor(() =>
      expect(SubscriptionStore.errors[unloadedOrganization.slug]).toBeDefined()
    );
    await userEvent.hover(screen.getByText('Inner text'));

    expect(
      await screen.findByText('Only 1 member allowed with your current plan')
    ).toBeInTheDocument();
  });
});
