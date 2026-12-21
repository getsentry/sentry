import {useCallback, useRef, useState} from 'react';
import * as Sentry from '@sentry/react';

import {toast} from '@sentry/scraps/toast';

import {useCreateProjectAndRules} from 'sentry/components/onboarding/useCreateProjectAndRules';
import type {CreatedProjectWorkflow} from 'sentry/components/onboarding/useCreateProjectWorkflow';
import {t} from 'sentry/locale';
import type {Repository} from 'sentry/types/integrations';
import type {OnboardingSelectedSDK} from 'sentry/types/onboarding';
import type {Team} from 'sentry/types/organization';
import type {Project} from 'sentry/types/project';
import {trackAnalytics} from 'sentry/utils/analytics';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useProjects} from 'sentry/utils/useProjects';
import {useTeams} from 'sentry/utils/useTeams';

import {linkProjectToRepository} from './linkProjectToRepository';
import {getScmDefaultProjectName} from './scmProjectName';

/**
 * The project created by this onboarding session. Sessions written while the
 * messaging experiment ran can also carry `messagingSelection`; it is ignored.
 */
export type CreatedProject = {slug: string};

export interface ScmProjectCreationResult {
  project: Project;
  /**
   * True when an already-created project was reused (back-nav with an
   * unchanged platform) instead of creating a new one.
   */
  reused: boolean;
  workflowIds: string[];
  notificationRule?: CreatedProjectWorkflow;
}

interface UseScmProjectCreationOptions {
  /**
   * The project created earlier in this onboarding session. Drives the
   * reuse-on-back check. Persisted via onCreatedProjectChange.
   */
  createdProject: CreatedProject | undefined;
  /**
   * Persists the created project (onboarding session state). Called
   * immediately after the project POST succeeds and before repository linking
   * or completion, so the duplicate-prevention handoff to SDK setup is never
   * skipped by a later failure.
   */
  onCreatedProjectChange: (createdProject: CreatedProject) => void;
  selectedRepository: Repository | undefined;
}

interface CreateOrReuseProjectOptions {
  /**
   * Runs after creation (or reuse) succeeds, while the duplicate-submit guard
   * is still held. Completion must happen inside the guarded window: the
   * projects store and session state update asynchronously, so a second click
   * after the guard released but before the re-render could pass the reuse
   * check with stale data and create a duplicate.
   */
  onSuccess: (result: ScmProjectCreationResult) => void;
  platform: OnboardingSelectedSDK;
}

/**
 * Project + default alert-rule creation for the SCM onboarding flow, called
 * when the user continues from the platform/features step.
 *
 * Owns the onboarding-specific concerns around useCreateProjectAndRules:
 * synchronous duplicate-submit protection, reuse of an unchanged project on
 * back-navigation, created-project persistence ordering, default team/name
 * resolution, and best-effort repository linking.
 */
export function useScmProjectCreation({
  createdProject,
  onCreatedProjectChange,
  selectedRepository,
}: UseScmProjectCreationOptions) {
  const organization = useOrganization();
  const {teams, fetching: isLoadingTeams} = useTeams();
  const {projects, initiallyLoaded: projectsLoaded} = useProjects();
  const createProjectAndRules = useCreateProjectAndRules();

  // The ref is the synchronous re-entry guard; the state drives busy/disabled
  // UI. See useScmProjectDetails for the same pattern and rationale.
  const isCreatingRef = useRef(false);
  const [isCreating, setIsCreating] = useState(false);

  // Callers must gate submission on this so the reuse check below can't be
  // bypassed by a race while the teams/projects stores load.
  const isDataPending = isLoadingTeams || !projectsLoaded;

  const createOrReuseProject = useCallback(
    async ({
      platform,
      onSuccess,
    }: CreateOrReuseProjectOptions): Promise<ScmProjectCreationResult | undefined> => {
      if (isCreatingRef.current) {
        return undefined;
      }

      // Reuse the project created earlier in this session (e.g. the user went
      // back after it received its first event) when its platform is
      // unchanged. A platform change abandons the old project and creates a
      // new one, matching the unchanged-return check in useScmProjectDetails.
      const existingProject = createdProject
        ? projects.find(p => p.slug === createdProject.slug)
        : undefined;
      if (existingProject && existingProject.platform === platform.key) {
        const result: ScmProjectCreationResult = {
          project: existingProject,
          reused: true,
          workflowIds: [],
        };
        onSuccess(result);
        return result;
      }

      const firstAdminTeam = teams.find((team: Team) =>
        team.access.includes('team:admin')
      );

      isCreatingRef.current = true;
      setIsCreating(true);
      // oxlint-disable-next-line react/todo
      try {
        const creation = await createProjectAndRules
          .mutateAsync({
            projectName: getScmDefaultProjectName({
              repository: selectedRepository,
              platformKey: platform.key,
            }),
            platform,
            team: firstAdminTeam?.slug,
            alertRuleConfig: {defaultRules: true},
            getIntegrationAction: () => {},
          })
          .catch(error => {
            toast.error(t('Failed to create project'));
            Sentry.captureException(error);
            return null;
          });
        if (!creation) {
          return undefined;
        }

        // Before the linking await below, so a reload during linking still
        // finds the project for the reuse check.
        onCreatedProjectChange({slug: creation.project.slug});

        // Recorded before the best-effort repository link: the project and its
        // rules exist at this point whatever linking does.
        trackAnalytics('onboarding.scm_project_created', {
          organization,
          platform: platform.key,
          project_id: creation.project.id,
          notification: creation.notificationRule ? 'integration' : 'email_only',
        });

        if (selectedRepository?.id) {
          await linkProjectToRepository({
            orgSlug: organization.slug,
            projectSlug: creation.project.slug,
            repositoryId: selectedRepository.id,
          });
        }

        const result: ScmProjectCreationResult = {
          project: creation.project,
          reused: false,
          workflowIds: creation.workflowIds,
          notificationRule: creation.notificationRule,
        };
        onSuccess(result);
        return result;
      } finally {
        isCreatingRef.current = false;
        setIsCreating(false);
      }
    },
    [
      createProjectAndRules,
      createdProject,
      onCreatedProjectChange,
      organization,
      projects,
      selectedRepository,
      teams,
    ]
  );

  return {createOrReuseProject, isCreating, isDataPending};
}
