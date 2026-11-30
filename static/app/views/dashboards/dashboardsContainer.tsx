import {Outlet} from 'react-router';

import {NoAccess} from 'sentry/components/noAccess';
import {useOrganization} from 'sentry/utils/useOrganization';

export default function DashboardsContainer() {
  const organization = useOrganization();
  // `Scope` does not list granular scopes such as `dashboard:read` yet.
  const canReadDashboards = (organization.access as string[]).includes('dashboard:read');

  return canReadDashboards ? <Outlet /> : <NoAccess />;
}
