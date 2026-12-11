import {skipToken} from '@tanstack/react-query';

import {apiOptions} from 'sentry/utils/api/apiOptions';
import type {IntegrationChannel} from 'sentry/utils/integrations/messagingIntegrationTypes';

/**
 * Returns the query options for checking whether a manually entered integration
 * channel (e.g., Slack channel, Discord server) is valid.
 */
export function validateChannelQueryOptions({
  organizationSlug,
  channel,
  integrationId,
}: {
  organizationSlug: string;
  channel?: IntegrationChannel;
  integrationId?: string;
}) {
  return apiOptions(
    '/organizations/$organizationIdOrSlug/integrations/$integrationId/channel-validate/',
    {
      path: integrationId
        ? {organizationIdOrSlug: organizationSlug, integrationId}
        : skipToken,
      query: {channel: channel?.label},
      staleTime: 0,
    }
  );
}
