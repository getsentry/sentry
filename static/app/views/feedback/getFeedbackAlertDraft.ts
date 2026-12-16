import {ALL_ACCESS_PROJECTS} from 'sentry/components/pageFilters/constants';
import type {PageFilters} from 'sentry/types/core';
import {GroupCategory} from 'sentry/types/group';
import type {Organization} from 'sentry/types/organization';
import type {Project} from 'sentry/types/project';
import {
  DataConditionGroupLogicType,
  DataConditionType,
} from 'sentry/types/workflowEngine/dataConditions';
import type {AutomationDraft} from 'sentry/views/automations/automationDraftParams';
import {
  hasAllProjectsAutomationWriteAccess,
  hasAutomationWriteAccess,
} from 'sentry/views/automations/utils/permissions';

/**
 * Conditions every feedback alert starts with. Each feedback creates its own issue,
 * so only alert when one is created.
 */
const FEEDBACK_ALERT_CONDITIONS = {
  triggers: {
    logicType: DataConditionGroupLogicType.ANY_SHORT_CIRCUIT,
    conditions: [{type: DataConditionType.FIRST_SEEN_EVENT, comparison: true}],
  },
  actionFilters: [
    {
      logicType: DataConditionGroupLogicType.ALL,
      conditions: [
        {
          type: DataConditionType.ISSUE_CATEGORY,
          comparison: {value: GroupCategory.FEEDBACK, include: true},
        },
      ],
      actions: [],
    },
  ],
} satisfies AutomationDraft;

export function getFeedbackAlertDraft({
  organization,
  projects,
  selection,
}: {
  organization: Organization;
  projects: Project[];
  selection: PageFilters;
}): AutomationDraft {
  const draft = {
    ...FEEDBACK_ALERT_CONDITIONS,
    environment: selection.environments.length === 1 ? selection.environments[0] : null,
  };

  const allProjects = selection.projects.includes(ALL_ACCESS_PROJECTS);
  if (allProjects && hasAllProjectsAutomationWriteAccess(organization)) {
    return {...draft, allProjects: true};
  }
  if (!allProjects && selection.projects.length > 0) {
    return {...draft, projectIds: selection.projects.map(String)};
  }

  // Avoid listing every project in the URL for My Projects or a restricted All Projects.
  const fallback = projects.find(
    project =>
      project.isMember &&
      project.hasFeedbacks &&
      hasAutomationWriteAccess({organization, project})
  );
  return fallback ? {...draft, projectIds: [fallback.id]} : draft;
}
