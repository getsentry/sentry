import {useQuery} from '@tanstack/react-query';
import type {Location} from 'history';

import {eventsMetaApiOptions} from 'sentry/actionCreators/events';
import type {EventView} from 'sentry/utils/discover/eventView';
import {useOrganization} from 'sentry/utils/useOrganization';

interface UseDiscoverExportEstimatedRowCountOptions {
  enabled: boolean;
  eventView: EventView;
  loadedRowCount: number;
  location: Location;
}

interface UseDiscoverExportEstimatedRowCountResult {
  estimatedRowCount: number;
  /** True while the estimate is being fetched and no value is available yet. */
  isPending: boolean;
}

export function useDiscoverExportEstimatedRowCount({
  enabled,
  eventView,
  loadedRowCount,
  location,
}: UseDiscoverExportEstimatedRowCountOptions): UseDiscoverExportEstimatedRowCountResult {
  const organization = useOrganization();

  const {data, isLoading, isError} = useQuery({
    ...eventsMetaApiOptions({
      orgSlug: organization.slug,
      query: eventView.getEventsAPIPayload(location),
      staleTime: 30_000,
    }),
    enabled,
  });

  // When the count can't be fetched we only know about the rows already loaded,
  // so estimate from those rather than fabricating a large total that would push
  // even a tiny, fully-loaded result into the async (email) export.
  const estimatedRowCount = isError
    ? loadedRowCount
    : Math.max(loadedRowCount, data?.count ?? 0);

  return {estimatedRowCount, isPending: isLoading};
}
