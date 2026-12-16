import {useEffect} from 'react';
import {useTheme, css} from '@emotion/react';
import styled from '@emotion/styled';
import {parseAsInteger, useQueryState} from 'nuqs';
import {useStore} from 'zustand';
import {useShallow} from 'zustand/react/shallow';

import connectDotsImg from 'sentry-images/spot/performance-connect-dots.svg';

import {LinkButton} from '@sentry/scraps/button';
import {Container, Flex} from '@sentry/scraps/layout';

import {GuidedSteps} from 'sentry/components/guidedSteps/guidedSteps';
import * as Layout from 'sentry/components/layouts/thirds';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {AuthTokenGeneratorProvider} from 'sentry/components/onboarding/gettingStartedDoc/authTokenGenerator';
import {ContentBlocksRenderer} from 'sentry/components/onboarding/gettingStartedDoc/contentBlocks/renderer';
import {OnboardingCopyMarkdownButton} from 'sentry/components/onboarding/gettingStartedDoc/onboardingCopyMarkdownButton';
import {
  StepIndexProvider,
  TabSelectionScope,
} from 'sentry/components/onboarding/gettingStartedDoc/selectedCodeTabContext';
import type {DocsParams} from 'sentry/components/onboarding/gettingStartedDoc/types';
import {
  ProductSolution,
  StepType,
} from 'sentry/components/onboarding/gettingStartedDoc/types';
import {useSourcePackageRegistries} from 'sentry/components/onboarding/gettingStartedDoc/useSourcePackageRegistries';
import {useLoadGettingStarted} from 'sentry/components/onboarding/gettingStartedDoc/utils/useLoadGettingStarted';
import type {DatePageFilterProps} from 'sentry/components/pageFilters/date/datePageFilter';
import {DatePageFilter} from 'sentry/components/pageFilters/date/datePageFilter';
import {EnvironmentPageFilter} from 'sentry/components/pageFilters/environment/environmentPageFilter';
import {ProjectPageFilter} from 'sentry/components/pageFilters/project/projectPageFilter';
import {Panel} from 'sentry/components/panels/panel';
import {PanelBody} from 'sentry/components/panels/panelBody';
import {BodyTitle, SetupTitle} from 'sentry/components/updatedEmptyState';
import {withoutMetricsSupport} from 'sentry/data/platformCategories';
import {otherPlatform, allPlatforms as platforms} from 'sentry/data/platforms';
import {t, tct} from 'sentry/locale';
import {ConfigStore} from 'sentry/stores/configStore';
import type {Organization} from 'sentry/types/organization';
import type {Project} from 'sentry/types/project';
import {trackAnalytics} from 'sentry/utils/analytics';
import {useApi} from 'sentry/utils/useApi';
import {ExploreBodySearch} from 'sentry/views/explore/components/styles';
import {useLLMContext} from 'sentry/views/seerExplorer/contexts/llmContext';
import {registerLLMContext} from 'sentry/views/seerExplorer/contexts/registerLLMContext';
import {
  toLLMContextProjectFields,
  useSelectedProjectsForLLMContext,
} from 'sentry/views/seerExplorer/utils/selectedProjectsForLLMContext';

import {FilterBarContainer, StyledPageFilterBar} from './styles';

const METRICS_GH_DISCUSSION_LINK =
  'https://github.com/getsentry/sentry/discussions/102275';

type OnboardingProps = {organization: Organization; project: Project};

function OnboardingPanel({
  project,
  children,
  isUnsupportedPlatform = false,
}: {
  children: React.ReactNode;
  project: Project;
  isUnsupportedPlatform?: boolean;
}) {
  return (
    <Panel>
      <PanelBody>
        <AuthTokenGeneratorProvider projectSlug={project?.slug}>
          <TabSelectionScope>
            <div>
              <Flex justify="between" gap="2xl" radius="md" padding="3xl">
                <Container flex={{zero: '1', xl: '0.65'}}>
                  <Title>{t('Measure what matters with Application Metrics')}</Title>
                  <SubTitle>
                    {t(
                      'Track application metrics with powerful aggregation and visualization capabilities. Application metrics will be connected to your errors, logs and spans enabling easier debugging'
                    )}
                  </SubTitle>
                  {isUnsupportedPlatform && <div>{children}</div>}
                </Container>
                <Container display={{zero: 'none', xl: 'block'}}>
                  <Image src={connectDotsImg} />
                </Container>
              </Flex>
              <Divider />
              <Body isUnsupportedPlatform={isUnsupportedPlatform}>
                {!isUnsupportedPlatform && <Setup>{children}</Setup>}
                <Preview isUnsupportedPlatform={isUnsupportedPlatform}>
                  <BodyTitle>{t('Preview a Sentry Application Metric')}</BodyTitle>
                  <Arcade
                    src="https://demo.arcade.software/wNDJOXTJw64xiuVi7Hp6?embed"
                    loading="lazy"
                    allowFullScreen
                  />
                </Preview>
              </Body>
            </div>
          </TabSelectionScope>
        </AuthTokenGeneratorProvider>
      </PanelBody>
    </Panel>
  );
}

const STEP_TITLES: Record<StepType, string> = {
  [StepType.INSTALL]: t('Install Sentry'),
  [StepType.CONFIGURE]: t('Configure Sentry'),
  [StepType.VERIFY]: t('Send Application Metrics and Verify'),
};

function Onboarding({organization, project}: OnboardingProps) {
  const theme = useTheme();
  const api = useApi();
  const [guidedStep, setGuidedStep] = useQueryState(
    'guidedStep',
    parseAsInteger.withOptions({history: 'push'})
  );
  const {isSelfHosted, urlPrefix} = useStore(
    ConfigStore,
    useShallow(state => ({isSelfHosted: state.isSelfHosted, urlPrefix: state.urlPrefix}))
  );
  const currentPlatform = project.platform
    ? platforms.find(p => p.id === project.platform)
    : undefined;

  const {isLoading, docs, dsn, projectKeyId} = useLoadGettingStarted({
    platform: currentPlatform || otherPlatform,
    orgSlug: organization.slug,
    projSlug: project.slug,
    productType: 'metrics',
  });

  const {isPending: isLoadingRegistry, data: registryData} =
    useSourcePackageRegistries(organization);

  const doesNotSupportMetrics = project.platform
    ? withoutMetricsSupport.has(project.platform)
    : false;

  const analyticsPlatform = currentPlatform?.id ?? project.platform ?? 'unknown';

  useEffect(() => {
    if (isLoading || !currentPlatform || !dsn || !projectKeyId) {
      return;
    }

    trackAnalytics('metrics.onboarding', {
      organization,
      platform: analyticsPlatform,
      supports_onboarding_checklist: !doesNotSupportMetrics,
    });
  }, [
    currentPlatform,
    isLoading,
    dsn,
    projectKeyId,
    organization,
    doesNotSupportMetrics,
    analyticsPlatform,
  ]);

  const metricsDocs = docs?.metricsOnboarding ?? docs?.onboarding;

  if (isLoading) {
    return <LoadingIndicator />;
  }

  // This will not be hit until `withoutMetricsSupport` is filled out.
  if (doesNotSupportMetrics) {
    return (
      <OnboardingPanel project={project}>
        <div>
          {tct(
            "Fiddlesticks. Application Metrics aren't available for your [platform] project yet, but we're definitely still working on it. Stay tuned.",
            {platform: currentPlatform?.name || project.slug}
          )}
        </div>
        <br />
        <div>
          <LinkButton
            size="sm"
            href={METRICS_GH_DISCUSSION_LINK}
            external
            onClick={() => {
              trackAnalytics('metrics.onboarding_platform_docs_viewed', {
                organization,
                platform: analyticsPlatform,
              });
            }}
          >
            {t('Join the discussion')}
          </LinkButton>
        </div>
      </OnboardingPanel>
    );
  }

  if (!currentPlatform || !metricsDocs || !dsn || !projectKeyId) {
    // This currently covers all non-supported platforms as `doesNotSupportMetrics` is empty.
    return (
      <OnboardingPanel project={project} isUnsupportedPlatform>
        <div>{t('Stay updated by joining the discussion!')}</div>
        <br />
        <div>
          <LinkButton
            size="sm"
            href={METRICS_GH_DISCUSSION_LINK}
            external
            onClick={() => {
              trackAnalytics('metrics.onboarding_platform_docs_viewed', {
                organization,
                platform: analyticsPlatform,
              });
            }}
          >
            {t('Join the discussion')}
          </LinkButton>
        </div>
      </OnboardingPanel>
    );
  }

  const docParams: DocsParams<any> = {
    api,
    projectKeyId,
    dsn,
    organization,
    platformKey: project.platform || 'other',
    project,
    isLogsSelected: false,
    isMetricsSelected: true,
    isFeedbackSelected: false,
    isPerformanceSelected: false,
    isProfilingSelected: false,
    isReplaySelected: false,
    sourcePackageRegistries: {isLoading: isLoadingRegistry, data: registryData},
    platformOptions: [ProductSolution.METRICS],
    feedbackOptions: {},
    urlPrefix,
    isSelfHosted,
  };

  const installSteps = metricsDocs.install(docParams);
  const configureSteps = metricsDocs.configure(docParams);
  const verifySteps = metricsDocs.verify(docParams);

  const steps = [...installSteps, ...configureSteps, ...verifySteps];

  return (
    <OnboardingPanel project={project}>
      <SetupTitle project={project} />
      <GuidedSteps
        initialStep={guidedStep ?? undefined}
        onStepChange={step => void setGuidedStep(step)}
      >
        {steps.map((step, index) => {
          const title = step.title ?? STEP_TITLES[step.type];
          return (
            <GuidedSteps.Step
              key={title}
              stepKey={title}
              title={title}
              trailingItems={
                index === 0 ? (
                  <OnboardingCopyMarkdownButton
                    borderless
                    steps={steps}
                    source="metrics_onboarding"
                  />
                ) : undefined
              }
            >
              <StepIndexProvider index={index}>
                <ContentBlocksRenderer
                  spacing={theme.space.md}
                  contentBlocks={step.content}
                />
              </StepIndexProvider>
              {index === steps.length - 1 ? (
                <GuidedSteps.ButtonWrapper>
                  <GuidedSteps.BackButton size="md" />
                </GuidedSteps.ButtonWrapper>
              ) : (
                <GuidedSteps.ButtonWrapper>
                  <GuidedSteps.BackButton size="md" />
                  <GuidedSteps.NextButton size="md" />
                </GuidedSteps.ButtonWrapper>
              )}
            </GuidedSteps.Step>
          );
        })}
      </GuidedSteps>
    </OnboardingPanel>
  );
}

const SubTitle = styled('div')`
  margin-bottom: ${p => p.theme.space.md};
`;

const Title = styled('div')`
  font-size: 26px;
  font-weight: ${p => p.theme.font.weight.sans.medium};
`;

const Setup = styled('div')`
  padding: ${p => p.theme.space['3xl']};

  &:after {
    content: '';
    position: absolute;
    right: 50%;
    top: 2.5%;
    height: 95%;
    border-right: 1px ${p => p.theme.tokens.border.primary} solid;
  }
`;

const Preview = styled('div')<{isUnsupportedPlatform?: boolean}>`
  padding: ${p => p.theme.space['3xl']};

  ${p =>
    p.isUnsupportedPlatform &&
    css`
      display: flex;
      flex-direction: column;
    `}
`;

const Body = styled('div')<{isUnsupportedPlatform?: boolean}>`
  display: grid;
  position: relative;
  grid-auto-columns: minmax(0, 1fr);
  grid-auto-flow: column;

  ${p =>
    p.isUnsupportedPlatform &&
    css`
      grid-auto-flow: row;
      grid-auto-columns: unset;
    `}

  h4 {
    margin-bottom: 0;
  }
`;

const Image = styled('img')`
  display: block;
  pointer-events: none;
  height: 120px;
  overflow: hidden;
`;

const Divider = styled('hr')`
  height: 1px;
  width: 95%;
  /* oxlint-disable-next-line @sentry/scraps/use-semantic-token */
  background: ${p => p.theme.tokens.border.primary};
  border: none;
  margin-top: 0;
  margin-bottom: 0;
`;

const Arcade = styled('iframe')`
  width: 653px;
  max-width: 100%;
  margin-top: ${p => p.theme.space['2xl']};
  height: 375px;
  border: 0;
`;

type MetricsTabOnboardingProps = {
  datePageFilterProps: DatePageFilterProps;
  organization: Organization;
  project: Project;
};

function MetricsTabOnboardingInner({
  datePageFilterProps,
  organization,
  project,
}: MetricsTabOnboardingProps) {
  const selectedProjects = useSelectedProjectsForLLMContext();

  useLLMContext({
    contextHint:
      'Sentry application metrics explorer page. Shows setup instructions because the selected projects have not sent any metrics yet. ' +
      'onboardingProject is the project the setup instructions are for. ' +
      'projectSelectionInstruction describes the page-filter project scope (explicit pins vs My/All Projects). ' +
      'When projectIds/projectSlugs are empty, that is expected for My/All Projects — follow projectSelectionInstruction.',
    onboardingProject: {slug: project.slug, platform: project.platform},
    ...toLLMContextProjectFields(selectedProjects),
  });

  return (
    <ExploreBodySearch>
      <Layout.Main width="full">
        <FilterBarContainer>
          <StyledPageFilterBar condensed>
            <ProjectPageFilter />
            <EnvironmentPageFilter />
            <DatePageFilter {...datePageFilterProps} />
          </StyledPageFilterBar>
        </FilterBarContainer>
        <Onboarding project={project} organization={organization} />
      </Layout.Main>
    </ExploreBodySearch>
  );
}

export const MetricsTabOnboarding = registerLLMContext(
  'metrics-explorer',
  MetricsTabOnboardingInner
);
