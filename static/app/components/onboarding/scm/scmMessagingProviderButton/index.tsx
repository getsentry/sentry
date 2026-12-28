import {Button, type ButtonProps} from '@sentry/scraps/button';

import {hasEveryAccess} from 'sentry/components/acl/access';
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

const LOGO_SIZE = 16;

interface ScmMessagingProviderButtonProps extends Pick<ButtonProps, 'variant'> {
  analyticsParams: NonNullable<AddIntegrationParams['analyticsParams']>;
  /**
   * Called when an install that runs in the modal finishes. The Microsoft Teams
   * hand-off finishes in Teams, so it does not call this.
   */
  onInstall: (integration: Integration) => void;
  /**
   * Shows the Microsoft Teams hand-off in place of the modal the button is in.
   */
  openMsTeamsConnection: (options: MsTeamsConnectionOptions) => void;
  /**
   * Runs the install inside the modal the button is in, in place of a modal of its own.
   */
  openPipeline: (options: OpenPipelineModalOptions<'integration'>) => void;
  resolvedProvider: ScmMessagingResolvedProvider;
  /**
   * Analytics for the click.
   */
  connectButtonAnalytics?: Pick<
    ButtonProps,
    'analyticsEventKey' | 'analyticsEventName' | 'analyticsParams'
  >;
}

/**
 * The button that installs a messaging provider. Microsoft Teams installs from
 * its marketplace, so its button opens the hand-off to it.
 */
export function ScmMessagingProviderButton({
  analyticsParams,
  connectButtonAnalytics,
  onInstall,
  openMsTeamsConnection,
  openPipeline,
  resolvedProvider: {provider, providerKey},
  variant,
}: ScmMessagingProviderButtonProps) {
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
    <Button
      variant={variant}
      icon={<ProviderLogo providerKey={providerKey} size={LOGO_SIZE} />}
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
      {provider.name}
    </Button>
  );
}
