import type {SectionRoutes} from 'sentry/router/routeSectionManifest';
import {authV2Routes} from 'sentry/views/authV2/routes';

export function routes(): SectionRoutes {
  return {auth: [authV2Routes]};
}
