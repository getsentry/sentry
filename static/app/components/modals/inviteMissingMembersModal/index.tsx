import {Fragment, useMemo, useState} from 'react';
import {css} from '@emotion/react';
import {IconCheckmark} from '@sentry/icons/checkmark';
import {IconCommit} from '@sentry/icons/commit';
import {IconGithub} from '@sentry/icons/github';
import {useMutation} from '@tanstack/react-query';

import {Button} from '@sentry/scraps/button';
import {Checkbox} from '@sentry/scraps/checkbox';
import {InfoTip} from '@sentry/scraps/info';
import {Container, Flex} from '@sentry/scraps/layout';
import type {ModalRenderProps} from '@sentry/scraps/modal';
import type {TableColumnConfig} from '@sentry/scraps/table';
import {Heading, Text} from '@sentry/scraps/text';

import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import type {InviteStatus} from 'sentry/components/modals/inviteMembersModal/types';
import type {InviteModalRenderFunc} from 'sentry/components/modals/memberInviteModalCustomization';
import {InviteModalHook} from 'sentry/components/modals/memberInviteModalCustomization';
import {RoleSelectControl} from 'sentry/components/roleSelectControl';
import {SimpleTable} from 'sentry/components/tables/simpleTable';
import {TeamSelector} from 'sentry/components/teamSelector';
import {t, tct, tn} from 'sentry/locale';
import type {MissingMember, Organization, OrgRole} from 'sentry/types/organization';
import {trackAnalytics} from 'sentry/utils/analytics';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {fetchMutation} from 'sentry/utils/queryClient';
import {RequestError} from 'sentry/utils/requestError/requestError';
import {StyledExternalLink} from 'sentry/views/settings/organizationMembers/inviteBanner';

const INVITE_COLUMNS: TableColumnConfig[] = [
  {key: 'select', width: 'max-content'},
  {key: 'userInformation', width: '1fr'},
  {key: 'recentCommits', width: 'max-content'},
  {key: 'role', width: '1fr'},
  {key: 'team', width: '1fr'},
];

interface MissingMemberInvite {
  role: string;
  selected: boolean;
  teamSlugs: string[];
}

function toInviteStatus(result: PromiseSettledResult<unknown>): InviteStatus[string] {
  if (result.status === 'fulfilled') {
    return {sent: true};
  }

  // Use the email error message if available. This inconsistently is
  // returned as either a list of errors for the field, or a single error.
  const email =
    result.reason instanceof RequestError ? result.reason.responseJSON?.email : undefined;
  const emailError = Array.isArray(email) ? email[0] : email;

  return {
    sent: false,
    error:
      typeof emailError === 'string' && emailError
        ? emailError
        : t('Could not invite user'),
  };
}

interface InviteStatusMessageProps {
  complete: boolean;
  inviteStatus: InviteStatus;
  sendingInvites: boolean;
}

function InviteStatusMessage({
  complete,
  inviteStatus,
  sendingInvites,
}: InviteStatusMessageProps) {
  if (sendingInvites) {
    return (
      <Flex gap="md" align="center">
        <LoadingIndicator mini relative size={16} />
        {t('Sending organization invitations\u2026')}
      </Flex>
    );
  }

  if (complete) {
    const statuses = Object.values(inviteStatus);
    const sentCount = statuses.filter(i => i.sent).length;
    const errorCount = statuses.filter(i => i.error).length;

    const invites = <strong>{tn('%s invite', '%s invites', sentCount)}</strong>;
    const tctComponents = {invites, failed: errorCount};

    return (
      <Flex gap="md" align="center">
        <IconCheckmark size="sm" />
        <span>
          {errorCount > 0
            ? tct('Sent [invites], [failed] failed to send.', tctComponents)
            : tct('Sent [invites]', tctComponents)}
        </span>
      </Flex>
    );
  }

  return null;
}

export interface InviteMissingMembersModalProps extends ModalRenderProps {
  allowedRoles: OrgRole[];
  // the API response returns {integration: "github", users: []}
  // but we only ever return Github missing members at the moment
  // so we can simplify the props and state to only store the users (missingMembers)
  missingMembers: MissingMember[];
  organization: Organization;
}

export function InviteMissingMembersModal({
  missingMembers,
  organization,
  allowedRoles,
  closeModal,
  modalContainerRef,
  Header,
  Body,
  Footer,
}: InviteMissingMembersModalProps) {
  const referrer = 'github_nudge_invite';

  const {
    mutate: sendMemberInvites,
    data: inviteStatus = {},
    isPending: sendingInvites,
    isSuccess: complete,
  } = useMutation({
    mutationFn: async (
      selectedInvites: Array<{email: string; role: string; teamSlugs: string[]}>
    ): Promise<InviteStatus> => {
      const results = await Promise.allSettled(
        selectedInvites.map(({email, role, teamSlugs}) =>
          fetchMutation({
            url: getApiUrl('/organizations/$organizationIdOrSlug/members/', {
              path: {organizationIdOrSlug: organization.slug},
            }),
            method: 'POST',
            data: {email, teams: teamSlugs, role},
            options: {query: {referrer}},
          })
        )
      );
      return Object.fromEntries(
        selectedInvites.map(({email}, i) => [email, toInviteStatus(results[i]!)])
      );
    },
    onSuccess: () => {
      trackAnalytics(
        'missing_members_invite_modal.requests_sent',
        {organization},
        {startSession: true}
      );
    },
  });

  const allowedRolesMap = useMemo<Record<string, OrgRole>>(
    () => allowedRoles.reduce((rolesMap, role) => ({...rolesMap, [role.id]: role}), {}),
    [allowedRoles]
  );

  const [invites, setInvites] = useState<Record<string, MissingMemberInvite>>(() =>
    Object.fromEntries(
      missingMembers.map(member => [
        member.email,
        {selected: true, role: organization.defaultRole, teamSlugs: []},
      ])
    )
  );

  const updateInvite = (email: string, patch: Partial<MissingMemberInvite>) => {
    setInvites(prev => ({...prev, [email]: {...prev[email]!, ...patch}}));
  };

  const setAllSelected = (selected: boolean) => {
    setInvites(prev =>
      Object.fromEntries(
        Object.entries(prev).map(([email, invite]) => [email, {...invite, selected}])
      )
    );
  };

  if (missingMembers.length === 0 || !organization.access.includes('org:write')) {
    return null;
  }

  const selectedInvites = missingMembers
    .filter(member => invites[member.email]?.selected)
    .map(({email}) => ({
      email,
      role: invites[email]!.role,
      teamSlugs: invites[email]!.teamSlugs,
    }));
  const selectedCount = selectedInvites.length;
  const selectedAll = missingMembers.length === selectedCount;

  const inviteButtonLabel = () => {
    return tct('Invite [prefix][memberCount] missing member[isPlural]', {
      prefix: selectedAll ? 'all ' : '',
      memberCount: selectedCount === 0 ? '' : selectedCount,
      isPlural: selectedCount === 1 ? '' : 's',
    });
  };

  const overrideRenderer: InviteModalRenderFunc = ({
    sendInvites,
    canSend,
    headerInfo,
  }) => (
    <Fragment>
      <Header closeButton>
        <Heading as="h4">{t('Invite Your Dev Team')}</Heading>
      </Header>
      <Body>
        {headerInfo}
        <SimpleTable columns={INVITE_COLUMNS} customSections maxHeight="475px" scrollable>
          <SimpleTable.Head sticky>
            <SimpleTable.HeaderRow>
              <SimpleTable.HeaderCell>
                <Checkbox
                  aria-label={selectedAll ? t('Deselect All') : t('Select All')}
                  checked={selectedAll}
                  onChange={() => setAllSelected(!selectedAll)}
                />
              </SimpleTable.HeaderCell>
              <SimpleTable.HeaderCell>{t('User Information')}</SimpleTable.HeaderCell>
              <SimpleTable.HeaderCell>
                <Flex gap="xs" align="center">
                  {t('Recent Commits')}
                  <InfoTip
                    title={t('Based on the last 30 days of commit data')}
                    size="xs"
                  />
                </Flex>
              </SimpleTable.HeaderCell>
              <SimpleTable.HeaderCell>{t('Role')}</SimpleTable.HeaderCell>
              <SimpleTable.HeaderCell>{t('Team')}</SimpleTable.HeaderCell>
            </SimpleTable.HeaderRow>
          </SimpleTable.Head>
          <SimpleTable.Body>
            {missingMembers.map(member => {
              const invite = invites[member.email]!;
              const username = member.externalId.split(':').pop();
              const isTeamRolesAllowed =
                allowedRolesMap[invite.role]?.isTeamRolesAllowed ?? true;
              return (
                <SimpleTable.Row key={member.email}>
                  <SimpleTable.RowCell>
                    <Checkbox
                      aria-label={t('Select %s', member.email)}
                      checked={invite.selected}
                      onChange={e =>
                        updateInvite(member.email, {selected: e.target.checked})
                      }
                    />
                  </SimpleTable.RowCell>
                  <SimpleTable.RowCell align="start" direction="column" justify="center">
                    <Flex align="center" gap="sm">
                      <IconGithub size="sm" />
                      <StyledExternalLink href={`https://github.com/${username}`}>
                        @{username}
                      </StyledExternalLink>
                    </Flex>
                    <Container maxWidth="150px">
                      <Text as="div" size="sm" variant="muted" ellipsis>
                        {member.email}
                      </Text>
                    </Container>
                  </SimpleTable.RowCell>
                  <SimpleTable.RowCell gap="sm">
                    <IconCommit size="sm" />
                    {member.commitCount}
                  </SimpleTable.RowCell>
                  <SimpleTable.RowCell>
                    <RoleSelectControl
                      aria-label={t('Role')}
                      disabled={false}
                      value={invite.role}
                      roles={allowedRoles}
                      disableUnallowed
                      onChange={value => {
                        const role = value?.value;
                        updateInvite(
                          member.email,
                          allowedRolesMap[role]?.isTeamRolesAllowed
                            ? {role}
                            : {role, teamSlugs: []}
                        );
                      }}
                      menuPortalTarget={modalContainerRef?.current}
                      isInsideModal
                    />
                  </SimpleTable.RowCell>
                  <SimpleTable.RowCell>
                    <TeamSelector
                      value={invite.teamSlugs}
                      aria-label={t('Add to Team')}
                      disabled={!isTeamRolesAllowed}
                      placeholder={
                        isTeamRolesAllowed ? t('None') : t('Role cannot join teams')
                      }
                      onChange={(opts: any) =>
                        updateInvite(member.email, {
                          teamSlugs: opts ? opts.map((v: any) => v.value) : [],
                        })
                      }
                      multiple
                      clearable
                      menuPortalTarget={modalContainerRef?.current}
                      isInsideModal
                    />
                  </SimpleTable.RowCell>
                </SimpleTable.Row>
              );
            })}
          </SimpleTable.Body>
        </SimpleTable>
      </Body>
      <Footer>
        <Flex justify="between" align="center" flex="1">
          <InviteStatusMessage
            complete={complete}
            inviteStatus={inviteStatus}
            sendingInvites={sendingInvites}
          />
          <Flex align="center" gap="md">
            <Button
              size="sm"
              onClick={() => {
                closeModal();
              }}
            >
              {t('Cancel')}
            </Button>
            <Button
              size="sm"
              variant="primary"
              aria-label={t('Send Invites')}
              onClick={sendInvites}
              disabled={!canSend || selectedCount === 0 || sendingInvites}
              analyticsEventName="Github Invite Modal: Invite"
              analyticsEventKey="github_invite_modal.invite"
              analyticsParams={{invited_all: selectedAll, invited_count: selectedCount}}
            >
              {inviteButtonLabel()}
            </Button>
          </Flex>
        </Flex>
      </Footer>
    </Fragment>
  );

  return (
    <InviteModalHook
      organization={organization}
      willInvite
      onSendInvites={() => sendMemberInvites(selectedInvites)}
    >
      {overrideRenderer}
    </InviteModalHook>
  );
}

export const modalCss = css`
  width: 80%;
  max-width: 870px;
`;
