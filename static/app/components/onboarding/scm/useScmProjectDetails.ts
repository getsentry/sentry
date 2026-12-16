import {useRef, useState} from 'react';
import isEqual from 'lodash/isEqual';
import type {z} from 'zod';

import {defaultFormOptions, useScrapsForm} from '@sentry/scraps/form';
import {toast} from '@sentry/scraps/toast';

import {captureProjectCreationFailure} from 'sentry/components/onboarding/captureProjectCreationFailure';
import {useCreateProjectAndRules} from 'sentry/components/onboarding/useCreateProjectAndRules';
import {t} from 'sentry/locale';
import type {Repository} from 'sentry/types/integrations';
import type {OnboardingSelectedSDK} from 'sentry/types/onboarding';
import type {Team} from 'sentry/types/organization';
import type {Project} from 'sentry/types/project';
import {trackAnalytics} from 'sentry/utils/analytics';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useProjects} from 'sentry/utils/useProjects';
import {useTeams} from 'sentry/utils/useTeams';
import {
  getRequestDataFragment,
  RuleAction,
} from 'sentry/views/projectInstall/issueAlertOptions';

import {linkProjectToRepository} from './linkProjectToRepository';
import {
  getScmProjectDetailsDefaultValues,
  scmProjectDetailsSchema,
} from './scmProjectDetailsForm';
import type {ProjectDetailsFormState} from './scmProjectDetailsTypes';
import {getScmDefaultProjectName} from './scmProjectName';
import {type NotificationSeed, useScmNotificationSeed} from './useScmNotificationSeed';

export interface ScmProjectDetailsCompletion {
  /** The created project, or the reused one on the unchanged back-nav path. */
  project: Project;
  /** The form state the project was created with. */
  projectDetailsForm: ProjectDetailsFormState;
}

interface UseScmProjectDetailsOptions {
  /**
   * Called once the step is done: a project was created (or an unchanged one
   * reused on the back-nav path) and the repo link attempted. Receives the
   * project and the submitted form state together so the host can persist
   * both and advance in one place.
   */
  onComplete: (completion: ScmProjectDetailsCompletion) => void;
  /** The form state of a restored session, read once on mount. */
  projectDetailsForm: ProjectDetailsFormState | undefined;
  selectedPlatform: OnboardingSelectedSDK | undefined;
  selectedRepository: Repository | undefined;
  /** Slug of an already-created project, used for the back-nav reuse check. */
  createdProjectSlug?: string;
}

/**
 * Owns the SCM-first project-details form: its Scraps form state and zod
 * validation, the create-project and repo-link flow on submit, and
 * project-creation analytics. The host renders the sections with `form`.
 */
export function useScmProjectDetails({
  onComplete,
  projectDetailsForm,
  selectedPlatform,
  selectedRepository,
  createdProjectSlug,
}: UseScmProjectDetailsOptions) {
  const organization = useOrganization();
  const {teams, fetching: isLoadingTeams} = useTeams();
  const {projects, initiallyLoaded: projectsLoaded} = useProjects();
  const createProjectAndRules = useCreateProjectAndRules();

  // The restored session: seeds the form, and is the baseline for the
  // unchanged-return (reuse) check in submit.
  const [savedForm] = useState(projectDetailsForm);

  const accessTeams = teams.filter((team: Team) => team.access.includes('team:admin'));
  const defaultTeamSlug = accessTeams[0]?.slug;
  // A member with no admin team who also cannot create one may still create a
  // project; the backend assigns a team, matching classic project creation.
  const isOrgMemberWithNoAccess =
    accessTeams.length === 0 && !organization.access.includes('project:admin');
  const defaultProjectName = getScmDefaultProjectName({
    repository: selectedRepository,
    platformKey: selectedPlatform?.key,
  });

  const existingProject = createdProjectSlug
    ? projects.find(p => p.slug === createdProjectSlug)
    : undefined;

  const form = useScrapsForm({
    ...defaultFormOptions,
    defaultValues: getScmProjectDetailsDefaultValues(savedForm),
    validators: {onDynamic: scmProjectDetailsSchema},
    onSubmit: ({value}) => submit(scmProjectDetailsSchema.parse(value)),
  });

  const notificationSeed = useScmNotificationSeed({
    saved: savedForm?.notificationSelection,
    onSeed: (seed: NotificationSeed) => {
      form.setFieldValue('provider', seed.provider, {dontUpdateMeta: true});
      form.setFieldValue('integrationId', seed.integrationId, {dontUpdateMeta: true});
      form.setFieldValue('channel', seed.channel, {dontUpdateMeta: true});
      if (seed.notifyViaIntegration) {
        form.setFieldValue('notifyViaIntegration', true, {dontUpdateMeta: true});
      }
    },
  });

  // Teams, the projects store and any saved notification selection must load
  // first, so the reuse check in submit can't be bypassed by a race. The
  // platform is picked outside this form, in its own section.
  const isReady =
    !!selectedPlatform &&
    !isLoadingTeams &&
    projectsLoaded &&
    notificationSeed.isSelectionSettled;

  // Guards against a second submit while the create -> repo-link -> onComplete
  // handoff runs.
  const isCompletingRef = useRef(false);

  async function submit(value: z.output<typeof scmProjectDetailsSchema>) {
    if (!selectedPlatform || !isReady || isCompletingRef.current) {
      return;
    }
    isCompletingRef.current = true;

    trackAnalytics('project_creation.project_details_create_clicked', {
      organization,
      variant: 'scm',
    });

    const projectName = value.projectName ?? defaultProjectName;
    const teamSlug = value.teamSlug ?? defaultTeamSlug ?? '';
    const {alertRuleConfig, notificationSelection, integrationAction} = value;
    const submittedForm: ProjectDetailsFormState = {
      projectName,
      teamSlug,
      alertRuleConfig,
      notificationSelection,
      wasNameManuallyModified: value.projectName !== undefined,
    };
    // Mirror the legacy project_creation_page.created `issue_alert` breakdown
    // (see createProject.tsx): Custom > Default > No Rule, derived from the
    // configured alert setting.
    const issueAlert = ISSUE_ALERT_ANALYTICS_VALUE[alertRuleConfig.alertSetting];

    // User navigated back and clicked Create without changing anything; skip
    // to completion without creating a duplicate. Any actual change abandons
    // the previous project and creates a new one, matching legacy onboarding.
    // Platform is compared against the project record because the Project
    // model tracks it; the rest is compared against the restored form.
    const nothingChanged =
      !!existingProject &&
      !!savedForm &&
      existingProject.platform === selectedPlatform.key &&
      projectName === savedForm.projectName &&
      teamSlug === savedForm.teamSlug &&
      alertRuleConfig.alertSetting === savedForm.alertRuleConfig?.alertSetting &&
      alertRuleConfig.interval === savedForm.alertRuleConfig?.interval &&
      alertRuleConfig.metric === savedForm.alertRuleConfig?.metric &&
      alertRuleConfig.threshold === savedForm.alertRuleConfig?.threshold &&
      isEqual(notificationSelection, savedForm.notificationSelection);

    // oxlint-disable-next-line react/todo
    try {
      if (existingProject && nothingChanged) {
        // Back-nav "nothing changed" path: no project or rules were created
        // this pass, so the rule breakdown reflects "nothing new created now"
        // while issue_alert echoes the configured setting.
        trackAnalytics('project_creation_page.created', {
          organization,
          project_id: existingProject.id,
          platform: selectedPlatform.key,
          issue_alert: issueAlert,
          notification_rule_created: false,
          workflow_ids: [],
          variant: 'scm',
        });
        onComplete({project: existingProject, projectDetailsForm: submittedForm});
        return;
      }

      const team = isOrgMemberWithNoAccess ? undefined : teamSlug;
      const creation = await createProjectAndRules
        .mutateAsync({
          projectName,
          platform: selectedPlatform,
          team,
          alertRuleConfig: getRequestDataFragment(alertRuleConfig),
          integrationAction,
        })
        .catch(error => {
          trackAnalytics('project_creation.project_details_create_failed', {
            organization,
            variant: 'scm',
          });
          toast.error(t('Failed to create project'));
          captureProjectCreationFailure({
            error,
            organization,
            team,
            accessTeams,
            variant: 'scm',
          });
          return null;
        });
      if (!creation) {
        return;
      }
      const {project, workflowIds, notificationRule} = creation;

      if (selectedRepository?.id) {
        await linkProjectToRepository({
          orgSlug: organization.slug,
          projectSlug: project.slug,
          repositoryId: selectedRepository.id,
        });
      }

      trackAnalytics('project_creation_page.created', {
        organization,
        project_id: project.id,
        platform: selectedPlatform.key,
        issue_alert: issueAlert,
        notification_rule_created: !!notificationRule,
        workflow_ids: workflowIds,
        variant: 'scm',
      });

      onComplete({project, projectDetailsForm: submittedForm});
    } finally {
      isCompletingRef.current = false;
    }
  }

  return {
    form,
    notificationSeed,
    defaultProjectName,
    defaultTeamSlug,
    isOrgMemberWithNoAccess,
    isReady,
    error: createProjectAndRules.error,
  };
}

const ISSUE_ALERT_ANALYTICS_VALUE: Record<RuleAction, 'Custom' | 'Default' | 'No Rule'> =
  {
    [RuleAction.DEFAULT_ALERT]: 'Default',
    [RuleAction.CUSTOMIZED_ALERTS]: 'Custom',
    [RuleAction.CREATE_ALERT_LATER]: 'No Rule',
  };
