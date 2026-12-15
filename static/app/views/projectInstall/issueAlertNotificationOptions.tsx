import {useCallback, useEffect, useMemo, useState} from 'react';
import {useQuery} from '@tanstack/react-query';

import type {OrganizationIntegration} from 'sentry/types/integrations';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {
  buildIntegrationAction,
  getChannelTarget,
  type IntegrationChannel,
  type IssueAlertNotificationProps,
  MultipleCheckboxOptions,
  type NotificationSelection,
} from 'sentry/utils/integrations/messagingIntegrationTypes';
import {useRouteAnalyticsParams} from 'sentry/utils/routeAnalytics/useRouteAnalyticsParams';
import {useOrganization} from 'sentry/utils/useOrganization';

import type {RequestDataFragment} from './issueAlertOptions';

/**
 * Result of resolving the initial notification-picker selection, computed
 * from whatever restore source a caller-specific hook uses, such as a raw
 * stored selection.
 */
type RestoreOutcome =
  | {kind: 'auto'}
  | {kind: 'wait'}
  | {
      actions: MultipleCheckboxOptions[];
      channel: IntegrationChannel | undefined;
      integration: OrganizationIntegration | undefined;
      kind: 'apply';
      provider: string | undefined;
      shouldRenderSetupButton: boolean;
    };

type RestoreResolver = (
  providersToIntegrations: Record<string, OrganizationIntegration[]>
) => RestoreOutcome;

/**
 * Flow-agnostic base for the messaging-integration notification picker: owns
 * the integrations query, picker state, the once-only restore/auto-select effect,
 * and resolution of the selected integration action. Callers only supply how
 * to resolve the initial selection via `resolveRestore`.
 */
function useNotificationPicker(resolveRestore: RestoreResolver) {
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

  const providersToIntegrations = useMemo(() => {
    const map: Record<string, OrganizationIntegration[]> = {};
    if (messagingIntegrationsQuery.data) {
      for (const i of messagingIntegrationsQuery.data) {
        if (i.status === 'active') {
          const providerSlug = i.provider.slug;
          map[providerSlug] = map[providerSlug] ?? [];
          map[providerSlug].push(i);
        }
      }
    }
    return map;
  }, [messagingIntegrationsQuery.data]);

  const [actions, setActions] = useState<MultipleCheckboxOptions[]>([
    MultipleCheckboxOptions.EMAIL,
  ]);
  const [provider, setProvider] = useState<string | undefined>(undefined);
  const [integration, setIntegration] = useState<OrganizationIntegration | undefined>(
    undefined
  );
  const [channel, setChannel] = useState<IntegrationChannel | undefined>(undefined);
  const [shouldRenderSetupButton, setShouldRenderSetupButton] = useState(false);
  const [seed, setSeed] = useState<'pending' | 'auto' | 'restored' | 'waiting'>(
    'pending'
  );

  // Seeds the notification picker after the integrations query resolves:
  // restores the selection via `resolveRestore` when it can, otherwise
  // auto-selects the first available integration. A restore is never
  // overwritten, and an auto-pick never repeats, so later user edits stick. A
  // restore source that only appears after an auto-pick (e.g. return params
  // added after mount) still gets applied.
  useEffect(() => {
    if (!messagingIntegrationsQuery.isSuccess || seed === 'restored') {
      return;
    }

    const outcome = resolveRestore(providersToIntegrations);

    if (outcome.kind === 'wait') {
      // The restore source names an integration that hasn't loaded yet: show
      // the setup CTA and do NOT latch, so this effect re-runs after a
      // refetch delivers it. Don't half-apply the restore, so the picker
      // can't look submittable with an unresolved integration.
      // oxlint-disable-next-line react/set-state-in-effect
      setShouldRenderSetupButton(true);
      setSeed('waiting');
      return;
    }

    if (outcome.kind === 'apply') {
      // eslint-disable react-you-might-not-need-an-effect/no-derived-state
      setProvider(outcome.provider);
      setIntegration(outcome.integration);
      // eslint-enable react-you-might-not-need-an-effect/no-derived-state
      // eslint-disable-next-line react-you-might-not-need-an-effect/no-derived-state
      setActions(outcome.actions);
      // eslint-disable-next-line react-you-might-not-need-an-effect/no-derived-state
      setShouldRenderSetupButton(outcome.shouldRenderSetupButton);
      if (outcome.channel) {
        // eslint-disable-next-line react-you-might-not-need-an-effect/no-derived-state
        setChannel(outcome.channel);
      }
      setSeed('restored');
      return;
    }

    if (seed === 'auto') {
      return;
    }

    // No restore source: auto-select the first available provider/integration.
    const providerKeys = Object.keys(providersToIntegrations);
    const firstProvider = providerKeys[0];
    if (!firstProvider) {
      // No integrations yet: show the setup CTA and do NOT latch, so this
      // effect re-runs after the user connects one and the query refetches.
      setShouldRenderSetupButton(true);
      return;
    }
    const firstIntegration = providersToIntegrations[firstProvider]?.[0];
    setProvider(firstProvider);
    setIntegration(firstIntegration);
    setChannel(undefined);
    setShouldRenderSetupButton(false);
    setSeed('auto');
  }, [
    messagingIntegrationsQuery.isSuccess,
    providersToIntegrations,
    resolveRestore,
    seed,
  ]);

  const getIntegrationAction = useCallback(
    ({shouldCreateRule}: Partial<RequestDataFragment>) => {
      const isCreatingIntegrationNotification = actions.find(
        action => action === MultipleCheckboxOptions.INTEGRATION
      );
      if (!shouldCreateRule || !isCreatingIntegrationNotification) {
        return;
      }

      const integrationAction = buildIntegrationAction({
        provider,
        integrationId: integration?.id,
        channel: getChannelTarget(provider, channel),
        channelId: channel?.channelId,
      });
      if (!integrationAction) {
        return;
      }

      return integrationAction;
    },
    [actions, provider, integration, channel]
  );

  return {
    getIntegrationAction,
    // True once any saved selection has been applied, or confirmed missing from
    // fresh data, or the query failed. Lets a page wait before comparing it.
    isSelectionSettled:
      messagingIntegrationsQuery.isError ||
      seed === 'restored' ||
      seed === 'auto' ||
      (seed === 'waiting' && !messagingIntegrationsQuery.isFetching),
    notificationProps: {
      actions,
      provider,
      integration,
      channel,
      setActions,
      setProvider,
      setIntegration,
      setChannel,
      providersToIntegrations,
      queryError: messagingIntegrationsQuery.isError,
      querySuccess: messagingIntegrationsQuery.isSuccess,
      shouldRenderSetupButton,
    },
  };
}

/**
 * SCM notification-picker adapter: restores the selection directly from raw
 * `provider`/`integrationId`/`channel` fields (e.g. persisted in the SCM
 * wizard's own session storage), with no decoding step.
 */
export function useScmNotificationAction({
  provider,
  integrationId,
  channel,
}: Partial<NotificationSelection> = {}) {
  const resolveRestore = useCallback<RestoreResolver>(
    providersToIntegrations => {
      // A stored selection always carries an integrationId (the encoder bails
      // without one); anything less is treated as no selection at all.
      if (!provider || !integrationId) {
        return {kind: 'auto'};
      }

      const matchedIntegration = providersToIntegrations[provider]?.find(
        i => i.id === integrationId
      );

      // Named integration not (yet) in the query response: show the setup CTA
      // and don't latch, so this re-resolves after a refetch delivers it.
      if (!matchedIntegration) {
        return {kind: 'wait'};
      }

      return {
        kind: 'apply',
        provider,
        integration: matchedIntegration,
        channel: channel ? {label: channel, value: channel} : undefined,
        actions: [MultipleCheckboxOptions.EMAIL, MultipleCheckboxOptions.INTEGRATION],
        shouldRenderSetupButton: false,
      };
    },
    [provider, integrationId, channel]
  );

  return useNotificationPicker(resolveRestore);
}

/**
 * Shared shell for the project-creation notification options: derives which
 * sub-controls to show and reports the setup-button impression.
 */
export function useIssueAlertNotificationOptions({
  actions,
  querySuccess,
  shouldRenderSetupButton,
}: IssueAlertNotificationProps) {
  const shouldRenderNotificationConfigs = actions.some(
    v => v !== MultipleCheckboxOptions.EMAIL
  );

  useRouteAnalyticsParams({
    setup_message_integration_button_shown: shouldRenderSetupButton,
  });

  return {querySuccess, shouldRenderNotificationConfigs, shouldRenderSetupButton};
}
