import {useCallback, useEffect, useMemo, useRef, useState} from 'react';
import {useMutation, useQuery} from '@tanstack/react-query';

import {t} from 'sentry/locale';
import type {Member, Organization} from 'sentry/types/organization';
import {trackAnalytics} from 'sentry/utils/analytics';
import type {InviteModalSource} from 'sentry/utils/analytics/growthAnalyticsEvents';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {uniqueId} from 'sentry/utils/guid';
import {fetchMutation} from 'sentry/utils/queryClient';

import type {InviteRow, InviteStatus, NormalizedInvite} from './types';

interface InviteModalState {
  complete: boolean;
  error: string | undefined;
  inviteStatus: InviteStatus;
  pendingInvites: InviteRow[];
  sendingInvites: boolean;
}

interface Props {
  organization: Organization;
  initialData?: Array<Partial<InviteRow>>;
  onInvitesSent?: () => void;
  source?: InviteModalSource;
}

function defaultInvite(): InviteRow {
  return {emails: new Set<string>(), teams: new Set<string>(), role: 'member'};
}

export function canInvite(organization: Organization) {
  return (
    organization.access?.includes('member:write') ||
    (organization.allowMemberInvite && organization.access?.includes('member:invite'))
  );
}

function useLogInviteModalOpened({
  organization,
  sessionId,
  source,
}: {
  organization: Organization;
  sessionId: string;
  source: InviteModalSource | undefined;
}) {
  useEffect(() => {
    trackAnalytics('invite_modal.opened', {
      organization,
      modal_session: sessionId,
      can_invite: canInvite(organization),
      source,
    });
  }, [organization, sessionId, source]);
}

export function useInviteModal({
  organization,
  initialData,
  onInvitesSent,
  source,
}: Props) {
  const willInvite = canInvite(organization);

  /**
   * Used for analytics tracking of the modals usage.
   */
  const sessionId = useRef(uniqueId());
  // oxlint-disable-next-line react/refs
  useLogInviteModalOpened({organization, sessionId: sessionId.current, source});

  const memberResult = useQuery(
    apiOptions.as<Member>()('/organizations/$organizationIdOrSlug/members/$memberId/', {
      path: {organizationIdOrSlug: organization.slug, memberId: 'me'},
      staleTime: 0,
    })
  );

  const [state, setState] = useState<InviteModalState>(() => {
    return {
      pendingInvites: initialData
        ? initialData.map(initial => ({...defaultInvite(), ...initial}))
        : [defaultInvite()],
      inviteStatus: {},
      complete: false,
      sendingInvites: false,
      error: undefined,
    };
  });

  const invites = useMemo(() => {
    return state.pendingInvites.reduce<NormalizedInvite[]>(
      (acc, row) =>
        acc.concat(
          Array.from(row.emails).map(email => ({email, teams: row.teams, role: row.role}))
        ),
      []
    );
  }, [state.pendingInvites]);

  const reset = useCallback(() => {
    setState({
      pendingInvites: [defaultInvite()],
      inviteStatus: {},
      complete: false,
      sendingInvites: false,
      error: undefined,
    });
    trackAnalytics('invite_modal.add_more', {
      organization,
      modal_session: sessionId.current,
    });
  }, [organization]);

  const {mutateAsync: createInvite} = useMutation({
    mutationFn: (data: {
      email: string;
      role: string;
      teams: string[];
      referrer?: string;
    }) =>
      fetchMutation({
        url: willInvite
          ? getApiUrl('/organizations/$organizationIdOrSlug/members/', {
              path: {organizationIdOrSlug: organization.slug},
            })
          : getApiUrl('/organizations/$organizationIdOrSlug/invite-requests/', {
              path: {organizationIdOrSlug: organization.slug},
            }),
        method: 'POST',
        data,
      }),
  });

  const sendInvite = useCallback(
    async (invite: NormalizedInvite) => {
      // The backend records the referrer on the member.invited event.
      const data = {
        email: invite.email,
        teams: [...invite.teams],
        role: invite.role,
        referrer: source,
      };

      setState(prev => ({
        ...prev,
        inviteStatus: {...prev.inviteStatus, [invite.email]: {sent: false}},
      }));

      try {
        await createInvite(data);
      } catch (err: any) {
        const errorResponse = err.responseJSON;

        // Use the email error message if available. This inconsistently is
        // returned as either a list of errors for the field, or a single error.
        const emailError = errorResponse?.email
          ? Array.isArray(errorResponse.email)
            ? errorResponse.email[0]
            : errorResponse.email
          : false;

        const orgLevelError = errorResponse?.organization;
        const error =
          orgLevelError ||
          emailError ||
          (errorResponse?.detail
            ? t('Could not invite user. %s', errorResponse?.detail)
            : t('Could not invite user.'));

        setState(prev => ({
          ...prev,
          inviteStatus: {...prev.inviteStatus, [invite.email]: {sent: false, error}},
          error: orgLevelError,
        }));
        return false;
      }

      setState(prev => ({
        ...prev,
        inviteStatus: {...prev.inviteStatus, [invite.email]: {sent: true}},
      }));
      return true;
    },
    [createInvite, source]
  );

  const removeSentInvites = useCallback(() => {
    setState(prev => {
      const emails = prev.pendingInvites[0]!.emails;
      const filteredEmails = Array.from(emails).filter(
        email => !prev.inviteStatus[email]?.sent
      );
      return {
        ...prev,
        pendingInvites: [{...prev.pendingInvites[0]!, emails: new Set(filteredEmails)}],
      };
    });
  }, []);

  useEffect(() => {
    const statuses = Object.values(state.inviteStatus);
    const sentCount = statuses.filter(i => i.sent).length;
    const errorCount = statuses.filter(i => i.error).length;
    // Don't track if no invites have been sent or invites are still sending
    if ((sentCount === 0 && errorCount === 0) || state.sendingInvites) {
      return;
    }
    trackAnalytics(
      willInvite ? 'invite_modal.invites_sent' : 'invite_modal.requests_sent',
      {organization, modal_session: sessionId.current}
    );
  }, [organization, state.inviteStatus, state.sendingInvites, willInvite]);

  const sendInvites = useCallback(async () => {
    setState(prev => ({...prev, sendingInvites: true}));
    const sentResults = await Promise.all(invites.map(sendInvite));
    removeSentInvites();
    setState(prev => ({...prev, sendingInvites: false, complete: true}));
    if (sentResults.some(Boolean)) {
      onInvitesSent?.();
    }
  }, [invites, sendInvite, removeSentInvites, onInvitesSent]);

  const setEmails = useCallback((emails: string[], index: number) => {
    setState(prev => {
      const pendingInvites = [...prev.pendingInvites];
      pendingInvites[index] = {...pendingInvites[index]!, emails: new Set(emails)};

      return {...prev, pendingInvites};
    });
  }, []);

  const setTeams = useCallback((teams: string[], index: number) => {
    setState(prev => {
      const pendingInvites = [...prev.pendingInvites];
      pendingInvites[index] = {...pendingInvites[index]!, teams: new Set(teams)};

      return {...prev, pendingInvites};
    });
  }, []);

  const setRole = useCallback((role: string, index: number) => {
    setState(prev => {
      const pendingInvites = [...prev.pendingInvites];
      pendingInvites[index] = {...pendingInvites[index]!, role};

      return {...prev, pendingInvites};
    });
  }, []);

  const setInviteStatus = useCallback((inviteStatus: InviteStatus) => {
    setState(prev => {
      return {...prev, inviteStatus};
    });
  }, []);

  return {
    invites,
    memberResult,
    reset,
    sendInvites,
    // oxlint-disable-next-line react/refs
    sessionId: sessionId.current,
    setEmails,
    setRole,
    setTeams,
    setInviteStatus,
    willInvite,
    complete: state.complete,
    inviteStatus: state.inviteStatus,
    pendingInvites: state.pendingInvites,
    sendingInvites: state.sendingInvites,
    error: state.error,
  };
}
