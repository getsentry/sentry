import {Fragment, useEffect, useState} from 'react';
import {IconOpen} from '@sentry/icons/open';

import {Alert} from '@sentry/scraps/alert';
import {Button} from '@sentry/scraps/button';
import {Stack} from '@sentry/scraps/layout';
import type {ModalRenderProps} from '@sentry/scraps/modal';
import {openModal} from '@sentry/scraps/modal';

import {useScmMessagingIntegrationsQuery} from 'sentry/components/onboarding/scm/useScmMessagingIntegrationsQuery';
import {isIntegrationActive} from 'sentry/components/onboarding/scm/useScmMessagingProviders';
import {ModalBackButton} from 'sentry/components/pipeline/modal';
import {t} from 'sentry/locale';
import type {IntegrationProvider} from 'sentry/types/integrations';
import {trackAnalytics} from 'sentry/utils/analytics';
import type {AddIntegrationParams} from 'sentry/utils/integrations/useAddIntegration';
import {useOrganization} from 'sentry/utils/useOrganization';

export interface MsTeamsConnectionOptions {
  analyticsParams: NonNullable<AddIntegrationParams['analyticsParams']>;
  onConnected: () => void;
  provider: IntegrationProvider;
}

interface MsTeamsConnectionProps extends MsTeamsConnectionOptions, ModalRenderProps {
  /**
   * Shows a back button, for a host modal that shows the hand-off in place of its
   * own content. Clicking it calls this.
   */
  onBack?: () => void;
}

/**
 * Sends the user to the Teams Marketplace and waits for the install to show up.
 */
export function MsTeamsConnection({
  Header,
  Body,
  closeModal,
  analyticsParams,
  provider,
  onBack,
  onConnected,
}: MsTeamsConnectionProps) {
  const organization = useOrganization();
  const externalInstall = provider.metadata.aspects.externalInstall;
  const [isWaiting, setIsWaiting] = useState(false);

  const {data: integrations} = useScmMessagingIntegrationsQuery();
  const hasMsteams = (integrations ?? []).some(
    i => i.provider.key === 'msteams' && isIntegrationActive(i)
  );

  // Teams finishes the install in its own app. The integrations query refetches when
  // this window regains focus, so close once any Teams workspace shows up in it.
  useEffect(() => {
    if (!isWaiting || !hasMsteams) {
      return;
    }
    onConnected();
    closeModal();
  }, [isWaiting, hasMsteams, onConnected, closeModal]);

  return (
    <Fragment>
      <Header title={t('Installing Microsoft Teams Integration')} />
      <Body>
        <Stack gap="xl" align="start">
          {onBack && <ModalBackButton onClick={onBack} />}
          <Alert variant="info">
            {t(
              "Visit the Teams Marketplace to add Sentry to a team and channel. You'll get a welcome message in the General channel to complete installation."
            )}
          </Alert>
          {externalInstall ? (
            <Button
              size="sm"
              variant="primary"
              icon={<IconOpen />}
              busy={isWaiting}
              onClick={() => {
                window.open(externalInstall.url, '_blank', 'noopener,noreferrer');
                if (!isWaiting) {
                  trackAnalytics('integrations.installation_start', {
                    integration: 'msteams',
                    integration_type: 'first_party',
                    is_scm: false,
                    organization,
                    ...analyticsParams,
                  });
                }
                setIsWaiting(true);
              }}
            >
              {externalInstall.buttonText}
            </Button>
          ) : null}
        </Stack>
      </Body>
    </Fragment>
  );
}

export function openMsTeamsConnectionModal(options: MsTeamsConnectionOptions) {
  openModal(
    deps => <MsTeamsConnection {...deps} {...options} />,
    // Escape closes the modal like the close button does; a backdrop click
    // must not, so the handoff to the Teams marketplace is not lost by accident.
    {closeEvents: 'escape-key'}
  );
}
