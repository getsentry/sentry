import {Outlet} from 'react-router';

import {AnalyticsArea} from 'sentry/components/analyticsArea';

export default function NewProjectLayout() {
  return (
    <AnalyticsArea name="new-project">
      <Outlet />
    </AnalyticsArea>
  );
}
