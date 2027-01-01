import {PrebuiltDashboardRenderer} from 'sentry/views/dashboards/prebuiltDashboardRenderer';
import {PrebuiltDashboardId} from 'sentry/views/dashboards/utils/prebuiltDashboardId';
import {useTransactionGlobalFilters} from 'sentry/views/insights/mobile/screens/utils/useTransactionDashboardFilters';

export function PlatformizedScreenRenderingOverview() {
  const additionalGlobalFilters = useTransactionGlobalFilters();

  return (
    <PrebuiltDashboardRenderer
      prebuiltId={PrebuiltDashboardId.MOBILE_VITALS_SCREEN_RENDERING}
      additionalGlobalFilters={additionalGlobalFilters}
    />
  );
}
