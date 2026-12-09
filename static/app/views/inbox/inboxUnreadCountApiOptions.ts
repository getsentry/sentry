import {skipToken} from '@tanstack/react-query';

import type {Organization} from 'sentry/types/organization';
import {apiOptions} from 'sentry/utils/api/apiOptions';

export function inboxUnreadCountApiOptions(organization: Organization | null) {
  return {
    ...apiOptions.as<{count: number}>()(
      '/organizations/$organizationIdOrSlug/inbox/count/',
      {
        path: organization?.features.includes('universal-inbox')
          ? {organizationIdOrSlug: organization.slug}
          : skipToken,
        query: {is_read: 'false'},
        staleTime: 0,
      }
    ),
    refetchOnWindowFocus: 'always' as const,
  };
}
