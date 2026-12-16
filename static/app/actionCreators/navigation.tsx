import type {To} from 'react-router';
import type {Query} from 'history';

import {openModal} from '@sentry/scraps/modal/store';

import {ContextPickerModalContainer as ContextPickerModal} from 'sentry/components/contextPickerModal';
import {legacyLocationDescriptorToTo} from 'sentry/router/legacy/location';
import {ProjectsStore} from 'sentry/stores/projectsStore';
import {replaceRouterParams} from 'sentry/utils/replaceRouterParams';
import {normalizeUrl} from 'sentry/utils/url/normalizeUrl';

export function navigateTo(
  to: string | {pathname: string; query?: Query},
  navigate: (to: To) => void,
  projectIds: readonly string[]
) {
  let pathname: string;
  if (typeof to === 'string') {
    pathname = to;
  } else {
    pathname = to.pathname;
  }
  // Check for placeholder params
  const needOrg = pathname.includes(':orgId');
  const needProject = pathname.includes(':projectId') || pathname.includes(':project');
  const needTeam = pathname.includes(':teamId');
  const [projectId] = projectIds;
  const projectById =
    projectIds.length === 1 && projectId ? ProjectsStore.getById(projectId) : undefined;

  if (needOrg || needTeam || (needProject && !projectById)) {
    openModal(
      modalProps => (
        <ContextPickerModal
          {...modalProps}
          nextPath={to}
          needOrg={needOrg}
          needProject={needProject}
          needTeam={needTeam}
          onFinish={path => {
            modalProps.closeModal();
            return window.setTimeout(
              () => navigate(legacyLocationDescriptorToTo(normalizeUrl(path))),
              0
            );
          }}
        />
      ),
      {}
    );
  } else {
    if (projectById) {
      pathname = replaceRouterParams(pathname, {
        projectId: projectById.slug,
        project: projectById.id,
      });
    }
    // Preserve query string
    navigate(
      legacyLocationDescriptorToTo(
        normalizeUrl(typeof to === 'string' ? pathname : {...to, pathname})
      )
    );
  }
}
