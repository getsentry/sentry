import {useEffect, useEffectEvent} from 'react';
import {useStore} from 'zustand';
import {useShallow} from 'zustand/react/shallow';

import agentTracingEmptyStateImg from 'sentry-images/spot/agent-tracing-empty-state.svg';

import {LinkButton} from '@sentry/scraps/button';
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
import {Referrer as ConversationsReferrer} from 'sentry/views/explore/conversations/utils/referrers';
import {
  PulsingIndicator,
  useOnboardingProject,
  useSpanWaiter,
} from 'sentry/views/insights/pages/onboardingUtils';

import {getAgentTracingSetupSteps, getConversationSteps} from './utils/agentSetupSteps';
import {
  AI_AGENTS_GETTING_STARTED_DOCS_LINK,
  AI_CONVERSATIONS_DOCS_LINK,
  getUnsupportedPlatformAgentTracingDocs,
  type AgentTracingDocsLink,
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

interface FirstEventFooterProps {
  onReceived: () => void;
  project: Project;
  /**
   * Waits for the first agent span, or with `conversation`, for the first span
   * that belongs to a conversation.
   */
  waitFor: 'agent_events' | 'conversation';
}

function FirstEventFooter({onReceived, project, waitFor}: FirstEventFooterProps) {
  const isConversation = waitFor === 'conversation';
  const spanRequest = useSpanWaiter({
    project,
    search: isConversation ? 'has:gen_ai.conversation.id' : getHasAiSpansFilter(),
    referrer: isConversation ? ConversationsReferrer.ONBOARDING : Referrer.ONBOARDING,
  });
  const hasEvents = Boolean(spanRequest.data?.length);

  // The page shows the data as soon as it knows about it, like tracing does.
  const notifyReceived = useEffectEvent(onReceived);
  useEffect(() => {
    if (hasEvents) {
      notifyReceived();
    }
  }, [hasEvents]);

  if (hasEvents) {
    return (
      <Text size="md" variant="success">
        {'🎉 '}
        {isConversation
          ? t("We've received this project's first conversation!")
          : t("We've received this project's first agent events!")}
      </Text>
    );
  }

  return (
    <Flex align="center" gap="md">
      <Text size="md" variant="promotion">
        {isConversation
          ? t("Waiting for this project's first conversation")
          : t("Waiting for this project's first agent events")}
      </Text>
      <PulsingIndicator />
    </Flex>
  );
}

function DocsFallback({children, href}: {children: React.ReactNode; href: string}) {
  return (
    <Stack gap="md">
      <Text>{children}</Text>
      <Container>
        <LinkButton size="sm" href={href} external>
          {t('Go to Documentation')}
        </LinkButton>
      </Container>
    </Stack>
  );
}

interface PlatformProps {
  currentPlatform: PlatformIntegration | undefined;
  project: Project;
}

// A project with no platform still gets the agent prompt, because the agent
// works out the platform from the code.
function isUnsupportedAgentTracingPlatform(platform: Project['platform']): boolean {
  return !!platform && platform !== 'other' && !agentMonitoringPlatforms.has(platform);
}

function UnsupportedPlatformSetup({
  currentPlatform,
  docsLinks,
  project,
}: PlatformProps & {docsLinks: AgentTracingDocsLink[]}) {
  const platformName = currentPlatform?.name ?? project.platform;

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
          <Container as="li" key={link.href}>
            <ExternalLink href={link.href}>{link.title}</ExternalLink>
          </Container>
        ))}
      </Stack>
    </Stack>
  );
}

function ConversationDocsNote() {
  return (
    <Text as="p">
      {tct(
        'To see conversations, set a conversation ID on your agent spans. Sentry groups the spans that share a [code:gen_ai.conversation.id] into one conversation. [link:Read the Conversations docs]',
        {code: <code />, link: <ExternalLink href={AI_CONVERSATIONS_DOCS_LINK} />}
      )}
    </Text>
  );
}

interface AgentTracingManualSetupProps {
  agentMonitoringDocs: OnboardingConfig | undefined;
  currentPlatform: PlatformIntegration | undefined;
  dsn: ProjectKey['dsn'] | undefined;
  project: Project;
  projectKeyId: string | undefined;
  /**
   * `conversation` shows only the steps that turn the project's agent spans
   * into conversations.
   */
  steps: 'agent_tracing' | 'conversation';
}

function AgentTracingManualSetup({
  agentMonitoringDocs,
  currentPlatform,
  dsn,
  project,
  projectKeyId,
  steps: stepsKind,
}: AgentTracingManualSetupProps) {
  const isConversation = stepsKind === 'conversation';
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

  const hasSetupSteps = agentMonitoringPlatforms.has(project.platform!);

  if (
    isConversation &&
    (!hasSetupSteps || !agentMonitoringDocs || !dsn || !projectKeyId)
  ) {
    return <ConversationDocsNote />;
  }

  // Only projects with no platform, or `other`, get here without setup steps.
  if (!hasSetupSteps) {
    return (
      <Text as="p">
        {t(
          "The manual setup steps depend on the project's platform, which isn't set for this project. Your coding agent can still set it up from your code."
        )}
      </Text>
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

  const getSteps = isConversation ? getConversationSteps : getAgentTracingSetupSteps;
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
      {introduction}
      {isConversation && (
        <Text as="p">
          {t(
            'Your agents already send traces. Set a conversation ID for each chat, so Sentry can group its spans into a conversation.'
          )}
        </Text>
      )}
      {!isConversation && !projectAgentIntegration && (
        <Text as="p">
          {tct(
            'To use [link:Conversations], set a conversation ID for each chat. Sentry uses the [code:gen_ai.conversation.id] attribute to group related AI spans.',
            {code: <code />, link: <ExternalLink href={AI_CONVERSATIONS_DOCS_LINK} />}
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

interface AgentTracingEmptyStateProps {
  /**
   * Called once the project's first agent events, or with `conversation`, its
   * first conversation, can be queried, so the page can show them.
   */
  onReceived: () => void;
  surface: AgentTracingSurface;
  /**
   * `conversation` is for a project that already sends agent spans, but no
   * conversations: it only asks for a conversation ID.
   */
  setup?: 'agent_tracing' | 'conversation';
}

export function AgentTracingEmptyState({
  onReceived,
  setup = 'agent_tracing',
  surface,
}: AgentTracingEmptyStateProps) {
  const project = useOnboardingProject();
  const organization = useOrganization();
  const header = SURFACE_HEADERS[surface];
  const isConversation = setup === 'conversation';

  const currentPlatform = project?.platform
    ? platforms.find(p => p.id === project.platform)
    : undefined;

  const {isLoading, docs, dsn, projectKeyId} = useLoadGettingStarted({
    platform: currentPlatform || otherPlatform,
    orgSlug: organization.slug,
    projSlug: project?.slug,
  });

  if (!project) {
    return <Text as="p">{t('No project found')}</Text>;
  }

  const isUnsupportedPlatform =
    !isConversation && isUnsupportedAgentTracingPlatform(project.platform);
  const unsupportedPlatformDocs = isUnsupportedPlatform
    ? getUnsupportedPlatformAgentTracingDocs(project.platform ?? '')
    : [];
  // Platforms without docs can't send agent spans, so there is nothing to wait for.
  const canSendData = !isUnsupportedPlatform || unsupportedPlatformDocs.length > 0;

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
      productName={isConversation ? t('Conversations') : t('Agent Tracing')}
      project={project}
      feedbackSource={
        surface === 'conversations'
          ? 'conversations-onboarding'
          : 'agent-tracing-onboarding'
      }
      // The copied prompt only sets up agent tracing, not conversations.
      manualOnly={isUnsupportedPlatform || isConversation}
      manualSetup={
        isUnsupportedPlatform ? (
          <UnsupportedPlatformSetup
            currentPlatform={currentPlatform}
            docsLinks={unsupportedPlatformDocs}
            project={project}
          />
        ) : (
          <AgentTracingManualSetup
            agentMonitoringDocs={docs?.agentMonitoringOnboarding}
            currentPlatform={currentPlatform}
            dsn={dsn}
            project={project}
            projectKeyId={projectKeyId}
            steps={setup}
          />
        )
      }
      footer={
        canSendData ? (
          <FirstEventFooter
            onReceived={onReceived}
            project={project}
            waitFor={isConversation ? 'conversation' : 'agent_events'}
          />
        ) : undefined
      }
    />
  );
}
