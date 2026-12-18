import {Fragment, useMemo, useState} from 'react';
import {css} from '@emotion/react';
import {IconCheckmark} from '@sentry/icons/checkmark';
import {IconCommit} from '@sentry/icons/commit';
import {IconGithub} from '@sentry/icons/github';
import {useMutation} from '@tanstack/react-query';
import {z} from 'zod';

import {Tag} from '@sentry/scraps/badge';
import {Button} from '@sentry/scraps/button';
import {Checkbox} from '@sentry/scraps/checkbox';
import {defaultFormOptions, useScrapsForm, useStore} from '@sentry/scraps/form';
import {InfoText, InfoTip} from '@sentry/scraps/info';
import {Container, Flex, Stack} from '@sentry/scraps/layout';
import type {ModalRenderProps} from '@sentry/scraps/modal';
import {Table, type TableColumnConfig} from '@sentry/scraps/table';
import {Heading, Text} from '@sentry/scraps/text';

import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import type {InviteStatus} from 'sentry/components/modals/inviteMembersModal/types';
import type {InviteModalRenderFunc} from 'sentry/components/modals/memberInviteModalCustomization';
import {InviteModalHook} from 'sentry/components/modals/memberInviteModalCustomization';
import {NotAvailable} from 'sentry/components/notAvailable';
import {RoleSelectControl} from 'sentry/components/roleSelectControl';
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
  {key: 'status', width: 'max-content'},
];

const inviteSchema = z.object({
  commitCount: z.number(),
  email: z.string(),
  externalId: z.string(),
  role: z.string(),
  teamSlugs: z.array(z.string()),
});

const schema = z.object({
  invites: z.array(inviteSchema),
  selectedEmails: z.array(z.string()).min(1, t('Select at least one member to invite')),
});

type MissingMemberInvite = z.infer<typeof inviteSchema>;

function getInviteErrorMessage(error: unknown): string {
  if (!(error instanceof RequestError) || !error.responseJSON) {
    return t('Could not invite user');
  }

  // Prefer the email error, then the request-level detail, then any other
  // field error. Field errors come back as either a list or a single string.
  const {email, detail, ...otherFields} = error.responseJSON;
  for (const value of [email, detail, ...Object.values(otherFields)]) {
    const message = Array.isArray(value) ? value[0] : value;
    if (typeof message === 'string' && message) {
      return message;
    }
  }

  return t('Could not invite user');
}

interface InviteRowStatusProps {
  pending: boolean;
  status: InviteStatus[string] | undefined;
}

function InviteRowStatus({pending, status}: InviteRowStatusProps) {
  // A retried row shows Sending, not its previous result
  if (pending) {
    return <Tag variant="muted">{t('Sending')}</Tag>;
  }

  if (status?.sent) {
    return <Tag variant="success">{t('Sent')}</Tag>;
  }

  if (status?.error) {
    return (
      <Tag variant="danger">
        <InfoText variant="danger" title={status.error}>
          {t('Not sent')}
        </InfoText>
      </Tag>
    );
  }

  return <NotAvailable />;
}

interface InviteStatusMessageProps {
  inviteStatus: InviteStatus;
  sendingInvites: boolean;
}

function InviteStatusMessage({inviteStatus, sendingInvites}: InviteStatusMessageProps) {
  if (sendingInvites) {
    return (
      <Flex gap="md" align="center">
        <LoadingIndicator mini relative size={16} />
        {t('Sending organization invitations\u2026')}
      </Flex>
    );
  }

  const statuses = Object.values(inviteStatus);
  if (statuses.length > 0) {
    const sentCount = statuses.filter(i => i.sent).length;
    const errorCount = statuses.filter(i => i.error).length;

    const invites = <strong>{tn('%s invite', '%s invites', sentCount)}</strong>;
    const tctComponents = {invites, failed: errorCount};

    return (
      <Flex gap="md" align="center">
        <IconCheckmark size="sm" />
        <span>
          {errorCount > 0
            ? tct('Sent [invites], [failed] not sent.', tctComponents)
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

  const [inviteResults, setInviteResults] = useState<InviteStatus>({});

  const {
    mutateAsync: sendInvites,
    variables: sendingBatch,
    isPending: sendingInvites,
  } = useMutation({
    mutationFn: async (invites: MissingMemberInvite[]): Promise<InviteStatus> => {
      const statuses = await Promise.all(
        invites.map(
          async ({email, role, teamSlugs}): Promise<[string, InviteStatus[string]]> => {
            try {
              await fetchMutation({
                url: getApiUrl('/organizations/$organizationIdOrSlug/members/', {
                  path: {organizationIdOrSlug: organization.slug},
                }),
                method: 'POST',
                data: {email, teams: teamSlugs, role},
                options: {query: {referrer}},
              });
              return [email, {sent: true}];
            } catch (error) {
              return [email, {sent: false, error: getInviteErrorMessage(error)}];
            }
          }
        )
      );
      return Object.fromEntries(statuses);
    },
    onSuccess: statuses => {
      setInviteResults(results => ({...results, ...statuses}));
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

  const defaultValues: z.infer<typeof schema> = {
    invites: missingMembers.map(member => ({
      email: member.email,
      commitCount: member.commitCount,
      role: organization.defaultRole,
      teamSlugs: [],
      externalId: member.externalId,
    })),
    selectedEmails: missingMembers.map(member => member.email),
  };

  const form = useScrapsForm({
    ...defaultFormOptions,
    defaultValues,
    validators: {onDynamic: schema},
    onSubmit: ({value, formApi}) =>
      sendInvites(
        value.invites.filter(invite => value.selectedEmails.includes(invite.email))
      ).then(statuses => {
        // Sent rows can't be invited again, so only failed rows stay selected.
        // This resets rather than sets the field so the submit attempt clears
        // too: otherwise, once every row is sent, the now-empty selection
        // would immediately be flagged as invalid.
        const values = formApi.state.values;
        formApi.reset(
          {
            ...values,
            selectedEmails: values.selectedEmails.filter(email => !statuses[email]?.sent),
          },
          {keepDefaultValues: true}
        );
      }),
  });

  const memberInvites = useStore(form.store, state => state.values.invites);
  const selectedEmails = useStore(form.store, state => state.values.selectedEmails);

  if (memberInvites.length === 0 || !organization.access.includes('org:write')) {
    return null;
  }

  const sentEmails = new Set(
    Object.entries(inviteResults)
      .filter(([, status]) => status.sent)
      .map(([email]) => email)
  );
  const selectableEmails = memberInvites
    .map(invite => invite.email)
    .filter(email => !sentEmails.has(email));
  const selectedCount = selectedEmails.length;
  const selectedAll =
    selectableEmails.length > 0 &&
    selectableEmails.every(email => selectedEmails.includes(email));

  const inviteButtonLabel = () => {
    return tct('Invite [prefix][memberCount] missing member[isPlural]', {
      prefix: selectedAll ? 'all ' : '',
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
        <Stack gap="md">
          <Table columns={INVITE_COLUMNS} customSections maxHeight="475px" scrollable>
            <Table.Head sticky>
              <Table.HeaderRow>
                <Table.HeaderCell>
                  <form.AppField name="selectedEmails">
                    {field => (
                      <field.Base<HTMLInputElement>>
                        {baseProps => (
                          <Checkbox
                            {...baseProps}
                            aria-label={selectedAll ? t('Deselect All') : t('Select All')}
                            checked={selectedAll}
                            disabled={selectableEmails.length === 0}
                            onChange={() =>
                              field.handleChange(selectedAll ? [] : selectableEmails)
                            }
                          />
                        )}
                      </field.Base>
                    )}
                  </form.AppField>
                </Table.HeaderCell>
                <Table.HeaderCell>{t('User Information')}</Table.HeaderCell>
                <Table.HeaderCell>
                  <Flex gap="xs" align="center">
                    {t('Recent Commits')}
                    <InfoTip
                      title={t('Based on the last 30 days of commit data')}
                      size="xs"
                    />
                  </Flex>
                </Table.HeaderCell>
                <Table.HeaderCell>{t('Role')}</Table.HeaderCell>
                <Table.HeaderCell>{t('Team')}</Table.HeaderCell>
                <Table.HeaderCell>{t('Status')}</Table.HeaderCell>
              </Table.HeaderRow>
            </Table.Head>
            <Table.Body>
              {memberInvites.map((member, i) => {
                const username = member.externalId.split(':').pop();
                const isTeamRolesAllowed =
                  allowedRolesMap[member.role]?.isTeamRolesAllowed ?? true;
                const isSent = sentEmails.has(member.email);
                return (
                  <Table.Row key={member.email}>
                    <Table.RowCell>
                      <Checkbox
                        aria-label={t('Select %s', member.email)}
                        checked={selectedEmails.includes(member.email)}
                        disabled={isSent}
                        onChange={e =>
                          form.setFieldValue('selectedEmails', emails =>
                            e.target.checked
                              ? [...emails, member.email]
                              : emails.filter(email => email !== member.email)
                          )
                        }
                      />
                    </Table.RowCell>
                    <Table.RowCell align="start" direction="column" justify="center">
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
                    </Table.RowCell>
                    <Table.RowCell gap="sm">
                      <IconCommit size="sm" />
                      {member.commitCount}
                    </Table.RowCell>
                    <Table.RowCell>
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
                                disabled={isSent}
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
                    </Table.RowCell>
                    <Table.RowCell>
                      <form.AppField name={`invites[${i}].teamSlugs`}>
                        {field => (
                          <field.Base>
                            {() => (
                              <TeamSelector
                                value={field.state.value}
                                aria-label={t('Add to Team')}
                                disabled={isSent || !isTeamRolesAllowed}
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
                    </Table.RowCell>
                    <Table.RowCell>
                      <InviteRowStatus
                        pending={
                          sendingInvites &&
                          !!sendingBatch?.some(invite => invite.email === member.email)
                        }
                        status={inviteResults[member.email]}
                      />
                    </Table.RowCell>
                  </Table.Row>
                );
              })}
            </Table.Body>
          </Table>
          <Container role="status">
            <InviteStatusMessage
              inviteStatus={inviteResults}
              sendingInvites={sendingInvites}
            />
          </Container>
        </Stack>
      </Body>
      <Footer>
        {selectableEmails.length === 0 ? (
          <Button variant="primary" onClick={closeModal}>
            {t('Done')}
          </Button>
        ) : (
          <Fragment>
            <Button onClick={closeModal}>{t('Cancel')}</Button>
            <form.SubmitButton
              analyticsEventName="Github Invite Modal: Invite"
              analyticsEventKey="github_invite_modal.invite"
              analyticsParams={{
                invited_all: selectedCount === memberInvites.length,
                invited_count: selectedCount,
              }}
            >
              {inviteButtonLabel()}
            </form.SubmitButton>
          </Fragment>
        )}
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
  max-width: 960px;
`;
