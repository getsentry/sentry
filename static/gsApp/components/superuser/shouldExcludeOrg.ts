import type {Organization} from 'sentry/types/organization';

export function shouldExcludeOrg(organization?: Organization | null) {
  return organization?.slug === 'demo';
}
