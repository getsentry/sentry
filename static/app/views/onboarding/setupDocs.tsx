import {Fragment} from 'react';
import {useQueryState} from 'nuqs';

import {Flex, Stack} from '@sentry/scraps/layout';

import {SdkDocumentation} from 'sentry/components/onboarding/gettingStartedDoc/sdkDocumentation';
import type {ProductSolution} from 'sentry/components/onboarding/gettingStartedDoc/types';
import {useOnboardingContext} from 'sentry/components/onboarding/onboardingContext';
import {otherPlatform, allPlatforms as platforms} from 'sentry/data/platforms';
import {t, tct} from 'sentry/locale';
import {trackAnalytics} from 'sentry/utils/analytics';
import {normalizeUrl} from 'sentry/utils/url/normalizeUrl';
import {parseAsStringArray} from 'sentry/utils/url/parseAsStringArray';
import {stringifySearch} from 'sentry/utils/url/qs';
import {useOrganization} from 'sentry/utils/useOrganization';
import {OtherPlatformsInfo} from 'sentry/views/projectInstall/otherPlatformsInfo';

import {FirstEventFooter} from './components/firstEventFooter';
import {SetupIntroduction} from './components/setupIntroduction';
import type {StepProps} from './types';
import {useLeaveOnboarding} from './useLeaveOnboarding';

export function SetupDocs({
  recentCreatedProject: project,
  isRecentCreatedProjectUnavailable,
  genBackButton,
}: StepProps) {
  const organization = useOrganization();
  const leaveOnboarding = useLeaveOnboarding();
  const {setSelectedFeatures} = useOnboardingContext();
  const [products] = useQueryState('product', parseAsStringArray);

  const currentPlatformKey = project?.platform ?? 'other';
  const currentPlatform =
    platforms.find(p => p.id === currentPlatformKey) ?? otherPlatform;

  if (!project || !currentPlatform) {
    return null;
  }

  return (
    <Fragment>
      <Flex justify="center" margin="xl">
        <Stack gap="xl" maxWidth="850px" minWidth="0" flexGrow={1}>
          <SetupIntroduction
            stepHeaderText={t('Configure %s SDK', currentPlatform.name)}
            platform={currentPlatformKey}
            description={tct(
              'Your project [projectName] is ready. Follow the steps below to send it your first event.',
              {projectName: <strong>{project.name}</strong>}
            )}
          />
          {currentPlatformKey === 'other' ? (
            <OtherPlatformsInfo
              projectSlug={project.slug}
              platform={currentPlatform.name}
            />
          ) : (
            <SdkDocumentation
              platform={currentPlatform}
              organization={organization}
              project={project}
              activeProductSelection={products as ProductSolution[]}
              onProductSelectionSync={setSelectedFeatures}
              docsFlow="onboarding-scm"
            />
          )}
        </Stack>
      </Flex>
      <FirstEventFooter
        project={project}
        organization={organization}
        isProjectUnavailable={isRecentCreatedProjectUnavailable}
        leading={genBackButton?.()}
        onClickSetupLater={() => {
          trackAnalytics('onboarding.scm_setup_platform_later_clicked', {
            organization,
            platform: currentPlatformKey,
            project_id: project.id,
          });

          leaveOnboarding({
            to: {
              pathname: normalizeUrl(`/organizations/${organization.slug}/issues/`),
              search: stringifySearch({
                project: project.id,
                referrer: 'onboarding-setup-docs',
              }),
            },
            sidebarSource: 'targeted_onboarding_setup_docs_setup_later',
          });
        }}
      />
    </Fragment>
  );
}
