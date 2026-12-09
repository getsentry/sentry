import styled from '@emotion/styled';
import {useStore} from 'zustand';
import {useShallow} from 'zustand/react/shallow';

import agentTracingEmptyStateImg from 'sentry-images/spot/agent-tracing-empty-state.svg';

import {Button, LinkButton} from '@sentry/scraps/button';
import {Image} from '@sentry/scraps/image';
import {Container, Flex, Stack} from '@sentry/scraps/layout';
import {ExternalLink} from '@sentry/scraps/link';
import {Text} from '@sentry/scraps/text';

import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import type {
  DocsParams,
  OnboardingConfig,
  OnboardingStep,
} from 'sentry/components/onboarding/gettingStartedDoc/types';
import {DocsPageLocation} from 'sentry/components/onboarding/gettingStartedDoc/types';
import {useSourcePackageRegistries} from 'sentry/components/onboarding/gettingStartedDoc/useSourcePackageRegistries';
import {useLoadGettingStarted} from 'sentry/components/onboarding/gettingStartedDoc/utils/useLoadGettingStarted';
import {PlatformOptionDropdown} from 'sentry/components/onboarding/platformOptionDropdown';
import {ManualSetupSteps} from 'sentry/components/productEmptyState/manualSetupSteps';
import {ProductEmptyState} from 'sentry/components/productEmptyState/productEmptyState';
import {agentMonitoringPlatforms} from 'sentry/data/platformCategories';
import {otherPlatform, allPlatforms as platforms} from 'sentry/data/platforms';
import {t, tct} from 'sentry/locale';
import {ConfigStore} from 'sentry/stores/configStore';
import type {PlatformIntegration, Project, ProjectKey} from 'sentry/types/project';
import {useApi} from 'sentry/utils/useApi';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useProjects} from 'sentry/utils/useProjects';
import {
  PulsingIndicator,
  useOnboardingProject,
  useSpanWaiter,
} from 'sentry/views/insights/pages/onboardingUtils';

import {
  AI_AGENTS_GETTING_STARTED_DOCS_LINK,
  AI_INSTRUMENTATION_DOCS_LINKS,
} from './utils/docsLinks';
import {getHasAiSpansFilter} from './utils/query';
import {Referrer} from './utils/referrers';
import {useAgentOnboardingOptions} from './utils/useAgentOnboardingOptions';

const AGENT_MONITORING_BENEFITS = [
  t('Track token usage, costs, and latency across all your LLM calls'),
  t('Follow agent conversations, tool calls, and decisions step by step'),
  t('Debug failed requests and slow prompts with detailed traces'),
];

export const AGENT_MONITORING_AGENT_STEPS = [
  t('Install or update the Sentry SDK with tracing'),
  t('Add the integration for your AI library or agent framework'),
  t('Run an agent call and check its traces in Sentry'),
];

function FirstAgentEventFooter({project}: {project: Project}) {
  const spanRequest = useSpanWaiter({
    project,
    search: getHasAiSpansFilter(),
    referrer: Referrer.ONBOARDING,
  });
  const {reloadProjects, fetching} = useProjects();
  const hasEvents = Boolean(spanRequest.data?.length);

  if (!hasEvents) {
    return (
      <Flex align="center" gap="md">
        <Text size="md" variant="accent">
          {t("Waiting for this project's first agent events")}
        </Text>
        <PulsingIndicator />
      </Flex>
    );
  }

  return (
    <Flex align="center" justify="between" gap="md">
      <Text size="md" variant="success">
        {t("We've received this project's first agent events!")}
      </Text>
      <Button variant="primary" busy={fetching} onClick={reloadProjects}>
        {t('View Agent Monitoring')}
      </Button>
    </Flex>
  );
}

function DocsFallback({children, href}: {children: React.ReactNode; href: string}) {
  return (
    <Stack gap="md">
      <Text>{children}</Text>
      <div>
        <LinkButton size="sm" href={href} external>
          {t('Go to Documentation')}
        </LinkButton>
      </div>
    </Stack>
  );
}

export interface AgentSetupStepsParams {
  docParams: DocsParams<any>;
  docs: OnboardingConfig;
  isPhpPlatform: boolean;
  isPythonPlatform: boolean;
  selectedIntegration: string | undefined;
}

function getAgentMonitoringSteps({docs, docParams}: AgentSetupStepsParams) {
  return [
    ...(docs.install?.(docParams) || []),
    ...(docs.configure?.(docParams) || []),
    ...(docs.verify?.(docParams) || []),
  ];
}

interface AgentMonitoringManualSetupProps {
  agentMonitoringDocs: OnboardingConfig | undefined;
  currentPlatform: PlatformIntegration | undefined;
  dsn: ProjectKey['dsn'] | undefined;
  project: Project;
  projectKeyId: string | undefined;
  getSteps?: (params: AgentSetupStepsParams) => OnboardingStep[];
  /**
   * Shows a note on setting a conversation ID. Turn it off when the steps
   * already cover conversation IDs.
   */
  showConversationsNote?: boolean;
}

export function AgentMonitoringManualSetup({
  agentMonitoringDocs,
  currentPlatform,
  dsn,
  getSteps = getAgentMonitoringSteps,
  project,
  projectKeyId,
  showConversationsNote = true,
}: AgentMonitoringManualSetupProps) {
  const api = useApi();
  const organization = useOrganization();
  const {isSelfHosted, urlPrefix} = useStore(
    ConfigStore,
    useShallow(state => ({isSelfHosted: state.isSelfHosted, urlPrefix: state.urlPrefix}))
  );
  const {
    deploymentTarget,
    integrationDeploymentTarget,
    isPhpPlatform,
    isPythonPlatform,
    platformOptions,
    projectAgentIntegration,
    selectedPlatformOptions,
    showPlatformOptions,
  } = useAgentOnboardingOptions({
    platform: project.platform,
    platformInfo: currentPlatform,
  });
  const {isPending: isLoadingRegistry, data: registryData} =
    useSourcePackageRegistries(organization);

  if (!agentMonitoringPlatforms.has(project.platform!)) {
    return (
      <DocsFallback
        href={
          project.platform?.startsWith('javascript')
            ? `${AI_INSTRUMENTATION_DOCS_LINKS.javascript}manual-instrumentation/`
            : `${AI_INSTRUMENTATION_DOCS_LINKS.python}manual-instrumentation/`
        }
      >
        {tct(
          'Auto instrumentation of AI Agents is not available for your [platform] project. You can manually instrument your agents using the Sentry SDK tracing API.',
          {platform: currentPlatform?.name || project.slug}
        )}
      </DocsFallback>
    );
  }

  if (!agentMonitoringDocs || !dsn || !projectKeyId) {
    return (
      <DocsFallback href={AI_AGENTS_GETTING_STARTED_DOCS_LINK}>
        {tct(
          "The agent monitoring setup steps aren't available for your [project] project yet. Read the docs to set up the Sentry SDK.",
          {project: project.slug}
        )}
      </DocsFallback>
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
    isFeedbackSelected: false,
    isMetricsSelected: false,
    isPerformanceSelected: true,
    isProfilingSelected: false,
    isReplaySelected: false,
    sourcePackageRegistries: {isLoading: isLoadingRegistry, data: registryData},
    platformOptions: {...selectedPlatformOptions, deploymentTarget},
    docsLocation: DocsPageLocation.PROFILING_PAGE,
    urlPrefix,
    isSelfHosted,
  };

  const introduction = agentMonitoringDocs.introduction?.(docParams);

  const steps = getSteps({
    docParams,
    docs: agentMonitoringDocs,
    isPhpPlatform,
    isPythonPlatform,
    selectedIntegration: selectedPlatformOptions.integration,
  }).filter(s => !s.collapsible);

  return (
    <Stack gap="xl">
      {showPlatformOptions && (
        <Flex align="center" gap="md" wrap="wrap">
          <PlatformOptionDropdown
            platformOptions={platformOptions}
            // Framework projects only render the runtime selector, which then
            // directly follows "with".
            connectors={projectAgentIntegration ? undefined : {deploymentTarget: t('on')}}
            lockedValues={
              integrationDeploymentTarget
                ? {deploymentTarget: integrationDeploymentTarget}
                : undefined
            }
          />
        </Flex>
      )}
      {introduction && <DescriptionWrapper>{introduction}</DescriptionWrapper>}
      {showConversationsNote && !projectAgentIntegration && (
        <DescriptionWrapper>
          <p>
            {tct(
              'To use [link:Conversations], set a conversation ID for each chat. Sentry uses the [code:gen_ai.conversation.id] attribute to group related AI spans.',
              {
                code: <code />,
                link: (
                  <ExternalLink href="https://docs.sentry.io/product/agents/conversations/" />
                ),
              }
            )}
          </p>
        </DescriptionWrapper>
      )}
      <ManualSetupSteps
        // Remount when the integration or runtime changes so the steps don't
        // carry over stale per-step state from the previous selection.
        key={`${selectedPlatformOptions.integration}-${deploymentTarget}`}
        project={project}
        steps={steps}
      />
    </Stack>
  );
}

export function Onboarding() {
  const project = useOnboardingProject();
  const organization = useOrganization();

  const currentPlatform = project?.platform
    ? platforms.find(p => p.id === project.platform)
    : undefined;

  const {isLoading, docs, dsn, projectKeyId} = useLoadGettingStarted({
    platform: currentPlatform || otherPlatform,
    orgSlug: organization.slug,
    projSlug: project?.slug,
  });

  if (!project) {
    return <div>{t('No project found')}</div>;
  }

  if (isLoading) {
    return <LoadingIndicator />;
  }

  return (
    <ProductEmptyState
      title={t('Agent Monitoring in Sentry')}
      benefits={AGENT_MONITORING_BENEFITS}
      media={
        <Container pointerEvents="none">
          <Image src={agentTracingEmptyStateImg} alt="" height="180px" width="auto" />
        </Container>
      }
      agentSteps={AGENT_MONITORING_AGENT_STEPS}
      product="agent_monitoring"
      productName={t('Agent Monitoring')}
      project={project}
      feedbackSource="agent-monitoring-onboarding"
      manualSetup={
        <AgentMonitoringManualSetup
          agentMonitoringDocs={docs?.agentMonitoringOnboarding}
          currentPlatform={currentPlatform}
          dsn={dsn}
          project={project}
          projectKeyId={projectKeyId}
        />
      }
      footer={<FirstAgentEventFooter project={project} />}
    />
  );
}

const DescriptionWrapper = styled('div')`
  /* The introduction renders nothing when the SDK is up to date. */
  &:empty {
    display: none;
  }

  code:not([class*='language-']) {
    color: ${p => p.theme.colors.pink500};
  }

  && > * {
    margin: 0;
    &:not(:last-child) {
      margin-bottom: ${p => p.theme.space.md};
    }
  }
`;
