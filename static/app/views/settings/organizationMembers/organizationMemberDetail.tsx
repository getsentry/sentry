import {Fragment, useMemo, useState} from 'react';
import {useNavigate} from 'react-router';
import styled from '@emotion/styled';
import {IconRefresh} from '@sentry/icons/refresh';
import * as Sentry from '@sentry/react';
import {useMutation, useQuery, useQueryClient} from '@tanstack/react-query';
import isEqual from 'lodash/isEqual';

import {Button} from '@sentry/scraps/button';
import {Confirm} from '@sentry/scraps/confirm';
import {DateTime} from '@sentry/scraps/dateTime';
import {Flex, Grid, useResponsivePropValue} from '@sentry/scraps/layout';
import {ExternalLink} from '@sentry/scraps/link';
import {toast} from '@sentry/scraps/toast';
import {Tooltip} from '@sentry/scraps/tooltip';

import {removeAuthenticator} from 'sentry/actionCreators/account';
import {resendMemberInvite, updateMember} from 'sentry/actionCreators/members';
import {FieldGroup} from 'sentry/components/forms/fieldGroup';
import {LoadingError} from 'sentry/components/loadingError';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {OverrideOrDefault} from 'sentry/components/overrideOrDefault';
import {Panel} from 'sentry/components/panels/panel';
import {PanelBody} from 'sentry/components/panels/panelBody';
import {PanelHeader} from 'sentry/components/panels/panelHeader';
import {PanelItem} from 'sentry/components/panels/panelItem';
import {SentryDocumentTitle} from 'sentry/components/sentryDocumentTitle';
import {t, tct} from 'sentry/locale';
import type {Member} from 'sentry/types/organization';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {isMemberDisabledFromLimit} from 'sentry/utils/isMemberDisabledFromLimit';
import {isNotFoundError, type RequestError} from 'sentry/utils/requestError/requestError';
import {useApi} from 'sentry/utils/useApi';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useParams} from 'sentry/utils/useParams';
import {useTeamsById} from 'sentry/utils/useTeamsById';
import {NotFoundPage} from 'sentry/views/notFoundPage';
import {SettingsPageHeader} from 'sentry/views/settings/components/settingsPageHeader';
import {TeamSelect as TeamSelectForMember} from 'sentry/views/settings/components/teamSelect/teamSelectForMember';

import {OrganizationRoleSelect} from './inviteMember/orgRoleSelect';

const MULTIPLE_ORGS = t('Cannot be reset since user is in more than one organization');
const NOT_ENROLLED = t('Not enrolled in two-factor authentication');
const NO_PERMISSION = t('You do not have permission to perform this action');
const TWO_FACTOR_REQUIRED = t(
  'Cannot be reset since two-factor is required for this organization'
);

const DisabledMemberTooltip = OverrideOrDefault({
  overrideName: 'component:disabled-member-tooltip',
  defaultComponent: ({children}) => <Fragment>{children}</Fragment>,
});

function MemberStatus({
  member,
  memberDeactivated,
}: {
  member: Member;
  memberDeactivated: boolean;
}) {
  if (memberDeactivated) {
    return (
      <em>
        <DisabledMemberTooltip>{t('Deactivated')}</DisabledMemberTooltip>
      </em>
    );
  }
  if (member.expired) {
    return <em>{t('Invitation Expired')}</em>;
  }
  if (member.pending) {
    return <em>{t('Invitation Pending')}</em>;
  }
  return t('Active');
}

const memberOptions = (orgSlug: string, memberId: string) =>
  apiOptions.as<Member>()('/organizations/$organizationIdOrSlug/members/$memberId/', {
    path: {organizationIdOrSlug: orgSlug, memberId},
    staleTime: 0,
  });

function OrganizationMemberDetailContent({member}: {member: Member}) {
  const api = useApi();
  const queryClient = useQueryClient();
  const organization = useOrganization();
  const navigate = useNavigate();
  const [orgRole, setOrgRole] = useState(member.orgRole);
  const [teamRoles, setTeamRoles] = useState(member.teamRoles);
  const hasTeamRoles = organization.features.includes('team-roles');
  const isLarge = useResponsivePropValue({zero: false, lg: true});
  const {isLoading: isLoadingTeams} = useTeamsById({slugs: member.teams});

  const {mutate: updatedMember, isPending: isSaving} = useMutation<Member, RequestError>({
    mutationFn: () => {
      return updateMember(api, {
        orgId: organization.slug,
        memberId: member.id,
        data: {orgRole, teamRoles} as any,
      });
    },
    onMutate: () => {
      toast.loading(t('Saving\u2026'));
    },
    onSuccess: data => {
      toast.success(t('Saved'));
      queryClient.setQueryData(
        memberOptions(organization.slug, member.id).queryKey,
        oldData => ({...oldData, json: data, headers: oldData?.headers ?? {}})
      );
    },
    onError: error => {
      const detail = error?.responseJSON?.detail;
      toast.error(typeof detail === 'string' ? detail : t('Failed to update member'));
    },
  });

  const {mutate: inviteMember, isPending: isInviting} = useMutation<Member, RequestError>(
    {
      mutationFn: () => {
        return resendMemberInvite(api, {
          orgId: organization.slug,
          memberId: member.id,
          regenerate: true,
        });
      },
      onSuccess: data => {
        toast.success(t('Sent invite!'));

        queryClient.setQueryData(
          memberOptions(organization.slug, member.id).queryKey,
          oldData => ({...oldData, json: data, headers: oldData?.headers ?? {}})
        );
      },
      onError: () => {
        toast.error(t('Could not send invite'));
      },
    }
  );

  const {mutate: reset2fa, isPending: isResetting2fa} = useMutation({
    mutationFn: () => {
      const {user} = member;
      const promises =
        user?.authenticators?.map(auth => removeAuthenticator(api, user.id, auth.id)) ??
        [];
      return Promise.all(promises);
    },
    onSuccess: () => {
      toast.success(t('All authenticators have been removed'));
      navigate(`/settings/${organization.slug}/members/`);
    },
    onError: error => {
      toast.error(t('Error removing authenticators'));
      Sentry.captureException(error);
    },
  });

  const onAddTeam = (teamSlug: string) => {
    const newTeamRoles = [...teamRoles];
    const i = newTeamRoles.findIndex(r => r.teamSlug === teamSlug);
    if (i !== -1) {
      return;
    }

    newTeamRoles.push({teamSlug, role: null});
    setTeamRoles(newTeamRoles);
  };

  const onRemoveTeam = (teamSlug: string) => {
    const newTeamRoles = teamRoles.filter(r => r.teamSlug !== teamSlug);
    setTeamRoles(newTeamRoles);
  };

  const onChangeTeamRole = (teamSlug: string, role: string) => {
    if (!hasTeamRoles) {
      return;
    }

    const newTeamRoles = [...teamRoles];
    const i = newTeamRoles.findIndex(r => r.teamSlug === teamSlug);
    if (i === -1) {
      return;
    }

    newTeamRoles[i] = {...newTeamRoles[i]!, role};
    setTeamRoles(newTeamRoles);
  };

  const showResetButton = useMemo(() => {
    const {user} = member;

    if (!user?.authenticators || organization.require2FA) {
      return false;
    }
    const hasAuth = user.authenticators.length >= 1;
    return hasAuth && user.canReset2fa;
  }, [member, organization.require2FA]);

  const getTooltip = (): string => {
    const {user} = member;

    if (!user) {
      return '';
    }

    if (!user.authenticators) {
      return NO_PERMISSION;
    }
    if (!user.authenticators.length) {
      return NOT_ENROLLED;
    }
    if (!user.canReset2fa) {
      return MULTIPLE_ORGS;
    }
    if (organization.require2FA) {
      return TWO_FACTOR_REQUIRED;
    }

    return '';
  };

  function hasFormChanged() {
    if (!member) {
      return false;
    }

    if (orgRole !== member.orgRole || !isEqual(teamRoles, member.teamRoles)) {
      return true;
    }

    return false;
  }

  const memberDeactivated = isMemberDisabledFromLimit(member);
  const canEdit = organization.access.includes('org:write') && !memberDeactivated;
  const isPartnershipUser = member.flags['partnership:restricted'];

  const {email, expired, pending} = member;
  const canResend = !expired;
  const showAuth = !pending;

  const showResendButton = (member.pending || member.expired) && canResend;

  return (
    <Fragment>
      <SentryDocumentTitle title={t('%s Member Settings', member.name || member.email)} />
      <SettingsPageHeader title={member.name || t('Member Settings')} />

      <Panel>
        <PanelHeader hasButtons={showResendButton}>
          {t('Basics')}

          {showResendButton && (
            <Button
              data-test-id="resend-invite"
              size="xs"
              variant="primary"
              icon={<IconRefresh />}
              tooltipProps={{
                title: t('Generate a new invite link and send a new email.'),
              }}
              busy={isInviting}
              onClick={() => inviteMember()}
            >
              {t('Resend Invite')}
            </Button>
          )}
        </PanelHeader>

        <PanelBody>
          <PanelItem>
            <Grid columns={{zero: '1fr', xl: '2fr 1fr 1fr'}} gap="xl" width="100%">
              <div>
                <DetailLabel>{t('Email')}</DetailLabel>
                <ExternalLink href={`mailto:${email}`}>{email}</ExternalLink>
              </div>
              <div>
                <DetailLabel>{t('Status')}</DetailLabel>
                <div data-test-id="member-status">
                  <MemberStatus member={member} memberDeactivated={memberDeactivated} />
                </div>
              </div>
              <div>
                <DetailLabel>{t('Added')}</DetailLabel>
                <DateTime date={member.dateCreated} mode="date" />
              </div>
            </Grid>
          </PanelItem>
        </PanelBody>
      </Panel>

      {showAuth && (
        <Panel>
          <PanelHeader>{t('Authentication')}</PanelHeader>
          <PanelBody>
            <FieldGroup
              alignRight={isLarge}
              flexibleControlStateSize
              inline={isLarge}
              label={t('Reset two-factor authentication')}
              help={t(
                'Resetting two-factor authentication will remove all two-factor authentication methods for this member.'
              )}
            >
              <Tooltip disabled={showResetButton} title={getTooltip()}>
                <Confirm
                  disabled={!showResetButton}
                  message={tct(
                    'Are you sure you want to disable all two-factor authentication methods for [name]?',
                    {name: member.name ? member.name : 'this member'}
                  )}
                  onConfirm={() => reset2fa()}
                >
                  <Button variant="danger" busy={isResetting2fa}>
                    {t('Reset two-factor authentication')}
                  </Button>
                </Confirm>
              </Tooltip>
            </FieldGroup>
          </PanelBody>
        </Panel>
      )}

      <OrganizationRoleSelect
        enforceAllowed={false}
        enforceRetired={hasTeamRoles}
        disabled={!canEdit || isPartnershipUser}
        roleList={organization.orgRoleList}
        roleSelected={orgRole}
        setSelected={(newOrgRole: Member['orgRole']) => {
          setOrgRole(newOrgRole);
        }}
        helpText={
          isPartnershipUser
            ? t('You cannot make changes to this partner-provisioned user.')
            : undefined
        }
      />

      <TeamSelectForMember
        disabled={!canEdit}
        organization={organization}
        member={member}
        selectedOrgRole={orgRole}
        selectedTeamRoles={teamRoles}
        onChangeTeamRole={onChangeTeamRole}
        onAddTeam={onAddTeam}
        onRemoveTeam={onRemoveTeam}
        loadingTeams={isLoadingTeams}
      />

      <Flex justify="end" paddingTop="xl">
        <Button
          variant="primary"
          busy={isSaving}
          onClick={() => updatedMember()}
          disabled={!canEdit || !hasFormChanged()}
        >
          {t('Save Member')}
        </Button>
      </Flex>
    </Fragment>
  );
}

export default function OrganizationMemberDetail() {
  const params = useParams<{memberId: string}>();
  const organization = useOrganization();

  const {
    data: member,
    isPending,
    isError,
    error,
    refetch,
  } = useQuery(memberOptions(organization.slug, params.memberId));

  if (isPending) {
    return <LoadingIndicator />;
  }

  if (isError && !isNotFoundError(error)) {
    return <LoadingError onRetry={refetch} />;
  }

  if (!member) {
    return (
      <NotFoundPage
        title={t('Unknown Member')}
        returnTo={{
          label: t('Go to members'),
          to: `/settings/${organization.slug}/members/`,
        }}
      />
    );
  }

  return <OrganizationMemberDetailContent member={member} key={member.id} />;
}

const DetailLabel = styled('div')`
  font-weight: ${p => p.theme.font.weight.sans.medium};
  margin-bottom: ${p => p.theme.space.xs};
  color: ${p => p.theme.tokens.content.primary};
`;
