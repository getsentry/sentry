import type {Project} from 'sentry/types/project';

import {BACKEND_PLATFORMS, FRONTEND_PLATFORMS, MOBILE_PLATFORMS} from './platforms';

export const categorizeProjects = (projects: Project[]) => {
  const otherProjects: Project[] = [];
  const backendProjects: Project[] = [];
  const frontendProjects: Project[] = [];
  const mobileProjects: Project[] = [];

  projects.forEach(project => {
    if (project?.platform && FRONTEND_PLATFORMS.includes(project.platform)) {
      frontendProjects.push(project);
    } else if (project?.platform && MOBILE_PLATFORMS.includes(project.platform)) {
      mobileProjects.push(project);
    } else if (project?.platform && BACKEND_PLATFORMS.includes(project.platform)) {
      backendProjects.push(project);
    } else {
      otherProjects.push(project);
    }
  });

  return {otherProjects, frontendProjects, mobileProjects, backendProjects};
};
