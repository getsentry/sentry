import {useQuery} from '@tanstack/react-query';
import moment from 'moment-timezone';

import type {OnboardingRecentCreatedProject} from 'sentry/types/onboarding';
import type {Organization} from 'sentry/types/organization';
import type {Project} from 'sentry/types/project';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {isRetryableRequestError} from 'sentry/utils/queryClientConfig';
import {useProjects} from 'sentry/utils/useProjects';

const DEFAULT_POLL_INTERVAL_MS = 1000;
// Most SDK setups send their first event within a few minutes. After that the
// user has likely stepped away or hit a problem, so poll less often but keep
// going: stopping outright would leave the page stuck if the event arrives later.
const FAST_POLL_DURATION_MS = 5 * 60 * 1000;
const SLOW_POLL_INTERVAL_MS = 10 * 1000;

function firstEventPollInterval(project: Project) {
  const msSinceCreated = Date.now() - new Date(project.dateCreated).getTime();
  return msSinceCreated > FAST_POLL_DURATION_MS
    ? SLOW_POLL_INTERVAL_MS
    : DEFAULT_POLL_INTERVAL_MS;
}

type Props = {
  orgSlug: Organization['slug'];
  pollUntilFirstEvent?: boolean;
  projectSlug?: Project['slug'];
};

function isProjectActive(project: Project) {
  const olderThanOneHour = project
    ? moment.duration(moment().diff(project.dateCreated)).asHours() > 1
    : false;
  return !!(
    project?.firstTransactionEvent ||
    project?.hasReplays ||
    project?.hasSessions ||
    project?.firstEvent ||
    olderThanOneHour
  );
}

/**
 * The project overview the onboarding setup docs read. Exported so a
 * platform edit can drop the cached response for the edited project.
 */
export function recentCreatedProjectApiOptions({
  orgSlug,
  projectSlug,
}: {
  orgSlug: Organization['slug'];
  projectSlug: Project['slug'];
}) {
  return apiOptions.as<Project>()(
    '/projects/$organizationIdOrSlug/$projectIdOrSlug/overview/',
    {path: {organizationIdOrSlug: orgSlug, projectIdOrSlug: projectSlug}, staleTime: 0}
  );
}

// This hook will fetch the project details endpoint until a firstEvent (issue) is received
// It uses useProjects() to leverage already loaded data while also fetching for updates
export function useRecentCreatedProject({
  orgSlug,
  projectSlug,
  pollUntilFirstEvent,
}: Props): OnboardingRecentCreatedProject {
  const {projects, initiallyLoaded} = useProjects({
    slugs: projectSlug ? [projectSlug] : undefined,
    orgId: orgSlug,
  });

  const project =
    projectSlug && initiallyLoaded
      ? projects.find(p => p.slug === projectSlug)
      : undefined;

  const {isPending: isProjectLoading, data: freshProject} = useQuery({
    ...recentCreatedProjectApiOptions({orgSlug, projectSlug: projectSlug!}),
    enabled: !!projectSlug,
    refetchInterval: query => {
      if (!query.state.data) {
        // A failed first fetch leaves no data. Keep polling through transient
        // errors so the page still sees the first event; client errors fail
        // the same way on every attempt, so stop on those.
        return query.state.error && !isRetryableRequestError(query.state.error)
          ? false
          : DEFAULT_POLL_INTERVAL_MS;
      }
      const projectData = query.state.data.json;

      if (pollUntilFirstEvent) {
        return projectData.firstEvent ? false : firstEventPollInterval(projectData);
      }
      return isProjectActive(projectData) ? false : DEFAULT_POLL_INTERVAL_MS;
    },
  });

  if (isProjectLoading || !freshProject) {
    return {isProjectActive: project ? isProjectActive(project) : false, project};
  }

  return {isProjectActive: isProjectActive(freshProject), project: freshProject};
}
