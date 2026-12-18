import {Fragment} from 'react';
import {OrganizationFixture} from 'sentry-fixture/organization';

import {SubscriptionFixture} from 'getsentry-test/fixtures/subscription';
import {render, screen, userEvent} from 'sentry-test/reactTestingLibrary';

import {GlobalModal} from '@sentry/scraps/modal';

import {SubscriptionStore} from 'getsentry/stores/subscriptionStore';

import {PostPaymentSetup} from './postPaymentSetup';

describe('PostPaymentSetup', () => {
  const organization = OrganizationFixture();

  function setTotalMembers(totalMembers: number) {
    SubscriptionStore.set(
      organization.slug,
      SubscriptionFixture({organization, totalMembers})
    );
  }

  it('starts on managing members when the org already has teammates', async () => {
    setTotalMembers(3);
    render(<PostPaymentSetup />, {organization});

    expect(await screen.findByRole('button', {name: 'Manage members'})).toHaveAttribute(
      'href',
      `/settings/${organization.slug}/members/`
    );
    expect(
      screen.queryByRole('button', {name: 'Invite Teammates'})
    ).not.toBeInTheDocument();
  });

  it('waits for the member count before showing the invite card', async () => {
    SubscriptionStore.init();
    MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/`,
      body: SubscriptionFixture({organization, totalMembers: 3}),
    });
    render(<PostPaymentSetup />, {organization});

    expect(
      screen.queryByRole('button', {name: 'Invite Teammates'})
    ).not.toBeInTheDocument();
    expect(
      await screen.findByRole('button', {name: 'Manage members'})
    ).toBeInTheDocument();
  });

  it('offers to manage members and invite more once teammates are invited', async () => {
    setTotalMembers(1);
    MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/`,
      body: SubscriptionFixture({organization, totalMembers: 2}),
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/members/me/`,
      body: {orgRoleList: []},
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/members/`,
      method: 'POST',
    });
    const inviter = {...organization, access: ['member:write' as const]};
    render(
      <Fragment>
        <PostPaymentSetup />
        <GlobalModal />
      </Fragment>,
      {organization: inviter}
    );

    await userEvent.click(await screen.findByRole('button', {name: 'Invite Teammates'}));
    await userEvent.type(
      await screen.findByRole('combobox', {name: 'Email Addresses'}),
      'teammate@example.com'
    );
    await userEvent.tab();
    await userEvent.click(screen.getByRole('button', {name: 'Send invite'}));

    expect(
      await screen.findByRole('button', {name: 'Manage members', hidden: true})
    ).toHaveAttribute('href', `/settings/${organization.slug}/members/`);
    expect(
      screen.getByRole('button', {name: 'Add another member', hidden: true})
    ).toBeInTheDocument();
  });
});
