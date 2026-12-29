import {Outlet} from 'react-router';

import {AnalyticsArea} from 'sentry/components/analyticsArea';

export default function OrganizationCreateLayout() {
  return (
    <AnalyticsArea name="organization-create">
      <Outlet />
    </AnalyticsArea>
  );
}
