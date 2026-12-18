import {useState} from 'react';
import {useIsMutating, useMutation, useQueryClient} from '@tanstack/react-query';

import {trackAnalytics} from 'sentry/utils/analytics';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {fetchMutation} from 'sentry/utils/queryClient';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useParams} from 'sentry/utils/useParams';

import {
  getDetectorSettingsMutationKey,
  getPerformanceIssueSettingsQueryOptions,
} from './detectors/useDetectorFieldMutationOptions';

type ProjectPerformanceReset = {
  detectorResetVersion: number;
  isResettingDetectorSettings: boolean;
  isSavingDetectorSettings: boolean;
  resetDetectorSettings: () => void;
};

export function useProjectPerformanceReset(): ProjectPerformanceReset {
  const organization = useOrganization();
  const {projectId: projectSlug} = useParams<{projectId: string}>();
  const queryClient = useQueryClient();
  const [detectorResetVersion, setDetectorResetVersion] = useState(0);

  const performanceIssueSettingsQueryOptions = getPerformanceIssueSettingsQueryOptions(
    organization.slug,
    projectSlug
  );
  const isSavingDetectorSettings =
    useIsMutating({
      mutationKey: getDetectorSettingsMutationKey(organization.slug, projectSlug),
      exact: true,
    }) > 0;

  const detectorSettingsReset = useMutation({
    mutationFn: () =>
      fetchMutation({
        url: getApiUrl(
          '/projects/$organizationIdOrSlug/$projectIdOrSlug/performance-issues/configure/',
          {path: {organizationIdOrSlug: organization.slug, projectIdOrSlug: projectSlug}}
        ),
        method: 'DELETE',
      }),
    onMutate: () => {
      trackAnalytics('performance_views.project_issue_detection_thresholds_reset', {
        organization,
        project_slug: projectSlug,
      });
    },
    onSuccess: async () => {
      await queryClient.fetchQuery(performanceIssueSettingsQueryOptions);
      setDetectorResetVersion(version => version + 1);
    },
  });

  return {
    detectorResetVersion,
    isResettingDetectorSettings: detectorSettingsReset.isPending,
    isSavingDetectorSettings,
    resetDetectorSettings: () => {
      if (!isSavingDetectorSettings) {
        detectorSettingsReset.mutate();
      }
    },
  };
}
