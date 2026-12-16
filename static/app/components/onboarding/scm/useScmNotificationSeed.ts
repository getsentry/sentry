import {useEffect, useRef} from 'react';
import {useQuery} from '@tanstack/react-query';

import type {OrganizationIntegration} from 'sentry/types/integrations';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import type {
  IntegrationChannel,
  NotificationSelection,
} from 'sentry/utils/integrations/messagingIntegrationTypes';
import {useRouteAnalyticsParams} from 'sentry/utils/routeAnalytics/useRouteAnalyticsParams';
import {useOrganization} from 'sentry/utils/useOrganization';

/** A notification selection to write into the form once integrations load. */
export type NotificationSeed = {
  channel: IntegrationChannel | null;
  integrationId: string;
  provider: string;
  /** Set when restoring, which turns integration alerts back on. */
  notifyViaIntegration?: true;
};

interface Options {
  /** Writes a seeded selection into the form. */
  onSeed: (seed: NotificationSeed) => void;
  /** A selection saved by an earlier session, restored once its integration loads. */
  saved: NotificationSelection | undefined;
}

/**
 * Loads the organization's messaging integrations and seeds the notification
 * picker once they load: it restores `saved` when its integration is
 * available, otherwise it picks the first integration. Each seed is applied
 * once, so later user edits stick.
 */
export function useScmNotificationSeed({saved, onSeed}: Options) {
  const organization = useOrganization();

  const messagingIntegrationsQuery = useQuery({
    ...apiOptions.as<OrganizationIntegration[]>()(
      '/organizations/$organizationIdOrSlug/integrations/',
      {
        path: {organizationIdOrSlug: organization.slug},
        query: {integrationType: 'messaging'},
        staleTime: 0,
      }
    ),
    refetchOnWindowFocus: true,
  });
  const {isSuccess, isError, isFetching} = messagingIntegrationsQuery;

  const providersToIntegrations: Record<string, OrganizationIntegration[]> = {};
  for (const integration of messagingIntegrationsQuery.data ?? []) {
    if (integration.status === 'active') {
      const providerSlug = integration.provider.slug;
      providersToIntegrations[providerSlug] = providersToIntegrations[providerSlug] ?? [];
      providersToIntegrations[providerSlug].push(integration);
    }
  }

  // A stored selection always carries an integrationId (the encoder bails
  // without one); anything less is treated as no selection at all.
  const hasSavedSelection = !!(saved?.provider && saved.integrationId);
  const savedIntegration = saved
    ? providersToIntegrations[saved.provider]?.find(
        integration => integration.id === saved.integrationId
      )
    : undefined;
  const firstIntegration = Object.values(providersToIntegrations)[0]?.[0];

  // Until the saved integration (or, without a saved selection, any
  // integration) loads, offer to connect one. A refetch that delivers it seeds
  // the form then.
  const shouldRenderSetupButton =
    isSuccess && !(hasSavedSelection ? savedIntegration : firstIntegration);

  const seededRef = useRef<'auto' | 'restored' | null>(null);
  useEffect(() => {
    if (seededRef.current === 'restored') {
      return;
    }
    if (savedIntegration) {
      onSeed({
        provider: savedIntegration.provider.slug,
        integrationId: savedIntegration.id,
        channel: saved?.channel ? {label: saved.channel, value: saved.channel} : null,
        notifyViaIntegration: true,
      });
      seededRef.current = 'restored';
      return;
    }
    if (!hasSavedSelection && !seededRef.current && firstIntegration) {
      onSeed({
        provider: firstIntegration.provider.slug,
        integrationId: firstIntegration.id,
        channel: null,
      });
      seededRef.current = 'auto';
    }
  }, [saved, savedIntegration, hasSavedSelection, firstIntegration, onSeed]);

  useRouteAnalyticsParams({
    setup_message_integration_button_shown: shouldRenderSetupButton,
  });

  return {
    providersToIntegrations,
    querySuccess: isSuccess,
    shouldRenderSetupButton,
    // True once any saved selection is applied, or confirmed missing from
    // fresh data, or the query failed. Lets a page wait before comparing it.
    isSelectionSettled:
      !hasSavedSelection || isError || !!savedIntegration || (isSuccess && !isFetching),
  };
}

export type ScmNotificationSeed = ReturnType<typeof useScmNotificationSeed>;
