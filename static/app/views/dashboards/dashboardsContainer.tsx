import {useEffect} from 'react';
import {Outlet} from 'react-router';
import * as Sentry from '@sentry/react';

import {NoAccess} from 'sentry/components/noAccess';
import {useOrganization} from 'sentry/utils/useOrganization';

export default function DashboardsContainer() {
  const organization = useOrganization();
  // `Scope` does not list granular scopes such as `dashboard:read` yet.
  const canReadDashboards = (organization.access as string[]).includes('dashboard:read');

  useEffect(() => {
    if (!canReadDashboards) {
      Sentry.logger.info('Dashboards access denied', {
        org_role: organization.orgRole,
        access: organization.access.join(','),
      });
    }
  }, [canReadDashboards, organization.orgRole, organization.access]);

  return canReadDashboards ? <Outlet /> : <NoAccess />;
}
