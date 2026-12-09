import type {Organization} from 'sentry/types/organization';

export function hasDatasetSelector(_organization: Organization): boolean {
  return true;
}
