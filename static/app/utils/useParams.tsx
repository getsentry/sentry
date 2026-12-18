import {useMemo} from 'react';
import {useParams as useReactRouterParams} from 'react-router';

import {CUSTOMER_DOMAIN, USING_CUSTOMER_DOMAIN} from 'sentry/constants';

/**
 * List of keys used in routes.tsx `/example/:paramKey/...`
 *
 * Prevents misspelling of param keys
 */
type ParamKeys =
  | 'alertId'
  | 'alertType'
  | 'apiKey'
  | 'appId'
  | 'appSlug'
  | 'artifactId'
  | 'attributeName'
  | 'attributeType'
  | 'authId'
  | 'automationId'
  | 'baseArtifactId'
  | 'beaconId'
  | 'broadcastId'
  | 'classifierId'
  | 'clientID'
  | 'codeId'
  | 'conversationId'
  | 'dashboardId'
  | 'dataExportId'
  | 'dataForwarderId'
  | 'detectorId'
  | 'docIntegrationSlug'
  | 'eventId'
  | 'eventSlug'
  | 'fineTuneType'
  | 'formulaId'
  | 'groupId'
  | 'headArtifactId'
  | 'id'
  | 'installationId'
  | 'integrationId'
  | 'integrationSlug'
  | 'anomalyId'
  | 'investigationId'
  | 'invoiceGuid'
  | 'invoiceId'
  | 'issueId'
  | 'memberId'
  | 'notificationSource'
  | 'orgId'
  | 'orgSlug'
  | 'policySlug'
  | 'projectId'
  | 'projectSlug'
  | 'providerKey'
  | 'region'
  | 'regionName'
  | 'release'
  | 'relocationUuid'
  | 'replaySlug'
  | 'repoId'
  | 'ruleId'
  | 'scrubbingId'
  | 'searchId'
  | 'sentryAppSlug'
  | 'serviceAccountId'
  | 'shareId'
  | 'snapshotId'
  | 'spanSlug'
  | 'step'
  | 'tagKey'
  | 'teamId'
  | 'templateId'
  | 'tokenId'
  | 'traceSlug'
  | 'userId'
  | 'viewId'
  | 'widgetIndex'
  | 'wizardHash';

/**
 * Get params from the current route. Param availability depends on the current route.
 *
 * @example
 * ```tsx
 * const params = useParams<{projectId: string}>();
 * ```
 */
// eslint-disable-next-line @typescript-eslint/no-unnecessary-type-parameters
export function useParams<P extends Partial<Record<ParamKeys, string | undefined>>>(): P {
  const contextParams = useReactRouterParams() as P;

  // Memoize params as mutating for customer domains causes other hooks
  // that depend on `useParams()` to refresh infinitely.
  return useMemo(() => {
    if (USING_CUSTOMER_DOMAIN && CUSTOMER_DOMAIN && contextParams.orgId === undefined) {
      // We do not know if the caller of this hook requires orgId, so we populate orgId implicitly.
      return {...contextParams, orgId: CUSTOMER_DOMAIN};
    }
    return contextParams;
  }, [contextParams]);
}
