import {FieldKind} from 'sentry/utils/fields/types';
import {MutableSearch} from 'sentry/utils/tokenizeSearch';
import {WidgetType} from 'sentry/views/dashboards/types';
import type {
  PrebuiltDashboard,
  PrebuiltWidget,
} from 'sentry/views/dashboards/utils/prebuiltConfigs';
import {NEXTJS_FRONTEND_OVERVIEW_PREBUILT_CONFIG} from 'sentry/views/dashboards/utils/prebuiltConfigs/nextJsOverview/nextJsOverview';
import {SCORE_BREAKDOWN_WHEEL_TRACE_METRICS_WIDGET} from 'sentry/views/dashboards/widgetLibrary/webVitalsWidgets';
import {OVERVIEW_PAGE_ALLOWED_OPS as BACKEND_OVERVIEW_PAGE_ALLOWED_OPS} from 'sentry/views/insights/pages/backend/settings';
import {OVERVIEW_PAGE_ALLOWED_OPS as FRONTEND_OVERVIEW_PAGE_OPS} from 'sentry/views/insights/pages/frontend/settings';
import {SpanFields} from 'sentry/views/insights/types';

const SCORE_COLUMN = `performance_score(${SpanFields.TOTAL_SCORE})`;

// Same as the default client query, without the web vital span ops.
const CLIENT_QUERY = new MutableSearch('');
CLIENT_QUERY.addFilterValue(
  'span.op',
  `[${[...FRONTEND_OVERVIEW_PAGE_OPS, 'default'].join(',')}]`
);
CLIENT_QUERY.addFilterValues('!span.op', BACKEND_OVERVIEW_PAGE_ALLOWED_OPS);
CLIENT_QUERY.addFilterValue(SpanFields.IS_TRANSACTION, 'true');
CLIENT_QUERY.addFilterValues(
  `!${SpanFields.SENTRY_ORIGIN}`,
  ['auto.db.*', 'auto'],
  false
);

// The score column reads web vital spans, so the table drops it and the wheel
// carries the score.
function withoutScoreColumn(table: PrebuiltWidget): PrebuiltWidget {
  const scoreIndex = table.queries[0]?.fields?.indexOf(SCORE_COLUMN) ?? -1;
  const dropScore = (_: unknown, index: number) => index !== scoreIndex;
  return {
    ...table,
    tableWidths: table.tableWidths?.filter(dropScore),
    queries: table.queries.map(query => ({
      ...query,
      conditions: CLIENT_QUERY.formatString(),
      aggregates: query.aggregates.filter(aggregate => aggregate !== SCORE_COLUMN),
      fields: query.fields?.filter(dropScore),
      fieldAliases: query.fieldAliases?.filter(dropScore),
    })),
  };
}

/**
 * The Next.js Overview dashboard with web vitals read from trace metrics,
 * for orgs on `dashboards-web-vitals-trace-metrics`.
 */
export const NEXTJS_FRONTEND_OVERVIEW_TRACE_METRICS_PREBUILT_CONFIG: PrebuiltDashboard = {
  ...NEXTJS_FRONTEND_OVERVIEW_PREBUILT_CONFIG,
  filters: {
    globalFilter: [
      ...(NEXTJS_FRONTEND_OVERVIEW_PREBUILT_CONFIG.filters?.globalFilter ?? []),
      {
        dataset: WidgetType.TRACEMETRICS,
        tag: {
          key: SpanFields.TRANSACTION,
          name: SpanFields.TRANSACTION,
          kind: FieldKind.TAG,
        },
        value: '',
      },
    ],
  },
  widgets: NEXTJS_FRONTEND_OVERVIEW_PREBUILT_CONFIG.widgets.map(widget => {
    if (widget.id === SCORE_BREAKDOWN_WHEEL_TRACE_METRICS_WIDGET.id) {
      return {...SCORE_BREAKDOWN_WHEEL_TRACE_METRICS_WIDGET, layout: widget.layout};
    }
    if (widget.id === 'client-transactions-table') {
      return withoutScoreColumn(widget);
    }
    return widget;
  }),
};
