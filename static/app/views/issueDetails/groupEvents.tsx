import {Spinner as LoadingIndicator} from '@sentry/scraps/spinner';

import {LoadingError} from 'sentry/components/loadingError';

import {EventList} from './eventList';
import {useGroupId} from './groupIdContext';
import {useGroup} from './useGroup';

export default function IssueEventsList() {
  const groupId = useGroupId();
  const {
    data: group,
    isPending: isGroupPending,
    isError: isGroupError,
    refetch: refetchGroup,
  } = useGroup({groupId});

  if (isGroupPending) {
    return <LoadingIndicator />;
  }

  if (isGroupError) {
    return <LoadingError onRetry={refetchGroup} />;
  }

  return <EventList group={group} />;
}
