import {css} from '@emotion/react';
import styled from '@emotion/styled';

import type {ModalRenderProps} from '@sentry/scraps/modal';

import {ErrorBoundary} from 'sentry/components/errorBoundary';
import {LoadingError} from 'sentry/components/loadingError';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {InviteModalHook} from 'sentry/components/modals/memberInviteModalCustomization';
import {ORG_ROLES} from 'sentry/constants';
import {t} from 'sentry/locale';
import {getOverride} from 'sentry/overrideRegistry';
import type {InviteModalSource} from 'sentry/utils/analytics/growthAnalyticsEvents';
import {isActiveSuperuser} from 'sentry/utils/isActiveSuperuser';
import {RequestError} from 'sentry/utils/requestError/requestError';
import {useOrganization} from 'sentry/utils/useOrganization';

import {ErrorAlert, InviteMessage} from './inviteHeaderMessages';
import {InviteMembersContext} from './inviteMembersContext';
import {InviteMembersFooter} from './inviteMembersFooter';
import {InviteRowControl} from './inviteRowControl';
import type {InviteRow} from './types';
import {useInviteModal} from './useInviteModal';

interface InviteMembersModalProps extends ModalRenderProps {
  initialData?: Array<Partial<InviteRow>>;
  /**
   * Called after a send in which at least one invite or invite request went through.
   */
  onInvitesSent?: () => void;
  source?: InviteModalSource;
}

export function InviteMembersModal({
  Header,
  Body,
  initialData,
  onInvitesSent,
  source,
  Footer,
}: InviteMembersModalProps) {
  const organization = useOrganization();

  const {
    invites,
    memberResult,
    reset,
    sendInvites,
    setEmails,
    setRole,
    setTeams,
    setInviteStatus,
    willInvite,
    complete,
    inviteStatus,
    pendingInvites,
    sendingInvites,
    error,
  } = useInviteModal({initialData, onInvitesSent, organization, source});

  if (memberResult.isPending) {
    return <LoadingIndicator />;
  }

  if (memberResult.isError && !isActiveSuperuser()) {
    if (memberResult.error instanceof RequestError && memberResult.error.status === 403) {
      return (
        <LoadingError
          message={t(
            'You do not have permission to view or invite members in this organization.'
          )}
        />
      );
    }

    return (
      <LoadingError
        message={t('Failed to load members')}
        onRetry={memberResult.refetch}
      />
    );
  }

  const defaultOrgRoles =
    getOverride('member-invite-modal:organization-roles')?.(organization) ?? ORG_ROLES;

  return (
    <ErrorBoundary>
      <InviteModalHook
        organization={organization}
        willInvite={willInvite}
        onSendInvites={sendInvites}
      >
        {({
          sendInvites: inviteModalSendInvites,
          canSend: canSend,
          headerInfo: headerInfo,
          isOverMemberLimit: isOverMemberLimit,
        }) => {
          return (
            <InviteMembersContext
              value={{
                willInvite,
                invites,
                setEmails,
                setRole,
                setTeams,
                setInviteStatus,
                sendInvites: inviteModalSendInvites,
                reset,
                inviteStatus,
                pendingInvites: pendingInvites[0]!,
                sendingInvites,
                complete,
                error,
                isOverMemberLimit,
              }}
            >
              <Header title={t('Invite New Members')} />
              <Body>
                <ErrorAlert />
                <InviteMessage />
                {headerInfo}
                <StyledInviteRow
                  roleOptions={memberResult.data?.orgRoleList ?? defaultOrgRoles}
                  roleDisabledUnallowed={willInvite}
                />
              </Body>
              <Footer>
                <InviteMembersFooter canSend={canSend} />
              </Footer>
            </InviteMembersContext>
          );
        }}
      </InviteModalHook>
    </ErrorBoundary>
  );
}

export const modalCss = css`
  width: 100%;
  max-width: 900px;
  margin: 50px auto;
`;

const StyledInviteRow = styled(InviteRowControl)`
  margin-bottom: ${p => p.theme.space.lg};
`;
