import {Fragment, type ReactNode} from 'react';
import {keepPreviousData, useQuery} from '@tanstack/react-query';

import {t} from 'sentry/locale';
import {memberUsersQueryOptions} from 'sentry/utils/members/shared';
import {useOrganization} from 'sentry/utils/useOrganization';
import {investigationPresenceQueryOptions} from 'sentry/views/investigations/api';
import type {WorkflowReport} from 'sentry/views/investigations/types';
import {ParticipantList} from 'sentry/views/issueDetails/sidebar/participantList';

// Fetch the most recent viewers for the dropdown. The heartbeat also returns the full count.
const VIEWER_LIMIT = 50;

export function InvestigationPeople({
  investigationId,
  participants = [],
  separator,
}: {
  investigationId: string;
  participants?: WorkflowReport['participants'];
  separator?: ReactNode;
}) {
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
  const {data: members = []} = useQuery({
    ...memberUsersQueryOptions({
      orgSlug: organization.slug,
      ids: viewers.map(viewer => viewer.userId),
      limit: VIEWER_LIMIT,
    }),
    enabled: viewers.length > 0,
    placeholderData: keepPreviousData,
  });
  const membersById = new Map(members.map(member => [member.id, member]));
  const viewed = viewers.flatMap(({userId, lastSeen}) => {
    const user = membersById.get(userId);
    return user ? [{...user, lastSeen}] : [];
  });
  const participating = participants.map(({name, email}, index) => ({
    type: 'user' as const,
    id: `${email ?? name}:${index}`,
    name,
    email,
  }));

  return (
    <Fragment>
      {viewed.length > 0 && (
        <Fragment>
          {separator}
          <ParticipantList
            users={viewed}
            totalUsers={presence?.total}
            label={t('viewed')}
          />
        </Fragment>
      )}
      {participating.length > 0 && (
        <Fragment>
          {separator}
          <ParticipantList
            users={participating}
            label={t('participating')}
            hideTimestamp
          />
        </Fragment>
      )}
    </Fragment>
  );
}
