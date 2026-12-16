import type {QueryClient} from '@tanstack/react-query';

import {t} from 'sentry/locale';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import type {IntegrationChannel} from 'sentry/utils/integrations/messagingIntegrationTypes';

/**
 * Checks a channel the user typed in, for an async form validator. Returns the
 * error, or undefined for a valid channel or one picked from the list.
 */
export async function validateTypedChannel({
  queryClient,
  organizationSlug,
  integrationId,
  channel,
}: {
  channel: IntegrationChannel | null;
  integrationId: string | null;
  organizationSlug: string;
  queryClient: QueryClient;
}): Promise<{message: string} | undefined> {
  if (!channel?.new || !integrationId) {
    return undefined;
  }
  try {
    const {json: result} = await queryClient.fetchQuery(
      apiOptions.as<{valid: boolean; detail?: string}>()(
        '/organizations/$organizationIdOrSlug/integrations/$integrationId/channel-validate/',
        {
          path: {organizationIdOrSlug: organizationSlug, integrationId},
          query: {channel: channel.label},
          staleTime: 0,
        }
      )
    );
    return result.valid
      ? undefined
      : {message: result.detail ?? t('Channel not found or restricted')};
  } catch {
    return {message: t('Unexpected integration channel validation error')};
  }
}
