import type {Group} from 'sentry/types/group';
import type {Organization} from 'sentry/types/organization';
import {normalizeUrl} from 'sentry/utils/url/normalizeUrl';

export function getShareUrl(organization: Organization, group: Group) {
  const path = `/organizations/${organization.slug}/share/issue/${group.shareId}/`;
  return `${window.location.origin}${normalizeUrl(path)}`;
}
