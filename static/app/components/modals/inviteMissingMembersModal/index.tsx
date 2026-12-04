import {Fragment, useMemo, useState} from 'react';
import {css} from '@emotion/react';
import {IconCheckmark} from '@sentry/icons/checkmark';
import {IconCommit} from '@sentry/icons/commit';
import {IconGithub} from '@sentry/icons/github';
import {useMutation} from '@tanstack/react-query';
import {z} from 'zod';

import {Button} from '@sentry/scraps/button';
import {Checkbox} from '@sentry/scraps/checkbox';
import {defaultFormOptions, useScrapsForm, useStore} from '@sentry/scraps/form';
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
import {StyledExternalLink} from 'sentry/views/settings/organizationMembers/inviteBanner';

const INVITE_COLUMNS: TableColumnConfig[] = [
  {key: 'select', width: 'max-content'},
  {key: 'userInformation', width: '1fr'},
  {key: 'recentCommits', width: 'max-content'},
  {key: 'role', width: '1fr'},
  {key: 'team', width: '1fr'},
];

const inviteSchema = z.object({
  commitCount: z.number(),
  email: z.string(),
  externalId: z.string(),
  role: z.string(),
  selected: z.boolean(),
  teamSlugs: z.array(z.string()),
});

const schema = z.object({
  invites: z
    .array(inviteSchema)
    .refine(
      invites => invites.some(invite => invite.selected),
      t('Select at least one member to invite')
    ),
});

type MissingMemberInvite = z.infer<typeof inviteSchema>;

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
  const [inviteStatus, setInviteStatus] = useState<InviteStatus>({});
  const [complete, setComplete] = useState(false);

  const {mutateAsync: createMember} = useMutation({
    mutationFn: (data: {email: string; role: string; teams: string[]}) =>
      fetchMutation({
        url: getApiUrl('/organizations/$organizationIdOrSlug/members/', {
          path: {organizationIdOrSlug: String(organization?.slug)},
        }),
        method: 'POST',
        data,
        options: {query: {referrer}},
      }),
  });

  const allowedRolesMap = useMemo<Record<string, OrgRole>>(
    () => allowedRoles.reduce((rolesMap, role) => ({...rolesMap, [role.id]: role}), {}),
    [allowedRoles]
  );

  const sendMemberInvite = async (invite: MissingMemberInvite) => {
    const data = {email: invite.email, teams: invite.teamSlugs, role: invite.role};

    try {
      await createMember(data);
    } catch (err: any) {
      const errorResponse = err.responseJSON;

      // Use the email error message if available. This inconsistently is
      // returned as either a list of errors for the field, or a single error.
      const emailError = errorResponse?.email
        ? Array.isArray(errorResponse.email)
          ? errorResponse.email[0]
          : errorResponse.email
        : false;

      const error = emailError || t('Could not invite user');

      setInviteStatus(prevInviteStatus => {
        return {...prevInviteStatus, [invite.email]: {sent: false, error}};
      });
    }

    setInviteStatus(prevInviteStatus => {
      return {...prevInviteStatus, [invite.email]: {sent: true}};
    });
  };

  const defaultValues: z.infer<typeof schema> = {
    invites: (missingMembers || []).map(member => ({
      email: member.email,
      commitCount: member.commitCount,
      role: organization.defaultRole,
      teamSlugs: [],
      externalId: member.externalId,
      selected: true,
    })),
  };

  const form = useScrapsForm({
    ...defaultFormOptions,
    defaultValues,
    validators: {onDynamic: schema},
    onSubmit: async ({value}) => {
      await Promise.all(value.invites.filter(i => i.selected).map(sendMemberInvite));
      setComplete(true);

      trackAnalytics(
        'missing_members_invite_modal.requests_sent',
        {organization},
        {startSession: true}
      );
    },
  });

  const memberInvites = useStore(form.store, state => state.values.invites);
  const sendingInvites = useStore(form.store, state => state.isSubmitting);

  if (memberInvites.length === 0 || !organization.access.includes('org:write')) {
    return null;
  }

  const selectedCount = memberInvites.filter(i => i.selected).length;
  const selectedAll = memberInvites.length === selectedCount;

  const inviteButtonLabel = () => {
    return tct('Invite [prefix][memberCount] missing member[isPlural]', {
      prefix: memberInvites.length === selectedCount ? 'all ' : '',
      memberCount: selectedCount === 0 ? '' : selectedCount,
      isPlural: selectedCount === 1 ? '' : 's',
    });
  };

  const overrideRenderer: InviteModalRenderFunc = ({headerInfo}) => (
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
                <form.AppField name="invites">
                  {field => (
                    <field.Base<HTMLInputElement>>
                      {baseProps => (
                        <Checkbox
                          {...baseProps}
                          aria-label={selectedAll ? t('Deselect All') : t('Select All')}
                          checked={selectedAll}
                          onChange={() =>
                            field.handleChange(
                              field.state.value.map(invite => ({
                                ...invite,
                                selected: !selectedAll,
                              }))
                            )
                          }
                        />
                      )}
                    </field.Base>
                  )}
                </form.AppField>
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
            {memberInvites.map((member, i) => {
              const username = member.externalId.split(':').pop();
              const isTeamRolesAllowed =
                allowedRolesMap[member.role]?.isTeamRolesAllowed ?? true;
              return (
                <SimpleTable.Row key={i}>
                  <SimpleTable.RowCell>
                    <form.AppField name={`invites[${i}].selected`}>
                      {field => (
                        <field.Base<HTMLInputElement>>
                          {baseProps => (
                            <Checkbox
                              {...baseProps}
                              aria-label={t('Select %s', member.email)}
                              checked={field.state.value}
                              onChange={e => field.handleChange(e.target.checked)}
                            />
                          )}
                        </field.Base>
                      )}
                    </form.AppField>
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
                    <form.AppField
                      name={`invites[${i}].role`}
                      listeners={{
                        onChange: ({value}) => {
                          if (!allowedRolesMap[value]?.isTeamRolesAllowed) {
                            form.setFieldValue(`invites[${i}].teamSlugs`, []);
                          }
                        },
                      }}
                    >
                      {field => (
                        <field.Base>
                          {() => (
                            <RoleSelectControl
                              aria-label={t('Role')}
                              disabled={false}
                              value={field.state.value}
                              roles={allowedRoles}
                              disableUnallowed
                              onChange={value => field.handleChange(value?.value)}
                              menuPortalTarget={modalContainerRef?.current}
                              isInsideModal
                            />
                          )}
                        </field.Base>
                      )}
                    </form.AppField>
                  </SimpleTable.RowCell>
                  <SimpleTable.RowCell>
                    <form.AppField name={`invites[${i}].teamSlugs`}>
                      {field => (
                        <field.Base>
                          {() => (
                            <TeamSelector
                              value={field.state.value}
                              aria-label={t('Add to Team')}
                              disabled={!isTeamRolesAllowed}
                              placeholder={
                                isTeamRolesAllowed
                                  ? t('None')
                                  : t('Role cannot join teams')
                              }
                              onChange={(opts: any) =>
                                field.handleChange(
                                  opts ? opts.map((v: any) => v.value) : []
                                )
                              }
                              multiple
                              clearable
                              menuPortalTarget={modalContainerRef?.current}
                              isInsideModal
                            />
                          )}
                        </field.Base>
                      )}
                    </form.AppField>
                  </SimpleTable.RowCell>
                </SimpleTable.Row>
              );
            })}
          </SimpleTable.Body>
        </SimpleTable>
      </Body>
      <Footer>
        <Flex justify="between" align="center" flex="1">
          <Container>
            <InviteStatusMessage
              complete={complete}
              inviteStatus={inviteStatus}
              sendingInvites={sendingInvites}
            />
          </Container>
          <Flex align="center" gap="md">
            <Button
              size="sm"
              onClick={() => {
                closeModal();
              }}
            >
              {t('Cancel')}
            </Button>
            <form.SubmitButton
              size="sm"
              aria-label={t('Send Invites')}
              analyticsEventName="Github Invite Modal: Invite"
              analyticsEventKey="github_invite_modal.invite"
              analyticsParams={{
                invited_all: memberInvites.length === selectedCount,
                invited_count: selectedCount,
              }}
            >
              {inviteButtonLabel()}
            </form.SubmitButton>
          </Flex>
        </Flex>
      </Footer>
    </Fragment>
  );

  return (
    <form.AppForm form={form}>
      <InviteModalHook
        organization={organization}
        willInvite
        onSendInvites={form.handleSubmit}
      >
        {overrideRenderer}
      </InviteModalHook>
    </form.AppForm>
  );
}

export const modalCss = css`
  width: 80%;
  max-width: 870px;
`;
