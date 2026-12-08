import {isActiveSuperuser} from 'sentry/utils/isActiveSuperuser';
import {useOrganization} from 'sentry/utils/useOrganization';

/**
 * Returns true if the user has access to replay data. The backend removes the
 * `replay:read` scope from members that the organization's replay permissions exclude.
 */
export function useHasReplayAccess() {
  const organization = useOrganization();

  return isActiveSuperuser() || organization.access.includes('replay:read');
}
