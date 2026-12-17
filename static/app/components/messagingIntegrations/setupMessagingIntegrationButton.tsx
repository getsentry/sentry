import {useQueries, useQuery} from '@tanstack/react-query';

import {Button} from '@sentry/scraps/button';
import {Flex} from '@sentry/scraps/layout';
import {useModal} from '@sentry/scraps/modal';

import {hasEveryAccess} from 'sentry/components/acl/access';
import {IntegrationSetupCtaViewTracker} from 'sentry/components/integrations/integrationSetupCtaViewTracker';
import {SCM_MESSAGING_PROVIDER_KEYS} from 'sentry/components/onboarding/scm/messagingProviders';
import {PluginIcon} from 'sentry/icons/pluginIcon';
import {t} from 'sentry/locale';
import type {
  IntegrationProvider,
  OrganizationIntegration,
} from 'sentry/types/integrations';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {getIntegrationFeatureGate} from 'sentry/utils/integrationUtil';
import {useOrganization} from 'sentry/utils/useOrganization';

import {MessagingIntegrationModal} from './messagingIntegrationModal';

export enum MessagingIntegrationAnalyticsView {
  ALERT_RULE_CREATION = 'alert_rule_creation_messaging_integration_onboarding',
  ONBOARDING = 'onboarding',
  PROJECT_CREATION = 'project_creation_messaging_integration_onboarding',
}

type Props = {
  analyticsView: MessagingIntegrationAnalyticsView;
  // `analyticsView` identifies the flow; `variant` identifies the SCM or legacy
  // project-creation experience. Alert-rule creation leaves `variant` undefined.
  variant?: 'scm' | 'legacy';
};

export function SetupMessagingIntegrationButton({analyticsView, variant}: Props) {
  const {openModal} = useModal();

  const organization = useOrganization();

  const onAddIntegration = () => {
    messagingIntegrationsQuery.refetch();
  };

  const messagingIntegrationsQuery = useQuery(
    apiOptions.as<OrganizationIntegration[]>()(
      '/organizations/$organizationIdOrSlug/integrations/',
      {
        path: {organizationIdOrSlug: organization.slug},
        query: {integrationType: 'messaging'},
        staleTime: Infinity,
      }
    )
  );

  const integrationProvidersQuery = useQueries({
    queries: SCM_MESSAGING_PROVIDER_KEYS.map(providerKey =>
      apiOptions.as<{providers: IntegrationProvider[]}>()(
        '/organizations/$organizationIdOrSlug/config/integrations/',
        {
          path: {organizationIdOrSlug: organization.slug},
          query: {provider_key: providerKey},
          staleTime: Infinity,
        }
      )
    ),
    combine: results => ({
      providers: results
        .map(r => r.data?.providers[0])
        .filter((p): p is IntegrationProvider => p !== undefined),
      isPending: results.some(r => r.isPending),
      isError: results.some(r => r.isError),
    }),
  });

  const {IntegrationFeatures} = getIntegrationFeatureGate();

  const shouldRenderSetupButton = messagingIntegrationsQuery.data?.every(
    integration => integration.status !== 'active'
  );

  if (
    messagingIntegrationsQuery.isPending ||
    messagingIntegrationsQuery.isError ||
    integrationProvidersQuery.isPending ||
    integrationProvidersQuery.isError ||
    integrationProvidersQuery.providers.length === 0
  ) {
    return null;
  }

  if (!shouldRenderSetupButton) {
    return null;
  }

  return (
    <IntegrationFeatures
      organization={organization}
      features={integrationProvidersQuery.providers[0]!.metadata?.features}
    >
      {({disabled, disabledReason}) => (
        <div>
          <Button
            size="sm"
            icon={
              <Flex gap="md">
                {SCM_MESSAGING_PROVIDER_KEYS.map(value => (
                  <PluginIcon key={value} pluginId={value} size={16} />
                ))}
              </Flex>
            }
            disabled={disabled}
            tooltipProps={{
              title: disabled
                ? disabledReason
                : t(
                    'Send alerts to your messaging service. Install the integration now.'
                  ),
            }}
            onClick={() => {
              openModal(
                deps => (
                  <MessagingIntegrationModal
                    {...deps}
                    headerContent={t('Connect with a messaging tool')}
                    bodyContent={t('Receive alerts and digests right where you work.')}
                    providers={integrationProvidersQuery.providers}
                    onAddIntegration={onAddIntegration}
                    analyticsView={analyticsView}
                    variant={variant}
                  />
                ),
                {closeEvents: 'escape-key'}
              );
            }}
          >
            {t('Connect to messaging')}
          </Button>
          {/* Without access, or on a plan without it, the button can't start an install, so it isn't counted. */}
          {!disabled && hasEveryAccess(['org:integrations'], {organization}) && (
            <IntegrationSetupCtaViewTracker
              integration="messaging"
              view={analyticsView}
              variant={variant}
            />
          )}
        </div>
      )}
    </IntegrationFeatures>
  );
}
