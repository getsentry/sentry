import {Outlet} from 'react-router';

import {NoAccess} from 'sentry/components/noAccess';
import {useOrganization} from 'sentry/utils/useOrganization';

export default function DashboardsContainer() {
  const organization = useOrganization();
  const canReadDashboards = organization.access.some(scope =>
    ['org:read', 'dashboard:read'].includes(scope)
  );

  return canReadDashboards ? <Outlet /> : <NoAccess />;
}
