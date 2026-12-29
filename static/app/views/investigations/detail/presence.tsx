import {keepPreviousData, useQuery} from '@tanstack/react-query';

import type {EntityHeaderPeopleProps} from '@sentry/scraps/entityHeader';
import {getRelativeDate} from '@sentry/scraps/relativeTime';

import {t} from 'sentry/locale';
import type {AvatarUser} from 'sentry/types/user';
import {memberUsersQueryOptions} from 'sentry/utils/members/shared';
import {useOrganization} from 'sentry/utils/useOrganization';
import {investigationPresenceQueryOptions} from 'sentry/views/investigations/api';
import type {InvestigationViewer} from 'sentry/views/investigations/types';

// Fetch the most recent viewers. The heartbeat also returns the full count.
const VIEWER_LIMIT = 50;

type UserStatus = ReturnType<NonNullable<EntityHeaderPeopleProps['getUserStatus']>>;

/** Someone viewing now stands out; everyone else is muted, with when they viewed. */
function presentViewer({active, lastSeen}: InvestigationViewer) {
  if (active) {
    return {status: {description: t('viewing now')}, viewedTime: t('Now')};
  }
  const viewedAgo = getRelativeDate(lastSeen);
  return {
    status: {variant: 'muted' as const, description: t('viewed %s', viewedAgo)},
    viewedTime: viewedAgo,
  };
}

export function useInvestigationViewers(investigationId: string) {
  const organization = useOrganization();
  const {data: presence} = useQuery({
    ...investigationPresenceQueryOptions(
      organization.slug,
      investigationId,
      VIEWER_LIMIT
    ),
    refetchInterval: query => query.state.data?.json.heartbeatIntervalMs ?? false,
    refetchIntervalInBackground: false,
  });
  const viewers = presence?.viewers ?? [];
  const {data: members = [], isLoading} = useQuery({
    ...memberUsersQueryOptions({
      orgSlug: organization.slug,
      ids: viewers.map(viewer => viewer.userId),
      limit: VIEWER_LIMIT,
    }),
    enabled: viewers.length > 0,
    placeholderData: keepPreviousData,
  });
  const membersById = new Map(members.map(member => [member.id, member]));
  const viewersById = new Map(viewers.map(viewer => [viewer.userId, viewer]));
  const users = viewers.flatMap(({userId}) => membersById.get(userId) ?? []);

  return {
    users,
    total: presence?.total,
    isLoading,
    getUserStatus: (user: AvatarUser): UserStatus => {
      const viewer = viewersById.get(user.id);
      return viewer ? presentViewer(viewer).status : undefined;
    },
    getViewedTime: (user: AvatarUser) => {
      const viewer = viewersById.get(user.id);
      return viewer ? presentViewer(viewer).viewedTime : undefined;
    },
  };
}
