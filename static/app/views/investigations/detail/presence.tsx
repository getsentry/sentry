import {keepPreviousData, useQuery} from '@tanstack/react-query';

import {memberUsersQueryOptions} from 'sentry/utils/members/shared';
import {useOrganization} from 'sentry/utils/useOrganization';
import {investigationPresenceQueryOptions} from 'sentry/views/investigations/api';
import type {InvestigationViewer} from 'sentry/views/investigations/types';

// Fetch the most recent viewers. The heartbeat also returns the full count.
const VIEWER_LIMIT = 50;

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
    getViewer: (
      userId: string
    ): Pick<InvestigationViewer, 'active' | 'lastSeen'> | undefined => {
      const viewer = viewersById.get(userId);
      return viewer ? {active: viewer.active, lastSeen: viewer.lastSeen} : undefined;
    },
  };
}
