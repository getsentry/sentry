import {IconAdd} from '@sentry/icons/add';

import {Button, type ButtonProps} from '@sentry/scraps/button';
import {InfoTip} from '@sentry/scraps/info';
import {Container, Flex} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {hasEveryAccess} from 'sentry/components/acl/access';
import {SCM_MESSAGING_PROVIDER_TOOLTIPS} from 'sentry/components/onboarding/scm/messagingProviders';
import type {ScmMessagingResolvedProvider} from 'sentry/components/onboarding/scm/useScmMessagingProviders';
import type {OpenPipelineModalOptions} from 'sentry/components/pipeline/modal';
import {t} from 'sentry/locale';
import type {Integration} from 'sentry/types/integrations';
import {
  useAddIntegration,
  type AddIntegrationParams,
} from 'sentry/utils/integrations/useAddIntegration';
import {useOrganization} from 'sentry/utils/useOrganization';

import {ProviderLogo} from './logo';
import type {MsTeamsConnectionOptions} from './msTeamsConnection';

interface ScmMessagingProviderRowProps {
  analyticsParams: NonNullable<AddIntegrationParams['analyticsParams']>;
  /**
   * Called when an install that runs in the modal finishes. The Microsoft Teams
   * hand-off finishes in Teams, so it does not call this.
   */
  onInstall: (integration: Integration) => void;
  /**
   * Shows the Microsoft Teams hand-off in place of the modal the row is in.
   */
  openMsTeamsConnection: (options: MsTeamsConnectionOptions) => void;
  /**
   * Runs the install inside the modal the row is in, in place of a modal of its own.
   */
  openPipeline: (options: OpenPipelineModalOptions<'integration'>) => void;
  resolvedProvider: ScmMessagingResolvedProvider;
  /**
   * Analytics for the Connect button.
   */
  connectButtonAnalytics?: Pick<
    ButtonProps,
    'analyticsEventKey' | 'analyticsEventName' | 'analyticsParams'
  >;
}

/**
 * A messaging provider with the button that installs it. Microsoft Teams
 * installs from its marketplace, so its button opens the hand-off to it.
 */
export function ScmMessagingProviderRow({
  analyticsParams,
  connectButtonAnalytics,
  onInstall,
  openMsTeamsConnection,
  openPipeline,
  resolvedProvider: {provider, providerKey},
}: ScmMessagingProviderRowProps) {
  const organization = useOrganization();
  const {startFlow} = useAddIntegration();
  const hasInstallAccess = hasEveryAccess(['org:integrations'], {organization});

  const connect = () => {
    if (providerKey === 'msteams') {
      openMsTeamsConnection({provider, analyticsParams});
      return;
    }
    startFlow({
      provider,
      organization,
      onInstall,
      analyticsParams,
      suppressSuccessMessage: true,
      modalParams: {openPipeline},
    });
  };

  return (
    <Container background="primary" borderColor="primary" radius="xl">
      <Flex padding="lg xl" gap="xl" align="center" justify="between">
        <Flex gap="xl" align="center" minWidth={0}>
          <Container flexShrink={0} paddingTop="2xs">
            <ProviderLogo providerKey={providerKey} />
          </Container>
          <Flex gap="md" align="center">
            <Text bold size="lg">
              {provider.name}
            </Text>
            <InfoTip
              title={SCM_MESSAGING_PROVIDER_TOOLTIPS[providerKey]}
              size="xs"
              variant="muted"
            />
          </Flex>
        </Flex>
        <Button
          size="sm"
          icon={<IconAdd size="xs" />}
          disabled={!hasInstallAccess}
          tooltipProps={
            hasInstallAccess
              ? undefined
              : {title: t('Ask an organization admin to connect %s.', provider.name)}
          }
          onClick={connect}
          aria-label={t('Connect %s', provider.name)}
          {...connectButtonAnalytics}
        >
          {t('Connect')}
        </Button>
      </Flex>
    </Container>
  );
}
