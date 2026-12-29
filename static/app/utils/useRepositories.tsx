import {useQuery} from '@tanstack/react-query';

import {apiOptions} from './api/apiOptions';

export function useRepositories({
  orgSlug,
  enabled = true,
}: {
  orgSlug: string;
  enabled?: boolean;
}) {
  return useQuery({
    ...apiOptions.query('/organizations/$organizationIdOrSlug/repos/', {
      path: {organizationIdOrSlug: orgSlug},
      staleTime: Infinity,
    }),
    enabled,
  });
}
