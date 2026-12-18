import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {getSelectedProjectList} from 'sentry/utils/project/useSelectedProjectsHaveField';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useProjects} from 'sentry/utils/useProjects';
import {getPrebuiltDashboardConfig} from 'sentry/views/dashboards/utils/prebuiltConfigs';
import {PrebuiltDashboardId} from 'sentry/views/dashboards/utils/prebuiltDashboardId';
import * as ModuleLayout from 'sentry/views/insights/common/components/moduleLayout';
import {ModulesOnboardingPanel} from 'sentry/views/insights/common/components/modulesOnboarding';
import {useHasFirstSpan} from 'sentry/views/insights/common/queries/useHasFirstSpan';
import {useOnboardingProject} from 'sentry/views/insights/common/queries/useOnboardingProject';
import {
  AgentTracingEmptyState,
  type AgentDashboardSurface,
} from 'sentry/views/insights/pages/agents/agentTracingEmptyState';
import {useHasAgentSpans} from 'sentry/views/insights/pages/agents/hooks/useHasAgentSpans';
import {Onboarding as AgentOnboarding} from 'sentry/views/insights/pages/agents/onboarding';
import {useAgentTracingOnboardingVariant} from 'sentry/views/insights/pages/agents/useAgentTracingOnboardingVariant';
import {ElixirRuntimeMetricsOnboarding} from 'sentry/views/insights/pages/elixirRuntime/onboarding';
import {Onboarding as MCPOnboarding} from 'sentry/views/insights/pages/mcp/onboarding';
import {NodeRuntimeMetricsOnboarding} from 'sentry/views/insights/pages/nodeRuntime/onboarding';
import {useOnboardingProject as useAgentOnboardingProject} from 'sentry/views/insights/pages/onboardingUtils';
import {ModuleName} from 'sentry/views/insights/types';
import {LegacyOnboarding} from 'sentry/views/performance/onboarding';
import {useLLMContext} from 'sentry/views/seerExplorer/contexts/llmContext';
import {registerLLMContext} from 'sentry/views/seerExplorer/contexts/registerLLMContext';
import {
  toLLMContextProjectFields,
  useSelectedProjectsForLLMContext,
} from 'sentry/views/seerExplorer/utils/selectedProjectsForLLMContext';

import {GenericOnboarding} from './genericOnboarding';

interface PrebuiltDashboardOnboardingGateProps {
  children: React.ReactNode;
  prebuiltId?: PrebuiltDashboardId;
}

export function PrebuiltDashboardOnboardingGate({
  prebuiltId,
  children,
}: PrebuiltDashboardOnboardingGateProps) {
  const organization = useOrganization();
  const {projects} = useProjects();
  const pageFilters = usePageFilters();

  const prebuiltDashboard = prebuiltId
    ? getPrebuiltDashboardConfig(prebuiltId, organization)
    : undefined;
  const onboarding = prebuiltDashboard?.onboarding;

  const moduleName =
    onboarding?.type === 'module' ? onboarding.moduleName : ModuleName.OTHER;

  // First project that doesn't have any span data at all
  const onboardingProject = useOnboardingProject();
  const hasAnySpanData = !onboardingProject;

  // Whether the selected projects have span of the required type
  const hasFirstSpan = useHasFirstSpan(moduleName);

  if (!onboarding) {
    return children;
  }

  const selectedProjects = getSelectedProjectList(
    pageFilters.selection.projects,
    projects
  );

  // If the dashboard uses module-specific onboarding, check whether
  // module-specific data is available
  if (onboarding.type === 'module') {
    if (
      onboarding.requiredProjectFlags?.some(flag => selectedProjects.some(p => p[flag]))
    ) {
      return children;
    }

    if (!hasAnySpanData) {
      return (
        <DashboardOnboarding title={prebuiltDashboard?.title}>
          <ModuleLayout.Full>
            <LegacyOnboarding organization={organization} project={onboardingProject} />
          </ModuleLayout.Full>
        </DashboardOnboarding>
      );
    }

    if (!hasFirstSpan) {
      return (
        <DashboardOnboarding title={prebuiltDashboard?.title}>
          <ModuleLayout.Full>
            <ModulesOnboardingPanel moduleName={onboarding.moduleName} />
          </ModuleLayout.Full>
        </DashboardOnboarding>
      );
    }

    return children;
  }

  if (onboarding.type === 'custom' && onboarding.componentId === 'agent-monitoring') {
    return (
      <AgentDashboardOnboardingGate
        title={prebuiltDashboard?.title}
        surface={getAgentTracingSurface(prebuiltId)}
      >
        {children}
      </AgentDashboardOnboardingGate>
    );
  }

  const hasData = onboarding.requiredProjectFlags.some(flag =>
    selectedProjects.some(p => p[flag])
  );

  if (hasData) {
    return children;
  }

  if (onboarding.type === 'custom') {
    if (onboarding.componentId === 'node-runtime-metrics') {
      return (
        <DashboardOnboarding title={prebuiltDashboard?.title}>
          <NodeRuntimeMetricsOnboarding />
        </DashboardOnboarding>
      );
    }

    if (onboarding.componentId === 'elixir-runtime-metrics') {
      return (
        <DashboardOnboarding title={prebuiltDashboard?.title}>
          <ElixirRuntimeMetricsOnboarding />
        </DashboardOnboarding>
      );
    }

    return (
      <DashboardOnboarding title={prebuiltDashboard?.title}>
        <MCPOnboarding />
      </DashboardOnboarding>
    );
  }

  return (
    <DashboardOnboarding title={prebuiltDashboard?.title}>
      <GenericOnboarding heading={onboarding.description} />
    </DashboardOnboarding>
  );
}

function getAgentTracingSurface(
  prebuiltId: PrebuiltDashboardId | undefined
): AgentDashboardSurface {
  switch (prebuiltId) {
    case PrebuiltDashboardId.AI_AGENTS_MODELS:
      return 'models';
    case PrebuiltDashboardId.AI_AGENTS_TOOLS:
      return 'tools';
    default:
      return 'overview';
  }
}

function AgentDashboardOnboardingGate({
  children,
  surface,
  title,
}: {
  children: React.ReactNode;
  surface: AgentDashboardSurface;
  title: string | undefined;
}) {
  const {hasAgenticSpans, isLoading, isError, refetch} = useHasAgentSpans();

  if (isLoading) {
    return <LoadingIndicator />;
  }

  // A failed availability check is not evidence that instrumentation is missing.
  if (hasAgenticSpans || isError) {
    return children;
  }

  return (
    <DashboardOnboarding title={title}>
      <AgentTracingOnboarding surface={surface} onReceived={refetch} />
    </DashboardOnboarding>
  );
}

function AgentTracingOnboarding({
  onReceived,
  surface,
}: {
  onReceived: () => void;
  surface: AgentDashboardSurface;
}) {
  const project = useAgentOnboardingProject();
  const variant = useAgentTracingOnboardingVariant({page: 'agents', project});
  return variant === 'agent_handoff' ? (
    <AgentTracingEmptyState surface={surface} onReceived={onReceived} />
  ) : (
    <AgentOnboarding />
  );
}

function DashboardOnboardingInner({
  children,
  title,
}: {
  children: React.ReactNode;
  title: string | undefined;
}) {
  const selectedProjects = useSelectedProjectsForLLMContext();

  useLLMContext({
    contextHint:
      'Sentry prebuilt dashboard. Shows setup instructions instead of widgets because the selected projects have not sent the data this dashboard needs yet. ' +
      'projectSelectionInstruction describes the page-filter project scope (explicit pins vs My/All Projects). ' +
      'When projectIds/projectSlugs are empty, that is expected for My/All Projects — follow projectSelectionInstruction.',
    title,
    ...toLLMContextProjectFields(selectedProjects),
  });

  return children;
}

const DashboardOnboarding = registerLLMContext('dashboard', DashboardOnboardingInner);
