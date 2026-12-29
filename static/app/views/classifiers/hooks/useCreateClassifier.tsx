import {useMutation} from '@tanstack/react-query';

import {parseQueryKey} from 'sentry/utils/api/apiQueryKey';
import {fetchMutation} from 'sentry/utils/queryClient';
import {useOrganization} from 'sentry/utils/useOrganization';
import type {TelemetryClassifier} from 'sentry/views/classifiers/types';

import {classifierListApiOptions} from './classifierApiOptions';

type CreateClassifierPayload = Pick<
  TelemetryClassifier,
  'dataset' | 'filterQuery' | 'name' | 'resultAttribute'
> & {project: number} & ({compileId: string} | {prebuiltClassifierKey: string});

export function useCreateClassifier() {
  const organization = useOrganization();
  return useMutation({
    mutationFn: (data: CreateClassifierPayload) =>
      fetchMutation<TelemetryClassifier>({
        url: parseQueryKey(classifierListApiOptions(organization.slug).queryKey).url,
        method: 'POST',
        data,
      }),
  });
}
