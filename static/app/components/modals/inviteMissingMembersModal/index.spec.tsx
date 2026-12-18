import type {PropsWithChildren} from 'react';
import styled from '@emotion/styled';
import {MissingMembersFixture} from 'sentry-fixture/missingMembers';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {TeamFixture} from 'sentry-fixture/team';

import {render, screen, userEvent, within} from 'sentry-test/reactTestingLibrary';
import {selectEvent} from 'sentry-test/selectEvent';

import {makeCloseButton} from '@sentry/scraps/modal';

import type {InviteMissingMembersModalProps} from 'sentry/components/modals/inviteMissingMembersModal';
import {InviteMissingMembersModal} from 'sentry/components/modals/inviteMissingMembersModal';
import {TeamStore} from 'sentry/stores/teamStore';
import type {OrgRole} from 'sentry/types/organization';

const roles = [
  {id: 'admin', name: 'Admin', desc: 'This is the admin role', isAllowed: true},
  {id: 'member', name: 'Member', desc: 'This is the member role', isAllowed: true},
] as OrgRole[];

const mockRefObject = {current: document.body as HTMLDivElement};

describe('InviteMissingMembersModal', () => {
  const team = TeamFixture();
  const org = OrganizationFixture({access: ['member:write']});
  TeamStore.loadInitialData([team]);
  const missingMembers = MissingMembersFixture();

  const inviteButton = () => screen.getByRole('button', {name: /missing member/});

  const styledWrapper = styled((c: PropsWithChildren) => c.children);
  const modalProps: InviteMissingMembersModalProps = {
    Body: styledWrapper(),
    Header: p => <span>{p.children}</span>,
    Footer: styledWrapper(),
    closeModal: () => {},
    CloseButton: makeCloseButton(() => {}),
    organization: OrganizationFixture(),
    missingMembers: [],
    allowedRoles: [],
    modalContainerRef: mockRefObject,
  };

  beforeEach(() => {
    MockApiClient.clearMockResponses();
    MockApiClient.addMockResponse({
      url: `/organizations/${org.slug}/members/me/`,
      method: 'GET',
      body: {roles},
    });
  });

  it('does not render if no missing members', () => {
    render(<InviteMissingMembersModal {...modalProps} />);

    expect(
      screen.queryByRole('heading', {name: 'Invite Your Dev Team'})
    ).not.toBeInTheDocument();
  });

  it('does not render without org:write', () => {
    const organization = OrganizationFixture({access: []});
    render(<InviteMissingMembersModal {...modalProps} organization={organization} />);

    expect(
      screen.queryByRole('heading', {name: 'Invite Your Dev Team'})
    ).not.toBeInTheDocument();
  });

  it('shows a validation error instead of inviting when no members are selected', async () => {
    const createMemberMock = MockApiClient.addMockResponse({
      url: `/organizations/${org.slug}/members/`,
      method: 'POST',
      body: {},
    });
    render(<InviteMissingMembersModal {...modalProps} missingMembers={missingMembers} />);

    expect(
      screen.getByRole('heading', {name: 'Invite Your Dev Team'})
    ).toBeInTheDocument();

    await userEvent.click(screen.getByLabelText('Deselect All'));

    expect(screen.getByText('Invite missing members')).toBeInTheDocument();

    await userEvent.click(inviteButton());

    expect(
      await screen.findByText('Select at least one member to invite')
    ).toBeInTheDocument();
    expect(createMemberMock).not.toHaveBeenCalled();

    await userEvent.click(screen.getByLabelText('Select hello@sentry.io'));

    expect(
      screen.queryByText('Select at least one member to invite')
    ).not.toBeInTheDocument();
  });

  it('updates the invite button label when toggling one checkbox', async () => {
    render(<InviteMissingMembersModal {...modalProps} missingMembers={missingMembers} />);

    expect(
      screen.getByRole('heading', {name: 'Invite Your Dev Team'})
    ).toBeInTheDocument();

    await userEvent.click(screen.getByLabelText('Deselect All'));
    await userEvent.click(screen.getByLabelText('Select hello@sentry.io'));

    expect(screen.getByText('Invite 1 missing member')).toBeInTheDocument();

    await userEvent.click(screen.getByLabelText('Select hello@sentry.io'));

    expect(screen.getByText('Invite missing members')).toBeInTheDocument();
  });

  it('can deselect and select all rows', async () => {
    render(<InviteMissingMembersModal {...modalProps} missingMembers={missingMembers} />);

    expect(
      screen.getByRole('heading', {name: 'Invite Your Dev Team'})
    ).toBeInTheDocument();

    await userEvent.click(screen.getByLabelText('Deselect All'));

    expect(screen.getByText('Invite missing members')).toBeInTheDocument();

    await userEvent.click(screen.getByLabelText('Select All'));

    expect(screen.getByText('Invite all 5 missing members')).toBeInTheDocument();
  });

  it('can invite all members', async () => {
    render(
      <InviteMissingMembersModal
        {...modalProps}
        organization={OrganizationFixture({defaultRole: 'member'})}
        missingMembers={missingMembers}
        allowedRoles={roles}
      />
    );

    const createMemberMock = MockApiClient.addMockResponse({
      url: `/organizations/${org.slug}/members/`,
      method: 'POST',
      match: [MockApiClient.matchQuery({referrer: 'github_nudge_invite'})],
      body: {},
    });

    expect(
      screen.getByRole('heading', {name: 'Invite Your Dev Team'})
    ).toBeInTheDocument();

    await userEvent.click(inviteButton());

    // Verify data sent to the backend
    expect(createMemberMock).toHaveBeenCalledTimes(5);

    missingMembers.forEach((member, i) => {
      expect(createMemberMock).toHaveBeenNthCalledWith(
        i + 1,
        `/organizations/${org.slug}/members/`,
        expect.objectContaining({
          data: {email: member.email, role: 'member', teams: []},
          query: {referrer: 'github_nudge_invite'},
        })
      );
    });
  });

  it('can invite multiple members', async () => {
    render(
      <InviteMissingMembersModal
        {...modalProps}
        organization={OrganizationFixture({defaultRole: 'member'})}
        missingMembers={missingMembers}
        allowedRoles={roles}
      />
    );

    const createMemberMock = MockApiClient.addMockResponse({
      url: `/organizations/${org.slug}/members/`,
      method: 'POST',
      match: [MockApiClient.matchQuery({referrer: 'github_nudge_invite'})],
      body: {},
    });

    expect(
      screen.getByRole('heading', {name: 'Invite Your Dev Team'})
    ).toBeInTheDocument();

    await userEvent.click(screen.getByLabelText('Deselect All'));

    const roleInputs = screen.getAllByRole('combobox', {name: 'Role'});
    const teamInputs = screen.getAllByRole('combobox', {name: 'Add to Team'});

    await userEvent.click(screen.getByLabelText('Select hello@sentry.io'));
    await selectEvent.select(roleInputs[0]!, 'Admin', {container: document.body});

    await userEvent.click(screen.getByLabelText('Select abcd@sentry.io'));
    await selectEvent.select(teamInputs[1]!, '#team-slug', {container: document.body});

    await userEvent.click(inviteButton());

    // Verify data sent to the backend
    expect(createMemberMock).toHaveBeenCalledTimes(2);

    expect(createMemberMock).toHaveBeenNthCalledWith(
      1,
      `/organizations/${org.slug}/members/`,
      expect.objectContaining({
        data: {email: 'hello@sentry.io', role: 'admin', teams: []},
        query: {referrer: 'github_nudge_invite'},
      })
    );

    expect(createMemberMock).toHaveBeenNthCalledWith(
      2,
      `/organizations/${org.slug}/members/`,
      expect.objectContaining({
        data: {email: 'abcd@sentry.io', role: 'member', teams: [team.slug]},
        query: {referrer: 'github_nudge_invite'},
      })
    );
  });

  it('reports invites that failed to send', async () => {
    render(
      <InviteMissingMembersModal
        {...modalProps}
        organization={OrganizationFixture({defaultRole: 'member'})}
        missingMembers={missingMembers}
        allowedRoles={roles}
      />
    );

    MockApiClient.addMockResponse({
      url: `/organizations/${org.slug}/members/`,
      method: 'POST',
      body: {},
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${org.slug}/members/`,
      method: 'POST',
      match: [MockApiClient.matchData({email: 'hello@sentry.io'})],
      statusCode: 400,
      body: {email: ['User already invited']},
    });

    await userEvent.click(screen.getByLabelText('Deselect All'));
    await userEvent.click(screen.getByLabelText('Select hello@sentry.io'));
    await userEvent.click(screen.getByLabelText('Select abcd@sentry.io'));
    await userEvent.click(inviteButton());

    expect(await screen.findByText(/1 not sent/)).toBeInTheDocument();
    expect(screen.getByText('1 invite')).toBeInTheDocument();

    const rowFor = (email: string) =>
      screen.getByRole('row', {name: name => name.includes(email)});

    expect(within(rowFor('abcd@sentry.io')).getByText('Sent')).toBeInTheDocument();

    // Rows outside the batch keep no result
    for (const email of ['hola@sentry.io', 'test@sentry.io', 'five@sentry.io']) {
      expect(within(rowFor(email)).getByText('\u2014')).toBeInTheDocument();
    }

    await userEvent.hover(within(rowFor('hello@sentry.io')).getByText('Not sent'));
    expect(await screen.findByText('User already invited')).toBeInTheDocument();
  });

  it('falls back to the request detail when there is no email error', async () => {
    render(
      <InviteMissingMembersModal
        {...modalProps}
        organization={OrganizationFixture({defaultRole: 'member'})}
        missingMembers={missingMembers}
        allowedRoles={roles}
      />
    );

    MockApiClient.addMockResponse({
      url: `/organizations/${org.slug}/members/`,
      method: 'POST',
      statusCode: 429,
      body: {detail: 'You are attempting to use this endpoint too frequently.'},
    });

    await userEvent.click(screen.getByLabelText('Deselect All'));
    await userEvent.click(screen.getByLabelText('Select hello@sentry.io'));
    await userEvent.click(inviteButton());

    await userEvent.hover(await screen.findByText('Not sent'));
    expect(
      await screen.findByText('You are attempting to use this endpoint too frequently.')
    ).toBeInTheDocument();
  });

  it('clears teams when switching to a role that cannot join teams', async () => {
    const teamRoles = [
      {...roles[1]!, isTeamRolesAllowed: true},
      {
        id: 'billing',
        name: 'Billing',
        desc: 'This is the billing role',
        isAllowed: true,
        isTeamRolesAllowed: false,
      },
    ] as OrgRole[];

    render(
      <InviteMissingMembersModal
        {...modalProps}
        organization={OrganizationFixture({defaultRole: 'member'})}
        missingMembers={missingMembers}
        allowedRoles={teamRoles}
      />
    );

    const createMemberMock = MockApiClient.addMockResponse({
      url: `/organizations/${org.slug}/members/`,
      method: 'POST',
      body: {},
    });

    await userEvent.click(screen.getByLabelText('Deselect All'));
    await userEvent.click(screen.getByLabelText('Select hello@sentry.io'));

    const roleInput = screen.getAllByRole('combobox', {name: 'Role'})[0]!;
    const teamInput = screen.getAllByRole('combobox', {name: 'Add to Team'})[0]!;

    await selectEvent.select(teamInput, '#team-slug', {container: document.body});

    await selectEvent.select(roleInput, 'Billing', {container: document.body});

    expect(teamInput).toBeDisabled();
    expect(screen.getByText('Role cannot join teams')).toBeInTheDocument();

    await userEvent.click(inviteButton());

    expect(createMemberMock).toHaveBeenCalledTimes(1);
    expect(createMemberMock).toHaveBeenCalledWith(
      `/organizations/${org.slug}/members/`,
      expect.objectContaining({
        data: {email: 'hello@sentry.io', role: 'billing', teams: []},
      })
    );
  });

  it('disables the invite button while invites are sending', async () => {
    render(
      <InviteMissingMembersModal
        {...modalProps}
        organization={OrganizationFixture({defaultRole: 'member'})}
        missingMembers={missingMembers}
        allowedRoles={roles}
      />
    );

    const {promise, resolve} = Promise.withResolvers<void>();
    MockApiClient.addMockResponse({
      url: `/organizations/${org.slug}/members/`,
      method: 'POST',
      body: {},
      asyncDelay: promise,
    });

    expect(screen.getAllByText('\u2014')).toHaveLength(5);

    await userEvent.click(inviteButton());

    expect(screen.getByText('Sending organization invitations…')).toBeInTheDocument();
    expect(inviteButton()).toBeDisabled();
    expect(screen.getAllByText('Sending')).toHaveLength(5);

    resolve();

    expect(await screen.findByText('5 invites')).toBeInTheDocument();
    for (const row of screen.getAllByRole('row').slice(1)) {
      expect(within(row).getByText('Sent')).toBeInTheDocument();
    }
    expect(screen.queryByText('Sending')).not.toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'Done'})).toBeInTheDocument();
  });

  it('retries only the invites that failed', async () => {
    render(
      <InviteMissingMembersModal
        {...modalProps}
        organization={OrganizationFixture({defaultRole: 'member'})}
        missingMembers={missingMembers}
        allowedRoles={roles}
      />
    );

    MockApiClient.addMockResponse({
      url: `/organizations/${org.slug}/members/`,
      method: 'POST',
      body: {},
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${org.slug}/members/`,
      method: 'POST',
      match: [MockApiClient.matchData({email: 'hello@sentry.io'})],
      statusCode: 400,
      body: {detail: 'Something went wrong'},
    });

    const rowFor = (email: string) =>
      screen.getByRole('row', {name: name => name.includes(email)});

    await userEvent.click(screen.getByLabelText('Deselect All'));
    await userEvent.click(screen.getByLabelText('Select hello@sentry.io'));
    await userEvent.click(screen.getByLabelText('Select abcd@sentry.io'));
    await userEvent.click(inviteButton());

    expect(await screen.findByText(/1 not sent/)).toBeInTheDocument();

    // The sent row is deselected and locked, the failed row stays selected
    expect(screen.getByLabelText('Select abcd@sentry.io')).not.toBeChecked();
    expect(screen.getByLabelText('Select abcd@sentry.io')).toBeDisabled();
    expect(
      within(rowFor('abcd@sentry.io')).getByRole('combobox', {name: 'Role'})
    ).toBeDisabled();
    expect(
      within(rowFor('abcd@sentry.io')).getByRole('combobox', {name: 'Add to Team'})
    ).toBeDisabled();
    expect(
      within(rowFor('hello@sentry.io')).getByRole('combobox', {name: 'Role'})
    ).toBeEnabled();
    expect(screen.getByLabelText('Select hello@sentry.io')).toBeChecked();
    expect(screen.getByText('Invite 1 missing member')).toBeInTheDocument();

    const {promise, resolve} = Promise.withResolvers<void>();
    const retryMock = MockApiClient.addMockResponse({
      url: `/organizations/${org.slug}/members/`,
      method: 'POST',
      body: {},
      asyncDelay: promise,
    });

    await userEvent.click(inviteButton());

    expect(within(rowFor('hello@sentry.io')).getByText('Sending')).toBeInTheDocument();
    expect(within(rowFor('abcd@sentry.io')).getByText('Sent')).toBeInTheDocument();

    resolve();

    expect(
      await within(rowFor('hello@sentry.io')).findByText('Sent')
    ).toBeInTheDocument();
    expect(within(rowFor('abcd@sentry.io')).getByText('Sent')).toBeInTheDocument();
    expect(screen.queryByText(/not sent/)).not.toBeInTheDocument();
    // The summary counts every send, not just the retry
    expect(screen.getByText('2 invites')).toBeInTheDocument();

    expect(retryMock).toHaveBeenCalledTimes(1);
    expect(retryMock).toHaveBeenCalledWith(
      `/organizations/${org.slug}/members/`,
      expect.objectContaining({data: expect.objectContaining({email: 'hello@sentry.io'})})
    );
  });

  it('selects all only the rows that were not sent', async () => {
    render(
      <InviteMissingMembersModal
        {...modalProps}
        organization={OrganizationFixture({defaultRole: 'member'})}
        missingMembers={missingMembers}
        allowedRoles={roles}
      />
    );

    MockApiClient.addMockResponse({
      url: `/organizations/${org.slug}/members/`,
      method: 'POST',
      body: {},
    });

    await userEvent.click(screen.getByLabelText('Deselect All'));
    await userEvent.click(screen.getByLabelText('Select hello@sentry.io'));
    await userEvent.click(inviteButton());

    expect(await screen.findByText('1 invite')).toBeInTheDocument();
    expect(screen.getByText('Invite missing members')).toBeInTheDocument();

    await userEvent.click(screen.getByLabelText('Select All'));

    expect(screen.getByText('Invite all 4 missing members')).toBeInTheDocument();
    expect(screen.getByLabelText('Select hello@sentry.io')).not.toBeChecked();
  });

  it('offers done instead of invite once every member is sent', async () => {
    const closeModal = jest.fn();
    render(
      <InviteMissingMembersModal
        {...modalProps}
        closeModal={closeModal}
        organization={OrganizationFixture({defaultRole: 'member'})}
        missingMembers={missingMembers}
        allowedRoles={roles}
      />
    );

    MockApiClient.addMockResponse({
      url: `/organizations/${org.slug}/members/`,
      method: 'POST',
      body: {},
    });

    await userEvent.click(inviteButton());

    expect(await screen.findByRole('button', {name: 'Done'})).toBeInTheDocument();
    expect(
      screen.queryByRole('button', {name: /missing member/})
    ).not.toBeInTheDocument();
    expect(
      screen.queryByText('Select at least one member to invite')
    ).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', {name: 'Done'}));
    expect(closeModal).toHaveBeenCalled();
  });

  it('shows sending only for rows in the batch being sent', async () => {
    render(
      <InviteMissingMembersModal
        {...modalProps}
        organization={OrganizationFixture({defaultRole: 'member'})}
        missingMembers={missingMembers}
        allowedRoles={roles}
      />
    );

    const {promise, resolve} = Promise.withResolvers<void>();
    MockApiClient.addMockResponse({
      url: `/organizations/${org.slug}/members/`,
      method: 'POST',
      body: {},
      asyncDelay: promise,
    });

    const rowFor = (email: string) =>
      screen.getByRole('row', {name: name => name.includes(email)});

    await userEvent.click(screen.getByLabelText('Deselect All'));
    await userEvent.click(screen.getByLabelText('Select hello@sentry.io'));
    await userEvent.click(inviteButton());

    // Changing the selection mid-send doesn't change what's being sent
    await userEvent.click(screen.getByLabelText('Select hello@sentry.io'));
    await userEvent.click(screen.getByLabelText('Select abcd@sentry.io'));

    expect(within(rowFor('hello@sentry.io')).getByText('Sending')).toBeInTheDocument();
    expect(within(rowFor('abcd@sentry.io')).getByText('\u2014')).toBeInTheDocument();

    resolve();

    expect(
      await within(rowFor('hello@sentry.io')).findByText('Sent')
    ).toBeInTheDocument();
  });
});
