import type {Organization, Team} from 'sentry/types/organization';

/**
 * Used to determine if viewer can see project creation button
 */
export function canCreateProject(organization: Organization, teams?: Team[]) {
  if (organization.access.includes('project:admin')) {
    return true;
  }

  // Org allows member project creation (no longer requires team-roles)
  if (organization.allowMemberProjectCreation) {
    return true;
  }

  // Team admins can still create projects for their teams when member creation
  // is disabled. Without team-roles the only stored Team Admin role is the
  // auto-created personal team, which the backend does not honor.
  if (!organization.features.includes('team-roles')) {
    return false;
  }
  return Boolean(
    teams?.some(team => team.teamRole === 'admin' && team.access.includes('team:admin'))
  );
}
