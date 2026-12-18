import {PrebuiltDashboardRenderer} from 'sentry/views/dashboards/prebuiltDashboardRenderer';
import {PrebuiltDashboardId} from 'sentry/views/dashboards/utils/prebuiltDashboardId';

export function PlatformizedNextJsOverviewPage() {
  return (
    <PrebuiltDashboardRenderer
      prebuiltId={PrebuiltDashboardId.NEXTJS_FRONTEND_OVERVIEW}
    />
  );
}
