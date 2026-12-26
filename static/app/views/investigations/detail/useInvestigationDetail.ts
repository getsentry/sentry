import {useEffect, useRef} from 'react';
import {useQuery} from '@tanstack/react-query';

import {useOrganization} from 'sentry/utils/useOrganization';
import {shouldRefreshOnFocus} from 'sentry/views/investigations/actionRequests/actionRequestDetails';
import {
  getInvestigationDetailQueryOptions,
  isFollowUpPending,
  workflowPollInterval,
} from 'sentry/views/investigations/api';
import {useSeerExplorerContext} from 'sentry/views/seerExplorer/useSeerExplorerContext';

import {shouldPollInvestigationBlocks} from './block';

export function useInvestigationDetail(investigationId: string) {
  const organization = useOrganization();
  const detailOptions = getInvestigationDetailQueryOptions(
    organization.slug,
    investigationId
  );
  // Seer Agent can write blocks and start their runs from a chat on this page. Nothing else
  // refreshes these queries for it once a settled investigation has stopped polling.
  const isSeerWorking = useSeerExplorerContext().sessionState === 'thinking';
  const detailQuery = useQuery({
    ...detailOptions,
    refetchInterval: query => {
      const data = query.state.data?.json;
      return isSeerWorking ||
        data?.actionRequests?.some(isFollowUpPending) ||
        shouldPollInvestigationBlocks(data?.blocks ?? [])
        ? 2000
        : workflowPollInterval(data);
    },
    refetchOnWindowFocus: query =>
      query.state.data?.json.workflowReport ||
      query.state.data?.json.workflowLaunch ||
      query.state.data?.json.actionRequests?.some(shouldRefreshOnFocus)
        ? 'always'
        : false,
  });
  const {refetch} = detailQuery;

  const wasSeerWorking = useRef(isSeerWorking);
  useEffect(() => {
    if (wasSeerWorking.current && !isSeerWorking) {
      // Picks up what it wrote after the last poll.
      void refetch();
    }
    wasSeerWorking.current = isSeerWorking;
  }, [isSeerWorking, refetch]);

  return detailQuery;
}
