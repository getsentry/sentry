import {useMutation} from '@tanstack/react-query';

import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {fetchMutation} from 'sentry/utils/queryClient';
import {useOrganization} from 'sentry/utils/useOrganization';
import type {ClassifierSource, TelemetryClassifier} from 'sentry/views/classifiers/types';
import type {Conversation} from 'sentry/views/explore/conversations/hooks/useConversations';

interface ClassifierPreview {
  matches: Conversation[];
  total: number;
}

type PreviewClassifierPayload = Pick<TelemetryClassifier, 'dataset' | 'filterQuery'> & {
  project: number;
} & ClassifierSource;

export function useClassifierPreview() {
  const organization = useOrganization();
  return useMutation({
    mutationFn: (data: PreviewClassifierPayload) =>
      fetchMutation<ClassifierPreview>({
        url: getApiUrl('/organizations/$organizationIdOrSlug/classifiers/preview/', {
          path: {organizationIdOrSlug: organization.slug},
        }),
        method: 'POST',
        data,
      }),
  });
}
