import connectChatIllustration from 'sentry-images/checkout/connect-slack.png';

import {SCM_MESSAGING_PROVIDER_KEYS} from 'sentry/components/onboarding/scm/messagingProviders';
import {SCM_MESSAGING_PROVIDER_LOGOS} from 'sentry/components/onboarding/scm/scmMessagingProviderButton/logo';
import {useScmMessagingProviders} from 'sentry/components/onboarding/scm/useScmMessagingProviders';
import {t} from 'sentry/locale';
import {
  canManageIntegrations,
  getIntegrationFeatureGate,
} from 'sentry/utils/integrationUtil';
import {makeAutomationBasePathname} from 'sentry/utils/url/automationPathnames';
import {useOrganization} from 'sentry/utils/useOrganization';

import {useBillingConfig} from 'getsentry/hooks/useBillingConfig';
import {useSubscription} from 'getsentry/hooks/useSubscription';

import {openConnectChatModal} from './connectChatModal';
import {NoIntegrationAccessButton} from './noIntegrationAccessButton';
import {
  SetupTaskButton,
  SetupTaskCard,
  SetupTaskConnected,
  SetupTaskIllustration,
  SetupTaskLogos,
  SetupTaskPending,
} from './setupTaskCard';

const ILLUSTRATION_PLACEMENT = {
  width: '425px',
  height: '382px',
  top: '-146px',
  left: '-42px',
} as const;

// Where the art visibly ends, measured from the image and its placement.
const ART_BOTTOM = 232;

interface ConnectChatTaskProps {
  isPrimary: boolean;
}

export function ConnectChatTask({isPrimary}: ConnectChatTaskProps) {
  return (
    <SetupTaskCard
      task="messaging"
      illustration={
        <SetupTaskIllustration
          src={connectChatIllustration}
          {...ILLUSTRATION_PLACEMENT}
        />
      }
      logos={{
        artBottom: ART_BOTTOM,
        content: (
          <SetupTaskLogos
            logos={SCM_MESSAGING_PROVIDER_KEYS.map(providerKey => ({
              name: providerKey,
              source: SCM_MESSAGING_PROVIDER_LOGOS[providerKey],
            }))}
          />
        ),
      }}
      description={t(
        'Get Sentry alerts where your team talks, then resolve, archive or assign issues without leaving the conversation.'
      )}
      learnMoreUrl="https://docs.sentry.io/organization/integrations/notification-incidents/"
    >
      <ConnectChatAction isPrimary={isPrimary} />
    </SetupTaskCard>
  );
}

function ConnectChatAction({isPrimary}: ConnectChatTaskProps) {
  const organization = useOrganization();
  const {providers, activeIntegration, isPending} = useScmMessagingProviders();
  // The plan gate below shows a full-size spinner, then nothing, while these load.
  // Waiting for them here keeps the card's own placeholder until it can render.
  const subscription = useSubscription({organization});
  const {data: billingConfig} = useBillingConfig({organization});
  const label = t('Connect chat');

  if (isPending || !subscription || !billingConfig) {
    return <SetupTaskPending />;
  }
  if (activeIntegration) {
    return (
      <SetupTaskConnected
        manageLabel={t('Configure alerts')}
        manageUrl={makeAutomationBasePathname(organization.slug)}
      />
    );
  }
  const [firstProvider] = providers;
  if (!firstProvider) {
    return null;
  }
  if (!canManageIntegrations(organization)) {
    return <NoIntegrationAccessButton>{label}</NoIntegrationAccessButton>;
  }

  const {IntegrationFeatures} = getIntegrationFeatureGate();

  return (
    // Gated on one provider's plan features, as the messaging setup button is.
    <IntegrationFeatures
      organization={organization}
      features={firstProvider.provider.metadata.features}
    >
      {({disabled, disabledReason}) => (
        <SetupTaskButton
          isPrimary={isPrimary}
          disabled={disabled}
          tooltipProps={disabled ? {title: disabledReason} : undefined}
          onClick={openConnectChatModal}
        >
          {label}
        </SetupTaskButton>
      )}
    </IntegrationFeatures>
  );
}
