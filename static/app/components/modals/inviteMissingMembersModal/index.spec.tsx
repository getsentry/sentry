import type {PropsWithChildren} from 'react';
import styled from '@emotion/styled';
import {MissingMembersFixture} from 'sentry-fixture/missingMembers';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {TeamFixture} from 'sentry-fixture/team';

import {render, screen, userEvent} from 'sentry-test/reactTestingLibrary';
import {selectEvent} from 'sentry-test/selectEvent';

import {makeCloseButton} from '@sentry/scraps/modal';

import type {InviteMissingMembersModalProps} from 'sentry/components/modals/inviteMissingMembersModal';
import {InviteMissingMembersModal} from 'sentry/components/modals/inviteMissingMembersModal';
import {registerOverride} from 'sentry/overrideRegistry';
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

    await userEvent.click(screen.getByLabelText('Send Invites'));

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

    await userEvent.click(screen.getByLabelText('Send Invites'));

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

    await userEvent.click(screen.getByLabelText('Send Invites'));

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
    await userEvent.click(screen.getByLabelText('Send Invites'));

    expect(await screen.findByText(/1 failed to send/)).toBeInTheDocument();
    expect(screen.getByText('1 invite')).toBeInTheDocument();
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

    await userEvent.click(screen.getByLabelText('Send Invites'));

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

    await userEvent.click(screen.getByLabelText('Send Invites'));

    expect(screen.getByText('Sending organization invitations…')).toBeInTheDocument();
    expect(screen.getByLabelText('Send Invites')).toBeDisabled();

    resolve();

    expect(await screen.findByText('5 invites')).toBeInTheDocument();
    expect(screen.getByLabelText('Send Invites')).toBeEnabled();
  });
  it('disables the invite button when the invite hook does not allow sending', () => {
    registerOverride(
      'member-invite-modal:customization',
      () =>
        ({children, onSendInvites}) =>
          children({sendInvites: onSendInvites, canSend: false, isOverMemberLimit: true})
    );

    render(<InviteMissingMembersModal {...modalProps} missingMembers={missingMembers} />);

    expect(screen.getByLabelText('Send Invites')).toBeDisabled();

    registerOverride(
      'member-invite-modal:customization',
      () =>
        ({children, onSendInvites}) =>
          children({sendInvites: onSendInvites, canSend: true, isOverMemberLimit: false})
    );
  });
});
