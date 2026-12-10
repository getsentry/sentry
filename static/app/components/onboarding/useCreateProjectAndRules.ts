import {useCallback} from 'react';
import * as Sentry from '@sentry/react';
import {useIsMutating, useMutation, useMutationState} from '@tanstack/react-query';

import {removeProject} from 'sentry/actionCreators/projects';
import type {OnboardingSelectedSDK} from 'sentry/types/onboarding';
import type {Project} from 'sentry/types/project';
import type {RequestError} from 'sentry/utils/requestError/requestError';
import {useApi} from 'sentry/utils/useApi';
import {useOrganization} from 'sentry/utils/useOrganization';
import type {useCreateNotificationAction} from 'sentry/views/projectInstall/issueAlertNotificationOptions';
import type {RequestDataFragment} from 'sentry/views/projectInstall/issueAlertOptions';

import {useCreateProject} from './useCreateProject';
import {
  type CreatedProjectWorkflow,
  type ProjectWorkflowVariables,
  useCreateProjectWorkflow,
} from './useCreateProjectWorkflow';
const MUTATION_KEY = 'create-project-and-rules';

type Variables = {
  alertRuleConfig: Partial<RequestDataFragment>;
  getIntegrationAction: ReturnType<
    typeof useCreateNotificationAction
  >['getIntegrationAction'];
  platform: OnboardingSelectedSDK;
  projectName: string;
  team?: string;
};

type Response = {
  project: Project;
  workflowIds: string[];
  notificationRule?: CreatedProjectWorkflow;
};

type IntegrationAction = ReturnType<Variables['getIntegrationAction']>;

/**
 * The workflow created alongside a new project. Also used when onboarding
 * edits its project's destination, so the edited project ends up with the
 * same workflow a fresh creation would have.
 */
export function getProjectWorkflowVariables({
  project,
  alertRuleConfig,
  integrationAction,
}: {
  alertRuleConfig: Partial<RequestDataFragment> | undefined;
  integrationAction: IntegrationAction;
  project: Project;
}): ProjectWorkflowVariables {
  return {
    projectId: project.id,
    name: project.name,
    conditions: alertRuleConfig?.conditions,
    isHighPriority:
      (alertRuleConfig?.defaultRules ?? true) && !alertRuleConfig?.shouldCreateCustomRule,
    actions: [
      ...(alertRuleConfig?.actions ?? []),
      ...(integrationAction ? [integrationAction] : []),
    ],
    frequency: alertRuleConfig?.frequency,
  };
}

function useRollbackProject() {
  const api = useApi();
  const organization = useOrganization();

  return useCallback(
    async (project: Project) => {
      Sentry.logger.error('Rolling back project', {projectToRollback: project});

      try {
        // Rolling back the project also deletes its associated alert rules
        // due to the cascading delete constraint.
        await removeProject({
          api,
          orgSlug: organization.slug,
          projectSlug: project.slug,
          origin: 'getting_started',
        });
      } catch (err) {
        Sentry.withScope(scope => {
          // oxlint-disable-next-line react/invariant
          scope.setExtra('error', err);
          Sentry.captureMessage('Failed to rollback project');
        });
      }
    },
    [api, organization.slug]
  );
}

export function useCreateProjectAndRules() {
  const createProject = useCreateProject();
  const createProjectWorkflow = useCreateProjectWorkflow();
  const rollbackProject = useRollbackProject();

  return useMutation<Response, RequestError, Variables>({
    mutationKey: [MUTATION_KEY],
    mutationFn: async ({
      projectName,
      platform,
      alertRuleConfig,
      team,
      getIntegrationAction,
    }) => {
      const integrationAction = getIntegrationAction({
        shouldCreateRule: alertRuleConfig?.shouldCreateRule,
      });
      const shouldCreateWorkflow = Boolean(
        alertRuleConfig?.shouldCreateCustomRule || integrationAction
      );
      const project = await createProject.mutateAsync({
        name: projectName,
        platform,
        // The server-created default workflow only contains email. When an
        // integration is selected, create the combined workflow below instead.
        default_rules: (alertRuleConfig?.defaultRules ?? true) && !integrationAction,
        firstTeamSlug: team,
      });

      try {
        const workflow = shouldCreateWorkflow
          ? await createProjectWorkflow.mutateAsync(
              getProjectWorkflowVariables({project, alertRuleConfig, integrationAction})
            )
          : undefined;
        const notificationRule = integrationAction ? workflow : undefined;
        const workflowIds = workflow ? [workflow.id] : [];

        return {project, notificationRule, workflowIds};
      } catch (error) {
        await rollbackProject(project);
        throw error;
      }
    },
  });
}

export function useIsCreatingProjectAndRules() {
  return Boolean(useIsMutating({mutationKey: [MUTATION_KEY]}));
}

export function useCreateProjectAndRulesError(): RequestError | undefined {
  const mutations = useMutationState<RequestError | undefined>({
    filters: {mutationKey: [MUTATION_KEY]},
    select: mutation => mutation.state.error as RequestError | undefined,
  });

  if (mutations.length === 0) {
    return undefined;
  }

  return mutations[mutations.length - 1] ?? undefined;
}
