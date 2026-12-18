import {useQuery} from '@tanstack/react-query';

import {apiOptions} from 'sentry/utils/api/apiOptions';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useParams} from 'sentry/utils/useParams';
import {AnomalyContent} from 'sentry/views/investigations/anomaly';
import type {Anomaly} from 'sentry/views/investigations/anomaly/types';
import {InvestigationAccess} from 'sentry/views/investigations/detail/investigationAccess';

function EventLoader() {
  const {anomalyId} = useParams<{anomalyId: string}>();
  const {slug} = useOrganization();
  const result = useQuery({
    ...apiOptions.as<Anomaly>()(
      '/organizations/$organizationIdOrSlug/anomaly-detection/events/$eventId/',
      {path: {organizationIdOrSlug: slug, eventId: anomalyId}, staleTime: 5_000}
    ),
    // A launched investigation shows up here once Seer creates it.
    refetchInterval: query =>
      query.state.data?.json.status === 'ruled_out' &&
      !query.state.data.json.investigationId
        ? 5_000
        : query.state.data?.json.isOpen
          ? 60_000
          : false,
  });
  return <AnomalyContent {...result} />;
}

export default function AnomalyEventView() {
  return (
    <InvestigationAccess>
      <EventLoader />
    </InvestigationAccess>
  );
}
