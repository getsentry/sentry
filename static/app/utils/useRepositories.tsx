import {useQuery} from '@tanstack/react-query';

import type {Repository} from 'sentry/types/integrations';

import {apiOptions} from './api/apiOptions';

export function useRepositories({
  orgSlug,
  enabled = true,
}: {
  orgSlug: string;
  enabled?: boolean;
}) {
  return useQuery({
    ...apiOptions.as<Repository[]>()('/organizations/$organizationIdOrSlug/repos/', {
      path: {organizationIdOrSlug: orgSlug},
      staleTime: Infinity,
    }),
    enabled,
  });
}
