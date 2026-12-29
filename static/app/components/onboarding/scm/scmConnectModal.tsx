import {Fragment} from 'react';
import {useQuery, useQueryClient} from '@tanstack/react-query';

import {Alert} from '@sentry/scraps/alert';
import {Stack} from '@sentry/scraps/layout';
import type {ModalRenderProps} from '@sentry/scraps/modal';
import {Text} from '@sentry/scraps/text';

import {
  InModalPipeline,
  useInModalPipeline,
} from 'sentry/components/pipeline/inModalPipeline';
import {Placeholder} from 'sentry/components/placeholder';
import {t} from 'sentry/locale';
import type {Integration, IntegrationProvider} from 'sentry/types/integrations';
import {addInstalledIntegration} from 'sentry/utils/integrations/addInstalledIntegration';
import {organizationConfigIntegrationsQueryOptions} from 'sentry/utils/integrations/organizationConfigIntegrationsQueryOptions';
import {useOrganization} from 'sentry/utils/useOrganization';

import {ScmProviderPills} from './scmProviderPills';

interface ScmConnectModalProps extends ModalRenderProps {
  analyticsFlow: React.ComponentProps<typeof ScmProviderPills>['analyticsFlow'];
  description: React.ReactNode;
  isOfferedProvider: (provider: IntegrationProvider) => boolean;
  onInstall: (integration: Integration) => void;
  title: string;
  /**
   * Shown under the provider buttons.
   */
  children?: React.ReactNode;
}

/**
 * Lists source control providers and runs the chosen one's install without
 * leaving the modal.
 */
export function ScmConnectModal({
  analyticsFlow,
  children,
  description,
  isOfferedProvider,
  onInstall,
  title,
  ...modalProps
}: ScmConnectModalProps) {
  const {Header, Body} = modalProps;
  const organization = useOrganization();
  const queryClient = useQueryClient();
  const {data, isPending, isLoadingError} = useQuery(
    organizationConfigIntegrationsQueryOptions({organization})
  );
  const providers = (data?.providers ?? []).filter(isOfferedProvider);
  const {pipeline, openPipeline, closePipeline} = useInModalPipeline();

  function handleInstall(integration: Integration) {
    onInstall(integration);
    addInstalledIntegration({
      integration,
      integrationType: 'source_code_management',
      organization,
      queryClient,
    });
  }

  if (pipeline) {
    return (
      <InModalPipeline {...modalProps} pipeline={pipeline} onClose={closePipeline} />
    );
  }

  return (
    <Fragment>
      <Header title={title} />
      <Body>
        <Stack gap="xl">
          <Text>{description}</Text>
          {isPending ? (
            <Placeholder height="36px" width="240px" />
          ) : isLoadingError ? (
            <Alert variant="danger">
              {t("Couldn't load the source control providers. Try again in a moment.")}
            </Alert>
          ) : (
            <ScmProviderPills
              analyticsFlow={analyticsFlow}
              providers={providers}
              onInstall={handleInstall}
              openInstallPipeline={openPipeline}
            />
          )}
          {children}
        </Stack>
      </Body>
    </Fragment>
  );
}
