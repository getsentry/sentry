import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import type {WidgetBuilderSearchBarProps} from 'sentry/views/dashboards/datasetConfig/base';
import {PreprodSearchBar} from 'sentry/views/preprod/components/preprodSearchBar';

export function MobileAppSizeSearchBar({
  widgetQuery,
  onSearch,
  portalTarget,
  onClose,
}: Pick<
  WidgetBuilderSearchBarProps,
  'widgetQuery' | 'onSearch' | 'portalTarget' | 'onClose'
>) {
  const {
    selection: {projects},
  } = usePageFilters();

  return (
    <PreprodSearchBar
      initialQuery={widgetQuery.conditions}
      projects={projects}
      onSearch={onSearch}
      portalTarget={portalTarget}
      searchSource="dashboards"
      onChange={(query, state) => {
        onClose?.(query, {validSearch: state.queryIsValid});
      }}
    />
  );
}
