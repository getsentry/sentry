import {useCallback, useEffect, useLayoutEffect, useState} from 'react';
import {useNavigate} from 'react-router';
import {IconArrow} from '@sentry/icons/arrow';
import {AnimatePresence, motion} from 'motion/react';
import {createSerializer, parseAsNativeArrayOf, parseAsString, useQueryState} from 'nuqs';

import {Button} from '@sentry/scraps/button';
import {Flex, Grid, Stack} from '@sentry/scraps/layout';

import {AnalyticsArea} from 'sentry/components/analyticsArea';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {LogoSentry} from 'sentry/components/logoSentry';
import {
  OnboardingContextProvider,
  useOnboardingContext,
} from 'sentry/components/onboarding/onboardingContext';
import {Stepper} from 'sentry/components/onboarding/stepper';
import {useRecentCreatedProject} from 'sentry/components/onboarding/useRecentCreatedProject';
import {canCreateProject} from 'sentry/components/projects/canCreateProject';
import {Redirect} from 'sentry/components/redirect';
import {SentryDocumentTitle} from 'sentry/components/sentryDocumentTitle';
import {categoryList} from 'sentry/data/platformPickerCategories';
import {allPlatforms as platforms} from 'sentry/data/platforms';
import {t} from 'sentry/locale';
import {defined} from 'sentry/utils/defined';
import {useReplayForCriticalFlow} from 'sentry/utils/replays/useReplayForCriticalFlow';
import {normalizeUrl} from 'sentry/utils/url/normalizeUrl';
import {parseAsStringArray} from 'sentry/utils/url/parseAsStringArray';
import {useExperiment} from 'sentry/utils/useExperiment';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useParams} from 'sentry/utils/useParams';
import {useUserTeams} from 'sentry/utils/useUserTeams';

import {useOnboardingAgentSetupRun} from './agenticProgress/useOnboardingAgentSetupRun';
import {OnboardingChecklistWorkflow} from './checklistWorkflow/onboardingChecklistWorkflow';
import {FOOTER_HEIGHT} from './components/genericFooter';
import {NewWelcomeUI} from './components/newWelcome';
import {OnboardingSkipButton} from './components/onboardingSkipButton';
import {ONBOARDING_STAGGER} from './animations';
import {ScmConnect} from './scmConnect';
import {ScmPlatformFeatures} from './scmPlatformFeatures';
import {SetupDocs} from './setupDocs';
import {OnboardingStepId, type StepDescriptor, type StepProps} from './types';
import {useBackActions} from './useBackActions';

// Adapters bridge the SCM step components — which accept all flow state via
// props — to the onboarding flow's OnboardingContext. They let the same step
// components be reused by other flows (e.g. project creation) that source
// state from somewhere other than session storage.

function ScmConnectAdapter({onComplete, genBackButton}: StepProps) {
  const {
    selectedIntegration,
    setSelectedIntegration,
    selectedRepository,
    setSelectedRepository,
    clearDerivedState,
  } = useOnboardingContext();

  return (
    <ScmConnect
      selectedIntegration={selectedIntegration}
      selectedRepository={selectedRepository}
      onIntegrationChange={setSelectedIntegration}
      onRepositoryChange={setSelectedRepository}
      onClearDerivedState={clearDerivedState}
      onComplete={onComplete}
      genBackButton={genBackButton}
    />
  );
}

function ScmPlatformFeaturesAdapter({genBackButton, onComplete}: StepProps) {
  const {
    selectedRepository,
    selectedPlatform,
    setSelectedPlatform,
    selectedFeatures,
    setSelectedFeatures,
    createdProject,
    setCreatedProject,
  } = useOnboardingContext();

  return (
    <ScmPlatformFeatures
      selectedRepository={selectedRepository}
      selectedPlatform={selectedPlatform}
      selectedFeatures={selectedFeatures}
      createdProject={createdProject}
      onPlatformChange={setSelectedPlatform}
      onFeaturesChange={setSelectedFeatures}
      onCreatedProjectChange={setCreatedProject}
      onComplete={onComplete}
      genBackButton={genBackButton}
    />
  );
}

const serializeStepQuery = createSerializer({product: parseAsStringArray});

const onboardingSteps: StepDescriptor[] = [
  {id: OnboardingStepId.WELCOME, title: t('Welcome'), Component: NewWelcomeUI},
  {
    id: OnboardingStepId.SCM_CONNECT,
    title: t('Connect repository'),
    Component: ScmConnectAdapter,
  },
  {
    id: OnboardingStepId.SCM_PLATFORM_FEATURES,
    title: t('Create your first project'),
    Component: ScmPlatformFeaturesAdapter,
  },
  {
    id: OnboardingStepId.SETUP_DOCS,
    title: t('Install the Sentry SDK'),
    Component: SetupDocs,
    hasFooter: true,
  },
];

export function OnboardingWithoutContext() {
  const [platformsFromUrl] = useQueryState(
    'platform',
    parseAsNativeArrayOf(parseAsString)
  );
  const navigate = useNavigate();
  const {step: stepId} = useParams<{step: string}>();
  const organization = useOrganization();
  const onboardingContext = useOnboardingContext();
  const {teams: userTeams, isLoading: isLoadingUserTeams} = useUserTeams();
  const canUserCreateProject = canCreateProject(organization, userTeams);
  // Only a project this session created may back the docs step. The platform key
  // is not a safe stand-in: the server dedupes slugs, so it can name an unrelated
  // project (which Back would then delete) or none at all.
  const createdProjectSlug = onboardingContext.createdProject?.slug;

  useReplayForCriticalFlow({flowName: 'scm_onboarding', enabled: true, sampleRate: 0.5});

  const stepObj = onboardingSteps.find(({id}) => stepId === id);
  const stepIndex = onboardingSteps.findIndex(({id}) => stepId === id);

  const projectSlug = stepObj?.id === 'setup-docs' ? createdProjectSlug : undefined;

  const {
    project: recentCreatedProject,
    isProjectActive,
    isProjectUnavailable: isRecentCreatedProjectUnavailable,
  } = useRecentCreatedProject({
    orgSlug: organization.slug,
    projectSlug,
    // Wait until the first event is received as we have an UI element that depends on it
    pollUntilFirstEvent: true,
  });

  useEffect(() => {
    if (
      stepId === OnboardingStepId.SETUP_DOCS &&
      (platformsFromUrl.length > 1 || platformsFromUrl[0]) &&
      onboardingContext.selectedPlatform === undefined
    ) {
      const platform =
        platformsFromUrl.length === 1
          ? platforms.find(p => p.id === platformsFromUrl[0])
          : undefined;

      // if no platform found, redirect to the appropriate platform selection step
      if (!platform) {
        navigate(
          normalizeUrl(
            `/onboarding/${organization.slug}/${OnboardingStepId.SCM_PLATFORM_FEATURES}/`
          )
        );
        return;
      }

      const frameworkCategory =
        categoryList.find(category => {
          return category.platforms?.has(platform.id);
        })?.id ?? 'all';

      onboardingContext.setSelectedPlatform({
        key: platform.id,
        category: frameworkCategory,
        language: platform.language,
        type: platform.type,
        link: platform.link,
        name: platform.name,
      });
    }
  }, [platformsFromUrl, navigate, onboardingContext, organization.slug, stepId]);

  const shallProjectBeDeleted =
    stepObj?.id === 'setup-docs' && defined(isProjectActive) && !isProjectActive;

  const [containerHasFooter, setContainerHasFooter] = useState(false);

  const goToStep = useCallback(
    (step: StepDescriptor) => {
      if (!stepObj) {
        return;
      }
      navigate(normalizeUrl(`/onboarding/${organization.slug}/${step.id}/`));
    },
    [organization.slug, navigate, stepObj]
  );

  // Welcome becomes "You're All Set" once the agent run completes, and then
  // there is nothing left to skip. Welcome starts the run. This read waits
  // until the stored session is one the hook adopts (a run id without the
  // legacy onboarding code), so it never starts a second run of its own.
  const isAgentSetupWelcome =
    stepObj?.id === OnboardingStepId.WELCOME &&
    organization.features.includes('onboarding-agentic-setup');
  const {isSetupComplete: isAgentSetupComplete} = useOnboardingAgentSetupRun({
    enabled:
      isAgentSetupWelcome &&
      defined(onboardingContext.agenticProgressClientRunId) &&
      !onboardingContext.agenticProgressOnboardingCode,
  });
  const showSkipButton = !(isAgentSetupWelcome && isAgentSetupComplete);

  const {handleGoBack} = useBackActions({
    stepIndex,
    onboardingSteps,
    goToStep,
    recentCreatedProject,
    isRecentCreatedProjectActive: isProjectActive,
  });

  const goNextStep: StepProps['onComplete'] = (platform, query) => {
    const nextStep = onboardingSteps[stepIndex + 1]!;

    if (
      nextStep.id === OnboardingStepId.SETUP_DOCS &&
      !platform &&
      !onboardingContext.selectedPlatform
    ) {
      return;
    }

    const pathname = `/onboarding/${organization.slug}/${nextStep.id}/`;
    navigate({pathname: normalizeUrl(pathname), search: serializeStepQuery(query ?? {})});
  };

  const genBackButton = () => {
    if (stepIndex <= 0) {
      return null;
    }
    return (
      <Button
        onClick={() => handleGoBack()}
        icon={<IconArrow direction="left" />}
        variant="transparent"
      >
        {t('Back')}
      </Button>
    );
  };

  // A member who may not create projects would otherwise go through the whole
  // flow and only fail at the create request. The projects list explains why
  // its Create button is disabled. Team Admin on any team also allows creation,
  // so wait for the user's teams before deciding.
  if (!canUserCreateProject) {
    if (isLoadingUserTeams) {
      return <LoadingIndicator />;
    }
    return (
      <Redirect to={normalizeUrl(`/organizations/${organization.slug}/projects/`)} />
    );
  }

  // Redirect when the step cannot render from the staged state. Steps that
  // depend on the platform step go back to it rather than to Welcome, which
  // resets the session and would drop the SCM connection.
  const isInvalidDocsStep = stepId === OnboardingStepId.SETUP_DOCS && !projectSlug;
  if (!stepObj || stepIndex === -1 || isInvalidDocsStep) {
    const fallbackStep = isInvalidDocsStep
      ? OnboardingStepId.SCM_PLATFORM_FEATURES
      : onboardingSteps[0]!.id;
    return (
      <Redirect to={normalizeUrl(`/onboarding/${organization.slug}/${fallbackStep}/`)} />
    );
  }

  return (
    <Stack as="main" flexGrow={1} data-test-id="targeted-onboarding">
      <SentryDocumentTitle title={stepObj.title} />
      <Grid
        as="header"
        columns="repeat(2, 1fr)"
        padding="md 3xl"
        position="sticky"
        minHeight="60px"
        align="center"
        top={0}
        background="primary"
        style={{zIndex: 100}}
      >
        <LogoSentry showWordmark={false} height="24px" />
        <Flex align="center" justify="end">
          {showSkipButton && <OnboardingSkipButton stepId={stepObj.id} />}
        </Flex>
      </Grid>
      <Stack
        containerType="inline-size"
        flexGrow={1}
        position="relative"
        overflowX="hidden"
        background="primary"
        width="100%"
        margin="0 auto"
        paddingLeft="2xl"
        paddingRight="2xl"
        style={{
          paddingTop: 60,
          paddingBottom: containerHasFooter ? FOOTER_HEIGHT : 60,
          marginBottom: containerHasFooter ? FOOTER_HEIGHT : undefined,
        }}
      >
        <AnimatePresence mode="wait">
          <OnboardingStep
            key={stepObj.id}
            {...ONBOARDING_STAGGER}
            flexGrow={1}
            justify="center"
            data-test-id={`onboarding-step-${stepObj.id}`}
          >
            <SyncFooterOffset
              hasFooter={stepObj.hasFooter ?? false}
              onChange={setContainerHasFooter}
            />
            {stepObj.Component && (
              <stepObj.Component
                data-test-id={`onboarding-step-${stepObj.id}`}
                onComplete={goNextStep}
                recentCreatedProject={recentCreatedProject}
                isRecentCreatedProjectUnavailable={isRecentCreatedProjectUnavailable}
                genBackButton={genBackButton}
              />
            )}
          </OnboardingStep>
        </AnimatePresence>
        {stepIndex !== -1 && (
          <Flex justify="center" paddingTop="3xl">
            <Stepper
              numSteps={onboardingSteps.length}
              currentStepIndex={stepIndex}
              onClick={i => {
                if (i < stepIndex && shallProjectBeDeleted) {
                  handleGoBack(i);
                  return;
                }

                goToStep(onboardingSteps[i]!);
              }}
            />
          </Flex>
        )}
      </Stack>
    </Stack>
  );
}

/**
 * Mounts with its step. In "wait" mode AnimatePresence mounts the next step only
 * after the previous one has exited, so the offset changes when the step
 * appears. This includes the first render, where no step exits.
 */
function SyncFooterOffset({
  hasFooter,
  onChange,
}: {
  hasFooter: boolean;
  onChange: (hasFooter: boolean) => void;
}) {
  useLayoutEffect(() => {
    onChange(hasFooter);
  }, [hasFooter, onChange]);
  return null;
}

export default function Onboarding() {
  // Exposure is reported here because this is where each org is shown one side
  // of the split, whichever step it lands on.
  const {inExperiment} = useExperiment({
    feature: 'onboarding-with-checklist-workflow',
    reportExposure: true,
  });

  if (inExperiment) {
    return (
      <AnalyticsArea name="checklist">
        <OnboardingChecklistWorkflow />
      </AnalyticsArea>
    );
  }

  return (
    <AnalyticsArea name="classic">
      <OnboardingContextProvider>
        <OnboardingWithoutContext />
      </OnboardingContextProvider>
    </AnalyticsArea>
  );
}

const OnboardingStep = motion.create(Stack);
