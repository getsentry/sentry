import {lazy, useMemo} from 'react';
import {IconSeer} from '@sentry/icons/seer';
import {useQuery} from '@tanstack/react-query';

import {Flex} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {getAutofixRunId} from 'sentry/components/events/autofix/autofixRunId';
import {
  explorerAutofixApiOptions,
  getAutofixArtifactFromSection,
  getOrderedAutofixSections,
  isCodeChangesArtifact,
  isCodingAgentsSection,
  isPullRequestsSection,
  isRootCauseSection,
  isSingleRunAutofix,
  isSolutionSection,
  useExplorerAutofix,
} from 'sentry/components/events/autofix/useExplorerAutofix';
import {
  AutofixSetupCard,
  useAutofixSetupStep,
} from 'sentry/components/events/autofix/v3/autofixSetupCard';
import {AutofixStartCard} from 'sentry/components/events/autofix/v3/autofixStartCard';
import {useAutoTriggerAutofix} from 'sentry/components/events/autofix/v3/useAutoTriggerAutofix';
import {useIsSingleRunChatOpen} from 'sentry/components/events/autofix/v3/useToggleSingleRunChat';
import {artifactToMarkdown} from 'sentry/components/events/autofix/v3/utils';
import {LazyLoad} from 'sentry/components/lazyLoad';
import {OverrideOrDefault} from 'sentry/components/overrideOrDefault';
import {Placeholder} from 'sentry/components/placeholder';
import {t} from 'sentry/locale';
import type {Group} from 'sentry/types/group';
import type {Project} from 'sentry/types/project';
import {getConfigForIssueType} from 'sentry/utils/issueTypeConfig';
import {useRouteAnalyticsParams} from 'sentry/utils/routeAnalytics/useRouteAnalyticsParams';
import {useOrganization} from 'sentry/utils/useOrganization';
import {SectionKey} from 'sentry/views/issueDetails/context';
import {SidebarFoldSection} from 'sentry/views/issueDetails/foldSection';
import {useAiConfig} from 'sentry/views/issueDetails/hooks/useAiConfig';
import {Tab} from 'sentry/views/issueDetails/types';
import {useCurrentTab} from 'sentry/views/issueDetails/useGroupDetailsRoute';
import {useLLMContext} from 'sentry/views/seerExplorer/contexts/llmContext';
import {registerLLMContext} from 'sentry/views/seerExplorer/contexts/registerLLMContext';

import type {AutofixContentProps} from './autofixSectionTypes';
import {Resources} from './resources';
import {useOpenSeerDrawer} from './seerDrawer';

const LazyAutofixPreviews = lazy(() =>
  import('./autofixSectionPreviews').then(m => ({default: m.AutofixPreviews}))
);

interface AutofixSectionProps {
  group: Group;
  project: Project;
}

export function AutofixSection({group, project}: AutofixSectionProps) {
  const organization = useOrganization();
  const aiConfig = useAiConfig(group, project);
  const isOnAutofixTab = useCurrentTab() === Tab.AUTOFIX;

  const issueTypeConfig = getConfigForIssueType(group, project);

  const issueTypeSupportsSeer =
    issueTypeConfig.autofix || issueTypeConfig.issueSummary.enabled;

  const {data} = useQuery({
    ...explorerAutofixApiOptions(organization.slug, group.id),
    enabled: aiConfig.areAiFeaturesAllowed && issueTypeSupportsSeer,
  });
  const runState = data?.autofix ?? null;
  const isAutofixChatOpen = useIsSingleRunChatOpen(
    getAutofixRunId(isSingleRunAutofix(runState) ? runState : null)
  );

  if (!aiConfig.areAiFeaturesAllowed || !issueTypeSupportsSeer) {
    if (!issueTypeConfig.resources) {
      return null;
    }

    return (
      <SidebarFoldSection
        title={
          <Flex>
            <Text size="md">{t('Resources')}</Text>
          </Flex>
        }
        sectionKey={SectionKey.SEER}
        preventCollapse={false}
      >
        <Resources
          configResources={issueTypeConfig.resources}
          platform={group.platform}
          group={group}
        />
      </SidebarFoldSection>
    );
  }

  const startCollapsed = isOnAutofixTab || isAutofixChatOpen;

  return (
    <SidebarFoldSection
      // The autofix tab already shows the full analysis, so start collapsed
      // there. Opening it on that tab shouldn't change the saved preference
      // for every other tab, and the key remounts it so each tab starts from
      // its own state.
      key={`${isOnAutofixTab}-${isAutofixChatOpen}`}
      title={
        <Flex align="center" gap="xs">
          <Text size="md">{t('Seer Autofix')}</Text>
          <IconSeer />
        </Flex>
      }
      sectionKey={SectionKey.SEER}
      preventCollapse={false}
      initialCollapse={startCollapsed}
      disableCollapsePersistence={startCollapsed}
    >
      <AutofixQuotaContent aiConfig={aiConfig} group={group} project={project} />
    </SidebarFoldSection>
  );
}

const AutofixQuotaContent = registerLLMContext(
  'autofix',
  OverrideOrDefault({
    overrideName: 'component:ai-configure-seer-quota-sidebar',
    defaultComponent: AutofixContent,
  })
);

export function AutofixContent({aiConfig, group, project}: AutofixContentProps) {
  const autofix = useExplorerAutofix(group);
  const {isPending, needOrgSetup, needProjSetup, setupType} = useAutofixSetupStep({
    seerReposLinked: aiConfig.seerReposLinked,
  });

  useAutoTriggerAutofix({autofix, group});

  const autofixContextData = useMemo(() => {
    if (!autofix.runState) {
      return null;
    }

    const data: Record<string, string> = {autofixStatus: autofix.runState.status};

    const sections = getOrderedAutofixSections(autofix.runState);

    for (const section of sections) {
      const artifact = getAutofixArtifactFromSection(section);
      if (!artifact) {
        continue;
      }

      if (isCodeChangesArtifact(artifact)) {
        // Summarize code changes as file names only to avoid bloating context with full diffs
        const filesByRepo: Record<string, string[]> = {};
        for (const filePatch of artifact) {
          const files = filesByRepo[filePatch.repo_name] ?? [];
          files.push(filePatch.patch.target_file);
          filesByRepo[filePatch.repo_name] = files;
        }
        const parts = Object.entries(filesByRepo).map(
          ([repo, files]) => `${repo}: ${files.join(', ')}`
        );
        data.codeChanges = parts.join('\n');
      } else {
        const md = artifactToMarkdown(artifact, 2);
        if (md) {
          if (isRootCauseSection(section)) {
            data.rootCause = md;
          } else if (isSolutionSection(section)) {
            data.solution = md;
          } else if (isPullRequestsSection(section)) {
            data.pullRequests = md;
          } else if (isCodingAgentsSection(section)) {
            data.codingAgents = md;
          }
        }
      }
    }

    return data;
  }, [autofix.runState]);

  useLLMContext(autofixContextData);

  useRouteAnalyticsParams({
    seerNeedOrgSetup: isPending ? undefined : needOrgSetup,
    seerNeedProjSetup:
      isPending || aiConfig.isAutofixSetupLoading ? undefined : needProjSetup,
  });

  const isLoadingRun =
    autofix.isLoading || (autofix.isPolling && !autofix.runState?.blocks?.length);
  const showRunPlaceholder = isLoadingRun && !autofix.isWaitingForRun;

  if (isPending || aiConfig.isAutofixSetupLoading || showRunPlaceholder) {
    return <Placeholder height="160px" />;
  }

  if (setupType) {
    return <AutofixSetupCard group={group} project={project} setupType={setupType} />;
  }

  return <AutofixArtifacts autofix={autofix} group={group} project={project} />;
}

interface AutofixArtifactsProps {
  autofix: ReturnType<typeof useExplorerAutofix>;
  group: Group;
  project: Project;
}

function AutofixArtifacts({autofix, group, project}: AutofixArtifactsProps) {
  const sections = useMemo(
    () => getOrderedAutofixSections(autofix.runState),
    [autofix.runState]
  );

  const referrer = autofix.runState?.blocks?.[0]?.message?.metadata?.referrer;

  if (!sections.length) {
    return <AutofixEmptyState autofix={autofix} group={group} project={project} />;
  }

  return (
    <LazyLoad
      LazyComponent={LazyAutofixPreviews}
      loadingFallback={<Placeholder height="160px" />}
      sections={sections}
      group={group}
      project={project}
      referrer={referrer}
      singleRunId={
        autofix.runState && isSingleRunAutofix(autofix.runState)
          ? getAutofixRunId(autofix.runState)
          : undefined
      }
    />
  );
}

interface AutofixEmptyStateProps {
  autofix: ReturnType<typeof useExplorerAutofix>;
  group: Group;
  project: Project;
}

function AutofixEmptyState({autofix, group, project}: AutofixEmptyStateProps) {
  const {openSeerDrawer} = useOpenSeerDrawer({group, project});

  const referrer = autofix.runState?.blocks?.[0]?.message?.metadata?.referrer;

  return (
    <AutofixStartCard
      autofix={autofix}
      group={group}
      referrer={referrer}
      onStarted={openSeerDrawer}
      showOutOfCreditsNotice
    />
  );
}
