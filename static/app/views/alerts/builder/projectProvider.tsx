import {useLocation, useNavigate, Outlet, useOutletContext} from 'react-router';
import {useQuery} from '@tanstack/react-query';
import {parseAsString, useQueryStates} from 'nuqs';

import {Alert} from '@sentry/scraps/alert';

import {navigateTo} from 'sentry/actionCreators/navigation';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {t} from 'sentry/locale';
import type {Member} from 'sentry/types/organization';
import type {Project} from 'sentry/types/project';
import {useProjectMembersQueryOptions} from 'sentry/utils/members/projectMembers';
import {loadProjectQuery} from 'sentry/utils/url/pageFilterParsers';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useParams} from 'sentry/utils/useParams';
import {useProjects} from 'sentry/utils/useProjects';
import {useScrollToTop} from 'sentry/utils/useScrollToTop';
import {makeAlertsPathname} from 'sentry/views/alerts/pathnames';

type AlertBuilderOutletContext = {members: Member[] | undefined; project: Project};

function AlertBuilderOutlet(props: AlertBuilderOutletContext) {
  return <Outlet context={props} />;
}

export function useAlertBuilderOutlet() {
  return useOutletContext<AlertBuilderOutletContext>();
}

export default function AlertBuilderProjectProvider() {
  const organization = useOrganization();
  const location = useLocation();
  const {project: projectIds} = loadProjectQuery(location.search);
  const params = useParams<{projectId?: string}>();
  const navigate = useNavigate();
  const [{project: projectParam, referrer}] = useQueryStates({
    project: parseAsString,
    referrer: parseAsString,
  });
  useScrollToTop({location});

  const projectId = params.projectId || projectParam || undefined;
  const useFirstProject = projectId === undefined;

  const {projects, initiallyLoaded, fetching, fetchError} = useProjects();
  const project = useFirstProject
    ? (projects.find(p => p.isMember) ?? (projects.length && projects[0]))
    : projects.find(({slug}) => slug === projectId);

  const {data: members} = useQuery({
    ...useProjectMembersQueryOptions(project ? [project.id] : undefined),
    enabled: Boolean(project),
  });

  if (!initiallyLoaded || fetching) {
    return <LoadingIndicator />;
  }

  // If there's no project show the project selector modal
  if (!project && !fetchError) {
    navigateTo(
      makeAlertsPathname({path: '/wizard/', organization}) +
        `?referrer=${referrer ?? undefined}&project=:projectId`,
      navigate,
      projectIds
    );
  }

  // if loaded, but project fetching states incomplete or project can't be found, project doesn't exist
  if (!project || fetchError) {
    return (
      <Alert.Container>
        <Alert variant="warning" showIcon={false}>
          {t('The project you were looking for was not found.')}
        </Alert>
      </Alert.Container>
    );
  }

  return <AlertBuilderOutlet project={project} members={members} />;
}
