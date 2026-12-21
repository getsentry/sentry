import bitbucketLogo from 'sentry-logos/logo-bitbucket.svg';
import githubLogo from 'sentry-logos/logo-github.svg';
import gitlabLogo from 'sentry-logos/logo-gitlab.svg';

import connectCodeIllustration from 'sentry-images/checkout/connect-code.png';

import {openModal} from '@sentry/scraps/modal';

import {
  ScmAccessInfo,
  ScmRevokeAccessNote,
} from 'sentry/components/onboarding/scm/scmAccessInfo';
import {ScmConnectModal} from 'sentry/components/onboarding/scm/scmConnectModal';
import {useScmProviders} from 'sentry/components/onboarding/scm/useScmProviders';
import {t} from 'sentry/locale';
import {canManageIntegrations, isScmProvider} from 'sentry/utils/integrationUtil';
import {useOrganization} from 'sentry/utils/useOrganization';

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
  width: '455px',
  height: '432px',
  top: '-171px',
  left: '-50px',
  cssTransform: 'rotate(-18.71deg)',
} as const;

// Where the art visibly ends, measured from the image and its placement.
const ART_BOTTOM = 187;

interface ConnectCodeTaskProps {
  isPrimary: boolean;
}

export function ConnectCodeTask({isPrimary}: ConnectCodeTaskProps) {
  return (
    <SetupTaskCard
      task="code"
      illustration={
        <SetupTaskIllustration
          src={connectCodeIllustration}
          {...ILLUSTRATION_PLACEMENT}
        />
      }
      logos={{
        artBottom: ART_BOTTOM,
        content: (
          <SetupTaskLogos
            logos={[
              {name: 'github', source: githubLogo},
              {name: 'gitlab', source: gitlabLogo},
              {name: 'bitbucket', source: bitbucketLogo},
            ]}
            note={t('and more')}
          />
        ),
      }}
      description={t(
        'Connect your repos to jump from stack traces to your code, find the suspect commits behind errors, and resolve issues straight from your PRs.'
      )}
      learnMoreUrl="https://docs.sentry.io/organization/integrations/source-code-mgmt/"
    >
      <ConnectCodeAction isPrimary={isPrimary} />
    </SetupTaskCard>
  );
}

function ConnectCodeAction({isPrimary}: ConnectCodeTaskProps) {
  const organization = useOrganization();
  const {activeIntegrationExisting, isPending} = useScmProviders();
  const label = t('Connect code');

  if (isPending) {
    return <SetupTaskPending />;
  }
  if (activeIntegrationExisting) {
    return (
      <SetupTaskConnected
        manageLabel={t('Manage integrations')}
        manageUrl={`/settings/${organization.slug}/integrations/${activeIntegrationExisting.provider.key}/`}
      />
    );
  }
  if (!canManageIntegrations(organization)) {
    return <NoIntegrationAccessButton>{label}</NoIntegrationAccessButton>;
  }

  return (
    <SetupTaskButton isPrimary={isPrimary} onClick={openConnectCodeModal}>
      {label}
    </SetupTaskButton>
  );
}

function openConnectCodeModal() {
  openModal(
    modalProps => (
      <ScmConnectModal
        {...modalProps}
        title={t('Connect your code')}
        description={t(
          'With your repo connected, Sentry links each stack trace to the matching file in your code, tracks your commits, and more.'
        )}
        analyticsFlow="post-payment-setup"
        isOfferedProvider={isScmProvider}
        onInstall={modalProps.closeModal}
      >
        <ScmRevokeAccessNote />
        <ScmAccessInfo />
      </ScmConnectModal>
    ),
    {closeEvents: 'escape-key'}
  );
}
