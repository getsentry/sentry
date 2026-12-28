import type {OAuthApplication, OAuthOrganization, OAuthOrganizationSso} from './types';

/**
 * An application limited to one organization only needs SSO for the selected one.
 */
export function getRequiredSso(
  organizationSso: OAuthOrganizationSso[] | undefined,
  application: OAuthApplication,
  selectedOrganization: OAuthOrganization | undefined
): OAuthOrganizationSso[] {
  const all = organizationSso ?? [];
  return application.requiresOrgLevelAccess
    ? all.filter(({id}) => id === selectedOrganization?.id)
    : all;
}
