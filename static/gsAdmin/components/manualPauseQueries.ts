import {mutationOptions} from '@tanstack/react-query';

import type {Project} from 'sentry/types/project';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {fetchMutation} from 'sentry/utils/queryClient';

import type {ManualPause} from 'getsentry/types';

const PAUSES_URL = '/_admin/customers/$organizationIdOrSlug/pauses/';

export function manualPausesApiOptions({
  orgId,
  projectId,
  cursor,
}: {
  orgId: string;
  cursor?: string;
  projectId?: string;
}) {
  return apiOptions.as<ManualPause[]>()(PAUSES_URL, {
    path: {organizationIdOrSlug: orgId},
    query: {cursor, per_page: 10, project: projectId},
    staleTime: 0,
  });
}

export function manualPausesQueryFilter(orgId: string) {
  return apiOptions.queryFilter(PAUSES_URL, {path: {organizationIdOrSlug: orgId}});
}

function pauseUrl(orgId: string, projectSlug: string | undefined, category: string) {
  if (projectSlug === undefined) {
    return getApiUrl('/organizations/$organizationIdOrSlug/pause/', {
      path: {organizationIdOrSlug: orgId},
    });
  }
  return getApiUrl(
    '/organizations/$organizationIdOrSlug/projects/$projectIdOrSlug/category-pauses/$category/',
    {path: {organizationIdOrSlug: orgId, projectIdOrSlug: projectSlug, category}}
  );
}

export function addManualPauseMutationOptions({
  orgId,
  project,
}: {
  orgId: string;
  project?: Pick<Project, 'slug'>;
}) {
  return mutationOptions({
    mutationFn: ({
      category,
      reasonSuffix,
    }: {
      category: string;
      reasonSuffix: string | null;
    }) =>
      fetchMutation({
        method: 'PUT',
        url: pauseUrl(orgId, project?.slug, category),
        data: {reasonSuffix},
      }),
  });
}

export function removeManualPauseMutationOptions(orgId: string) {
  return mutationOptions({
    mutationFn: (pause: ManualPause) =>
      fetchMutation({
        method: 'DELETE',
        url: pauseUrl(orgId, pause.project?.slug, pause.category ?? ''),
      }),
  });
}
