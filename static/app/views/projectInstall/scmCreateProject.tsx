import {useCallback, useState} from 'react';
import {useNavigate} from 'react-router';
import {IconProject} from '@sentry/icons/project';
import {LayoutGroup, motion} from 'motion/react';
import {createSerializer, parseAsString, useQueryStates} from 'nuqs';

import {Tag} from '@sentry/scraps/badge';
import {Button} from '@sentry/scraps/button';
import {Container, Flex, Stack} from '@sentry/scraps/layout';
import {ExternalLink} from '@sentry/scraps/link';
import {Separator} from '@sentry/scraps/separator';
import {Heading, Text} from '@sentry/scraps/text';

import {Access} from 'sentry/components/acl/access';
import type {ProductSolution} from 'sentry/components/onboarding/gettingStartedDoc/types';
import {ProjectCreationErrorAlert} from 'sentry/components/onboarding/projectCreationErrorAlert';
import {ScmAlertFrequencySection} from 'sentry/components/onboarding/scm/scmAlertFrequencySection';
import {ScmFeatureSelectionPanel} from 'sentry/components/onboarding/scm/scmFeatureSelectionPanel';
import {ScmIntegrationConnect} from 'sentry/components/onboarding/scm/scmIntegrationConnect';
import {ScmPlatformFeaturesCore} from 'sentry/components/onboarding/scm/scmPlatformFeaturesCore';
import {ScmProjectDetailsCore} from 'sentry/components/onboarding/scm/scmProjectDetailsCore';
import type {ProjectDetailsFormState} from 'sentry/components/onboarding/scm/scmProjectDetailsTypes';
import {useScmPlatformDetection} from 'sentry/components/onboarding/scm/useScmPlatformDetection';
import {
  isProjectNameManuallyModified,
  type ScmProjectDetailsCompletion,
  useScmProjectDetails,
} from 'sentry/components/onboarding/scm/useScmProjectDetails';
import {useScmProviders} from 'sentry/components/onboarding/scm/useScmProviders';
import {useScmSelectedFeatures} from 'sentry/components/onboarding/scm/useScmSelectedFeatures';
import {SentryDocumentTitle} from 'sentry/components/sentryDocumentTitle';
import {t, tct} from 'sentry/locale';
import type {Integration, Repository} from 'sentry/types/integrations';
import type {OnboardingSelectedSDK} from 'sentry/types/onboarding';
import {useReplayForCriticalFlow} from 'sentry/utils/replays/useReplayForCriticalFlow';
import {useRouteAnalyticsEventNames} from 'sentry/utils/routeAnalytics/useRouteAnalyticsEventNames';
import {useRouteAnalyticsParams} from 'sentry/utils/routeAnalytics/useRouteAnalyticsParams';
import {parseAsStringArray} from 'sentry/utils/url/parseAsStringArray';
import {makeProjectsPathname} from 'sentry/utils/url/projectPathnames';
import {useCanCreateProject} from 'sentry/utils/useCanCreateProject';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useSessionStorage, writeStorageValue} from 'sentry/utils/useSessionStorage';
import {TopBar} from 'sentry/views/navigation/topBar';

import {AgenticCreateProject} from './agenticCreateProject';
import {FROM_PROJECT_CREATION_STATE} from './gettingStartedLocationState';
import {useProjectCreationPageOrigin} from './projectCreationOrigin';
import {WIZARD_STORAGE_KEY, type WizardState} from './scmCreateProjectSession';

const CREATE_PROJECT_MAX_WIDTH = '700px';

const INITIAL_STATE: WizardState = {
  createdProjectId: undefined,
  createdProjectSlug: undefined,
  projectDetailsForm: undefined,
  selectedFeatures: undefined,
  selectedIntegration: undefined,
  selectedPlatform: undefined,
  selectedRepository: undefined,
};

const serializeGettingStarted = createSerializer({
  projectCreationVariant: parseAsString,
  product: parseAsStringArray,
});

const autoFillParsers = {referrer: parseAsString, project: parseAsString};

export function ScmCreateProject() {
  const organization = useOrganization();
  const [{referrer, project: projectId}] = useQueryStates(autoFillParsers);

  // Single page-viewed event for the whole flow. Unlike onboarding's discrete
  // steps, every section renders at once here, so the per-section step_viewed
  // events the shared cores fire in onboarding are intentionally suppressed in
  // this flow. Reuses the classic project_creation_page.viewed counter (shared
  // with the legacy CreateProject flow) and carries variant:'scm' so the SCM
  // funnel stays separable without splitting the absolute page-view count.
  useRouteAnalyticsEventNames(
    'project_creation_page.viewed',
    'Project Create: Creation page viewed'
  );
  // Journey origin is sticky (sessionStorage seeded by
  // ?projectCreationOrigin=org_creation from org-create). Orthogonal to
  // `variant` and to `referrer=getting-started` autofill — back-from-docs
  // must not reclassify an org-activation visit as existing_org.
  useRouteAnalyticsParams({variant: 'scm', origin: useProjectCreationPageOrigin()});

  // Above the keyed wizard so the per-mount sampling decision survives the
  // restore remount below.
  useReplayForCriticalFlow({flowName: 'scm_project_creation', sampleRate: 0.5});

  // Snapshot of the last completed wizard session, written when a project is
  // created (see handleComplete in the wizard). Restored when this mount is a
  // return from that project's getting-started page, whose back nav tags the
  // URL with referrer + project id (mirrors createProject's autofill
  // condition). Computed reactively rather than once at mount because the tag
  // can arrive late: deleting an inactive project redirects here bare before
  // the back nav's replace navigation appends the query params (browser-back
  // POPs race the same way).
  const [savedSession] = useSessionStorage<WizardState | null>(WIZARD_STORAGE_KEY, null);
  const isReturnFromGettingStarted =
    referrer === 'getting-started' &&
    !!savedSession?.createdProjectId &&
    projectId === savedSession.createdProjectId;
  const restoredSession = isReturnFromGettingStarted ? savedSession : null;

  if (
    organization.features.includes('onboarding-agentic-setup') &&
    !isReturnFromGettingStarted
  ) {
    return (
      <AgenticCreateProject key={organization.slug}>
        {agentSetupAction => (
          <ScmCreateProjectWizard
            key={restoredSession ? 'restored' : 'fresh'}
            initialState={restoredSession ?? INITIAL_STATE}
            agentSetupAction={agentSetupAction}
          />
        )}
      </AgenticCreateProject>
    );
  }

  // Keyed so a restore arriving after mount remounts the wizard and
  // mount-seeded form state re-reads the restored session.
  return (
    <ScmCreateProjectWizard
      key={restoredSession ? 'restored' : 'fresh'}
      initialState={restoredSession ?? INITIAL_STATE}
    />
  );
}

function ScmCreateProjectWizard({
  initialState,
  agentSetupAction,
}: {
  initialState: WizardState;
  agentSetupAction?: React.ReactNode;
}) {
  const organization = useOrganization();
  const navigate = useNavigate();

  // In-memory while in progress, so a fresh visit or reload starts clean; the
  // session is only persisted once a project is created.
  const [wizardState, setState] = useState(initialState);
  const {
    createdProjectSlug,
    projectDetailsForm,
    selectedFeatures,
    selectedIntegration,
    selectedPlatform,
    selectedRepository,
  } = wizardState;

  const canUserCreateProject = useCanCreateProject();
  // Also subscribes the parent to integration state changes inside
  // ScmIntegrationConnect, letting framer-motion's layout="position" siblings
  // below re-measure and animate position shifts. React Query dedupes with
  // the child's call.
  const {activeIntegrations} = useScmProviders();

  // Members lack org:integrations, so the install pipeline rejects them with a
  // 403 — but an already-connected integration is fully usable with member
  // scopes (listing, repo search, and the post-create repo link). While
  // integrations load, members see the section only once an active
  // integration is confirmed.
  const showRepositorySection =
    organization.access.includes('org:integrations') || activeIntegrations.length > 0;

  useScmPlatformDetection(selectedRepository);

  const {currentFeatures, isPending: isFeaturesPending} = useScmSelectedFeatures({
    selectedFeatures,
    selectedPlatform,
    selectedRepository,
  });

  const handleIntegrationChange = useCallback(
    (integration: Integration | undefined) => {
      setState(s => ({...s, selectedIntegration: integration}));
    },
    [setState]
  );

  const handleRepositoryChange = useCallback(
    (repository: Repository | undefined) => {
      setState(s => ({...s, selectedRepository: repository}));
    },
    [setState]
  );

  const handlePlatformChange = useCallback(
    (platform: OnboardingSelectedSDK | undefined) => {
      setState(s => {
        const form = s.projectDetailsForm;
        // A manual name survives a platform change; an untouched name tracks
        // the platform default, so drop it and let the hook re-derive it.
        const shouldResetName = !!form && !isProjectNameManuallyModified(form);

        return {
          ...s,
          selectedPlatform: platform,
          selectedFeatures: undefined,
          projectDetailsForm: shouldResetName ? {...form, projectName: undefined} : form,
        };
      });
    },
    [setState]
  );

  const handleFeaturesChange = useCallback(
    (features: ProductSolution[]) => {
      setState(s => ({...s, selectedFeatures: features}));
    },
    [setState]
  );

  // Clear state derived from the repository when the repo changes. Platform,
  // features, and the project-details form are all repo-dependent: auto-detection
  // seeds the platform and the repo name seeds the project name. The restored
  // created project is too: the reuse check skips the repository link, so a
  // new repository must create a new project (mirrors onboarding's
  // clearDerivedState).
  const handleClearDerivedState = useCallback(() => {
    setState(s => ({
      ...s,
      createdProjectId: undefined,
      createdProjectSlug: undefined,
      selectedPlatform: undefined,
      selectedFeatures: undefined,
      projectDetailsForm: undefined,
    }));
  }, [setState]);

  const handleProjectDetailsFormChange = useCallback(
    (projectDetailsFormState: ProjectDetailsFormState) => {
      setState(s => ({...s, projectDetailsForm: projectDetailsFormState}));
    },
    [setState]
  );

  // Snapshot the completed session (the created project's id validates the
  // return from getting-started, the slug feeds the reuse check, and the form
  // seeds the fields) so it can be restored later (see ScmCreateProject), then
  // leave for the project's getting-started page. Live wizard state never
  // holds the created project, so there is nothing to commit before unmount.
  const handleComplete = useCallback(
    ({project, projectDetailsForm: submittedForm}: ScmProjectDetailsCompletion) => {
      writeStorageValue(WIZARD_STORAGE_KEY, {
        ...wizardState,
        selectedFeatures: currentFeatures,
        // An optimistic repo (empty id, see useScmRepoSelection) can never
        // fetch detection; restoring one would strand the platform section in
        // a permanent spinner, so it is not worth persisting.
        selectedRepository: wizardState.selectedRepository?.id
          ? wizardState.selectedRepository
          : undefined,
        createdProjectId: project.id,
        createdProjectSlug: project.slug,
        projectDetailsForm: submittedForm,
      });
      navigate(
        {
          pathname: makeProjectsPathname({
            path: `/${project.slug}/getting-started/`,
            organization,
          }),
          // Carry both the creating flow and upfront product selection into the
          // setup-docs and getting-started analytics to the SCM variant; the
          // product query seeds the selected instructions.
          search: serializeGettingStarted({
            projectCreationVariant: 'scm',
            product: currentFeatures,
          }),
        },
        {state: FROM_PROJECT_CREATION_STATE}
      );
    },
    [wizardState, currentFeatures, navigate, organization]
  );

  const form = useScmProjectDetails({
    selectedPlatform,
    selectedRepository,
    createdProjectSlug,
    projectDetailsForm,
    onProjectDetailsFormChange: handleProjectDetailsFormChange,
    onComplete: handleComplete,
  });

  const canSubmit = form.canSubmit && !isFeaturesPending;

  // A real form so Enter in the project name field submits through the
  // Create project button (implicit submission). It does nothing while
  // canSubmit is false.
  const handleSubmit = (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (canSubmit) {
      form.submit();
    }
  };

  return (
    <SentryDocumentTitle title={t('Create a project')}>
      <Access access={canUserCreateProject ? ['project:read'] : ['project:admin']}>
        <form onSubmit={handleSubmit}>
          <Stack padding={{zero: 'xl', md: '3xl'}} gap="2xl" align="center">
            <LayoutGroup>
              {/* Keep spacing inside each animated section so it collapses with it. */}
              <MotionStack
                flexGrow={1}
                gap="0"
                padding="2xl"
                maxWidth={CREATE_PROJECT_MAX_WIDTH}
                width="100%"
                borderColor="primary"
                radius="lg"
                layout
              >
                <TopBar.Slot
                  name="breadcrumbs"
                  title={{type: 'page-title', label: t('Create a project')}}
                />

                <MotionStack gap="md" paddingBottom="2xl" layout="position">
                  <Heading as="h1">{t('Create a project')}</Heading>
                  <Text variant="secondary" density="comfortable">
                    {tct(
                      'Set up a separate project for each part of your application (for example, your API server and frontend client), to quickly pinpoint which part of your application errors are coming from. [link: Read the docs].',
                      {
                        link: (
                          <ExternalLink href="https://docs.sentry.io/product/sentry-basics/integrate-frontend/create-new-project/" />
                        ),
                      }
                    )}
                  </Text>
                </MotionStack>

                {showRepositorySection && (
                  <MotionStack gap="md" paddingBottom="2xl" layout="position">
                    <Flex justify="between" align="center">
                      <Stack gap="sm">
                        <Heading as="h4">{t('Repository')}</Heading>
                        <Text variant="secondary" density="comfortable" size="sm">
                          {t(
                            'Source context in stack traces, suspect commits, and deploy tracking'
                          )}
                        </Text>
                      </Stack>
                      <Tag variant="muted">{t('Optional')}</Tag>
                    </Flex>

                    <ScmIntegrationConnect
                      analyticsFlow="project-creation"
                      allowIntegrationSwitching
                      selectedIntegration={selectedIntegration}
                      selectedRepository={selectedRepository}
                      onIntegrationChange={handleIntegrationChange}
                      onRepositoryChange={handleRepositoryChange}
                      onClearDerivedState={handleClearDerivedState}
                      maxWidth={CREATE_PROJECT_MAX_WIDTH}
                    />
                  </MotionStack>
                )}

                <MotionContainer layout="position" paddingBottom="2xl">
                  <ScmPlatformFeaturesCore
                    analyticsFlow="project-creation"
                    selectedRepository={selectedRepository}
                    selectedPlatform={selectedPlatform}
                    onPlatformChange={handlePlatformChange}
                  />
                </MotionContainer>

                <MotionContainer layout="position" paddingBottom="2xl">
                  <Separator orientation="horizontal" />
                </MotionContainer>

                <ScmFeatureSelectionPanel
                  analyticsFlow="project-creation"
                  selectedRepository={selectedRepository}
                  selectedPlatform={selectedPlatform}
                  selectedFeatures={selectedFeatures}
                  onFeaturesChange={handleFeaturesChange}
                  trailing={
                    <MotionContainer
                      layout="position"
                      paddingTop="2xl"
                      paddingBottom="2xl"
                    >
                      <Separator orientation="horizontal" />
                    </MotionContainer>
                  }
                />

                <MotionContainer layout="position" paddingBottom="2xl">
                  <ScmProjectDetailsCore
                    projectName={form.projectName}
                    onProjectNameChange={form.onProjectNameChange}
                    onProjectNameBlur={form.onProjectNameBlur}
                    teamSlug={form.teamSlug}
                    onTeamChange={form.onTeamChange}
                    isOrgMemberWithNoAccess={form.isOrgMemberWithNoAccess}
                  />
                </MotionContainer>

                <MotionContainer layout="position" paddingBottom="2xl">
                  <Separator orientation="horizontal" />
                </MotionContainer>

                <MotionContainer layout="position">
                  <ScmAlertFrequencySection
                    analyticsFlow="project-creation"
                    alertRuleConfig={form.alertRuleConfig}
                    notificationProps={form.notificationProps}
                    onAlertChange={form.onAlertChange}
                  />
                </MotionContainer>
              </MotionStack>
              <MotionStack
                gap="md"
                maxWidth={CREATE_PROJECT_MAX_WIDTH}
                width="100%"
                layout="position"
              >
                <ProjectCreationErrorAlert error={form.error} />
                <Flex justify={agentSetupAction ? 'between' : 'end'} gap="md" wrap="wrap">
                  {agentSetupAction}
                  {/* aria-disabled rather than disabled so the CTA stays
                  focusable and the tooltip that says what is missing opens on
                  keyboard focus. */}
                  <Button
                    type="submit"
                    variant="primary"
                    aria-disabled={!canSubmit}
                    busy={form.isBusy}
                    icon={<IconProject />}
                    tooltipProps={{title: form.submitTooltipText}}
                  >
                    {t('Create project')}
                  </Button>
                </Flex>
              </MotionStack>
            </LayoutGroup>
          </Stack>
        </form>
      </Access>
    </SentryDocumentTitle>
  );
}

const MotionStack = motion.create(Stack);
const MotionContainer = motion.create(Container);
