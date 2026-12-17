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
import {Referrer as ConversationsReferrer} from 'sentry/views/explore/conversations/utils/referrers';
import {
  PulsingIndicator,
  useOnboardingProject,
  useSpanWaiter,
} from 'sentry/views/insights/pages/onboardingUtils';

import {
  getAgentTracingSetupSteps,
  getConversationSetupSteps,
} from './utils/agentSetupSteps';
import {
  AI_AGENTS_GETTING_STARTED_DOCS_LINK,
  AI_INSTRUMENTATION_DOCS_LINKS,
  getUnsupportedPlatformAgentTracingDocs,
} from './utils/docsLinks';
import {getHasAiSpansFilter} from './utils/query';
import {Referrer} from './utils/referrers';
import {useAgentOnboardingOptions} from './utils/useAgentOnboardingOptions';

export type AgentDashboardSurface = 'overview' | 'models' | 'tools';
type AgentTracingSurface = AgentDashboardSurface | 'conversations';

interface SurfaceHeader {
  benefits: string[];
  title: string;
}

const SURFACE_HEADERS: Record<AgentTracingSurface, SurfaceHeader> = {
  overview: {
    title: t('See What Your AI Agents Are Doing'),
    benefits: [
      t('Track agent runs, LLM calls, and tool calls over time'),
      t('Watch token usage, estimated cost, and duration across your agents'),
      t('Open any agent trace to debug failed or slow runs'),
    ],
  },
  models: {
    title: t('Compare the Models Behind Your Agents'),
    benefits: [
      t('Compare estimated cost and token usage for each model'),
      t('Break token usage down into input, cached, output, and reasoning tokens'),
      t('Spot the models that error or respond slowly'),
    ],
  },
  tools: {
    title: t('See How Your Agents Use Tools'),
    benefits: [
      t('Track how often your agents call each tool'),
      t('Find the tools that fail most often'),
      t('Compare tool durations to find the slow ones'),
    ],
  },
  conversations: {
    title: t('See Exactly What Your Agent Said'),
    benefits: [
      t('Follow the full thread of messages between users and agents'),
      t('Inspect tool calls, handoffs, and model responses in context'),
      t('Pinpoint where conversations went wrong with detailed traces'),
    ],
  },
};

const AGENT_TRACING_AGENT_STEPS = [
  t('Install or update the Sentry CLI'),
  t('Update the SDK and add the integration for your AI library or agent framework'),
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
        {t('View Agent Tracing')}
      </Button>
    </Flex>
  );
}

function FirstConversationFooter({
  project,
  onDismiss,
}: {
  onDismiss: () => void;
  project: Project;
}) {
  const spanRequest = useSpanWaiter({
    project,
    search: 'has:gen_ai.conversation.id',
    referrer: ConversationsReferrer.ONBOARDING,
  });
  const hasEvents = Boolean(spanRequest.data?.length);

  if (!hasEvents) {
    return (
      <Flex align="center" gap="md">
        <Text size="md" variant="accent">
          {t("Waiting for this project's first conversation")}
        </Text>
        <PulsingIndicator />
      </Flex>
    );
  }

  return (
    <Flex align="center" justify="between" gap="md">
      <Text size="md" variant="success">
        {t("We've received this project's first conversation!")}
      </Text>
      <Button
        variant="primary"
        analyticsEventKey="conversations.onboarding.interaction"
        analyticsEventName="Conversations: Onboarding Interaction"
        analyticsParams={{action: 'view_conversations'}}
        onClick={onDismiss}
      >
        {t('View Conversations')}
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

interface ManualInstrumentationDocsProps {
  currentPlatform: PlatformIntegration | undefined;
  project: Project;
}

function ManualInstrumentationDocs({
  project,
  currentPlatform,
}: ManualInstrumentationDocsProps) {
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

// A project with no platform still gets the agent prompt, because the agent
// works out the platform from the code.
function isUnsupportedAgentTracingPlatform(platform: Project['platform']): boolean {
  return !!platform && platform !== 'other' && !agentMonitoringPlatforms.has(platform);
}

function UnsupportedPlatformSetup({
  currentPlatform,
  project,
}: ManualInstrumentationDocsProps) {
  const platformName = currentPlatform?.name ?? project.platform;
  const docsLinks = getUnsupportedPlatformAgentTracingDocs(project.platform ?? '');

  if (docsLinks.length === 0) {
    return (
      <Text as="p">
        {tct(
          "Agent tracing isn't available for [platform] projects yet. We're working on bringing it to more platforms.",
          {platform: platformName}
        )}
      </Text>
    );
  }

  return (
    <Stack gap="md">
      <Text as="p">
        {tct(
          'Agent tracing has no guided setup for [platform] projects yet. Follow these docs to instrument your agents:',
          {platform: platformName}
        )}
      </Text>
      <Stack as="ul" gap="sm" margin="0" padding="0 0 0 xl">
        {docsLinks.map(link => (
          <li key={link.href}>
            <ExternalLink href={link.href}>{link.title}</ExternalLink>
          </li>
        ))}
      </Stack>
    </Stack>
  );
}

interface AgentTracingManualSetupProps {
  agentMonitoringDocs: OnboardingConfig | undefined;
  currentPlatform: PlatformIntegration | undefined;
  dsn: ProjectKey['dsn'] | undefined;
  project: Project;
  projectKeyId: string | undefined;
  /**
   * Without the conversation steps, the setup notes how to turn on
   * Conversations instead.
   */
  withConversationSteps: boolean;
}

function AgentTracingManualSetup({
  agentMonitoringDocs,
  currentPlatform,
  dsn,
  project,
  projectKeyId,
  withConversationSteps,
}: AgentTracingManualSetupProps) {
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
      <ManualInstrumentationDocs project={project} currentPlatform={currentPlatform} />
    );
  }

  if (!agentMonitoringDocs || !dsn || !projectKeyId) {
    return (
      <DocsFallback href={AI_AGENTS_GETTING_STARTED_DOCS_LINK}>
        {tct(
          "The agent tracing setup steps aren't available for your [project] project yet. Read the docs to set up the Sentry SDK.",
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

  const getSteps = withConversationSteps
    ? getConversationSetupSteps
    : getAgentTracingSetupSteps;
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
      {introduction && <IntroductionWrapper>{introduction}</IntroductionWrapper>}
      {!withConversationSteps && !projectAgentIntegration && (
        <Text as="p">
          {tct(
            'To use [link:Conversations], set a conversation ID for each chat. Sentry uses the [code:gen_ai.conversation.id] attribute to group related AI spans.',
            {
              code: <code />,
              link: (
                <ExternalLink href="https://docs.sentry.io/product/agents/conversations/" />
              ),
            }
          )}
        </Text>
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

type AgentTracingEmptyStateProps =
  | {surface: AgentDashboardSurface}
  | {onDismiss: () => void; surface: 'conversations'};

export function AgentTracingEmptyState(props: AgentTracingEmptyStateProps) {
  const project = useOnboardingProject();
  const organization = useOrganization();
  const isConversations = props.surface === 'conversations';
  const header = SURFACE_HEADERS[props.surface];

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

  const isUnsupportedPlatform = isUnsupportedAgentTracingPlatform(project.platform);
  const canSendData =
    !isUnsupportedPlatform ||
    getUnsupportedPlatformAgentTracingDocs(project.platform ?? '').length > 0;

  if (isLoading && !isUnsupportedPlatform) {
    return <LoadingIndicator />;
  }

  return (
    <ProductEmptyState
      title={header.title}
      benefits={header.benefits}
      media={
        <Container pointerEvents="none">
          <Image src={agentTracingEmptyStateImg} alt="" height="180px" width="auto" />
        </Container>
      }
      agentSteps={AGENT_TRACING_AGENT_STEPS}
      product="agent_tracing"
      productName={t('Agent Tracing')}
      project={project}
      feedbackSource={
        isConversations ? 'conversations-onboarding' : 'agent-tracing-onboarding'
      }
      manualOnly={isUnsupportedPlatform}
      manualSetup={
        isUnsupportedPlatform ? (
          <UnsupportedPlatformSetup project={project} currentPlatform={currentPlatform} />
        ) : (
          <AgentTracingManualSetup
            agentMonitoringDocs={docs?.agentMonitoringOnboarding}
            currentPlatform={currentPlatform}
            dsn={dsn}
            project={project}
            projectKeyId={projectKeyId}
            withConversationSteps={isConversations}
          />
        )
      }
      footer={
        canSendData ? (
          props.surface === 'conversations' ? (
            <FirstConversationFooter project={project} onDismiss={props.onDismiss} />
          ) : (
            <FirstAgentEventFooter project={project} />
          )
        ) : undefined
      }
    />
  );
}

const IntroductionWrapper = styled('div')`
  /* The introduction renders nothing when the SDK is up to date. */
  &:empty {
    display: none;
  }
`;
