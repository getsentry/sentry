import {useEffect} from 'react';

import type {Event} from 'sentry/types/event';
import type {Project} from 'sentry/types/project';
import {useOrganization} from 'sentry/utils/useOrganization';

import {getDetectorDetails} from './sidebar/detectorSection';
import {useIssueDetails} from './context';

export function useSyncDetectorDetails({
  event,
  project,
}: {
  event: Event | undefined;
  project: Project;
}) {
  const organization = useOrganization();
  const {dispatch} = useIssueDetails();

  useEffect(() => {
    if (event) {
      // Since detector details are identical across the issue but only provided at the event level,
      // we need to persist the details in state to prevent breakage when an event is unloaded.
      const detectorDetails = getDetectorDetails({event, organization, project});
      dispatch({type: 'UPDATE_DETECTOR_DETAILS', detectorDetails});
    }
  }, [event, organization, project, dispatch]);
}
