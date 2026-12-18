import {Fragment, useState} from 'react';
import {useQueryClient} from '@tanstack/react-query';

import {Stack} from '@sentry/scraps/layout';
import {openModal, type ModalRenderProps} from '@sentry/scraps/modal';
import {Text} from '@sentry/scraps/text';

import {ScmMessagingProviderRow} from 'sentry/components/onboarding/scm/scmMessagingProviderRow';
import {
  MsTeamsConnection,
  type MsTeamsConnectionOptions,
} from 'sentry/components/onboarding/scm/scmMessagingProviderRow/msTeamsConnection';
import {useScmMessagingProviders} from 'sentry/components/onboarding/scm/useScmMessagingProviders';
import {
  InModalPipeline,
  useInModalPipeline,
} from 'sentry/components/pipeline/inModalPipeline';
import {t} from 'sentry/locale';
import type {Integration} from 'sentry/types/integrations';
import {addInstalledIntegration} from 'sentry/utils/integrations/addInstalledIntegration';
import {useOrganization} from 'sentry/utils/useOrganization';

import {chatProviderButtonAnalytics} from 'getsentry/views/amCheckout/checkoutSuccessAnalytics';

const INSTALL_ANALYTICS = {view: 'post_payment_setup', already_installed: false} as const;

export function openConnectChatModal() {
  openModal(deps => <ConnectChatModal {...deps} />, {closeEvents: 'escape-key'});
}

function ConnectChatModal(modalProps: ModalRenderProps) {
  const {Header, Body, closeModal} = modalProps;
  const organization = useOrganization();
  const queryClient = useQueryClient();
  const {providers} = useScmMessagingProviders();
  const {pipeline, openPipeline, closePipeline} = useInModalPipeline();
  const [msTeamsConnection, setMsTeamsConnection] = useState<MsTeamsConnectionOptions>();

  if (pipeline) {
    return (
      <InModalPipeline {...modalProps} pipeline={pipeline} onClose={closePipeline} />
    );
  }
  if (msTeamsConnection) {
    return (
      <MsTeamsConnection
        {...modalProps}
        {...msTeamsConnection}
        onBack={() => setMsTeamsConnection(undefined)}
      />
    );
  }

  const handleInstall = (integration: Integration) => {
    addInstalledIntegration({
      integration,
      integrationType: 'messaging',
      organization,
      queryClient,
    });
    closeModal();
  };

  return (
    <Fragment>
      <Header title={t('Get alerts where your team works')} />
      <Body>
        <Stack gap="xl">
          <Text>
            {t(
              'Connect Slack, Microsoft Teams or Discord. You choose which alerts go there in your alert settings.'
            )}
          </Text>
          <Stack gap="md">
            {providers.map(resolvedProvider => (
              <ScmMessagingProviderRow
                key={resolvedProvider.providerKey}
                resolvedProvider={resolvedProvider}
                analyticsParams={INSTALL_ANALYTICS}
                connectButtonAnalytics={chatProviderButtonAnalytics(
                  resolvedProvider.providerKey
                )}
                openPipeline={openPipeline}
                openMsTeamsConnection={setMsTeamsConnection}
                onInstall={handleInstall}
              />
            ))}
          </Stack>
        </Stack>
      </Body>
    </Fragment>
  );
}
