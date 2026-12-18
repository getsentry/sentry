import {Fragment} from 'react';
import {OrganizationFixture} from 'sentry-fixture/organization';

import {render, screen, userEvent} from 'sentry-test/reactTestingLibrary';

import {GlobalModal} from '@sentry/scraps/modal';

import {PostPaymentSetup} from './postPaymentSetup';

describe('PostPaymentSetup', () => {
  const organization = OrganizationFixture();

  it('offers to manage members and invite more once teammates are invited', async () => {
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
