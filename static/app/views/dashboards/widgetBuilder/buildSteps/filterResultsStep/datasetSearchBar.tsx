import type {WidgetBuilderSearchBarProps} from 'sentry/views/dashboards/datasetConfig/base';
import {WidgetType} from 'sentry/views/dashboards/types';

import {EventsSearchBar} from './eventsSearchBar';
import {IssuesSearchBar} from './issuesSearchBar';
import {LogsSearchBar} from './logsSearchBar';
import {MobileAppSizeSearchBar} from './mobileAppSizeSearchBar';
import {ReleaseSearchBar} from './releaseSearchBar';
import {SpansSearchBar} from './spansSearchBar';
import {TraceMetricsSearchBar} from './traceMetricsSearchBar';

interface DatasetSearchBarProps extends WidgetBuilderSearchBarProps {
  widgetType: WidgetType;
}

/**
 * The search bar for the 'Filter' step of the widget builder.
 */
export function DatasetSearchBar({widgetType, ...props}: DatasetSearchBarProps) {
  switch (widgetType) {
    case WidgetType.ERRORS:
    case WidgetType.TRANSACTIONS:
      return <EventsSearchBar {...props} />;
    case WidgetType.ISSUE:
      return <IssuesSearchBar {...props} />;
    case WidgetType.RELEASE:
      return <ReleaseSearchBar {...props} />;
    case WidgetType.LOGS:
      return <LogsSearchBar {...props} />;
    case WidgetType.SPANS:
      return <SpansSearchBar {...props} />;
    case WidgetType.TRACEMETRICS:
      return <TraceMetricsSearchBar {...props} />;
    case WidgetType.PREPROD_APP_SIZE:
      return <MobileAppSizeSearchBar {...props} />;
    default:
      throw new Error(`Unsupported widget type: ${widgetType}`);
  }
}
