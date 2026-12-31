import {useCallback, useState} from 'react';
import {IconCode} from '@sentry/icons/code';
import {IconCommit} from '@sentry/icons/commit';
import {IconSearch} from '@sentry/icons/search';
import type {SVGIconProps} from '@sentry/icons/svgIcon';
import {useQueryClient} from '@tanstack/react-query';

import {toast} from '@sentry/scraps/toast';

import {matchesAutofixRunId} from 'sentry/components/events/autofix/autofixRunId';
import {
  explorerAutofixApiOptions,
  isLegacyAutofixRun,
  useExplorerAutofix,
} from 'sentry/components/events/autofix/useExplorerAutofix';
import {t} from 'sentry/locale';
import {trackAnalytics} from 'sentry/utils/analytics';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import type {RequestError} from 'sentry/utils/requestError/requestError';
import {useOrganization} from 'sentry/utils/useOrganization';

import type {AutofixStateKey, MilestoneKey, OverviewRun} from './types';
import {OVERVIEW_SECTIONS} from './types';

export type ActionableSectionKey = Exclude<AutofixStateKey, 'merged' | 'review_pr'>;

interface ActionConfig {
  Icon: React.ComponentType<SVGIconProps>;
  action: 'create_plan' | 'generate_code' | 'draft_pr';
  busyLabel: string;
  description: string;
  handoffStep: 'root_cause' | 'solution' | 'code_changes';
  label: string;
  trigger: (
    autofix: Pick<ReturnType<typeof useExplorerAutofix>, 'startStep' | 'createPR'>,
    runId: string
  ) => Promise<unknown>;
  errorFallback?: string;
}

const ACTIONS: Record<ActionableSectionKey, ActionConfig> = {
  needs_investigation: {
    Icon: IconSearch,
    action: 'create_plan',
    busyLabel: t('Creating Plan…'),
    description: t('Seer stopped at a diagnosis. Review the root cause to continue.'),
    errorFallback: t('Seer could not start creating a plan.'),
    handoffStep: 'root_cause',
    label: t('Create Plan'),
    trigger: (autofix, runId) => autofix.startStep('solution', {runId}),
  },
  solution_ready: {
    Icon: IconCode,
    action: 'generate_code',
    busyLabel: t('Generating Code…'),
    description: t('Autofix proposed a fix. Continue the pipeline to generate code.'),
    errorFallback: t('Seer could not start generating code.'),
    handoffStep: 'solution',
    label: t('Generate code'),
    trigger: (autofix, runId) => autofix.startStep('code_changes', {runId}),
  },
  code_changes_ready: {
    Icon: IconCommit,
    action: 'draft_pr',
    busyLabel: t('Creating PR…'),
    description: t('Autofix wrote a diff. Review it and open a pull request.'),
    handoffStep: 'code_changes',
    label: t('Draft PR'),
    trigger: (autofix, runId) => autofix.createPR(runId),
  },
};

const SECTION_BY_MILESTONE = Object.fromEntries(
  OVERVIEW_SECTIONS.map(section => [section.milestone, section.key])
) as Record<MilestoneKey, AutofixStateKey>;

export function sectionKeyForMilestone(milestone: MilestoneKey): AutofixStateKey {
  return SECTION_BY_MILESTONE[milestone];
}

export function isActionableSection(
  sectionKey: AutofixStateKey
): sectionKey is ActionableSectionKey {
  return sectionKey in ACTIONS;
}

export function isSingleRunAtRootCause(run: OverviewRun, sectionKey: AutofixStateKey) {
  return Boolean(run.isSingleRun) && sectionKey === 'needs_investigation';
}

export function getProcessingLabel(
  sectionKey: AutofixStateKey,
  run: OverviewRun
): string {
  return isActionableSection(sectionKey) && !isSingleRunAtRootCause(run, sectionKey)
    ? ACTIONS[sectionKey].busyLabel
    : t('Working…');
}

export function useNextAction({
  run,
  sectionKey,
}: {
  run: OverviewRun;
  sectionKey: ActionableSectionKey;
}) {
  const organization = useOrganization();
  const queryClient = useQueryClient();
  const config = ACTIONS[sectionKey];
  const [isDispatched, setIsDispatched] = useState(false);

  const autofix = useExplorerAutofix(
    {id: run.groupId, shortId: run.shortId},
    {
      enabled: false,
      codingAgentAnalyticsSource: 'overview',
      onCodingAgentError: messages => messages.forEach(message => toast.error(message)),
    }
  );

  const verifyRunCanContinue = useCallback(async () => {
    const autofixQuery = explorerAutofixApiOptions(organization.slug, run.groupId);
    try {
      const response = await queryClient.fetchQuery({...autofixQuery, staleTime: 0});
      const runState = response.json.autofix;

      if (!matchesAutofixRunId(runState, run.seerRunId)) {
        toast.error(t('This Autofix run is no longer current. Refresh and try again.'));
        return false;
      }
      if (isLegacyAutofixRun(runState)) {
        toast.error(t('Start a new Autofix run to continue.'));
        return false;
      }
      return true;
    } catch (error) {
      const detail = (error as RequestError)?.responseJSON?.detail;
      toast.error(
        typeof detail === 'string'
          ? detail
          : t('Seer could not verify this Autofix run. Refresh and try again.')
      );
      queryClient.removeQueries({queryKey: autofixQuery.queryKey, exact: true});
      return false;
    }
  }, [organization.slug, queryClient, run.groupId, run.seerRunId]);

  const trigger = useCallback(async () => {
    setIsDispatched(true);
    trackAnalytics('autofix.overview.action_clicked', {
      organization,
      group_id: run.groupId,
      run_id: run.seerRunId,
      action: config.action,
      section: sectionKey,
    });
    try {
      if (!(await verifyRunCanContinue())) {
        setIsDispatched(false);
        return;
      }

      await config.trigger(autofix, run.seerRunId);
      queryClient.invalidateQueries(
        apiOptions.queryFilter(
          '/organizations/$organizationIdOrSlug/seer/autofix-overview/',
          {path: {organizationIdOrSlug: organization.slug}}
        )
      );
    } catch (error) {
      if (config.errorFallback) {
        const detail = (error as RequestError)?.responseJSON?.detail;
        toast.error(typeof detail === 'string' ? detail : config.errorFallback);
      }
      queryClient.removeQueries(
        apiOptions.queryFilter(
          '/organizations/$organizationIdOrSlug/issues/$issueId/autofix/',
          {path: {organizationIdOrSlug: organization.slug, issueId: run.groupId}}
        )
      );
      setIsDispatched(false);
    }
  }, [
    autofix,
    config,
    organization,
    queryClient,
    run.groupId,
    run.seerRunId,
    sectionKey,
    verifyRunCanContinue,
  ]);

  return {autofix, config, isDispatched, trigger, verifyRunCanContinue};
}
