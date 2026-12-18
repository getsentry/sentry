import {DataCategory} from 'sentry/types/dataCategory';
import {useMaxPickableDays} from 'sentry/utils/useMaxPickableDays';
import {PrebuiltDashboardRenderer} from 'sentry/views/dashboards/prebuiltDashboardRenderer';
import {PrebuiltDashboardId} from 'sentry/views/dashboards/utils/prebuiltDashboardId';
import {ModulePageProviders} from 'sentry/views/insights/common/components/modulePageProviders';

export function PlatformizedResourceSummaryPage() {
  const maxPickableDays = useMaxPickableDays({dataCategories: [DataCategory.SPANS]});

  return (
    <ModulePageProviders
      moduleName="resource"
      maxPickableDays={maxPickableDays.maxPickableDays}
    >
      <PrebuiltDashboardRenderer
        prebuiltId={PrebuiltDashboardId.FRONTEND_ASSETS_SUMMARY}
      />
    </ModulePageProviders>
  );
}
