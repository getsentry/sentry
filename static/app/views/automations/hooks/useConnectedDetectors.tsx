import {useQuery} from '@tanstack/react-query';

import {useOrganization} from 'sentry/utils/useOrganization';
import {useAutomationFormValue} from 'sentry/views/automations/components/forms/context';
import {detectorListApiOptions} from 'sentry/views/detectors/hooks';

export function useConnectedDetectors(detectorIdsOverride?: string[]) {
  const formDetectorIds = useAutomationFormValue('detectorIds');
  const detectorIds = detectorIdsOverride ?? formDetectorIds;
  const organization = useOrganization();

  const {
    data: connectedDetectors = [],
    isError,
    isLoading,
    refetch,
  } = useQuery({
    ...detectorListApiOptions(organization, {
      ids: detectorIds,
      includeIssueStreamDetectors: true,
    }),
    enabled: detectorIds.length > 0,
  });

  return {connectedDetectors, isError, isLoading, refetch};
}
