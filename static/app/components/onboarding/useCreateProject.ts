import {useMutation, useQueryClient, type QueryClient} from '@tanstack/react-query';

import {fetchOrganizationDetails} from 'sentry/actionCreators/organization';
import type {Client} from 'sentry/api';
import {ProjectsStore} from 'sentry/stores/projectsStore';
import type {OnboardingSelectedSDK} from 'sentry/types/onboarding';
import type {Project} from 'sentry/types/project';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {RequestError} from 'sentry/utils/requestError/requestError';
import {useApi} from 'sentry/utils/useApi';
import {useOrganization} from 'sentry/utils/useOrganization';

interface Variables {
  platform: OnboardingSelectedSDK;
  default_rules?: boolean;
  firstTeamSlug?: string;
  name?: string;
}

function createProject(
  api: Client,
  orgSlug: string,
  {firstTeamSlug, name, platform, default_rules}: Variables
): Promise<Project> {
  return api.requestPromise(
    firstTeamSlug
      ? getApiUrl('/teams/$organizationIdOrSlug/$teamIdOrSlug/projects/', {
          path: {organizationIdOrSlug: orgSlug, teamIdOrSlug: firstTeamSlug},
        })
      : getApiUrl('/organizations/$organizationIdOrSlug/projects/', {
          path: {organizationIdOrSlug: orgSlug},
        }),
    {
      method: 'POST',
      data: {
        platform: platform.key,
        name,
        default_rules: default_rules ?? true,
        origin: 'ui',
      },
    }
  );
}

/**
 * Whether the connection dropped before the whole response arrived: either the
 * request failed without a status, or a successful response lost its body.
 */
function isResponseLost(error: unknown): boolean {
  return (
    error instanceof RequestError && (error.status === undefined || error.status === 201)
  );
}

/**
 * Creates a project, and recovers when the response is lost.
 *
 * Browsers don't resend a POST that went out on a connection the server had
 * already closed. Sending it again blindly could create a second project,
 * because the server gives a taken name a new slug instead of rejecting it. So
 * first check whether the project was created.
 */
async function createProjectOnce(
  api: Client,
  queryClient: QueryClient,
  orgSlug: string,
  variables: Variables
): Promise<Project> {
  const knownIds = new Set(ProjectsStore.getState().projects.map(({id}) => id));

  try {
    return await createProject(api, orgSlug, variables);
  } catch (error) {
    // Without the known projects, an older one could pass for the new one.
    if (!isResponseLost(error) || ProjectsStore.isLoading()) {
      throw error;
    }

    let projects: Project[];
    try {
      const response = await queryClient.fetchQuery(
        apiOptions.as<Project[]>()('/organizations/$organizationIdOrSlug/projects/', {
          path: {organizationIdOrSlug: orgSlug},
          query: {all_projects: 1, query: variables.name},
          staleTime: 0,
        })
      );
      projects = response.json;
    } catch {
      throw error;
    }

    const created = projects.find(
      ({id, name}) => name === variables.name && !knownIds.has(id)
    );
    return created ?? createProject(api, orgSlug, variables);
  }
}

export function useCreateProject() {
  const api = useApi({persistInFlight: true});
  const queryClient = useQueryClient();
  const organization = useOrganization();

  return useMutation<Project, RequestError, Variables>({
    mutationFn: variables =>
      createProjectOnce(api, queryClient, organization.slug, variables),
    onSuccess: response => {
      ProjectsStore.onCreateSuccess(response);
      // Reload organization details since we've created a new project
      fetchOrganizationDetails(api, organization.slug);
    },
  });
}
