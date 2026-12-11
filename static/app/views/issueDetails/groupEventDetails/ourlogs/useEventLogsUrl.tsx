import moment from 'moment-timezone';

import type {Event} from 'sentry/types/event';
import {useOrganization} from 'sentry/utils/useOrganization';
import {getTraceLogsUrl} from 'sentry/views/explore/logs/utils';

export function useEventLogsUrl(event: Event) {
  const organization = useOrganization();
  const traceId = event.contexts.trace?.trace_id;
  if (!traceId) {
    return null;
  }

  const eventTimestamp = event.dateCreated || event.dateReceived;
  if (!eventTimestamp) {
    return null;
  }

  return getTraceLogsUrl({organization, timestamp: moment(eventTimestamp), traceId});
}
